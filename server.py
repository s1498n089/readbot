"""
Readbot — Backend（書籍看板）

掃書庫目錄（預設 cwd/book，可用 --book-dir 指定）當書籍清單；選一本後顯示它 output/ 底下的產物。
src/（原始 PDF／EPUB／照片）不經 UI。資料夾結構見 CLAUDE.md「資料模型」：
  output/<語言>/ipynb/ch<n>/   本文＋images/（digitize-book 寫）
  output/<語言>/audio/ch<n>/   口語稿＋mp3（audiobook 寫）

看板不寫 output 產物；只做管理寫入：建書（POST，建骨架＋config/progress）、改任務（PUT config）、刪書（DELETE 整個資料夾，含 src）。
預設只綁 127.0.0.1（--host 可改）。前端的 Vue／marked／KaTeX 等從 CDN 載入，離線時看板開不起來。

執行：
    uv run python server.py                          # 書庫 = ./book
    uv run python server.py --book-dir /path/book    # 指定書庫目錄（plugin 安裝後指向使用者專案）
接著開啟 http://localhost:5050
"""

import argparse
import json
import os
import re
import shutil
import sys

# 強制 stdout/stderr 使用 UTF-8（避免 Windows cp950/cp1252 出現 UnicodeEncodeError）
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

from urllib.parse import quote

from flask import Flask, jsonify, request, send_file

ROOT = os.path.dirname(os.path.abspath(__file__))  # 前端靜態檔（index.html / frontend/）位置
# 書庫目錄：預設專案根的 book/（dev 在 repo 內跑時即 repo/book）；可用 BOOK_DIR 環境變數或 --book-dir 覆寫。
# plugin 安裝後由 serve skill 補 --book-dir "$(pwd)/book" → 讀「使用者專案」的 book/。
BOOK_DIR = os.environ.get("BOOK_DIR") or os.path.join(os.getcwd(), "book")
# 刪書密碼：防誤觸用，不是資安（同網段的人照樣看得到前端送什麼）
DELETE_PASSWORD = os.environ.get("DELETE_PASSWORD") or "3333"

# 繞過 Jinja：template_folder=None。index.html 以原始檔案透過 send_file 提供（UTF-8）。
# 靜態檔只開放 frontend/：別改回整個 ROOT——在 repo 內開發時 ROOT 底下有 book/、.claude/、
# .browser/（Chrome 登入資料），serve 又預設綁 0.0.0.0，整個區網都讀得到。
app = Flask(__name__, static_folder=os.path.join(ROOT, "frontend"), static_url_path="/frontend", template_folder=None)
# 註：不需要 CORS — 前端由本 server 同源服務。


def _safe_name(name):
    """資料夾名守門（擋路徑穿越／隱藏檔）：純 basename、不以 . 開頭、無 '..'。非法回 None。"""
    if not name or name != os.path.basename(name) or name.startswith(".") or ".." in name:
        return None
    return name


DOC_EXT = {"ipynb": "ipynb", "audio": "txt"}  # 格式資料夾 → 該章文件副檔名（audio＝口語稿）


def _book_path(book_id):
    return os.path.join(BOOK_DIR, book_id)


def _natkey(name):
    """章資料夾排序：有數字的照數字（ch0、ch1…ch10、refs-11…），沒數字的（apxA、appendix…）排在最後。"""
    m = re.search(r"\d+", name)
    return (0, int(m.group()), name) if m else (1, 0, name)


def _scan_output(book_id):
    """掃 <book>/output → {語言: {格式: {chapters:[…]}}}。只列看板會顯示的格式（DOC_EXT），
    且章資料夾裡要有同名文件（ch3/ch3.ipynb、ch3/ch3.txt）才算一章；空的格式／語言不列。"""
    base = os.path.join(_book_path(book_id), "output")
    tree = {}
    if not os.path.isdir(base):
        return tree
    for lang in sorted(os.listdir(base)):
        lp = os.path.join(base, lang)
        if not os.path.isdir(lp):
            continue
        fmts = {}
        for fmt in sorted(os.listdir(lp)):
            fp = os.path.join(lp, fmt)
            if fmt not in DOC_EXT or not os.path.isdir(fp):
                continue
            chapters = []
            for entry in os.listdir(fp):
                if os.path.isfile(os.path.join(fp, entry, entry + "." + DOC_EXT[fmt])):
                    chapters.append(entry)  # ch1, ch2…
            if chapters:
                fmts[fmt] = {"chapters": sorted(chapters, key=_natkey)}
        if fmts:
            tree[lang] = fmts
    return tree


