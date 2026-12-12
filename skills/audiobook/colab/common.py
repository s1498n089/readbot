"""Readbot audiobook — Colab 端共用：口語稿 txt → 分段 → 切句 → 呼叫引擎 synth(text)→(wav, sr) → 加停頓串接 → mp3。

環境變數：
  RB_JOBS     要做的工作名（逗號分隔；對應 /content/rb/job/<名>.txt）
  RB_OUT      輸出資料夾（預設 /content/rb/out/<引擎>）
  RB_VOICE    語者（各引擎自己解讀）
  RB_BITRATE  mp3 位元率（預設 96k）
每段先存 <段>.wav（續跑時直接讀回、不重合成），再轉 <段>.mp3；整章另串一個 <章>.mp3。
"""
import json
import os
import re
import subprocess
import time

ROOT = "/content/rb"
HEAD = re.compile(r"^【(.+)】$")


def speak_title(t):
    t = t.strip().replace("　", "，")
    return t if t.endswith(("。", "？", "！")) else t + "。"


def read_segments(path):
    """口語稿 → (章名, [{id, title, paras}])。【標題】開新段；只有標題沒內文的段併進下一段。"""
    name = os.path.splitext(os.path.basename(path))[0]
    raw, cur = [], None
    for line in open(path, encoding="utf-8").read().splitlines():
        s = line.strip()
        if not s:
            continue
        m = HEAD.match(s)
        if m:
            cur = {"title": m.group(1), "lines": []}
            raw.append(cur)
            continue
        if cur is None:
            cur = {"title": "", "lines": []}
            raw.append(cur)
        cur["lines"].append(s)
    segs, carry = [], []
    for sg in raw:
        titles = carry + ([sg["title"]] if sg["title"] else [])
        if not sg["lines"]:
            carry = titles
            continue
        carry = []
        segs.append({"titles": titles, "lines": sg["lines"]})
    if carry and segs:
        segs[-1]["lines"] += [speak_title(t) for t in carry]
    out = []
    for k, sg in enumerate(segs):
        out.append({"id": f"{name}-{k:02d}", "title": " / ".join(sg["titles"]),
                    "paras": [speak_title(t) for t in sg["titles"]] + sg["lines"]})
    return name, out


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


def chunks(text, maxlen):
    """依句末標點切句、短句合併到 maxlen；單句過長就在 maxlen 內最後一個「，、：」切。"""
    sents = [x for x in re.split(r"(?<=[。！？；])", text) if x.strip()]
    out, buf = [], ""
    for s in sents:
        while len(s) > maxlen:
            cut = max(s.rfind(p, 0, maxlen) for p in "，、：")
            if cut < maxlen // 3:
                cut = maxlen - 1
            if buf:
                out.append(buf)
                buf = ""
            out.append(s[:cut + 1])
            s = s[cut + 1:]
        if len(buf) + len(s) <= maxlen:
            buf += s
        else:
            if buf:
                out.append(buf)
            buf = s
    if buf:
        out.append(buf)
    return [c.strip() for c in out if c.strip()]


def encode(src, dst, sr):
    br = os.environ.get("RB_BITRATE", "96k")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                    "-ar", str(sr), "-ac", "1", "-b:a", br, dst], check=True)


def run_job(synth, engine, voice="", maxlen=80, t2s=False):
    import numpy as np
    import soundfile as sf
    conv = None
    if t2s:
        from opencc import OpenCC
        conv = OpenCC("t2s")
    jobs = [j for j in os.environ.get("RB_JOBS", "").split(",") if j]
    outroot = os.environ.get("RB_OUT", f"{ROOT}/out/{engine}")
    for job in jobs:
        name, segs = read_segments(f"{ROOT}/job/{job}.txt")
        odir = os.path.join(outroot, name)
        os.makedirs(odir, exist_ok=True)
        full, sr0, t_audio, t_synth = [], None, 0.0, 0.0
        manifest = {"engine": engine, "voice": voice, "segments": []}
        for sg in segs:
            wavp = os.path.join(odir, sg["id"] + ".wav")
            if os.path.exists(wavp):
                wav, sr = sf.read(wavp, dtype="float32")
            else:
                pieces, sr, t0 = [], None, time.time()
                for para in sg["paras"]:
                    for ch in chunks(tts_text(para), maxlen):
                        w, sr = synth(conv.convert(ch) if conv else ch)
                        pieces.append(np.asarray(w, dtype=np.float32).reshape(-1))
                        pieces.append(np.zeros(int(sr * 0.25), np.float32))
                    pieces.append(np.zeros(int(sr * 0.45), np.float32))
                wav = np.concatenate(pieces)
                sf.write(wavp, wav, sr)
                dt = time.time() - t0
                t_synth += dt
                print(f"[{engine}] {sg['id']} 音訊 {len(wav) / sr:6.1f}s／合成 {dt:6.1f}s（RTF {dt / (len(wav) / sr):.2f}）"
                      f"  {sg['title'][:30]}", flush=True)
            sr0 = sr0 or sr
            t_audio += len(wav) / sr
            encode(wavp, os.path.join(odir, sg["id"] + ".mp3"), sr)
            full += [wav, np.zeros(int(sr * 1.0), np.float32)]
            manifest["segments"].append({"id": sg["id"], "title": sg["title"], "sec": round(len(wav) / sr, 1)})
        allwav = os.path.join(odir, name + "_all.wav")
        sf.write(allwav, np.concatenate(full), sr0)
        encode(allwav, os.path.join(odir, name + ".mp3"), sr0)
        os.remove(allwav)
        manifest.update({"audio_sec": round(t_audio, 1), "synth_sec_this_run": round(t_synth, 1)})
        json.dump(manifest, open(os.path.join(odir, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"[{engine}] {name} 完成：共 {t_audio / 60:.1f} 分鐘音訊，本次合成 {t_synth / 60:.1f} 分鐘", flush=True)
    print("RB_DONE", engine, flush=True)
