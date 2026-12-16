"""
Readbot audiobook 工具：檢查口語稿、估長度、產生 Colab 推論 notebook（Breeze TTS 2）和中途要加的工作檔、把下載回來的 zip 放進 output。

用語：音檔段＝從一個【標題】開始、對應一個 <章>-NN.mp3；段落＝口語稿的一行；片段＝讀稿機清單裡的一個字串，模型一次唸一個。

口語稿（<章>.txt，給人讀的稿子，看板顯示它）：
  - 一行一個段落，段落之間空一行。
  - 【…】獨立一行＝一個音檔段的開頭。標題只用來分段與在看板上顯示，不唸。
  - 只有標題、沒有內文的音檔段併進下一段，結尾的併進最後一段。
  分段規則兩處要一致：colab/common.py 的 HEAD 與 merge_heads（本檔也用它們）、frontend/app.js 的 renderAudio。

讀稿機清單（<章>_pieces.py，寫稿時一起寫）：PIECES = [...]，Colab 上的讀稿機照順序一個一個唸，不會自己切。
  - "【…】"＝開始下一個音檔段。
  - ""＝段落結束。
  - 其他字串＝一個片段，送進模型一次。
  - 片段接起來要跟口語稿一字不差，check 會對帳。
  - 每個片段唸起來不超過 MAX_PIECE，最後一個字要是中文：停在英文單字上，模型常把那個字吃掉一半。

子命令（uv run --project "<PLUGIN_DIR>" python "<PLUGIN_DIR>/skills/audiobook/narrate.py" …）：
  check <script.txt> [--src ch.ipynb]   唸不出來的殘留、讀稿機清單對帳；給 --src 時列出書上有、稿子沒提到的節號與圖號
  stats <script.txt> ...                每個音檔段的字數、估計分鐘與合成時間
  colab <out.ipynb> --job <章>=<口語稿.txt> ... [聲音參數]
                                        產生 Colab notebook：準備環境、工作佇列、背景合成程式（清單、程式、參考音都內嵌）
  job <資料夾> --job <章>=<口語稿.txt> ... [聲音參數]
                                        產生合成中途要加的工作檔 <章>_<聲音>.rbjob.json（錄音也內嵌），從檔案面板上傳到 /content
  unpack <zip> <audio 資料夾> [--voice <聲音>]
                                        把 zip 裡一個聲音的 mp3＋manifest 放進 <audio 資料夾>/<章>/，對帳後刪掉 zip；列出「仍被切」的片段
聲音參數（colab、job 共用）：[--voice <聲音描述>]... [--ref-audio <錄音> --ref-text <逐字稿或 .txt>] [--direction <指示>] [--bitrate 96k]
"""

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
CPM = 220  # 估計語速：每分鐘字數（漢字＋英文字；用錄音當參考音的實測，各段在 200～235 之間）
RTF = 3.5  # Breeze TTS 2 在 Colab L4 的合成時間 ÷ 音檔長度（品質優先、不開快速模式；實測約 3.4～3.5）
MAX_REF_BYTES = 3 * 1024 * 1024  # 自己的錄音內嵌進 notebook 和工作檔，太大會拖慢 Colab
MAX_PIECE = 80  # 一個片段唸起來的長度上限（common.weight：漢字 1、半形字元 0.3）。再長容易漏字、重複
HAN = re.compile("[㐀-鿿豈-﫿\U00020000-\U0003134f]")  # 漢字（含擴充區、相容區）
TAIL_PUNCT = "，。！？；：、…—～ \t.!?;:,’‘'"
NAME = re.compile(r"[A-Za-z0-9_\-]+")  # 工作名＝章資料夾名、mp3 檔名前綴

sys.path.insert(0, os.path.join(HERE, "colab"))
from common import HEAD, load_pieces, merge_heads, pieces_hash, segments, tts_text, weight  # noqa: E402  讀稿機本人的規則，check 直接拿來用


