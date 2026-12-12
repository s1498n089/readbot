"""
Readbot audiobook 工具：ipynb 本文 → 口語稿（<章>.txt）→ Colab 推論 notebook。

口語稿格式（<章>.txt，就是「要唸出來的字」）：
  - 一行一段，段與段之間空一行。
  - 【…】獨立一行＝標題，也會被唸出來（【1.1 節　在 LLM 的脈絡中定義推理】→「1.1 節，在 LLM 的脈絡中定義推理。」）；
    每個標題開一個音檔段落（<章>-NN.mp3）。只有標題、沒有內文的段落會併進下一段。

子命令（一律 uv run --project "<PLUGIN_DIR>" python "<PLUGIN_DIR>/skills/audiobook/narrate.py" …）：
  draft <ch.ipynb> <workdir>                   產生 draft.txt（散文照抄＋朗讀正規化；要改寫的區塊留 ⟪ID⟫）與 todo.md
  merge <workdir> <out.txt> [--src ch.ipynb]   把 fills.md 填回 draft.txt → 口語稿，接著跑 check
  check <script.txt> [--src ch.ipynb]          殘留符號／佔位符；給 --src 時逐段核對散文有沒有照抄、每張圖有沒有描述
  stats <script.txt> ...                       每段字數與估計分鐘
  colab <out.ipynb> --job 名稱=口語稿.txt ... --run 引擎[:語者][@工作,...] ...   產生 Colab 推論 notebook（口語稿內嵌）
"""

import argparse
import json
import os
import re
import sys
from difflib import SequenceMatcher

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
CPM = 260  # 估計語速：每分鐘字數（漢字＋英文字），實測後可調

# ───────────────────────── 行內正規化（散文照抄，只把「念不出來的寫法」換成念得出來的） ─────────────────────────

GREEK = ["alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta", "theta", "vartheta", "iota",
         "kappa", "lambda", "mu", "nu", "xi", "pi", "rho", "sigma", "tau", "upsilon", "phi", "varphi", "chi", "psi",
         "omega", "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Phi", "Psi", "Omega"]
MATH_WORDS = {"infty": "無限大", "times": "乘", "cdot": "乘", "le": "小於等於", "leq": "小於等於", "ge": "大於等於",
              "geq": "大於等於", "neq": "不等於", "ne": "不等於", "approx": "約等於", "in": "屬於", "to": "到",
              "rightarrow": "到", "ldots": "到", "dots": "到", "cdots": "到", "log": "log", "exp": "exp",
              "max": "max", "min": "min", "top": "轉置"}
KNOWN_LABELS = ("譯注", "譯註", "注意", "提示", "警告", "重要", "備註", "注", "說明", "小提醒")
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿️]")
URL = re.compile(r"https?://[^\s）)」』，。；、]+")


def speak_code(c):
    """行內程式碼 → 念得出來的寫法；判斷不了回 None（交給人改寫）。"""
    c = c.strip()
    m = re.fullmatch(r"<(\w+)>.*</\1>", c) or re.fullmatch(r"</?(\w+)\s*/?>", c)
    if m:
        return f"{m.group(1)} 標籤"
    if re.fullmatch(r"[A-Za-z0-9_.]+(\(\))?", c) and len(c) <= 40:
        parts = [p.replace("_", " ").strip() for p in c.replace("()", "").split(".") if p]
        return " 點 ".join(parts)
    m = re.fullmatch(r"([A-Za-z0-9_]+)\s*=\s*([A-Za-z0-9_.\-]+)", c)
    if m:
        return f"{m.group(1).replace('_', ' ')} 等於 {m.group(2).replace('_', ' ')}"
    return None