DEFAULT_CONFIG = {"task": "translate", "title": "", "author": "", "cover": None}  # title/author/cover 由 digitize-book 從書的前幾頁抽出後填
VALID_TASK = ("translate", "transcribe")  # translate=翻成繁中；transcribe=原文照錄（不翻譯）

_PROGRESS_TEMPLATE = """# {name} — 處理進度

> 口語記錄即可，讓各 skill 知道進度到哪。**未提及的一律視為「未作業」。**
> 格式範例：
>   前言: 已完成
>   Ch1: 已做到 1.3 節，其餘未做

（尚未開始）
"""


def _read_config(book_id):
    """讀 <book>/config.json；缺檔/壞檔回預設，補齊缺欄、非法值正規化回預設。
    只回 DEFAULT_CONFIG 的欄位（要加新欄位就加進 DEFAULT_CONFIG）；其他欄位讀時略過，PUT 寫回時原樣保留。"""
    cfg = dict(DEFAULT_CONFIG)
    p = os.path.join(_book_path(book_id), "config.json")
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                cfg.update({k: d[k] for k in DEFAULT_CONFIG if k in d})
        except Exception:
            pass
    if cfg.get("task") not in VALID_TASK:
        cfg["task"] = DEFAULT_CONFIG["task"]
    for k in ("title", "author"):  # 自由字串，非字串就正規化成空字串
        if not isinstance(cfg.get(k), str):
            cfg[k] = ""
    if not (cfg.get("cover") is None or isinstance(cfg.get("cover"), str)):
        cfg["cover"] = None
    return cfg


