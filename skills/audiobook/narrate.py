"""
Readbot audiobook 工具：檢查口語稿、估長度、產生 Colab 推論 notebook（Breeze TTS 2）。

口語稿格式（<章>.txt，就是要唸出來的字）：
  - 一行一段，段與段之間空一行。
  - 【…】獨立一行＝一個音檔段落（<章>-NN.mp3）的開頭。標題只用來分段與在看板上顯示，不唸。
  - 只有標題、沒有內文的段落併進下一段，結尾的併進最後一段。
  分段規則三處要一致：本檔 read_segments、colab/common.py read_segments、frontend/app.js renderAudio。

子命令（uv run --project "<PLUGIN_DIR>" python "<PLUGIN_DIR>/skills/audiobook/narrate.py" …）：
  check <script.txt> [--src ch.ipynb]   唸不出來的殘留；給 --src 時列出書上有、稿子沒提到的節號與圖號
  stats <script.txt> ...                每段字數、估計分鐘與合成時間
  colab <out.ipynb> --job <章>=<口語稿.txt> ... [--voice <聲音描述>]... [--ref-audio <錄音> --ref-text <逐字稿>]
                                        產生 Colab notebook（口語稿內嵌）
"""

import argparse
import base64
import hashlib
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
CPM = 260  # 估計語速：每分鐘字數（漢字＋英文字）
RTF = 3.3  # Breeze TTS 2 在 Colab L4（保守模式）的合成時間 ÷ 音檔長度（2026-12 試聽實測）
MAX_REF_BYTES = 3 * 1024 * 1024  # 自己的錄音內嵌進 notebook，太大會拖慢 Colab
HEAD = re.compile(r"^【(.+)】$")


def read_segments(text):
    """口語稿 → [{"titles": [...], "lines": [...]}]。規則見檔頭。"""
    raw, cur = [], None
    for line in text.splitlines():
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
        segs[-1]["titles"] += carry
    return segs


def count_units(s):
    return len(re.findall(r"[一-鿿]", s)) + len(re.findall(r"[A-Za-z]+|\d+(?:\.\d+)?", s))


# ───────────────────────── check ─────────────────────────

BAD = [
    (re.compile(r"\*\*|__|`|\$|!\[|\]\(|\|"), "markdown 殘留"),
    (re.compile(r"https?://|www\."), "網址"),
    (re.compile(r"^(>|[-*+]\s|#)"), "行首 markdown 符號"),
    (re.compile(r"<[^>]+>"), "HTML 標籤"),
]
WARN = [
    (re.compile(r"[_{}\\^=\[\]→@#~]"), "唸不出來的符號"),
    (re.compile(r"[A-Za-z0-9 .,:;'\"()\-]{45,}"), "一長串英數（可能是沒改寫的程式碼）"),
]
SECNUM = re.compile(r"(?<![\w.])((?:\d+|[A-Z])(?:\.\d+)+)(?![\w]|\.\d)")
FIGNUM = re.compile(r"^\*\*(?:圖|Figure|Fig\.)\s*([0-9A-Za-z]+(?:[.\-－][0-9A-Za-z]+)*)\*\*")


def source_refs(ipynb):
    """本文 ipynb → (節號清單, 圖號清單)，依出現順序、去重。略過圍欄裡的行（程式碼註解的 # 不是標題）。"""
    nb = json.load(open(ipynb, encoding="utf-8"))
    secs, figs = [], []
    for c in nb.get("cells", []):
        if c.get("cell_type") != "markdown":
            continue
        src = c.get("source", "")
        fence = False
        for ln in ("".join(src) if isinstance(src, list) else src).splitlines():
            if ln.lstrip().startswith("```"):
                fence = not fence
                continue
            if fence:
                continue
            h = re.match(r"^#{1,6}\s+(.+)", ln)
            if h:
                for n in SECNUM.findall(h.group(1)):
                    if n not in secs:
                        secs.append(n)
            f = FIGNUM.match(ln.strip())
            if f and f.group(1) not in figs:
                figs.append(f.group(1))
    return secs, figs


def mentioned(text, num, prefix=""):
    parts = re.split(r"[.\-－]", num)
    sep = r"[.\-－]" if prefix else r"\."
    pat = prefix + r"(?<![\w.])" + sep.join(re.escape(p) for p in parts) + r"(?![\w]|[.\-－]\d)"
    return re.search(pat, text) is not None


