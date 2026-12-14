---
name: serve
description: 啟動 Readbot 的看板 WebUI（Flask，port 5050，同一個 Wi-Fi 的手機也能看），檢視目前專案 book/ 底下的書與產物。觸發詞（含口語）：「開看板 / 開啟 WebUI / 打開介面 / 開網頁 / 把 server 跑起來 / 啟動服務 / 開 UI / 開 dashboard / 看做好的書 / 用手機看 / 打開 localhost:5050 / 開 5050」等。
---

# serve

照步驟把看板 server 跑起來，讓使用者在電腦或手機上看 `book/` 底下的書。

## 步驟
1. **先確認 5050 是不是讀書機器人**：`curl -s http://localhost:5050/api/health`
   - 回應有 `"ok":true` → 是讀書機器人，再看 `book_dir`：
     - 是目前專案的 `book/` → 已經在跑，不重開，直接回報網址（第 4 步）。
     - 是別的專案的 → 問使用者：關掉它改開這個專案，或這個專案另開一個 port。
   - 有回應但不是這個 → 5050 被別的程式佔了 → 問使用者要開在哪個 port，第 2 步的 `--port` 改用它。
   - 連不上 → 5050 空著 → 下一步。
2. **啟動（背景執行）**：
   ```bash
   uv run --project "<PLUGIN_DIR>" python "<PLUGIN_DIR>/server.py" --book-dir "$(pwd)/book" --host 0.0.0.0 --port 5050
   ```
   - `<PLUGIN_DIR>`：這個 skill 的 Base directory 往上兩層（plugin 根）。
   - `--project`：讓 uv 用 plugin 的虛擬環境（Flask 等相依裝在那裡）。
   - `--book-dir`：使用者目前專案的 `book/`。
   - `--host 0.0.0.0`：同一個 Wi-Fi 的手機才連得到。
   - 缺相依 → 先 `uv sync --project "<PLUGIN_DIR>"`。
   - 沒有 uv → 請使用者先跑 `/readbot:setup`。
3. **確認起來了**：重試 health 幾秒，回應有 `"ok":true` 才算成功。背景輸出出現「啟動失敗」＝port 被別的程式佔了（不回 HTTP 的程式，第 1 步測不出來）→ 一樣問使用者要開在哪個 port，再重跑。
4. **回報網址**（port 換過就用實際的）：
   - 電腦：`http://localhost:5050`
   - 手機（同一個 Wi-Fi）：`http://<區網 IP>:5050`。區網 IP 是這台電腦 Wi-Fi 網卡的 IPv4（例：`192.168.x.x`），自己查。
   - Windows 第一次會跳防火牆詢問，要按允許，手機才連得到。

## 注意
- 綁 `0.0.0.0` 後，同一個 Wi-Fi 的裝置都能開看板、也能刪書。使用者在公共網路時，改成不加 `--host`（只限本機）。
- 看板從 CDN 載入 Vue 等套件，離線時開不起來。