def read_text(path):
    return open(path, encoding="utf-8-sig").read()  # 使用者寫的檔可能帶 BOM（Windows 記事本）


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
    return merge_heads(raw, "lines")


def count_units(s):
    return len(HAN.findall(s)) + len(re.findall(r"[A-Za-z]+|\d+(?:\.\d+)?", s))


# ───────────────────────── check ─────────────────────────

BAD = [
    (re.compile(r"\*|__|`|\$|!\[|\]\(|\|"), "markdown 殘留"),
    (re.compile(r"https?://|www\.", re.I), "網址"),
    (re.compile(r"^(>|[-*+]\s|#|\d+[.)]\s)"), "行首 markdown 符號"),
    (re.compile(r"<[^>]+>"), "HTML 標籤"),
]
WARN = [
    (re.compile(r"[_{}\\^=\[\]→@#~]"), "唸不出來的符號"),
    (re.compile(r"[A-Za-z0-9 .,:;'\"()\-]{45,}"), "一長串英數（可能是沒改寫的程式碼）"),
]
AN = "0-9A-Za-z"  # 編號的邊界只看英數：中文字緊貼編號（「第1.2節」「圖1.2所示」）也要認得出來
SECNUM = re.compile(rf"(?<![{AN}.])((?:\d+|[A-Z])(?:\.\d+)+)(?![{AN}]|\.\d)")
FIGNUM = re.compile(r"^\*\*(?:圖|Figure|Fig\.)\s*([0-9A-Za-z]+(?:[.\-－][0-9A-Za-z]+)*)\*\*")
FIGREF = re.compile(r"(?:圖|表|Figure|Fig\.|Table)\s*[0-9A-Za-z]+(?:[.\-－][0-9A-Za-z]+)*", re.I)


def source_refs(ipynb):
    """本文 ipynb → (節號清單, 圖號清單)，依出現順序、去重。略過圍欄裡的行（程式碼註解的 # 不是標題）。"""
    nb = json.loads(read_text(ipynb))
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
    pat = prefix + rf"(?<![{AN}.])" + sep.join(re.escape(p) for p in parts) + rf"(?![{AN}]|[.\-－]\d)"
    return re.search(pat, text) is not None


def pieces_path(script):
    return os.path.splitext(script)[0] + "_pieces.py"


def _norm(s):
    """對帳用：空白縮成一個，再拿掉不是夾在兩個英數字中間的空白。
    中文和英文之間有沒有空白都算一樣；New York 和 NewYork 不一樣。"""
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"(?<![0-9A-Za-z]) | (?![0-9A-Za-z])", "", s)


def check_pieces(want, ppath, errs):
    """讀稿機清單跟口語稿對帳（音檔段、標題、段落一一對應，片段接起來一字不差），再檢查每個片段。"""
    name = os.path.basename(ppath)
    if not os.path.exists(ppath):
        errs.append(f"  缺讀稿機清單 {name}：寫稿時一起寫（格式見 narrate.py 檔頭）")
        return
    try:
        got = segments(load_pieces(ppath), "seg")
    except (ValueError, SyntaxError) as e:
        errs.append(f"  {name} 讀不了：{e}")
        return
    if len(want) != len(got):
        errs.append(f"  {name} 有 {len(got)} 個音檔段，稿子有 {len(want)} 個（【標題】要一一對應）")
    for k, (w, g) in enumerate(zip(want, got)):
        if w["titles"] != g["titles"]:
            errs.append(
                f"  第 {k:02d} 段標題不同：稿子「{' / '.join(w['titles'])}」，清單「{' / '.join(g['titles'])}」"
            )
        if len(w["lines"]) != len(g["paras"]):
            errs.append(f'  第 {k:02d} 段段落數不同：稿子 {len(w["lines"])}，清單 {len(g["paras"])}（段落之間要放 ""）')
            continue
        for n, (line, para) in enumerate(zip(w["lines"], g["paras"]), 1):
            a, b = _norm(line), _norm("".join(para))
            if a != b:
                i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                errs.append(
                    f"  第 {k:02d} 段第 {n} 段落，清單跟稿子不一樣：稿子「…{a[max(0, i - 8) : i + 8]}…」，"
                    f"清單「…{b[max(0, i - 8) : i + 8]}…」"
                )
    for g in got:
        for para in g["paras"]:
            for piece in para:
                t = tts_text(piece)
                core = t.rstrip(TAIL_PUNCT)
                if not core:
                    errs.append(f"  {name} 空片段：{piece!r}")
                    continue
                if weight(t) > MAX_PIECE:
                    errs.append(f"  片段太長（{weight(t):.1f}，上限 {MAX_PIECE}），拆成兩個：{piece[:30]}…")
                if not HAN.match(core[-1]):
                    errs.append(
                        f"  片段停在「…{core[-14:]}」：最後一個字要是中文（跟下一句放同一個片段，或在稿子補幾個中文字）"
                    )


