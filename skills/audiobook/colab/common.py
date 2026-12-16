"""Readbot audiobook — Colab 端的讀稿機：照讀稿機清單一個一個唸 synth(text)→(wav, sr)，加停頓串接成 mp3。

用語：音檔段＝從一個【標題】開始、對應一個 <章>-NN.mp3；段落＝口語稿的一行；片段＝清單裡的一個字串，模型一次唸一個。

工作佇列（run_queue；合成程式 eng_breeze.py 載入模型後呼叫它）：
  - 一個工作＝一章（＋一種聲音）的 JSON：{"name": 章, "voice": {聲音設定}, "bitrate": "96k", "pieces": [讀稿機清單]}。
  - 工作從兩個地方來：notebook 寫進 /content/rb/queue/ 的；從檔案面板上傳到 /content 的 *.rbjob.json（narrate.py job 產生）。
    依放進來的先後一個一個做：上傳的排在後面。開始做之前先移到 queue/running/。
  - 一個工作做完，在 /content 放 rb_out_<章>_<聲音>_<完成時間>.zip。暫存檔寫在 /content/rb/ 裡，寫完才搬過去：
    檔案面板上看到的 zip 都是完整的。檔名帶完成時間：同一章重做也是新的檔名。
    失敗就放 rb_failed_<章>_<聲音>_<時間>.txt（錯誤訊息），接著做下一個。
  - 佇列空了再等 RB_GRACE 秒（預設 300），還是沒有新工作，就放 /content/RB_DONE.txt（列出每個工作最後的結果）、結束。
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
import traceback
import zipfile

ROOT = os.environ.get("RB_ROOT", "/content/rb")  # VM 上的工作資料夾（本機測試時才改）
DROP = os.environ.get("RB_DROP", "/content")  # 檔案面板的最上層：上傳的工作檔落在這裡，zip 和記號檔也放這裡
HEAD = re.compile(r"^【([^【】]+)】$")  # 標題：獨立一行，裡面不能再有【】（frontend/app.js renderAudio 用同一條規則）
NAME = re.compile(r"[A-Za-z0-9_\-]+")  # 章名、聲音資料夾名：會變成路徑和檔名的一部分


def load_pieces(path):
    """讀稿機清單 → PIECES 這個 list。用 ast 只讀值、不執行檔案。"""
    for node in ast.parse(open(path, encoding="utf-8-sig").read()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "PIECES" for t in node.targets):
            items = ast.literal_eval(node.value)
            if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
                raise ValueError(f"{path}：PIECES 要是字串的 list")
            return items
    raise ValueError(f"{path}：找不到 PIECES = [...]")


def pieces_hash(items):
    """讀稿機清單的雜湊：寫進 manifest，unpack 拿來確認 zip 是用目前這一版清單合成的。"""
    return hashlib.sha1(json.dumps(items, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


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
    其他字串＝一個片段，送進模型一次（送之前 synth_job 會先用 tts_text 整理符號，再轉簡體）。"""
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


def encode(src, dst, sr, br="96k"):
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
NOTES = {"retried": 0, "still_cut": []}  # 這個工作的重唸次數、重唸到上限仍被切的片段：寫進 manifest 給驗收用