def run_check(path, src=None):
    text = open(path, encoding="utf-8").read()
    errs, warns = [], []
    for n, ln in enumerate(text.splitlines(), 1):
        s = ln.strip()
        if not s:
            continue
        if s.startswith("【") and not HEAD.match(s):
            errs.append(f"  L{n} 標題格式不對（要獨立一行的【…】）：{s[:70]}")
            continue
        if HEAD.match(s):
            continue
        for rx, why in BAD:
            if rx.search(s):
                errs.append(f"  L{n} {why}：{s[:70]}")
        for rx, why in WARN:
            if rx.search(s):
                warns.append(f"  L{n} {why}：{s[:70]}")
    segs = read_segments(text)
    if not segs:
        errs.append("  沒有任何要唸的內文")
    elif not segs[0]["titles"]:
        warns.append("  開頭沒有【標題】：第一段在看板上不會有標題")
    if src:
        secs, figs = source_refs(src)
        miss_s = [s for s in secs if not mentioned(text, s)]
        miss_f = [f for f in figs if not mentioned(text, f, prefix=r"圖\s*")]
        if miss_s:
            warns.append(f"  稿子沒提到的節（確認有講到）：{'、'.join(miss_s)}")
        if miss_f:
            warns.append(f"  稿子沒提到的圖（確認有講到）：{'、'.join(miss_f)}")
    print(f"check {os.path.basename(path)}：錯誤 {len(errs)}、提醒 {len(warns)}")
    for e in errs:
        print("✗", e)
    for w in warns:
        print("△", w)
    return not errs


def cmd_check(a):
    sys.exit(0 if run_check(a.script, a.src) else 1)


# ───────────────────────── stats ─────────────────────────


def cmd_stats(a):
    for p in a.scripts:
        segs = read_segments(open(p, encoding="utf-8").read())
        rows = [(" / ".join(sg["titles"]) or "（開頭）", sum(count_units(x) for x in sg["lines"])) for sg in segs]
        tot = sum(n for _, n in rows)
        mins = tot / CPM
        print(f"{p}：{tot} 字（漢字＋英文字），{len(rows)} 段，約 {mins:.0f} 分鐘。"
              f"Breeze 合成約 {mins * RTF:.0f} 分鐘（Colab L4，RTF≈{RTF}）")
        for k, (t, n) in enumerate(rows):
            print(f"  {k:02d}  {n:6d} 字  {n / CPM:5.1f} 分  {t}")


# ───────────────────────── colab ─────────────────────────

INSTALL = [
    "![ -d /content/rb/src/breeze-tts ] || git clone -q --depth 1 https://github.com/breezeblue-ai/breeze-tts.git /content/rb/src/breeze-tts",
    "!uv venv -q --allow-existing /content/rb/venvs/breeze --python 3.12",
    "!uv pip install -q --python /content/rb/venvs/breeze/bin/python -r /content/rb/src/breeze-tts/requirements.txt opencc-python-reimplemented",
]

RUNNER = '''import os, subprocess

def rb_run(tag, **env):
    """跑 eng_breeze.py：輸出即時印在格子裡、也存進 log；失敗就讓這格報錯。"""
    log = f"/content/rb/log_{tag}.txt"
    env = {**os.environ, "RB_OUT": f"/content/rb/out/{tag}", **env}
    p = subprocess.Popen(["/content/rb/venvs/breeze/bin/python", "-u", "eng_breeze.py"], cwd="/content/rb", env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    with open(log, "a", encoding="utf-8") as f:
        for line in p.stdout:
            print(line, end="", flush=True)
            f.write(line)
    if p.wait() != 0:
        raise RuntimeError(f"Breeze 失敗（exit {p.returncode}），看 {log}")'''