def run_check(path, src=None):
    text = read_text(path)
    errs, warns = [], []
    for n, ln in enumerate(text.splitlines(), 1):
        s = ln.strip()
        if not s:
            continue
        if s.startswith("【") and not HEAD.match(s):
            errs.append(f"  L{n} 標題格式不對（要獨立一行的【…】，裡面不能再有【】）：{s[:70]}")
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
    check_pieces(segs, pieces_path(path), errs)
    if src:
        secs, figs = source_refs(src)
        no_fig = FIGREF.sub(" ", text)  # 「圖 1.2」不算提到第 1.2 節
        miss_s = [s for s in secs if not mentioned(no_fig, s)]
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
    total = 0
    for p in a.scripts:
        segs = read_segments(read_text(p))
        rows = [(" / ".join(sg["titles"]) or "（開頭）", sum(count_units(x) for x in sg["lines"])) for sg in segs]
        tot = sum(n for _, n in rows)
        total += tot
        mins = tot / CPM
        print(
            f"{p}：{tot} 字（漢字＋英文字），{len(rows)} 段，約 {mins:.1f} 分鐘。"
            f"Breeze 合成約 {mins * RTF:.1f} 分鐘（Colab L4，RTF≈{RTF}）"
        )
        for k, (t, n) in enumerate(rows):
            print(f"  {k:02d}  {n:6d} 字  {n / CPM:5.1f} 分  {t}")
    if len(a.scripts) > 1:
        print(
            f"合計 {len(a.scripts)} 份：{total} 字，約 {total / CPM:.1f} 分鐘，Breeze 合成約 {total / CPM * RTF:.1f} 分鐘"
        )


# ───────────────────────── colab ─────────────────────────

TEMPLATE = os.path.join(HERE, "colab", "template.ipynb")  # notebook 的結構與每步說明都在範本裡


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


def one_line(s):
    return " ".join(s.split())


def read_ref_text(v):
    """--ref-text：是現有的檔案就讀檔，否則當成逐字稿本身。像 .txt 檔名卻找不到、或內容是空的，都直接報錯。"""
    if os.path.isfile(v):
        t = read_text(v)
    elif v.lower().endswith(".txt"):
        sys.exit(f"--ref-text 找不到檔案：{v}")
    else:
        t = v
    t = t.strip()
    if not t:
        sys.exit("--ref-text 是空的：要給錄音的逐字稿")
    return t