def say(synth, text, engine, sid, show=""):
    """唸一個片段。text 是整理好、轉成簡體的字串；show 是印 log 用的原文。
    合成出空白或無效的音訊，或結尾被切（模型太早結束），就換種子重唸（取樣有隨機性，換種子通常就好）。
    重唸完還是被切，就留結尾最收斂的那次；一次有效的音訊都沒有，就報錯。"""
    import numpy as np

    show = show or text
    best = None
    for k in range(RETRY + 1):
        again = k < RETRY  # 這次不行的話，還能不能再唸一次
        w, sr = synth(text, seed=42 + k)
        w = np.asarray(w, dtype=np.float32).reshape(-1)
        if not valid_audio(w, sr):
            NOTES["retried"] += again
            print(f"[{engine}] {sid} 合成出空白或無效的音訊（第 {k + 1} 次）：…{show[-12:]}", flush=True)
            continue
        end_db, quiet_ms = tail_metrics(w, sr)
        if not tail_cut(end_db, quiet_ms):
            return w, sr
        if best is None or end_db < best[2]:
            best = (w, sr, end_db, quiet_ms)
        if again:
            NOTES["retried"] += 1
            print(
                f"[{engine}] {sid} 結尾被切（{end_db:.0f} dB、安靜 {quiet_ms}ms），換種子重唸：…{show[-12:]}",
                flush=True,
            )
    if best is None:
        raise RuntimeError(f"{sid} 重唸 {RETRY} 次都合成不出有效的音訊：{show}")
    # 走到這裡＝每次都被切或無效：留結尾最收斂的那次，記進 manifest 的 still_cut（unpack 會列出來，請人抽聽）
    NOTES["still_cut"].append(f"{sid} …{show[-12:]}")
    print(
        f"[{engine}] {sid} 重唸 {RETRY} 次仍被切，留最好的一次（{best[2]:.0f} dB、安靜 {best[3]}ms）：…{show[-12:]}",
        flush=True,
    )
    return best[0], best[1]