def _raw_config(book_id):
    """config.json 原始內容（含表外欄位）；缺檔／壞檔回 {}。給 PUT 保留表外欄位用。"""
    try:
        with open(os.path.join(_book_path(book_id), "config.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write_config(book_id, cfg):
    """原子寫入 config.json（.tmp → os.replace）。"""
    p = os.path.join(_book_path(book_id), "config.json")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


@app.route("/")
def index():
    return send_file(os.path.join(ROOT, "index.html"), mimetype="text/html")


@app.route("/api/health")
def health():
    return jsonify({"ok": True, "book_dir": os.path.realpath(BOOK_DIR)})  # serve skill 靠 book_dir 認是不是這個專案開的


@app.route("/api/books", methods=["GET", "POST"])
def api_books():
    """GET：列出書；POST：建一本書（以書名為資料夾名，建 src/、output/、config.json、progress.md）。"""
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        name = _safe_name((body.get("name") or "").strip())
        if name is None:
            return jsonify({"error": "書名不合法（不可空白、含路徑分隔、.. 或以 . 開頭）"}), 400
        path = _book_path(name)
        if os.path.isdir(path):
            return jsonify({"error": "同名書已存在"}), 409
        os.makedirs(os.path.join(path, "src"), exist_ok=True)
        os.makedirs(os.path.join(path, "output"), exist_ok=True)
        _write_config(name, dict(DEFAULT_CONFIG))
        with open(os.path.join(path, "progress.md"), "w", encoding="utf-8") as f:
            f.write(_PROGRESS_TEMPLATE.format(name=name))
        return jsonify({"id": name, "title": name, "has_output": False, "config": _read_config(name)}), 201

    books = []
    if os.path.isdir(BOOK_DIR):
        for name in sorted(os.listdir(BOOK_DIR)):
            p = os.path.join(BOOK_DIR, name)
            if not os.path.isdir(p) or name.startswith("."):
                continue
            out = os.path.join(p, "output")
            cfg = _read_config(name)
            cover = None
            if cfg.get("cover") and os.path.isfile(os.path.join(out, cfg["cover"])):
                cover = f"/api/books/{quote(name, safe='')}/output/{quote(cfg['cover'])}"
            books.append({
                "id": name,
                "title": cfg.get("title") or name,
                "author": cfg.get("author") or "",
                "cover": cover,
                "has_output": bool(_scan_output(name)),  # 有本文或有聲書才算；只有 cover.png 不算
            })
    return jsonify({"books": books})


@app.route("/api/books/<book_id>", methods=["GET", "DELETE"])
def api_book(book_id):
    """GET：回傳設定＋output 樹；DELETE：刪除整本書資料夾（含 src／output，無法復原）。"""
    if _safe_name(book_id) is None or not os.path.isdir(_book_path(book_id)):
        return jsonify({"error": "找不到該書"}), 404
    if request.method == "DELETE":
        if request.headers.get("X-Delete-Password", "") != DELETE_PASSWORD:
            return jsonify({"error": "密碼錯誤"}), 403
        p = _book_path(book_id)
        if os.path.islink(p) or getattr(os.path, "isjunction", lambda _: False)(p):
            return jsonify({"error": "這本書是連結（symlink／junction），不從看板刪"}), 400
        rp = os.path.realpath(p)
        root = os.path.realpath(BOOK_DIR)
        if rp == root or not rp.startswith(root + os.sep):  # 多一層保險：必須在書庫底下
            return jsonify({"error": "路徑不合法"}), 400
        try:
            shutil.rmtree(rp)
        except OSError as e:  # Windows：檔案被其他程式鎖住可能半途失敗，如實回報而非吞成 500
            return jsonify({"error": f"刪除未完成（可能有檔案正開啟中）：{e}"}), 500
        return jsonify({"ok": True})
    cfg = _read_config(book_id)
    return jsonify({"id": book_id, "title": cfg.get("title") or book_id, "author": cfg.get("author") or "",
                    "config": cfg, "output": _scan_output(book_id)})


@app.route("/api/books/<book_id>/config", methods=["GET", "PUT"])
def api_config(book_id):
    """讀／改每本書設定：PUT 只接受 task=translate|transcribe。"""
    if _safe_name(book_id) is None or not os.path.isdir(_book_path(book_id)):
        return jsonify({"error": "找不到該書"}), 404
    cfg = _read_config(book_id)
    if request.method == "PUT":
        body = request.get_json(silent=True) or {}
        if body.get("task") in VALID_TASK:
            cfg["task"] = body["task"]
        _write_config(book_id, {**_raw_config(book_id), **cfg})  # 表外欄位原樣保留
    return jsonify(cfg)


def _resolve_under_output(book_id, *parts):
    """把 parts 接到該書 output/ 下，逐段擋穿越＋用 realpath 守門。
    三個 output 讀檔端點（doc／figs／output）共用這一份，免得守門邏輯散落、補強漏一處（刪書端點另有自己的檢查）。
    parts 內可含 '/'（如 api_output_file 的 relpath）；每一路徑段都必須是無穿越的單一名字。
    回 (realpath, None) 成功，或 (None, (resp, code)) 失敗。"""
    out_root = os.path.realpath(os.path.join(_book_path(book_id), "output"))
    for part in parts:
        for comp in str(part).replace("\\", "/").split("/"):
            if comp in ("", "..") or comp != os.path.basename(comp):
                return None, (jsonify({"error": "參數不合法"}), 400)
    rp = os.path.realpath(os.path.join(out_root, *parts))
    if not (rp == out_root or rp.startswith(out_root + os.sep)):
        return None, (jsonify({"error": "找不到該檔"}), 404)
    return rp, None


@app.route("/api/books/<book_id>/doc")
def api_doc(book_id):
    """取單一產物檔內容。query：lang、fmt(ipynb|audio)、ch。audio＝audiobook skill 的口語稿 <ch>.txt。"""
    if _safe_name(book_id) is None:
        return jsonify({"error": "找不到該書"}), 404
    lang, fmt, ch = request.args.get("lang", ""), request.args.get("fmt", ""), request.args.get("ch", "")
    if fmt not in DOC_EXT:
        return jsonify({"error": "格式只支援 ipynb / audio"}), 400
    ext = DOC_EXT[fmt]
    parts = [lang, fmt, ch, ch + "." + ext]
    rp, err = _resolve_under_output(book_id, *parts)
    if err:
        return err
    if not os.path.isfile(rp):
        return jsonify({"error": "找不到該檔"}), 404
    mime = {"ipynb": "application/json", "txt": "text/plain"}[ext] + "; charset=utf-8"
    return send_file(rp, mimetype=mime)


@app.route("/api/books/<book_id>/figs")
def api_figs(book_id):
    """列某章 images/ 底下有哪些譯圖（figX-Y.<語言碼>.png，語言碼＝這個 lang）。看板靠它決定哪張圖要加「譯圖／原圖」對照切換，免逐張探測 404。query 同 doc：lang、fmt、ch。
    fmt=audio 時改列該章資料夾裡的 mp3（{"translated": [], "audio": [...]}），看板靠它決定哪幾段掛播放器。"""
    if _safe_name(book_id) is None:
        return jsonify({"error": "找不到該書"}), 404
    lang, fmt, ch = request.args.get("lang", ""), request.args.get("fmt", ""), request.args.get("ch", "")
    if fmt == "audio":
        rp, err = _resolve_under_output(book_id, lang, fmt, ch)
        if err:
            return err
        mp3 = sorted(f for f in os.listdir(rp) if f.lower().endswith(".mp3")) if os.path.isdir(rp) else []
        return jsonify({"translated": [], "audio": mp3})
    if fmt != "ipynb":
        return jsonify({"error": "格式只支援 ipynb / audio"}), 400
    parts = [lang, fmt, ch, "images"]
    rp, err = _resolve_under_output(book_id, *parts)
    if err:
        return err
    suffix = "." + lang.lower() + ".png"  # 譯圖副檔名＝語言碼（與 output 資料夾同步）
    translated = sorted(f for f in os.listdir(rp) if f.lower().endswith(suffix)) if os.path.isdir(rp) else []
    return jsonify({"translated": translated})


@app.route("/api/books/<book_id>/output/<path:relpath>")
def api_output_file(book_id, relpath):
    """服務 output/ 底下的任意檔（本文引用的插圖、有聲書的 mp3）。realpath 擋路徑穿越。"""
    if _safe_name(book_id) is None:
        return jsonify({"error": "找不到該書"}), 404
    rp, err = _resolve_under_output(book_id, relpath)
    if err:
        return err
    if not os.path.isfile(rp):
        return jsonify({"error": "找不到該檔"}), 404
    return send_file(rp)  # mimetype 由副檔名自動推斷（png → image/png）


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Readbot 書籍看板")
    ap.add_argument("--book-dir", help="書庫目錄（其下一本書一個資料夾），預設 ./book")
    # 預設 5050：macOS 的 AirPlay 接收器佔 5000，避開它（可用 --port 或 PORT 環境變數覆寫）
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 5050)))
    ap.add_argument("--reload", action="store_true", help="開發用：改 server.py 存檔就自動重啟（仍 debug=False）")
    ap.add_argument("--host", default="127.0.0.1",
                    help="綁定位址，預設 127.0.0.1（只本機）。設 0.0.0.0 可讓同區網／手機連——"
                         "⚠️ 同區網的裝置都能開看板、讀書庫，也能用無認證的管理端點（建／改／刪書），只在信任的網路用")
    args = ap.parse_args()
    if args.book_dir:
        BOOK_DIR = args.book_dir
    print(f"\nReadbot server 執行中：http://localhost:{args.port}", flush=True)
    if args.host not in ("127.0.0.1", "localhost"):
        print(f"⚠️ 已綁 {args.host}（同區網可連）——手機請用本機區網 IP:{args.port}；只在信任的網路開", flush=True)
    print(f"書庫目錄：{BOOK_DIR}\n", flush=True)
    try:
        app.run(host=args.host, port=args.port, debug=False, threaded=True, use_reloader=args.reload)
    except OSError as e:
        print(f"\n啟動失敗：port {args.port} 無法綁定（{e}），請改用 --port 指定別的 port。", flush=True)
        sys.exit(1)
