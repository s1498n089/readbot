# CLAUDE.md

## 這是什麼

**Readbot** —— 把 Claude Code 變成讀書機器人的 plugin：**把書數位化（可選翻譯）、陪讀問答、做成有聲書**。
核心是 `digitize-book` skill：把 `book/<書>/src` 的 PDF／EPUB／照片**逐頁轉圖 → 多模態讀 → 翻成繁中或原文照錄 → 寫成 ipynb 產物 ＋ 截出插圖**（EPUB 直接讀內文和圖檔）。

組成：
- plugin manifest（`.claude-plugin/`，repo 自己當 marketplace）。
- 六個 skill：
  - `digitize-book`：核心，數位化／翻譯。
  - `tutor`：陪讀，回答使用者的章節問題，不改本文。
  - `audiobook`：有聲書，本文 → 口語稿 txt＋讀稿機清單 → Colab 上跑 Breeze TTS 2 出 mp3 → 下載回來放進 output（選型見 `docs/有聲書-TTS-選型.md`）。
  - `voice`：新增有聲書的說書人聲音：錄音＋逐字稿放進 `voices/`，在 Colab 合成試聽，使用者確認後 audiobook 就能選。
  - `serve`：開看板。
  - `setup`：裝 uv＋Node＋**Codex CLI（必裝）**＋CDP 瀏覽器。
- **看板**：Flask（`server.py`）＋ Vue 3 CDN（`index.html`／`frontend/`）。
  - 掃 `book/` 當清單，顯示 `output/`：本文，以及有聲書的口語稿＋播放器。
  - 另有建書／改任務／刪書的管理寫入。
- **裁圖、譯圖一律 codex**：digitize-book 只走本機 Codex CLI（`codex exec`＋Pillow，見 `skills/digitize-book/figure-codex.md`）。
- **CDP 瀏覽器（9222）**：要操作瀏覽器（audiobook 的 Colab、看板渲染驗收）一律由 Claude **臨場寫 CDP 腳本**（Node 22+ 內建 WebSocket）。
  - 腳本放 `.browser/tmp/`（gitignored）。
  - **不用 Playwright**（觀念見 `docs/cdp-基本觀念.md`）。

## 資料模型（book/，在專案根）

```
book/<書>/
  src/                                     原始輸入：PDF、EPUB 或逐頁照片 1.jpg 2.jpg…（UI 不顯示）
  config.json                              每本書設定：task ＋ 書卡 metadata（title/author/cover）
  progress.md                              進度（口語記錄，給 skill 讀/寫）
  output/cover.png                         封面圖（書卡 icon，skill 抽自書第 1 頁）
  output/<語言>/ipynb/ch<n>/ch<n>.ipynb    本文（翻譯或數位化，語言預設 zh_tw）
  output/<語言>/ipynb/ch<n>/images/        插圖：figX-Y.png 原裁切、figX-Y.<語言>.png 譯圖（只有說明圖才做，見 digitize-book §4）
  output/<語言>/audio/ch<n>/               有聲書：ch<n>.txt 口語稿、ch<n>_pieces.py 讀稿機清單、ch<n>-NN.mp3 每段、ch<n>.mp3 整章、manifest.json
```
- 過程檔（PDF 逐頁 PNG 等）→ `tmp/<書>/`（gitignored）。產物只進 `book/<書>/output/`。
- 有譯圖時，看板自動加「原圖／譯圖」切換，預設顯示原圖。
- **個人風格檔**（專案根、gitignored）：
  - `tutorial-style.md`：陪讀助教風格，`tutor` 陪讀前讀。
  - `narration-style.md`：有聲書的口述風格，`audiobook` 讀。
  - 缺檔時 skill 先問使用者，不寫死預設（見各 skill）。

## 環境與指令（uv）

團隊統一用 **uv**（勿用 pip）。`uv.lock` 進版控。相依：**Flask**（看板）＋ **PyMuPDF／Pillow**（PDF→頁圖、封面與插圖處理）。

```bash
uv sync                     # 建 .venv + 裝相依
uv run python server.py     # 看板 → http://localhost:5050（讀 ./book）
```