def speak_math(t):
    """行內數學（$…$）→ 念得出來的寫法；複雜的回 None（交給人改寫）。"""
    t = t.strip()
    if re.search(r"\\(frac|sum|prod|int|sqrt|begin|left|right|mathbf|boldsymbol|operatorname|mathcal|hat|bar|tilde)", t):
        return None
    if len(t) > 40:
        return None
    s = t
    s = re.sub(r"\^\{\((\w+)\)\}", r" \1", s)            # x^{(2)} → x 2
    s = re.sub(r"\^\{?\\top\}?|\^\{?T\}?(?![a-z])", " 轉置", s)
    s = re.sub(r"\^\{?2\}?", " 的平方", s)
    s = re.sub(r"\^\{?3\}?", " 的立方", s)
    s = re.sub(r"\^\{([^{}]+)\}", r" 的 \1 次方", s)
    s = re.sub(r"\^(\w)", r" 的 \1 次方", s)
    s = re.sub(r"_\{([^{}]+)\}", r" \1", s)
    s = re.sub(r"_(\w)", r" \1", s)
    for g in GREEK:
        s = re.sub(r"\\" + g + r"(?![A-Za-z])", f" {g} ", s)
    for k, v in MATH_WORDS.items():
        s = re.sub(r"\\" + k + r"(?![A-Za-z])", f" {v} ", s)
    s = re.sub(r"(^|[=(+\-*/,])\s*-", r"\1 負 ", s)
    s = s.replace("=", " 等於 ").replace("+", " 加 ").replace("-", " 減 ").replace("/", " 除以 ")
    s = s.replace("<", " 小於 ").replace(">", " 大於 ").replace("*", " 乘 ")
    s = s.replace("(", " ").replace(")", " ").replace(",", " ")
    if re.search(r"[\\{}^_]", s):
        return None
    return re.sub(r"\s+", " ", s).strip()