def nb_cell(kind, text):
    parts = text.split("\n")
    src = [x + "\n" for x in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    c = {"cell_type": kind, "metadata": {}, "source": src}
    if kind == "code":
        c["execution_count"] = None
        c["outputs"] = []
    return c


def short_hash(b):
    return hashlib.sha1(b).hexdigest()[:8]


def cmd_colab(a):
    jobs = []
    for spec in a.job:
        if "=" not in spec:
            sys.exit(f"--job 要寫成 <章>=<口語稿.txt>：{spec}")
        name, path = spec.split("=", 1)
        if not re.fullmatch(r"[A-Za-z0-9_\-]+", name):
            sys.exit(f"工作名只能用英數、底線、連字號（要等於章資料夾名）：{name}")
        jobs.append((name, path))
    voices = []  # (tag, 環境變數, 說明)
    for desc in a.voice or []:
        voices.append((f"voice-{short_hash(desc.encode('utf-8'))}", {"RB_VOICE": desc}, desc))
    ref_cell = None
    if a.ref_audio or a.ref_text:
        if not (a.ref_audio and a.ref_text):
            sys.exit("--ref-audio 和 --ref-text 要一起給")
        data = open(a.ref_audio, "rb").read()
        if len(data) > MAX_REF_BYTES:
            sys.exit(f"錄音 {len(data) / 1e6:.1f} MB 太大：錄短一點（10～20 秒），或用手機錄音 App 的 m4a")
        ref_text = open(a.ref_text, encoding="utf-8").read() if os.path.isfile(a.ref_text) else a.ref_text
        tag = f"ref-{short_hash(data)}"
        src = f"/content/rb/ref/{tag}_src{os.path.splitext(a.ref_audio)[1].lower() or '.wav'}"
        wav = f"/content/rb/ref/{tag}.wav"
        b64 = base64.b64encode(data).decode("ascii")
        ref_cell = "\n".join(
            ["# 參考音（錄音）＋逐字稿：原檔照存，再用 ffmpeg 轉成單聲道 24 kHz WAV（手機錄的 m4a 也能用）",
             "import base64, os, subprocess", "os.makedirs('/content/rb/ref', exist_ok=True)", "B64 = ("]
            + [f"    '{b64[i:i + 1000]}'" for i in range(0, len(b64), 1000)]
            + [")", f"open({src!r}, 'wb').write(base64.b64decode(B64))",
               f"subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', {src!r}, '-ac', '1', '-ar', '24000', {wav!r}], check=True)",
               f"open('/content/rb/ref/{tag}.txt', 'w', encoding='utf-8').write({ref_text.strip()!r})",
               f"print('參考音', {wav!r}, os.path.getsize({wav!r}), 'bytes')"])
        voices.append((tag, {"RB_REF_AUDIO": wav, "RB_REF_TEXT": f"/content/rb/ref/{tag}.txt"}, "錄音（參考音）"))
    if not voices:
        voices.append(("default", {}, "預設聲音"))

    cells = [nb_cell("markdown", "\n".join([
        "# Readbot 有聲書：Colab 推論（Breeze TTS 2）",
        "",
        "由 `narrate.py colab` 產生，依序執行即可。",
        "- 模型、venv、輸出都放在 VM 本機 `/content/rb`，**不 mount Drive**。",
        "- 每段音檔已合成、內容也沒變就跳過（斷線可續跑）。",
        "- 最後一格把 mp3 打包成 `rb_out.zip` 下載。",
    ]))]
    cells.append(nb_cell("code", "\n".join([
        "import os",
        "for d in ('job', 'out', 'ref'):",
        "    os.makedirs(f'/content/rb/{d}', exist_ok=True)",
        "os.environ['HF_HOME'] = '/content/rb/hf'",
        "os.environ['UV_CACHE_DIR'] = '/content/rb/uvcache'",
        "!nvidia-smi --query-gpu=name,memory.total --format=csv",
        "!pip -q install uv",
        "!ffmpeg -version | head -1",
    ])))
    for name, path in jobs:
        cells.append(nb_cell("code", f"%%writefile /content/rb/job/{name}.txt\n" + open(path, encoding="utf-8").read()))
    common = open(os.path.join(HERE, "colab", "common.py"), encoding="utf-8").read()
    cells.append(nb_cell("code", "%%writefile /content/rb/common.py\n" + common))
    cells.append(nb_cell("markdown", "## Breeze TTS 2（BreezeBlue，3B；權重與自己跑出來的音檔限研究／非商用）"))
    cells.append(nb_cell("code", "\n".join(INSTALL)))
    drv = open(os.path.join(HERE, "colab", "eng_breeze.py"), encoding="utf-8").read()
    cells.append(nb_cell("code", "%%writefile /content/rb/eng_breeze.py\n" + drv))
    cells.append(nb_cell("code", RUNNER))
    if ref_cell:
        cells.append(nb_cell("code", ref_cell))
    joblist = ",".join(n for n, _ in jobs)
    for tag, env, label in voices:
        kv = ", ".join(f"{k}={v!r}" for k, v in {"RB_JOBS": joblist, "RB_BITRATE": a.bitrate, **env}.items())
        cells.append(nb_cell("code", f"# 聲音：{label}\nrb_run({tag!r}, {kv})"))
    cells.append(nb_cell("code", "\n".join([
        "!cd /content/rb/out && rm -f /content/rb/rb_out.zip && zip -qr /content/rb/rb_out.zip . -x '*.wav' && ls -la /content/rb/rb_out.zip",
        "from google.colab import files",
        "files.download('/content/rb/rb_out.zip')",
    ])))
    nb = {"cells": cells, "nbformat": 4, "nbformat_minor": 0,
          "metadata": {"accelerator": "GPU", "colab": {"gpuType": a.gpu, "provenance": []},
                       "kernelspec": {"display_name": "Python 3", "name": "python3"},
                       "language_info": {"name": "python"}}}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(nb, open(a.out, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=1)
    print(f"寫出 {a.out}：{len(cells)} 格；工作 {[n for n, _ in jobs]}；聲音 {[(t, lb) for t, _, lb in voices]}")
    print("zip 裡的資料夾＝<聲音>/<章>/：" + "、".join(t for t, _, _ in voices))


def main():
    ap = argparse.ArgumentParser(description="Readbot audiobook 工具")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check")
    p.add_argument("script")
    p.add_argument("--src", help="本文 ipynb：列出書上有、稿子沒提到的節號與圖號")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("stats")
    p.add_argument("scripts", nargs="+")
    p.set_defaults(fn=cmd_stats)
    p = sub.add_parser("colab")
    p.add_argument("out")
    p.add_argument("--job", action="append", required=True, help="<章>=<口語稿.txt>（可多個；章名要等於章資料夾名）")
    p.add_argument("--voice", action="append", help="中文聲音描述（可多個，每個各跑一格）")
    p.add_argument("--ref-audio", help="參考音錄音（10～20 秒、乾淨；m4a、wav 都可以）")
    p.add_argument("--ref-text", help="錄音的逐字稿（文字，或 .txt 檔路徑）")
    p.add_argument("--gpu", default="L4")
    p.add_argument("--bitrate", default="96k")
    p.set_defaults(fn=cmd_colab)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