def parse_jobs(a):
    """--job <章>=<口語稿.txt> … → [(章, 稿, 讀稿機清單)]。章名要等於章資料夾名、不能重複，每份稿子都要過 check。"""
    jobs = []
    for spec in a.job:
        if "=" not in spec:
            sys.exit(f"--job 要寫成 <章>=<口語稿.txt>：{spec}")
        name, path = spec.split("=", 1)
        if not NAME.fullmatch(name):
            sys.exit(f"工作名只能用英數、底線、連字號（要等於章資料夾名）：{name}")
        stem = os.path.splitext(os.path.basename(path))[0]
        if stem != name:
            sys.exit(
                f"工作名要等於口語稿的檔名（不含副檔名）：{name} ≠ {stem}。章的口語稿是 <章>/<章>.txt，工作名就是章資料夾名"
            )
        jobs.append((name, path))
    names = [n for n, _ in jobs]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        sys.exit(
            "工作名重複，後一個會蓋掉前一個："
            + "，".join(f"{n}（{'、'.join(p for m, p in jobs if m == n)}）" for n in dup)
        )
    for name, path in jobs:
        if not run_check(path):
            sys.exit(f"{path} 的 check 有錯誤，先修好再產生")
    return [(name, path, load_pieces(pieces_path(path))) for name, path in jobs]


def parse_voices(a):
    """聲音參數 → (聲音清單, 錄音)。
    聲音＝{"tag", "label", 再加 desc，或 ref＋ref_text，以及選用的 direction}。tag 是輸出資料夾名：
    聲音描述、錄音（含逐字稿）、指示改了，tag 就跟著換，快取才不會混在一起。ref 是錄音檔名（加了指示也不變）。
    錄音＝{"tag", "ext", "data"}，沒用錄音就是 None。"""
    voices = []
    for desc in a.voice or []:
        voices.append({"tag": f"voice-{short_hash(desc.encode('utf-8'))}", "label": desc, "desc": desc})
    ref = None
    if a.ref_audio or a.ref_text:
        if not (a.ref_audio and a.ref_text):
            sys.exit("--ref-audio 和 --ref-text 要一起給")
        data = open(a.ref_audio, "rb").read()
        if len(data) > MAX_REF_BYTES:
            sys.exit(f"錄音 {len(data) / 1e6:.1f} MB 太大：錄短一點（10～20 秒），或用手機錄音 App 的 m4a")
        ref_text = read_ref_text(a.ref_text)
        tag = f"ref-{short_hash(data + ref_text.encode('utf-8'))}"  # 錄音或逐字稿改了，資料夾（含快取）就跟著換
        ref = {"tag": tag, "ext": os.path.splitext(a.ref_audio)[1].lower() or ".wav", "data": data}
        voices.append({"tag": tag, "label": "錄音（參考音）", "ref": tag, "ref_text": ref_text})
    if not voices:
        voices.append({"tag": "default", "label": "預設聲音"})
    if a.direction:
        # 指示會改變聲音的唸法：tag 要跟著變，輸出資料夾（含已合成的快取）才不會跟沒加指示的混在一起
        d = a.direction.strip()
        voices = [
            {
                **v,
                "tag": f"{v['tag']}-d{short_hash(d.encode('utf-8'))[:4]}",
                "label": f"{v['label']}＋指示：{d}",
                "direction": d,
            }
            for v in voices
        ]
    return voices, ref


def job_doc(name, pieces, voice, bitrate, ref=None):
    """一個工作的 JSON（格式見 colab/common.py 檔頭）。給 ref 時把錄音內嵌進去：工作檔自己就能把錄音帶到 VM 上。"""
    v = {k: voice[k] for k in ("tag", "desc", "ref", "ref_text", "direction") if voice.get(k)}
    if ref and voice.get("ref") == ref["tag"]:
        v["ref_audio"] = {"ext": ref["ext"], "b64": base64.b64encode(ref["data"]).decode("ascii")}
    return {"name": name, "voice": v, "bitrate": bitrate, "pieces": pieces}


