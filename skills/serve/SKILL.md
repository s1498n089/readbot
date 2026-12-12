---
name: serve
description: 啟動 Readbot 的看板 WebUI（Flask，http://localhost:5050），檢視目前專案 book/ 底下的書與各書的產物（output/ 的 ipynb 本文與有聲書）。觸發詞（含口語）：「開看板 / 開啟 WebUI / 打開介面 / 開網頁 / 把 server 跑起來 / 啟動服務 / 開 UI / 開 dashboard / 看做好的書 / 打開 localhost:5050 / 開 5050」等。會用 skill 自己的位置定位 plugin 內的 server.py，並讀取使用者目前專案的 book/。
---

# serve

啟動 Readbot 看板（檢視產物）。看板掃**目前專案 `./book`** 底下的書當清單，選一本後顯示它 `output/` 的產物（ipynb 本文、有聲書口語稿＋播放器）。
plugin 內含 Flask 後端與 Vue 前端；**看板不寫 output 產物、預設只綁 127.0.0.1**（建書／改任務／刪書是管理寫入；**刪書會連 `src/` 原檔一起刪、無法復原**）。前端從 CDN 載入 Vue 等套件，離線時開不起來。數位化／翻譯由 `/readbot:digitize-book` 做、寫進 `book/<書>/output/`，產完**重刷頁面**即見。

## 步驟

### 1. 取得 plugin 根目錄
本 skill 被呼叫時系統會給「**Base directory for this skill**」（= `<plugin>/skills/serve`）。
**plugin 根 = 該 base 的上兩層**（`<base>/../..`），解析成絕對路徑 `<PLUGIN_DIR>`（裡面有 `server.py`、`frontend/`、`index.html`），後續指令都用它。不靠 cwd、不靠 `$CLAUDE_PLUGIN_ROOT`。

### 2. 確保相依（冪等）
```bash
uv sync --project "<PLUGIN_DIR>"
```
若 `uv` 不存在 → 請使用者先跑 `/readbot:setup`。

### 3. 啟動（背景執行），書庫指向使用者專案
伺服器會持續執行（長時間阻塞），請在**背景**跑：
```bash
uv run --project "<PLUGIN_DIR>" python "<PLUGIN_DIR>/server.py" --book-dir "$(pwd)/book"
```
（`<PLUGIN_DIR>` 換成步驟 1 的實際絕對路徑。前端從 plugin 服務，書庫讀使用者專案 `./book`。）
**啟動前先探一次** `curl -s http://localhost:5050/api/health`：已經有回應＝這個 port 上已有一台看板在跑（可能是別的專案、別的書庫）→ 問使用者要沿用還是改 `--port` 另開。
**啟動後確認真的起來再告知網址**：重試 health 幾秒，回應含 `"ok":true` 才算成功；並看背景輸出的「書庫目錄：」那行是不是這個專案的 `book/`。背景輸出有「啟動失敗」＝port 被占 → 改 `--port` 重跑、告知實際網址（換了 port，digitize-book 渲染驗收的網址也要跟著換）。

## 注意

- 看板沒書 = `book/` 還沒有書 → 用看板「＋ 新增書」（或建 `book/<書>/src/`）放入 PDF／照片，再用 `/readbot:digitize-book` 數位化／翻譯。
- 書顯示「待產出」= `output/` 還是空的 → 跑 digitize-book 產出後**重刷頁面**即見。
- 預設 port **5050**（避開 macOS AirPlay 佔用的 5000）；預設只綁 `127.0.0.1`、`debug=False`。