`server.py` 的完整參數（`--book-dir`／`--port`／`--reload`／`--host`、環境變數）與「cwd 不在 repo 根時」的跑法 → 見 **[README](README.md)** 的「開發者：直接在 repo 跑」。

改後端的驗法（沒有測試套件）：
1. `import server`：擋語法／import 錯。
2. 對著 `--reload` 的 server 打真端點做往返：用臨時 `--book-dir`、測完清掉、不碰真資料。

Lint/format：`uv run ruff format .`、`uv run ruff check --fix .`（手動跑）。

## 操作慣例

- **shell 動作走 Bash 工具**。
- 包內 python 一律 `uv run --project "<PLUGIN_DIR>"`：
  - `<PLUGIN_DIR>`＝plugin 根，skill 用自己的 Base directory 往上兩層推。plugin venv 才有 pymupdf/pillow。
  - 在本 repo 開發時 plugin 根就是 cwd，直接 `uv run …`＋相對路徑即可。
- 指令別用 `cd xxx && uv run …` 開頭（不符 setup 預核准的 `Bash(uv run:*)` 會跳框）。
- 🚨 **暫存檔別丟 project root**（都已 gitignore）：
  - PDF 逐頁圖等過程檔 → `tmp/<書>/`
  - 瀏覽器流程暫存 → `.browser/tmp/`
- **清理**：
  - 自己這次產生、可重建的過程檔（逐頁圖、裁切疊字腳本、驗收預覽圖…）收尾時自己判斷清，清完回報「清了什麼／留了什麼」。
  - 不可重建的（例：手寫、還沒進 output 的稿子），或可能有別的作業在用的（含 `taskkill` 殺進程），先問使用者。

## 重要 gotchas（勿誤改）

- `server.py` 開頭強制 stdout/stderr 為 UTF-8（避免 Windows cp950 `UnicodeEncodeError`），勿移除。
- 看板**不碰 output 內容**：產物（翻譯/數位化本文、插圖、有聲書）一律由 skill 寫。server 只做管理寫入——建書骨架（POST）、改 config（PUT）、刪書（DELETE），**不寫任何 output 產物**。
- Jinja 停用（`template_folder=None`），`index.html` 以 `send_file` 原始檔服務，勿改成 template 渲染。
- 靜態檔只開放 `frontend/`（`static_url_path='/frontend'`），`index.html` 由 `/` 另外回傳。別改回把整個 plugin 目錄當靜態目錄：在 repo 內開發時，`book/`、`.claude/`、`.browser/`（Chrome 登入資料）都在裡面。
- 建／改／刪書端點沒有認證（刪書要帶 `X-Delete-Password` 標頭，預設 `3333`、環境變數 `DELETE_PASSWORD` 可改；只防誤觸、不是認證）。server 預設只綁 127.0.0.1，但 serve skill 為了讓手機能看會加 `--host 0.0.0.0`，同一個 Wi-Fi 的裝置都能用——已知取捨。
- 路徑穿越守門：
  - 三個 output 讀檔端點（doc／figs／output）集中在 `_resolve_under_output()`（逐段驗名＋realpath）。
  - 刪書端點另有自己的 realpath 檢查。
  - book_id 用 `_safe_name`。
- 書庫用 `--book-dir`／`BOOK_DIR`，預設 `cwd/book`。前端靜態檔永遠從 plugin 目錄的 `frontend/` 服務。
- skill 要跑包內程式 → 用 skill 的「Base directory」推 plugin 根（`<base>/../..`），**勿**靠 `$CLAUDE_PLUGIN_ROOT`／cwd（見 `docs/plugin-tutorial.md`）。

## 程式風格

- Python：4 空格、無 type hints。JS：2 空格、camelCase。註解中英混用可接受。
- 換行一律 **LF**（`.gitattributes` 強制），Windows 腳本 `.bat` 例外用 CRLF。
- Git：
  - 在個人分支 `<name>_dev` 工作、開 PR 進 `main`（勿直接 push `main`）。
  - commit 用 **gitmoji + 繁中描述**，結尾加 `Co-Authored-By` trailer。