def ref_cell(ref):
    """notebook 的參考音格：內嵌錄音（base64），原檔照存，再用 ffmpeg 轉成單聲道 24 kHz 的 /content/rb/ref/<tag>.wav。
    先轉到暫存檔再改名：轉到一半失敗，不會留下殘缺的參考音被當成可用。"""
    src = f"/content/rb/ref/{ref['tag']}_src{ref['ext']}"
    wav = f"/content/rb/ref/{ref['tag']}.wav"
    part = f"/content/rb/ref/{ref['tag']}.part.wav"
    b64 = base64.b64encode(ref["data"]).decode("ascii")
    return "\n".join(
        [
            "# 參考音（錄音）：原檔照存，再用 ffmpeg 轉成單聲道 24 kHz WAV（手機錄的 m4a 也能用）",
            "import base64, os, subprocess",
            "os.makedirs('/content/rb/ref', exist_ok=True)",
            "B64 = (",
        ]
        + [f"    '{b64[i : i + 1000]}'" for i in range(0, len(b64), 1000)]
        + [
            ")",
            f"open({src!r}, 'wb').write(base64.b64decode(B64))",
            f"subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', {src!r}, '-ac', '1', '-ar', '24000', {part!r}], check=True)",
            f"os.replace({part!r}, {wav!r})",
            f"print('參考音', {wav!r}, os.path.getsize({wav!r}), 'bytes')",
        ]
    )