def synth_job(job, synth, engine, label):
    """做一個工作：每個音檔段合成完存成 wav 快取（有就讀回）→ 每段 mp3、整章 mp3、manifest.json。回傳輸出資料夾。"""
    import numpy as np
    import soundfile as sf

    name, tag = job["name"], job["voice"]["tag"]
    segs = segments(job["pieces"], name)
    if not segs:
        raise ValueError("讀稿機清單裡沒有要唸的片段")
    odir = os.path.join(ROOT, "out", tag, name)
    os.makedirs(odir, exist_ok=True)
    # 先清掉這個工作上次的 mp3 和 manifest（wav 快取留著）：跑到一半失敗時，才不會留下新舊混在一起、看起來卻像完整的成果
    for f in os.listdir(odir):
        if f == "manifest.json" or (f.endswith(".mp3") and (f == f"{name}.mp3" or f.startswith(f"{name}-"))):
            os.remove(os.path.join(odir, f))
    NOTES["retried"], NOTES["still_cut"] = 0, []
    br = job.get("bitrate") or "96k"
    full, sr0, t_audio, t_synth = [], None, 0.0, 0.0
    manifest = {"engine": engine, "voice": label, "tag": tag, "pieces_sha1": pieces_hash(job["pieces"]), "segments": []}
    for sg in segs:
        key = hashlib.sha1("\n\n".join("\n".join(p) for p in sg["paras"]).encode("utf-8")).hexdigest()[:8]
        wavp = os.path.join(odir, f"{sg['id']}.{key}.wav")
        notep = os.path.join(odir, f"{sg['id']}.{key}.notes.json")  # 這段的重唸紀錄：讀回快取時一起還原，驗收才不會漏掉
        if os.path.exists(wavp):
            wav, sr = sf.read(wavp, dtype="float32")
            if os.path.exists(notep):
                with open(notep, encoding="utf-8") as f:
                    n = json.load(f)
                NOTES["retried"] += n.get("retried", 0)
                NOTES["still_cut"] += n.get("still_cut", [])
        else:
            before = (NOTES["retried"], len(NOTES["still_cut"]))
            pieces, sr, t0 = [], None, time.time()
            for para in sg["paras"]:
                for piece in para:
                    w, sr = say(synth, t2s(tts_text(piece)), engine, sg["id"], show=piece)
                    pieces.append(w)
                    pieces.append(np.zeros(int(sr * 0.25), np.float32))  # 每個片段之後
                pieces.append(np.zeros(int(sr * 0.45), np.float32))  # 段落結束再多停一點
            wav = np.concatenate(pieces)
            with open(notep, "w", encoding="utf-8") as f:
                n = {"retried": NOTES["retried"] - before[0], "still_cut": NOTES["still_cut"][before[1] :]}
                json.dump(n, f, ensure_ascii=False)
            part = wavp[:-4] + ".part.wav"  # 先寫暫存檔：寫到一半停掉，不會留下殘缺的快取
            sf.write(part, wav, sr)
            os.replace(part, wavp)
            dt = time.time() - t0
            t_synth += dt
            print(
                f"[{engine}] {sg['id']} 音訊 {len(wav) / sr:6.1f}s／合成 {dt:6.1f}s（RTF {dt / (len(wav) / sr):.2f}）"
                f"  {sg['title'][:30]}",
                flush=True,
            )
        sr0 = sr0 or sr
        t_audio += len(wav) / sr
        encode(wavp, os.path.join(odir, sg["id"] + ".mp3"), sr, br)
        full += [wav, np.zeros(int(sr * 1.0), np.float32)]  # 串整章時，每個音檔段之後
        manifest["segments"].append({"id": sg["id"], "title": sg["title"], "sec": round(len(wav) / sr, 1)})
    allwav = os.path.join(odir, name + "_all.wav")
    sf.write(allwav, np.concatenate(full), sr0)
    encode(allwav, os.path.join(odir, name + ".mp3"), sr0, br)
    os.remove(allwav)
    manifest.update(
        {
            "audio_sec": round(t_audio, 1),
            "synth_sec_this_run": round(t_synth, 1),
            "retried": NOTES["retried"],
            "still_cut": NOTES["still_cut"],
        }
    )
    with open(os.path.join(odir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"[{engine}] {name} 完成：共 {t_audio / 60:.1f} 分鐘音訊，本次合成 {t_synth / 60:.1f} 分鐘", flush=True)
    return odir


def stamp():
    """完成時間（月日-時分，VM 的時區）：放進 zip 和失敗記號的檔名，同一章重做也是新的檔名。"""
    return time.strftime("%m%d-%H%M")


def pack(odir, name, tag):
    """一個工作的成果（每段 mp3、整章 mp3、manifest.json）→ DROP/rb_out_<章>_<聲音>_<完成時間>.zip，裡面是 <聲音>/<章>/ 兩層。
    暫存檔寫在 ROOT 裡，寫完才搬到 DROP：檔案面板的最上層只會出現完整的 zip。"""
    final = os.path.join(DROP, f"rb_out_{name}_{tag}_{stamp()}.zip")
    part = os.path.join(ROOT, f"rb_out_{name}_{tag}.zip.part")
    with zipfile.ZipFile(part, "w") as z:
        for f in sorted(os.listdir(odir)):
            if f.endswith(".mp3") or f == "manifest.json":
                z.write(os.path.join(odir, f), f"{tag}/{name}/{f}")
    os.replace(part, final)
    return final


def job_files():
    """排隊中的工作檔：notebook 寫進 queue/ 的，加上上傳到 DROP 的 *.rbjob.json。依放進來的先後（同時放的照檔名）排。"""
    found = []
    for d, suffix in ((os.path.join(ROOT, "queue"), ".json"), (DROP, ".rbjob.json")):
        for f in os.listdir(d):
            if f.endswith(suffix):
                p = os.path.join(d, f)
                try:
                    found.append((os.path.getmtime(p), f, p))
                except OSError:  # 剛好被移走，或取消上傳
                    pass
    return [p for _, _, p in sorted(found)]


def mark_failed(path, label, msg):
    """工作失敗：在 DROP 放 rb_failed_<label>_<時間>.txt（錯誤訊息），工作檔移到 queue/failed/。"""
    with open(os.path.join(DROP, f"rb_failed_{label}_{stamp()}.txt"), "w", encoding="utf-8") as f:
        f.write(msg)
    if os.path.exists(path):
        os.replace(path, os.path.join(ROOT, "queue", "failed", os.path.basename(path)))


UPLOAD_WAIT = 300  # 讀不了的工作檔，放進來不到 5 分鐘的先當成還在上傳：先做後面的，等一下再讀


def read_job(path):
    """讀一個工作檔，檢查章名和聲音資料夾名。讀不了就丟 ValueError（檔案不見了是 FileNotFoundError）。"""
    try:
        with open(path, encoding="utf-8-sig") as f:
            job = json.load(f)
        name, tag = job["name"], job["voice"]["tag"]
    except (KeyError, TypeError) as e:
        raise ValueError(f"缺欄位或格式不對：{e!r}") from e
    if not (isinstance(name, str) and isinstance(tag, str) and NAME.fullmatch(name) and NAME.fullmatch(tag)):
        raise ValueError(f"章名、聲音資料夾名只能用英數、底線、連字號：{name!r}、{tag!r}")
    return job


def run_queue(make_synth, engine):
    """依序做工作佇列（規則見檔頭）。make_synth(voice) → (synth, 聲音說明)：每個工作照自己的聲音設定唸。"""
    q = os.path.join(ROOT, "queue")
    running = os.path.join(q, "running")
    for d in ("done", "failed", "running"):
        os.makedirs(os.path.join(q, d), exist_ok=True)
    for f in os.listdir(running):  # 上次做到一半就停掉的工作：放回佇列重做
        os.replace(os.path.join(running, f), os.path.join(q, f))
    grace = float(os.environ.get("RB_GRACE", "300"))
    result, idle = {}, None  # 工作 → 最後的結果（同一章失敗後補排成功，就算做完）
    while True:
        files = job_files()
        job, path = None, None
        for p in files:
            try:
                job, path = read_job(p), p
                break
            except FileNotFoundError:  # 剛好被移走，或取消上傳
                continue
            except ValueError as e:
                try:
                    if time.time() - os.path.getmtime(p) < UPLOAD_WAIT:  # 可能還在上傳
                        continue
                except OSError:
                    continue
                label = os.path.basename(p).split(".")[0]
                print(f"[{engine}] 工作檔讀不了，跳過：{p}（{e}）", flush=True)
                result[label] = "失敗"
                mark_failed(p, label, f"工作檔讀不了：{p}\n{e}\n")
        if path is None:
            if files:  # 只剩還在上傳的工作檔：等它傳完
                time.sleep(10)
                continue
            if idle is None:
                idle = time.time()
                print(f"[{engine}] 佇列空了，再等 {grace / 60:.0f} 分鐘，看有沒有新上傳的工作", flush=True)
            if time.time() - idle > grace:
                break
            time.sleep(10)
            continue
        idle = None
        name, tag = job["name"], job["voice"]["tag"]
        label = f"{name}_{tag}"
        cur = os.path.join(running, os.path.basename(path))
        os.replace(path, cur)  # 先移出佇列：做的時候又上傳同名的工作檔，也會排在後面另外做
        print(f"[{engine}] 開始 {label}（佇列裡還有 {len(files) - 1} 個工作檔）", flush=True)
        try:
            synth, voice_label = make_synth(job["voice"])
            z = pack(synth_job(job, synth, engine, voice_label), name, tag)
            print(f"[{engine}] 打包好 {z}（{os.path.getsize(z) / 1e6:.0f} MB）", flush=True)
            os.replace(cur, os.path.join(q, "done", os.path.basename(path)))
            result[label] = "做完"
        except Exception:
            err = traceback.format_exc()
            print(f"[{engine}] {label} 失敗：\n{err}", flush=True)
            result[label] = "失敗"
            mark_failed(cur, label, err)
    done = [k for k, v in result.items() if v == "做完"]
    failed = [k for k, v in result.items() if v == "失敗"]
    summary = (
        f"做完 {len(done)} 個：{'、'.join(done) or '（無）'}\n失敗 {len(failed)} 個：{'、'.join(failed) or '（無）'}\n"
    )
    with open(os.path.join(DROP, "RB_DONE.txt"), "w", encoding="utf-8") as f:
        f.write(summary)
    print("RB_DONE", summary.replace("\n", "；"), flush=True)
