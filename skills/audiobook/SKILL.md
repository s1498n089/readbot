---
name: audiobook
description: 把已翻譯／數位化好的章節（output/<語言>/ipynb 本文）做成「有聲書」——先寫口語稿 txt（照使用者的口述風格），再到 Google Colab（CDP 接管瀏覽器、使用者自己登入）用 Breeze TTS 2 合成 mp3，存回 output/<語言>/audio/。觸發詞（含口語）：「做成語音版 / 有聲書 / 唸給我聽 / 我要用聽的 / 轉成音檔 / 做 audio / 口語稿 / 開車時聽 / audiobook / TTS / 用 Colab 產語音」等。前提：該章已有 ipynb 本文（還沒有就先用 digitize-book）。
---

# audiobook

把一章本文變成用聽的版本。分兩關，先文字、後聲音：
1. **口語稿**（`<章>.txt`）：在本機寫，使用者可以先看。
2. **語音**（`<章>-NN.mp3`、`<章>.mp3`）：用口語稿在 Colab 的 GPU 上跑 Breeze TTS 2（為什麼選它：`<PLUGIN_DIR>/docs/有聲書-TTS-選型.md`）。

工具：`uv run --project "<PLUGIN_DIR>" python "<PLUGIN_DIR>/skills/audiobook/narrate.py" <子命令> …`（`<PLUGIN_DIR>`＝這個 skill 的 Base directory 往上兩層）。

## 1. 先弄清楚
- **哪本書、哪一章**：預設一次一章，講 `output/<語言>/ipynb/<章>/<章>.ipynb` 的本文。
- **口述風格**：讀專案根的 `narration-style.md`。缺檔就先問使用者想要什麼風格（例：照書唸、像老師說書），照他說的寫，並幫他存成 `narration-style.md`。
- **聲音**：同一本書要一致，先看 `progress.md` 之前用哪個。第一次做就問使用者：
  - 預設聲音（用一段文字描述生成）。
  - 換一段聲音描述。
  - 用一段錄音當參考音：10～20 秒、安靜環境、照有聲書想要的語氣唸，加上一字不差的逐字稿。手機錄的 m4a 也可以。錄音會內嵌進 notebook（notebook 存在使用者的 Drive）。用別人的聲音要先取得本人同意。錄音放專案根的 `voices/`（不進版控），逐字稿存成同名 `.txt`。

## 2. 產物
```
book/<書>/output/<語言>/audio/<章>/
  <章>.txt         口語稿
  <章>-NN.mp3      每段一個（NN 從 00 起）
  <章>.mp3         整章連續版
  manifest.json    聲音、每段秒數
```
- 看板只認這幾種檔名：顯示口語稿，有音檔的段落附播放器。
- notebook 等過程檔放 `tmp/<書>/audio/`。

## 3. 口語稿
- **格式**：
  - 一行一段，段與段之間空一行。
  - `【標題】` 獨立一行＝一個音檔段落的開頭。標題只用來分段和在看板上顯示，**不會唸出來**。
  - 只有標題、沒有內文的段落併進下一段。
- **風格照 `narration-style.md`**。不管什麼風格都不變的底線：
  - 照書的順序，每一節都要講到，書上的內容不能講錯。
  - 書外的補充要讓人聽得出是補充（例：「這裡補充一下，書上沒有提到……」）。
  - 寫給耳朵聽：不能有 markdown、網址、程式碼原文、唸不出來的符號。
  - 講圖之前先 Read 圖檔（有譯圖就看譯圖），光看圖說會漏掉圖上的東西。
- **check**：`narrate.py check <稿.txt> --src <本文.ipynb>`
  - 錯誤 0 才算過：markdown／HTML 殘留、網址、標題格式。
  - 提醒逐條看：唸不出來的符號、一長串英數（沒改寫的程式碼）、書上有但稿子沒提到的節號和圖號。
- **stats**：`narrate.py stats <稿.txt>` → 字數、估計分鐘、估計合成時間。回報給使用者，請他先看口語稿，再進語音。

