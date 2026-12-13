"""Readbot audiobook — Colab 端的讀稿機：照讀稿機清單 <章>_pieces.py 一個一個唸 synth(text)→(wav, sr)，加停頓串接成 mp3。

用語：音檔段＝從一個【標題】開始、對應一個 <章>-NN.mp3；段落＝口語稿的一行；片段＝清單裡的一個字串，模型一次唸一個。

環境變數（notebook 的 rb_run 會設好）：
  RB_JOBS     要做的工作名（逗號分隔；對應 /content/rb/job/<名>_pieces.py）
  RB_OUT      輸出資料夾（每個聲音一個）
  RB_BITRATE  mp3 位元率（預設 96k）
每個音檔段先存 <段>.<內容雜湊>.wav 當快取：同一台 VM 上重跑，內容沒變就直接讀回，改過稿就重唸。再轉 <段>.mp3，整章另串一個 <章>.mp3。
narrate.py 在本機也 import 這個檔（check 用同一套分段規則），所以重的套件都在函式裡才 import。
"""

import ast
import hashlib
import json
import os
import re
import subprocess
import time

ROOT = "/content/rb"
HEAD = re.compile(r"^【([^【】]+)】$")  # 標題：獨立一行，裡面不能再有【】（frontend/app.js renderAudio 用同一條規則）


def load_pieces(path):
    """讀稿機清單 → PIECES 這個 list。用 ast 只讀值、不執行檔案。"""
    for node in ast.parse(open(path, encoding="utf-8-sig").read()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "PIECES" for t in node.targets):
            items = ast.literal_eval(node.value)
            if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
                raise ValueError(f"{path}：PIECES 要是字串的 list")
            return items
    raise ValueError(f"{path}：找不到 PIECES = [...]")


def merge_heads(raw, key):
    """[{title, <key>: [...]}] → [{titles, <key>}]：只有標題、沒有內文的音檔段併進下一段，結尾的併進最後一段。
    narrate.py 讀口語稿、segments() 讀清單都用這個；frontend/app.js renderAudio 照同一套規則。"""
    segs, carry = [], []
    for sg in raw:
        titles = carry + ([sg["title"]] if sg["title"] else [])
        if not sg[key]:
            carry = titles
            continue
        carry = []
        segs.append({"titles": titles, key: sg[key]})
    if carry and segs:
        segs[-1]["titles"] += carry
    return segs


def segments(items, name):
    """清單 → [{id, title, titles, paras}]，paras＝[[片段, …], …]。清單有三種元素：
    「【標題】」＝開始下一個音檔段（<章>-NN.mp3），只用來分段、不唸；
    空字串＝段落結束（停久一點）；
    其他字串＝一個片段，送進模型一次（送之前 run_job 會先用 tts_text 整理符號，再轉簡體）。"""
    raw, cur, para = [], None, None
    for item in items:
        s = item.strip()
        if not s:
            para = None
            continue
        m = HEAD.match(s)
        if m:
            cur, para = {"title": m.group(1), "paras": []}, None
            raw.append(cur)
            continue
        if cur is None:
            cur = {"title": "", "paras": []}
            raw.append(cur)
        if para is None:
            para = []
            cur["paras"].append(para)
        para.append(s)
    return [
        {"id": f"{name}-{k:02d}", "title": " / ".join(sg["titles"]), "titles": sg["titles"], "paras": sg["paras"]}
        for k, sg in enumerate(merge_heads(raw, "paras"))
    ]


_cc = None


def t2s(s):
    """繁轉簡（Breeze 官方範例是簡體）。只換字形，但會把不同的繁體字併成同一個簡體字（例：乾、幹 → 干），破音字可能因此唸錯。"""
    global _cc
    if _cc is None:
        from opencc import OpenCC

        _cc = OpenCC("t2s")
    return _cc.convert(s)


def tts_text(s):
    """送進 TTS 前的最後整理：括號改成停頓、去掉引號書名號。"""
    s = s.replace("」「", "、").replace("』『", "、")
    s = re.sub(r"[（(]", "，", s)
    s = re.sub(r"[）)]", "，", s)
    s = re.sub(r"[「」『』《》“”\"]", "", s)
    s = re.sub(r"，\s*(?=[，。！？；：、])", "", s)
    s = re.sub(r"([，。！？；：、])\s*，", r"\1", s)
    s = re.sub(r"，{2,}", "，", s)
    s = re.sub(r"([。！？])[。，]+", r"\1", s)
    s = re.sub(r"^[，、\s]+", "", s)
    return s.strip()


def weight(s):
    """估計唸起來多長：漢字和全形符號算 1，英數和半形符號算 0.3（一個英文字約等於一兩個漢字的時間）。"""
    return sum(0.3 if ord(c) < 128 else 1.0 for c in s)


def encode(src, dst, sr):
    br = os.environ.get("RB_BITRATE", "96k")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            src,
            "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar",
            str(sr),
            "-ac",
            "1",
            "-b:a",
            br,
            dst,
        ],
        check=True,
    )


def tail_metrics(w, sr):
    """結尾的樣子：(最後 30ms 的音量 dB, 結尾安靜了幾毫秒)。安靜＝低於 -45 dB。"""
    import numpy as np

    hop = max(1, int(sr * 0.01))
    n = len(w) // hop
    if n < 5:
        return -99.0, 0
    x = np.asarray(w[: n * hop], dtype=np.float64).reshape(n, hop)
    db = 20 * np.log10(np.sqrt((x**2).mean(axis=1)) + 1e-9)
    quiet = 0
    while quiet < n and db[n - 1 - quiet] < -45:
        quiet += 1
    k = n - quiet
    return (float(db[max(0, k - 3) : k].mean()) if k else -99.0), quiet * 10