def cmd_colab(a):
    jobs = parse_jobs(a)
    voices, ref = parse_voices(a)
    queue = [(v, name, pieces) for v in voices for name, _, pieces in jobs]  # 每個聲音把每一章做一輪
    common = read_text(os.path.join(HERE, "colab", "common.py"))
    drv = read_text(os.path.join(HERE, "colab", "eng_breeze.py"))
    fill = {  # 範本裡第一行是「# {{…}}」的佔位格，換成這些格子（可以是零格或多格）
        "JOBS": [
            f"%%writefile /content/rb/queue/{k:02d}_{name}_{v['tag']}.json\n"
            + json.dumps(job_doc(name, pieces, v, a.bitrate), ensure_ascii=False, indent=1)
            for k, (v, name, pieces) in enumerate(queue, 1)
        ],
        "COMMON_PY": ["%%writefile /content/rb/common.py\n" + common],
        "ENG_BREEZE_PY": ["%%writefile /content/rb/eng_breeze.py\n" + drv],
        "REF": [ref_cell(ref)] if ref else [],
    }
    nb = json.loads(read_text(TEMPLATE))
    cells, step = [], 0
    for c in nb["cells"]:
        src = "".join(c["source"])
        m = re.match(r"# \{\{(\w+)\}\}", src)
        if c["cell_type"] == "code" and m:
            cells += [nb_cell("code", x) for x in fill[m.group(1)]]
            continue
        if c.get("metadata", {}).get("readbot", {}).get("only_if") == "ref" and not ref:
            continue
        if c["cell_type"] == "markdown" and "{n}" in src:
            step += 1
            src = src.replace("{n}", str(step))
        cells.append(nb_cell(c["cell_type"], src))
    nb["cells"] = cells
    nb["metadata"]["colab"]["gpuType"] = a.gpu
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(nb, open(a.out, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=1)
    print(f"寫出 {a.out}：{len(cells)} 格；聲音 {[(v['tag'], one_line(v['label'])) for v in voices]}")
    print("工作佇列（照這個順序做）：" + "、".join(f"{name}_{v['tag']}" for v, name, _ in queue))
    print(
        "每個工作做完，/content 會出現 rb_out_<章>_<聲音>_<完成時間>.zip；聲音資料夾："
        + "、".join(v["tag"] for v in voices)
    )


def cmd_job(a):
    jobs = parse_jobs(a)
    voices, ref = parse_voices(a)
    os.makedirs(a.outdir, exist_ok=True)
    for v in voices:
        for name, _, pieces in jobs:
            out = os.path.join(a.outdir, f"{name}_{v['tag']}.rbjob.json")
            with open(out, "w", encoding="utf-8", newline="\n") as f:
                json.dump(job_doc(name, pieces, v, a.bitrate, ref), f, ensure_ascii=False, indent=1)
            print(f"寫出 {out}（{os.path.getsize(out) / 1e3:.0f} KB）：{name}，聲音 {one_line(v['label'])}")
    print("從 Colab 左側「檔案」面板上傳到 /content（最上層）：排在佇列最後（照上傳的時間）。")


# ───────────────────────── unpack ─────────────────────────


def write_retry(path, data, tries=10):
    """先寫暫存檔再換上去。Windows 上目標檔正被播放器開著時會暫時換不了，等一下再試。"""
    tmp = path + ".tmp"
    for k in range(tries):
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(1)
    if os.path.exists(tmp):
        os.remove(tmp)
    sys.exit(f"{path} 正被別的程式開著（例如正在播放），關掉再跑一次")


def cmd_unpack(a):
    """rb_out_<章>_<聲音>_<完成時間>.zip（裡面是 <聲音>/<章>/…）→ <audio 資料夾>/<章>/：只放一個聲音的 <章>-NN.mp3、<章>.mp3、manifest.json。
    先把每一章都驗過，全部沒問題才寫入：音檔段的段號和標題要跟目前的口語稿一模一樣、讀稿機清單要是同一版（拿錯版的 zip 會在這裡停下），
    檔案要齊全、讀得出來（zip 壞了也在這裡停下）。中途停下時本機的檔案都還沒動，zip 也留著。
    寫入後刪掉不在這次 manifest 裡的舊 <章>-NN.mp3，最後刪 zip（--keep 不刪）。manifest 記了「仍被切」的片段就列出來。"""
    import zipfile

    z = zipfile.ZipFile(a.zip)
    tree = {}  # 聲音 → 章 → {檔名: ZipInfo}
    for info in z.infolist():
        parts = info.filename.strip("/").split("/")
        if not info.is_dir() and len(parts) == 3:
            tree.setdefault(parts[0], {}).setdefault(parts[1], {})[parts[2]] = info
    if not tree:
        sys.exit(f"{a.zip} 裡沒有 <聲音>/<章>/ 的檔案")
    voice = a.voice or (next(iter(tree)) if len(tree) == 1 else None)
    if voice not in tree:
        sys.exit(f"zip 裡有這些聲音，用 --voice 選一個：{'、'.join(tree)}")
    ready = []  # (章, 目的資料夾, {檔名: 內容}, manifest)：全部驗過才寫
    for ch, files in tree[voice].items():
        if not NAME.fullmatch(ch):
            sys.exit(f"章資料夾名不合法：{ch}")
        dst = os.path.join(a.audio_dir, ch)
        script = os.path.join(dst, f"{ch}.txt")
        if not os.path.isfile(script):
            sys.exit(f"找不到 {script}：工作名要等於章資料夾名")
        if "manifest.json" not in files:
            sys.exit(
                f"{voice}/{ch}/ 沒有 manifest.json：合成沒跑完，看 notebook 最後一格的輸出或 /content/rb/runner.log"
            )
        try:
            man = json.loads(z.read(files["manifest.json"]).decode("utf-8"))
            got = [(s["id"], s["title"]) for s in man["segments"]]
        except (zipfile.BadZipFile, ValueError, KeyError, TypeError) as e:
            sys.exit(f"{ch}：manifest.json 讀不了（{e}），重新下載 zip")
        segs = read_segments(read_text(script))
        want = [(f"{ch}-{k:02d}", " / ".join(sg["titles"])) for k, sg in enumerate(segs)]
        if got != want:
            k = next((k for k, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
            g = got[k] if k < len(got) else ("（沒有）", "")
            w = want[k] if k < len(want) else ("（沒有）", "")
            sys.exit(
                f"{ch}：zip 跟目前的口語稿不是同一版（zip {len(got)} 段、稿子 {len(want)} 段；"
                f"第 {k} 段 zip 是 {g[0]}「{g[1]}」，稿子是 {w[0]}「{w[1]}」）"
            )
        if "pieces_sha1" in man:
            pp = os.path.join(dst, f"{ch}_pieces.py")
            if not os.path.isfile(pp) or pieces_hash(load_pieces(pp)) != man["pieces_sha1"]:
                sys.exit(f"{ch}：zip 是用另一版讀稿機清單合成的（合成之後稿子或清單改過），不放進 output")
        need = [f"{i}.mp3" for i, _ in want] + [f"{ch}.mp3", "manifest.json"]
        missing = [n for n in need if n not in files]
        if missing:
            sys.exit(f"{ch}：zip 裡缺 {'、'.join(missing)}")
        try:
            data = {n: z.read(files[n]) for n in need}  # 讀出來時會驗 CRC
        except zipfile.BadZipFile as e:
            sys.exit(f"{ch}：zip 壞了（{e}），重新下載")
        empty = [n for n, b in data.items() if not b]
        if empty:
            sys.exit(f"{ch}：zip 裡有空檔案 {'、'.join(empty)}，重新下載")
        ready.append((ch, dst, data, man))
    z.close()
    for ch, dst, data, man in ready:
        for n, b in data.items():
            write_retry(os.path.join(dst, n), b)
        for f in sorted(os.listdir(dst)):
            if re.fullmatch(rf"{re.escape(ch)}-\d+\.mp3", f) and f not in data:
                os.remove(os.path.join(dst, f))
                print(f"  刪掉舊的 {f}（不在這次的 manifest 裡）")
        print(
            f"{ch}（聲音 {voice}）：{len(man['segments'])} 段＋整章，共 {man.get('audio_sec', 0) / 60:.1f} 分鐘 → {dst}"
        )
        for s in man["segments"]:
            print(f"  {s['id']}  {s.get('sec', 0):7.1f} 秒  {s['title']}")
        if "retried" in man:
            cut = man.get("still_cut") or []
            print(
                f"  自動重唸 {man['retried']} 次；仍被切 {len(cut)} 個"
                + (f"（請使用者抽聽）：{'、'.join(cut)}" if cut else "")
            )
    if not a.keep:
        os.remove(a.zip)
        print(f"已刪掉 {a.zip}")


def add_job_args(p):
    """colab、job 共用的參數：要做哪些章、用什麼聲音。"""
    p.add_argument(
        "--job",
        action="append",
        required=True,
        help="<章>=<口語稿.txt>（可多個；章名要等於章資料夾名；讀稿機清單 <口語稿>_pieces.py 放同一夾）",
    )
    p.add_argument("--voice", action="append", help="中文聲音描述（可多個，每個聲音把每一章做一輪）")
    p.add_argument("--ref-audio", help="參考音錄音（10～20 秒、乾淨；m4a、wav 都可以）")
    p.add_argument("--ref-text", help="錄音的逐字稿（文字，或 .txt 檔路徑）")
    p.add_argument(
        "--direction", help="再加一句指示（Voice Direction）調整語氣、咬字，例：語氣再輕快一點；套用到每個聲音"
    )
    p.add_argument("--bitrate", default="96k")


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
    add_job_args(p)
    p.add_argument("--gpu", default="L4")
    p.set_defaults(fn=cmd_colab)
    p = sub.add_parser("job")
    p.add_argument("outdir", help="工作檔寫到這個資料夾（例：tmp/<書>/audio）")
    add_job_args(p)
    p.set_defaults(fn=cmd_job)
    p = sub.add_parser("unpack")
    p.add_argument("zip")
    p.add_argument("audio_dir", help="book/<書>/output/<語言>/audio")
    p.add_argument("--voice", help="zip 裡有多個聲音時才要給：選哪一個聲音資料夾（現在一個 zip 只有一個聲音）")
    p.add_argument("--keep", action="store_true", help="放好之後不刪 zip")
    p.set_defaults(fn=cmd_unpack)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