## 4. 語音：Colab 推論
- 瀏覽器：臨場寫 CDP 腳本（放 `.browser/tmp/`，Node 22+ 內建 WebSocket）接管 CDP Chrome。Chrome 沒開就跑 `.browser/launch-chrome-cdp.*`。
- 登入由使用者自己來：不碰帳密，可以幫他點開登入頁。
- 不 mount Drive：模型、venv、輸出都在 VM 的 `/content/rb`（notebook 本身存在 Drive 沒關係）。

1. **產 notebook**（口語稿直接內嵌）：
   ```
   narrate.py colab tmp/<書>/audio/<名>.ipynb --job <章>=<稿.txt> [--voice "<聲音描述>"] [--ref-audio <錄音> --ref-text "<逐字稿>"]
   ```
   - **工作名一定要等於章資料夾名**：它決定 mp3 檔名前綴，取別的名字看板就掛不上播放器。
   - 可以多個 `--job`。`--voice` 也可以給多個，每個聲音各跑一格，比較聲音時用（拿一段 2 分鐘左右的稿子當工作就好）。
   - `--gpu`（預設 L4，T4 不支援 bf16）、`--bitrate`（預設 96k）。換更大的顯卡（A100、G4）只會更快，音質一樣。
   - 每段已合成、內容也沒變就跳過，斷線重跑可以續。
2. **上傳與執行**（CDP）：
   - 找分頁：`GET http://127.0.0.1:9222/json/list` → Colab 分頁的 `webSocketDebuggerUrl`，連上後用 `Runtime.evaluate`（`awaitPromise`＋`returnByValue`）讀寫頁面。Colab 元件多包在 shadow DOM，找元素要穿透 `shadowRoot`。
   - 上傳：Colab 首頁「上傳筆記本」→ 對對話框裡的 `input[type=file]` 用 `DOM.setFileInputFiles`。上傳完分頁網址會變成 `/drive/<id>`。
   - 執行：點一下最後的打包格，送 **Ctrl+F8**（執行它前面所有格，不含它自己），等 `RB_DONE`。
   - 監看：格子報錯、或停了卻沒有 `RB_DONE`＝失敗，看該格輸出或 `/content/rb/log_<聲音>.txt`。一章要跑一兩個小時，隔幾分鐘看一次就好。
3. **收成**：
   - 執行打包格之前，先用 CDP `Browser.setDownloadBehavior`（`allow`、`downloadPath`＝`.browser/tmp/<名>`、`eventsEnabled`）把下載落點改進專案，再送 Ctrl+Enter 執行打包格，同一條連線等 `Browser.downloadProgress` 的 `completed`。
   - zip 裡是 `<聲音>/<章>/…` 兩層：解到 `.browser/tmp/<名>/`，只取選定聲音那一夾的 mp3＋manifest，放進 `output/<語言>/audio/<章>/`。
   - 想先拿已經做好的部分：Colab 左側「檔案」面板展開 `rb/out/<聲音>/<章>/`，對檔案按「下載」，一樣先設好下載落點。

## 5. 驗收
- `manifest.json` 的段數＝`stats` 印的段數。
- 每段秒數 ≈ 字數 ÷ 每分鐘 260 字。差很多＝漏唸、卡住或重複。
- 抽聽：開頭、一段圖的講解、一段英文術語密集的地方。
- 破音字或術語唸錯：改口語稿的寫法（例：換同音字），重跑那幾段，並記進 progress.md，下一章照改。Breeze 送進模型前會轉簡體（例：乾、幹 → 干），唸錯時也要看轉換後的字。

## 6. 收尾
- `progress.md` 記：哪章的口語稿、音檔做好了，用哪個聲音、多長。
- 清可重建的過程檔：`.browser/tmp/<名>/` 的 zip 與解壓暫存、`tmp/<書>/audio/` 的 notebook。回報清了什麼、留了什麼。
- **版權**：有聲版跟譯本一樣只供自己聽，不分享、不上傳公開空間。