def norm_inline(s, todos, ctx):
    """一段 markdown 文字 → 口語。行內程式碼／數學念得出來就換，念不出來的留 ⟦ID⟧ 交給人改寫。"""
    codes, maths = [], []
    s = re.sub(r"`([^`\n]+)`", lambda m: f"\x00C{codes.append(m.group(1)) or len(codes) - 1}\x00", s)
    s = re.sub(r"(?<!\\)\$([^$\n]+?)\$", lambda m: f"\x00M{maths.append(m.group(1)) or len(maths) - 1}\x00", s)
    s = re.sub(r"</?(strong|em|b|i|u|sup|sub|span|br)\b[^>]*>", "", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", s)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = URL.sub("", s)
    s = re.sub(r"[，,、]\s*）", "）", s)
    s = re.sub(r"（\s*）|\(\s*\)", "", s)
    s = s.replace("&#36;", "$").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " ")
    s = re.sub(r"\s+vs\.?\s+", " 對比 ", s, flags=re.I)
    s = re.sub(r"\s*[→⇒]\s*", " 到 ", s)
    s = re.sub(r"(?<=\d)\s*[～~]\s*(?=\d)", " 到 ", s)
    s = s.replace("～", " 到 ").replace("×", " 乘 ").replace("——", "，").replace("—", "，").replace("／", "、")
    s = EMOJI.sub("", s)

    def put_code(m):
        raw = codes[int(m.group(1))]
        sp = speak_code(raw)
        if sp is not None:
            return sp
        tid = f"I{len(todos) + 1}"
        todos.append({"id": tid, "kind": "inline-code", "src": raw, "ctx": ctx})
        return f"⟦{tid}⟧"

    def put_math(m):
        raw = maths[int(m.group(1))]
        sp = speak_math(raw)
        if sp is not None:
            return sp
        tid = f"I{len(todos) + 1}"
        todos.append({"id": tid, "kind": "inline-math", "src": raw, "ctx": ctx})
        return f"⟦{tid}⟧"

    s = re.sub(r"\x00C(\d+)\x00", put_code, s)
    s = re.sub(r"\x00M(\d+)\x00", put_math, s)
    s = re.sub(r"[ \t]+([，。；：、）！？])", r"\1", s)
    s = re.sub(r"([（「])[ \t]+", r"\1", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def end_punct(s):
    core = s.rstrip("」』）)\"”’")
    return s if not core or core[-1] in "。！？；：…" else s + "。"


# ───────────────────────── 區塊切分 ─────────────────────────

LIST_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")


def parse_blocks(text):
    """markdown → [(kind, payload)]。kind：head／para／list／quote／fence／math／table／img。"""
    lines = text.split("\n")
    blocks, i = [], 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1
            continue
        if s.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("```"):
                j += 1
            blocks.append(("fence", "\n".join(lines[i:j + 1])))
            i = j + 1
            continue
        if s.startswith("$$"):
            if s.count("$$") >= 2 and len(s) > 4:
                blocks.append(("math", s))
                i += 1
                continue
            j = i + 1
            while j < len(lines) and "$$" not in lines[j]:
                j += 1
            blocks.append(("math", "\n".join(lines[i:j + 1])))
            i = j + 1
            continue
        if s.startswith(">"):
            j = i
            while j < len(lines) and lines[j].strip().startswith(">"):
                j += 1
            blocks.append(("quote", "\n".join(re.sub(r"^\s*>\s?", "", x) for x in lines[i:j])))
            i = j
            continue
        if re.match(r"^#{1,6}\s", s):
            blocks.append(("head", s))
            i += 1
            continue
        if s.startswith("!["):
            blocks.append(("img", s))
            i += 1
            continue
        if s.startswith("|"):
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            blocks.append(("table", "\n".join(lines[i:j])))
            i = j
            continue
        if LIST_RE.match(ln):
            items, j = [], i
            while j < len(lines) and lines[j].strip() and not lines[j].strip().startswith(("```", ">", "$$", "|")):
                m = LIST_RE.match(lines[j])
                if m:
                    items.append(m.group(3).strip())
                elif items:
                    items[-1] += lines[j].strip()
                j += 1
            blocks.append(("list", items))
            i = j
            continue
        j = i
        buf = []
        while j < len(lines) and lines[j].strip() and not re.match(r"^\s*(```|>|\$\$|#{1,6}\s|!\[|\|)", lines[j]) \
                and not (j > i and LIST_RE.match(lines[j])):
            buf.append(lines[j].strip())
            j += 1
        blocks.append(("para", " ".join(buf) if any(re.search(r"[A-Za-z0-9]$", b) for b in buf[:-1]) else "".join(buf)))
        i = j
    return blocks


FIG_CAP = re.compile(r"^\*\*(圖|Figure|Fig\.)\s*([0-9A-Za-z][0-9A-Za-z.\-]*)\*\*[\s　]*(.*)$")
TAB_CAP = re.compile(r"^\*\*(表|Table)\s*([0-9A-Za-z][0-9A-Za-z.\-]*)\*\*[\s　]*(.*)$")


def head_marker(s):
    """# 第 1 章　X → 【第 1 章　X】；## 1.1　X → 【1.1 節　X】；## 摘要 → 【摘要】"""
    t = re.sub(r"^#{1,6}\s+", "", s).strip()
    t = re.sub(r"\*\*|`", "", t)
    t = re.sub(r"\s+vs\.?\s+", " 對比 ", t, flags=re.I)
    t = re.sub(r"\s*[→⇒]\s*", " 到 ", t)
    m = re.match(r"^(\d+(?:\.\d+)+)[\s　]+(.*)$", t)
    if m:
        t = f"{m.group(1)} 節　{m.group(2)}"
    m = re.match(r"^([A-Z](?:\.\d+)+)[\s　]+(.*)$", t)      # 附錄節號 A.1
    if m:
        t = f"{m.group(1)} 節　{m.group(2)}"
    return "【" + t + "】"


# ───────────────────────── draft ─────────────────────────

def build_draft(ipynb):
    """回傳 (lines, todos, prose)。prose＝照抄進口語稿的散文段（給 check --src 核對用）。"""
    nb = json.load(open(ipynb, encoding="utf-8"))
    base = os.path.dirname(os.path.abspath(ipynb))
    out, todos, prose = [], [], []
    state = {"last": "", "fig": None}

    def ctx():
        return state["last"][-120:]

    def add_para(text):
        out.append(text)
        out.append("")
        prose.append(text)
        state["last"] = text

    def add_todo(kind, src, extra=None):
        prefix = {"figure": "F", "code": "C", "output": "O", "math": "M", "table": "T", "dialog": "Q"}[kind]
        tid = f"{prefix}{sum(1 for t in todos if t['id'].startswith(prefix)) + 1}"
        item = {"id": tid, "kind": kind, "src": src, "ctx": ctx()}
        item.update(extra or {})
        todos.append(item)
        out.append(f"⟪{tid}⟫")
        out.append("")
        return item

    def emit(blocks, label=None):
        pending_label = label
        k = 0
        while k < len(blocks):
            kind, pay = blocks[k]
            if kind == "head":
                out.append(head_marker(pay))
                out.append("")
            elif kind == "para":
                cap = FIG_CAP.match(pay)
                if cap and state["fig"] is not None and not state["fig"].get("caption"):
                    state["fig"]["caption"] = norm_inline(pay, todos, ctx())
                    state["fig"]["num"] = cap.group(2)
                    state["fig"] = None
                elif TAB_CAP.match(pay) and k + 1 < len(blocks) and blocks[k + 1][0] == "table":
                    add_todo("table", blocks[k + 1][1], {"caption": norm_inline(pay, todos, ctx())})
                    k += 1
                else:
                    text = end_punct(norm_inline(pay, todos, ctx()))
                    if pending_label:
                        text = f"{pending_label}：{text}"
                        pending_label = None
                    add_para(text)
            elif kind == "list":
                for it in pay:
                    text = end_punct(norm_inline(it, todos, ctx()))
                    if pending_label:
                        text = f"{pending_label}：{text}"
                        pending_label = None
                    add_para(text)
            elif kind == "img":
                m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", pay)
                rel = m.group(2) if m else ""
                path = os.path.join(base, rel)
                zh = re.sub(r"\.png$", ".zh_tw.png", path)
                item = add_todo("figure", pay, {"image": os.path.relpath(zh if os.path.exists(zh) else path),
                                                "alt": m.group(1) if m else ""})
                state["fig"] = item
            elif kind == "fence":
                lang = pay.split("\n", 1)[0].strip("`").strip().lower()
                add_todo("code" if lang in ("python", "py", "bash", "sh", "js", "javascript", "json", "sql") else "output", pay)
            elif kind == "math":
                add_todo("math", pay)
            elif kind == "table":
                add_todo("table", pay)
            elif kind == "quote":
                qlines = pay.split("\n")
                first = qlines[0].strip() if qlines else ""
                m_title = re.fullmatch(r"\*\*(.+?)\*\*", first)
                m_label = re.match(r"^\*\*(.+?)\*\*[：:]?[\s　]*(.*)$", first)
                if m_title:
                    add_para(f"補充：{end_punct(norm_inline(m_title.group(1), todos, ctx()))}")
                    emit(parse_blocks("\n".join(qlines[1:])))
                elif m_label and m_label.group(1).strip().startswith(KNOWN_LABELS):
                    lab = norm_inline(m_label.group(1).strip(), todos, ctx())
                    rest = m_label.group(2) + ("\n" + "\n".join(qlines[1:]) if len(qlines) > 1 else "")
                    emit(parse_blocks(rest), label=lab)
                elif m_label:
                    add_todo("dialog", pay)
                else:
                    emit(parse_blocks(pay))
            k += 1

    for c in nb["cells"]:
        src = "".join(c.get("source", []))
        if c.get("cell_type") == "code":
            if src.strip():
                add_todo("code", src)
            continue
        emit(parse_blocks(src))

    while out and out[-1] == "":
        out.pop()
    return out, todos, prose


GUIDE = {
    "figure": "以「圖 {num} 中描述了：」開頭，接圖說（照唸、不改），再用 1～3 句講圖上畫了什麼（結構、流程、對照、重點）；只講圖上有的，不加書外知識。看圖：{image}",
    "code": "以「這裡有一段程式碼，」開頭，用口語講這段程式做什麼、關鍵步驟與用到的重點函式；不逐行唸、不唸符號；長程式可分 2～3 句交代結構。",
    "output": "以「執行結果顯示，」開頭，摘要輸出重點；只唸跟上下文有關的數字，別念整串陣列。",
    "math": "以「這裡有一條式子，」開頭，用口語講式子的意思；簡單的可以直接念（例：y 等於 w 乘 x 加 b）。",
    "table": "以「{caption}」或「這裡有一張表，」開頭；小表逐列念，大表講它整理了什麼與重點，再補一句「完整表格請看書」。",
    "dialog": "書上的對話範例：把標籤換成聽得懂的說法（例：使用者／模型、提示／回答），內容照唸。",
    "inline-code": "念得出來的短語（會直接嵌回原句，別加句號）。",
    "inline-math": "念得出來的短語（會直接嵌回原句，別加句號）。",
}


def cmd_draft(a):
    os.makedirs(a.workdir, exist_ok=True)
    lines, todos, prose = build_draft(a.ipynb)
    open(os.path.join(a.workdir, "draft.txt"), "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
    tl = [f"# 待改寫清單（{os.path.basename(a.ipynb)}）",
          "",
          "在同一資料夾寫 fills.md：每項一個「## ID」標題，下面接要唸的文字（可多段）。寫完跑 merge。",
          ""]
    for t in todos:
        g = GUIDE[t["kind"]].format(num=t.get("num", "?"), image=t.get("image", ""), caption=t.get("caption", ""))
        tl += [f"## {t['id']}　（{t['kind']}）", f"- 寫法：{g}"]
        if t.get("caption"):
            tl.append(f"- 圖說／表名：{t['caption']}")
        if t.get("ctx"):
            tl.append(f"- 前文：……{t['ctx']}")
        tl += ["- 原文：", "", "````", t["src"], "````", ""]
    open(os.path.join(a.workdir, "todo.md"), "w", encoding="utf-8", newline="\n").write("\n".join(tl))
    kinds = {}
    for t in todos:
        kinds[t["kind"]] = kinds.get(t["kind"], 0) + 1
    print(f"draft.txt：{len(lines)} 行；待改寫 {len(todos)} 項 {kinds} → {a.workdir}/todo.md")


# ───────────────────────── merge / check / stats ─────────────────────────

def read_fills(path):
    fills, cur, buf = {}, None, []
    for ln in open(path, encoding="utf-8").read().splitlines():
        m = re.match(r"^##\s+([A-Z]\d+)\b", ln)
        if m:
            if cur:
                fills[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1), []
        elif cur:
            buf.append(ln)
    if cur:
        fills[cur] = "\n".join(buf).strip()
    return fills


def cmd_merge(a):
    draft = open(os.path.join(a.workdir, "draft.txt"), encoding="utf-8").read()
    fills = read_fills(os.path.join(a.workdir, "fills.md"))
    used, missing = set(), []

    def block(m):
        tid = m.group(1)
        if tid not in fills:
            missing.append(tid)
            return m.group(0)
        used.add(tid)
        paras = [p.strip() for p in re.split(r"\n\s*\n", fills[tid]) if p.strip()]
        return "\n\n".join(" ".join(x.strip() for x in p.split("\n")) for p in paras)

    def inline(m):
        tid = m.group(1)
        if tid not in fills:
            missing.append(tid)
            return m.group(0)
        used.add(tid)
        return " ".join(fills[tid].split())

    text = re.sub(r"^⟪([A-Z]\d+)⟫$", block, draft, flags=re.M)
    text = re.sub(r"⟦([A-Z]\d+)⟧", inline, text)
    extra = sorted(set(fills) - used)
    if missing:
        print("缺 fills：", ", ".join(missing))
    if extra:
        print("多出來（draft 沒有）的 fills：", ", ".join(extra))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    tmp = a.out + ".tmp"
    open(tmp, "w", encoding="utf-8", newline="\n").write(text)
    os.replace(tmp, a.out)
    print("寫出", a.out)
    ok = run_check(a.out, a.src)
    sys.exit(0 if ok and not missing else 1)


BAD = [
    (re.compile(r"[⟪⟦]"), "未填的佔位符"),
    (re.compile(r"\*\*|__|`|\$|!\[|\]\(|\|"), "markdown 殘留"),
    (re.compile(r"https?://|www\."), "網址"),
    (re.compile(r"^(>|[-*+]\s|#)"), "行首 markdown 符號"),
    (re.compile(r"<[^>]+>"), "HTML 標籤"),
]
WARN = [
    (re.compile(r"[_{}\\^=\[\]→@#~]"), "念不出來的符號"),
    (re.compile(r"[A-Za-z0-9 .,:;'\"()\-]{45,}"), "一長串英數（可能是沒改寫的程式碼）"),
]


def run_check(path, src=None):
    lines = open(path, encoding="utf-8").read().splitlines()
    errs, warns = [], []
    for n, ln in enumerate(lines, 1):
        s = ln.strip()
        if not s or re.fullmatch(r"【[^】]+】", s):
            continue
        for rx, why in BAD:
            if rx.search(s):
                errs.append(f"  L{n} {why}：{s[:70]}")
        for rx, why in WARN:
            if rx.search(s):
                warns.append(f"  L{n} {why}：{s[:70]}")
    body = [ln.strip() for ln in lines if ln.strip()]
    if src:
        _, todos, prose = build_draft(src)
        lineset = set(body)
        changed = []
        for p in prose:
            if "⟦" in p:
                pat = re.escape(p)
                pat = re.sub(r"⟦I\d+⟧", ".{1,80}?", pat)
                if any(re.fullmatch(pat, b) for b in body):
                    continue
            elif p in lineset:
                continue
            best = max(body, key=lambda b: SequenceMatcher(None, p, b).ratio()) if body else ""
            r = SequenceMatcher(None, p, best).ratio() if best else 0
            changed.append((r, p, best))
        for r, p, best in changed:
            msg = f"  散文{'改動' if r >= 0.6 else '找不到（漏唸？）'}（相似度 {r:.2f}）\n    原：{p[:90]}\n    稿：{best[:90]}"
            (warns if r >= 0.6 else errs).append(msg)
        for t in todos:
            if t["kind"] == "figure":
                num = t.get("num")
                if num and not any(b.startswith(f"圖 {num} 中描述了") for b in body):
                    errs.append(f"  圖 {num} 沒有「圖 {num} 中描述了」的描述段")
    print(f"check {os.path.basename(path)}：錯誤 {len(errs)}、提醒 {len(warns)}")
    for e in errs:
        print("✗", e)
    for w in warns:
        print("△", w)
    return not errs


def cmd_check(a):
    sys.exit(0 if run_check(a.script, a.src) else 1)


def count_units(s):
    return len(re.findall(r"[一-鿿]", s)) + len(re.findall(r"[A-Za-z]+|\d+(?:\.\d+)?", s))


def segments(path):
    segs, cur = [], None
    for ln in open(path, encoding="utf-8").read().splitlines():
        s = ln.strip()
        if not s:
            continue
        if re.fullmatch(r"【[^】]+】", s):
            cur = [s, 0]
            segs.append(cur)
            cur[1] += count_units(s)
            continue
        if cur is None:
            cur = ["（開頭）", 0]
            segs.append(cur)
        cur[1] += count_units(s)
    return segs


def cmd_stats(a):
    for p in a.scripts:
        segs = segments(p)
        tot = sum(n for _, n in segs)
        print(f"{p}：{tot} 字（漢字＋英文字），約 {tot / CPM:.0f} 分鐘，{len(segs)} 個標題段")
        for t, n in segs:
            print(f"  {n:6d}  {n / CPM:5.1f} 分  {t}")


# ───────────────────────── colab ─────────────────────────

ENGINES = {
    "bluemagpie": {
        "title": "BlueMagpie-TTS（台灣口音、中英夾雜；OpenFormosa）",
        "install": [
            "!uv venv -q --allow-existing /content/rb/venvs/bluemagpie --python 3.12",
            '!uv pip install -q --python /content/rb/venvs/bluemagpie/bin/python "git+https://github.com/OpenFormosa/BlueMagpie-TTS.git" soundfile numpy',
        ],
        "default_voice": "female_voice",
    },
    "breeze": {
        "title": "Breeze TTS 2（BreezeBlue，3B；權重僅限研究／非商用）",
        "install": [
            "![ -d /content/rb/src/breeze-tts ] || git clone -q --depth 1 https://github.com/breezeblue-ai/breeze-tts.git /content/rb/src/breeze-tts",
            "!uv venv -q --allow-existing /content/rb/venvs/breeze --python 3.12",
            "!uv pip install -q --python /content/rb/venvs/breeze/bin/python -r /content/rb/src/breeze-tts/requirements.txt opencc-python-reimplemented",
        ],
        "default_voice": "",
    },
    "ming": {
        "title": "Ming-3.0-tts-0.5B（螞蟻集團 inclusionAI，MIT）",
        "install": [
            "![ -d /content/rb/src/Ming-3.0-tts ] || git clone -q --depth 1 https://github.com/inclusionAI/Ming-3.0-tts.git /content/rb/src/Ming-3.0-tts",
            "!uv venv -q --allow-existing /content/rb/venvs/ming --python 3.10",
            "!uv pip install -q --python /content/rb/venvs/ming/bin/python -r /content/rb/src/Ming-3.0-tts/requirements.txt opencc-python-reimplemented",
            '!uv pip install -q --python /content/rb/venvs/ming/bin/python pynini==2.1.6 || echo "pynini 沒裝起來：略過文字正規化"',
        ],
        "default_voice": "",
    },
}


def nb_cell(kind, text):
    parts = text.split("\n")
    src = [x + "\n" for x in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    c = {"cell_type": kind, "metadata": {}, "source": src}
    if kind == "code":
        c["execution_count"] = None
        c["outputs"] = []
    return c


def cmd_colab(a):
    jobs = []
    for spec in a.job:
        name, path = spec.split("=", 1)
        jobs.append((name, path))
    cells = [nb_cell("markdown", "\n".join([
        "# Readbot 有聲書：Colab 推論",
        "",
        "由 `narrate.py colab` 產生，依序執行即可（或「執行全部」）。",
        "- 模型、venv、輸出都放在 VM 本機 `/content/rb`，**不 mount Drive**。",
        "- 每個引擎各自一個 uv venv，互不衝突；每段音檔已存在就跳過（斷線可續跑）。",
        "- 最後一格把 mp3 打包成 `rb_out.zip` 下載。",
    ]))]
    cells.append(nb_cell("code", "\n".join([
        "import os",
        "os.makedirs('/content/rb/job', exist_ok=True)",
        "os.makedirs('/content/rb/out', exist_ok=True)",
        "os.environ['HF_HOME'] = '/content/rb/hf'",
        "os.environ['UV_CACHE_DIR'] = '/content/rb/uvcache'",
        "!nvidia-smi --query-gpu=name,memory.total --format=csv",
        "!pip -q install uv",
        "!ffmpeg -version | head -1",
    ])))
    for name, path in jobs:
        text = open(path, encoding="utf-8").read()
        cells.append(nb_cell("code", f"%%writefile /content/rb/job/{name}.txt\n" + text))
    common = open(os.path.join(HERE, "colab", "common.py"), encoding="utf-8").read()
    cells.append(nb_cell("code", "%%writefile /content/rb/common.py\n" + common))
    runs, seen, zipped = [], [], False
    for spec in a.run:
        if spec.startswith("zip"):  # zip[:工作名]：把（該工作的）mp3 打包下載
            job = spec.split(":", 1)[1] if ":" in spec else ""
            zname = f"rb_{job or 'out'}.zip"
            pattern = f"*/{job}" if job else "."
            cells.append(nb_cell("code", "\n".join([
                f"!cd /content/rb/out && rm -f /content/rb/{zname} && zip -qr /content/rb/{zname} {pattern} -x '*.wav' && ls -la /content/rb/{zname}",
                "from google.colab import files",
                f"files.download('/content/rb/{zname}')",
            ])))
            zipped = True
            continue
        if spec.startswith("note:"):  # note:文字 → 插一格 markdown 說明
            cells.append(nb_cell("markdown", spec[5:]))
            continue
        m = re.fullmatch(r"(\w+)(?::([^@]+))?(?:@(.+))?", spec)
        eng, voice, jl = m.group(1), m.group(2), m.group(3)
        voice, jl = voice or ENGINES[eng]["default_voice"], jl or ",".join(n for n, _ in jobs)
        runs.append((eng, voice, jl))
        if eng not in seen:
            seen.append(eng)
            e = ENGINES[eng]
            cells.append(nb_cell("markdown", f"## {e['title']}"))
            cells.append(nb_cell("code", "\n".join(e["install"])))
            drv = open(os.path.join(HERE, "colab", f"eng_{eng}.py"), encoding="utf-8").read()
            cells.append(nb_cell("code", f"%%writefile /content/rb/eng_{eng}.py\n" + drv))
        tag = eng + (f"_{re.sub(r'[^A-Za-z0-9]+', '', voice)}" if voice and voice != ENGINES[eng]["default_voice"] else "")
        env = f"RB_JOBS={jl} RB_OUT=/content/rb/out/{tag} RB_BITRATE={a.bitrate}"
        if voice:
            env += f" RB_VOICE='{voice}'"
        cells.append(nb_cell("code", f"!cd /content/rb && {env} /content/rb/venvs/{eng}/bin/python -u eng_{eng}.py 2>&1 | tee -a /content/rb/log_{tag}.txt"))
    if not zipped:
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
    print(f"寫出 {a.out}：{len(cells)} 格；工作 {[n for n, _ in jobs]}；執行 {runs}")


def main():
    ap = argparse.ArgumentParser(description="Readbot audiobook 工具")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("draft")
    p.add_argument("ipynb")
    p.add_argument("workdir")
    p.set_defaults(fn=cmd_draft)
    p = sub.add_parser("merge")
    p.add_argument("workdir")
    p.add_argument("out")
    p.add_argument("--src")
    p.set_defaults(fn=cmd_merge)
    p = sub.add_parser("check")
    p.add_argument("script")
    p.add_argument("--src")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("stats")
    p.add_argument("scripts", nargs="+")
    p.set_defaults(fn=cmd_stats)
    p = sub.add_parser("colab")
    p.add_argument("out")
    p.add_argument("--job", action="append", required=True, help="名稱=口語稿.txt（可多個）")
    p.add_argument("--run", action="append", required=True, help="引擎[:語者][@工作1,工作2]（可多個）")
    p.add_argument("--gpu", default="L4")
    p.add_argument("--bitrate", default="96k")
    p.set_defaults(fn=cmd_colab)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