def tail_cut(end_db, quiet_ms):
    """模型太早結束、最後一個字被切掉：結尾還很大聲（> -32 dB），後面又幾乎沒有安靜的尾巴（< 20ms）。"""
    return end_db > -32 and quiet_ms < 20


def valid_audio(w, sr):
    """空的、太短（< 0.2 秒）、有 NaN／Inf、或幾乎沒聲音（峰值 < 0.001），都不算合成成功。"""
    import numpy as np

    return w.size >= int(sr * 0.2) and bool(np.isfinite(w).all()) and float(np.abs(w).max()) >= 1e-3


RETRY = 3  # 換種子重唸的次數上限


def say(synth, text, engine, sid, show=""):
    """唸一個片段。text 是整理好、轉成簡體的字串；show 是印 log 用的原文。
    合成出空白或無效的音訊，或結尾被切（模型太早結束），就換種子重唸（取樣有隨機性，換種子通常就好）。
    重唸完還是被切，就留結尾最收斂的那次；一次有效的音訊都沒有，就報錯。"""
    import numpy as np

    show = show or text
    best = None
    for k in range(RETRY + 1):
        w, sr = synth(text, seed=42 + k)
        w = np.asarray(w, dtype=np.float32).reshape(-1)
        if not valid_audio(w, sr):
            print(f"[{engine}] {sid} 合成出空白或無效的音訊（第 {k + 1} 次）：…{show[-12:]}", flush=True)
            continue
        end_db, quiet_ms = tail_metrics(w, sr)
        if not tail_cut(end_db, quiet_ms):
            return w, sr
        if best is None or end_db < best[2]:
            best = (w, sr, end_db, quiet_ms)
        print(f"[{engine}] {sid} 結尾被切（{end_db:.0f} dB、安靜 {quiet_ms}ms），換種子重唸：…{show[-12:]}", flush=True)
    if best is None:
        raise RuntimeError(f"{sid} 重唸 {RETRY} 次都合成不出有效的音訊：{show}")
    # 走到這裡＝每次都被切或無效：留結尾最收斂的那次，並印出提醒（驗收時在合成格的輸出找「仍被切」，請人抽聽）
    print(
        f"[{engine}] {sid} 重唸 {RETRY} 次仍被切，留最好的一次（{best[2]:.0f} dB、安靜 {best[3]}ms）：…{show[-12:]}",
        flush=True,
    )
    return best[0], best[1]


def run_job(synth, engine, voice=""):
    import numpy as np
    import soundfile as sf

    jobs = [j for j in os.environ.get("RB_JOBS", "").split(",") if j]
    outroot = os.environ.get("RB_OUT", f"{ROOT}/out/{engine}")
    for job in jobs:
        segs = segments(load_pieces(f"{ROOT}/job/{job}_pieces.py"), job)
        odir = os.path.join(outroot, job)
        os.makedirs(odir, exist_ok=True)
        # 先清掉這個工作上次的 mp3 和 manifest（wav 快取留著）：跑到一半失敗時，才不會留下新舊混在一起、看起來卻像完整的成果
        for f in os.listdir(odir):
            if f == "manifest.json" or (f.endswith(".mp3") and (f == f"{job}.mp3" or f.startswith(f"{job}-"))):
                os.remove(os.path.join(odir, f))
        full, sr0, t_audio, t_synth = [], None, 0.0, 0.0
        manifest = {"engine": engine, "voice": voice, "tag": os.path.basename(outroot.rstrip("/")), "segments": []}
        for sg in segs:
            key = hashlib.sha1("\n\n".join("\n".join(p) for p in sg["paras"]).encode("utf-8")).hexdigest()[:8]
            wavp = os.path.join(odir, f"{sg['id']}.{key}.wav")
            if os.path.exists(wavp):
                wav, sr = sf.read(wavp, dtype="float32")
            else:
                pieces, sr, t0 = [], None, time.time()
                for para in sg["paras"]:
                    for piece in para:
                        w, sr = say(synth, t2s(tts_text(piece)), engine, sg["id"], show=piece)
                        pieces.append(w)
                        pieces.append(np.zeros(int(sr * 0.25), np.float32))  # 每個片段之後
                    pieces.append(np.zeros(int(sr * 0.45), np.float32))  # 段落結束再多停一點
                wav = np.concatenate(pieces)
                sf.write(wavp, wav, sr)
                dt = time.time() - t0
                t_synth += dt
                print(
                    f"[{engine}] {sg['id']} 音訊 {len(wav) / sr:6.1f}s／合成 {dt:6.1f}s（RTF {dt / (len(wav) / sr):.2f}）"
                    f"  {sg['title'][:30]}",
                    flush=True,
                )
            sr0 = sr0 or sr
            t_audio += len(wav) / sr
            encode(wavp, os.path.join(odir, sg["id"] + ".mp3"), sr)
            full += [wav, np.zeros(int(sr * 1.0), np.float32)]  # 串整章時，每個音檔段之後
            manifest["segments"].append({"id": sg["id"], "title": sg["title"], "sec": round(len(wav) / sr, 1)})
        allwav = os.path.join(odir, job + "_all.wav")
        sf.write(allwav, np.concatenate(full), sr0)
        encode(allwav, os.path.join(odir, job + ".mp3"), sr0)
        os.remove(allwav)
        manifest.update({"audio_sec": round(t_audio, 1), "synth_sec_this_run": round(t_synth, 1)})
        json.dump(
            manifest, open(os.path.join(odir, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1
        )
        print(f"[{engine}] {job} 完成：共 {t_audio / 60:.1f} 分鐘音訊，本次合成 {t_synth / 60:.1f} 分鐘", flush=True)
    print("RB_DONE", engine, flush=True)
