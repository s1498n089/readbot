---
name: audiobook
description: 把已翻譯／數位化好的章節（output/<語言>/ipynb 本文）做成「有聲書」——先產口語稿 txt（散文照唸、圖／程式碼／數學式／表格改成口述），再到 Google Colab（CDP 接管瀏覽器、使用者自己登入）用開源 TTS 推論出 mp3，存回 output/<語言>/audio/。觸發詞（含口語）：「做成語音版 / 有聲書 / 唸給我聽 / 我要用聽的 / 轉成音檔 / 做 audio / 口語稿 / 開車時聽 / audiobook / TTS / 用 Colab 產語音」等。前提：該章已有 ipynb 本文（還沒有就先用 digitize-book）。
---

# audiobook

把一章本文變成**可以用聽的版本**：開車、通勤時聽主線，遇到數學、程式碼這類要看的地方，再回書查。
分兩關，**先文字、後聲音**：

1. **口語稿**（`ch<n>.txt`）：照書唸，只把念不出來的東西改成口述。在本機做、使用者可先看。
2. **語音**（`ch<n>-NN.mp3`、`ch<n>.mp3`）：用口語稿在 **Colab GPU** 推論（TTS 模型要 GPU）。

## 0. 取得 plugin 根目錄
同其他 skill：系統給的「Base directory for this skill」上兩層＝`<PLUGIN_DIR>`。工具一律：
`uv run --project "<PLUGIN_DIR>" python "<PLUGIN_DIR>/skills/audiobook/narrate.py" <子命令> …`

## 1. 先弄清楚
- **哪本書、哪幾章**：預設一次一章；語言預設 `zh_tw`（唸譯文）。
- **讀專案根的 `narration-style.md`**（個人偏好：用哪個引擎／語者、圖描述要多細、發音修正清單……；目前三個引擎都沒有語速參數）。**缺檔就先問使用者**，別自己定；第一次做建議先跑「試聽」（§4）讓使用者用耳朵選，選完幫他存進 `narration-style.md`。
- 讀 `book/<書>/progress.md`：這本有沒有做過 audio、用的是哪個聲音（同一本書要一致）。

## 2. 產物與檔案
```
book/<書>/output/<語言>/audio/ch<n>/
  ch<n>.txt        口語稿：就是要唸的字。一行一段；【標題】獨立一行＝一個音檔段落（標題本身也會唸）
  ch<n>-NN.mp3     每段一個（NN 從 00 起，依序數有內文的段；只有標題沒內文的段併進下一段）
  ch<n>.mp3        整章連續版（開車用）
  manifest.json    引擎、語者、每段秒數
```
- 過程檔 → `tmp/<書>/audio/ch<n>/`（`draft.txt`／`todo.md`／`fills.md`）；Colab notebook → `tmp/<書>/audio/`。
- 看板的「audio」格式會顯示口語稿、有音檔的段落附播放器；看板只認 `ch<n>.txt`、`ch<n>-NN.mp3`、`ch<n>.mp3` 這三種檔名。

## 3. 口語稿（核心）
> 🎯 **能不改就不改**：散文**照抄譯文**——由工具抄、**不要手打**（手打必漏字改字）。工具只做「朗讀正規化」：去 markdown／網址／emoji、行內程式碼與簡單數學換成念得出來的寫法（`softmax_naive`→「softmax naive」、`<think>`→「think 標籤」、`$x^{(2)}$`→「x 2」）、`vs.`→「對比」。
>
> **只改寫念不出來的東西**，而且一律用**固定開場白**，讓聽的人一聽就知道「這段是口述版、細節回書查」：

| 遇到 | 開場白 | 怎麼講 |
|---|---|---|
| 圖 | 「圖 X 中描述了：」 | 圖說**照唸**，再用 1～3 句講圖上畫了什麼（結構、流程、對照、數字）。**看圖檔講**（優先 `.<語言>.png` 譯圖），只講圖上有的 |
| 程式碼 | 「這裡有一段程式碼，」 | 這段程式做什麼、關鍵步驟、用到的重點函式；不逐行唸、不唸符號 |
| 執行結果 | 「執行結果顯示，」 | 只唸跟上下文有關的數字，不唸整串陣列 |
| 數學式 | 「這裡有一條式子，」 | 講意思；簡單的直接唸（y 等於 w 乘 x 加 b） |
| 表格 | 「表 X 整理了……」／「這裡有一張表，」 | 小表逐列唸；大表講重點＋「完整表格請看書」 |
| 對話範例 | 「提示：」「模型回答：」 | 把畫面上的標籤（頭像、縮寫）換成聽得懂的說法，內容照唸 |
| 補充框／譯注 | 「補充：標題。」／「譯注：」 | 工具自動加，內容照唸 |

- **不加書外知識、不加評論**：口述只描述書上（圖上、程式裡）有的東西。
- 個別句子非改不可（例：逐個列出的 token「.」唸不出來 → 改成「句點」）可以直接改 `draft.txt`，但要少；check 會把它列成「散文改動」提醒，逐條確認是刻意的。

### 步驟
1. **draft**：`narrate.py draft <ch.ipynb> tmp/<書>/audio/ch<n>` → `draft.txt`（散文已照抄，待改寫處留 `⟪F1⟫`／`⟦I3⟧`）＋`todo.md`（每項的原文、前文、寫法提示、圖檔路徑）。
2. **寫 `fills.md`**：每項一個 `## ID`，下面接要唸的文字。**圖一定要 Read 圖檔**再寫（光看圖說會漏掉圖上的數字與流程）。
3. **merge**：`narrate.py merge tmp/<書>/audio/ch<n> book/<書>/output/<語言>/audio/ch<n>/ch<n>.txt --src <ch.ipynb>`
   - **錯誤 0 才算過**：未填佔位符、markdown／HTML 殘留、網址、散文**找不到**（漏唸）、有圖沒描述。
   - 提醒逐條看：念不出來的符號、一長串英數（沒改寫的程式碼）、散文改動。
4. **stats**：`narrate.py stats <ch.txt>` → 字數、估計分鐘、各段長度，回報給使用者，**請他先看口語稿**再進語音。

## 4. 語音：Colab 推論
> TTS 一律在 **Colab** 推論。
> - 瀏覽器：**臨場寫 CDP 腳本**（放 `.browser/tmp/`，Node 22+ 內建 WebSocket）接管 CDP Chrome。Chrome 沒開就跑 `.browser/launch-chrome-cdp.*`。
> - **登入由使用者自己來**（不碰帳密；可以幫他點開登入頁）。

1. **產 notebook**（口語稿直接內嵌，不必另外上傳檔案）：
   ```
   narrate.py colab tmp/<書>/audio/<名>.ipynb --job ch<n>=<ch.txt> --run <引擎>[:語者]@ch<n> --run zip:ch<n>
   ```
   - **工作名一定要等於章資料夾名**（`ch<n>`）：它決定 mp3 檔名前綴，取別的名字看板就掛不上播放器。
   - 可多個 `--job`／`--run`；`zip:<工作>` 插一格「打包下載」；`note:<文字>` 插一格說明；`--gpu`（預設 L4）、`--bitrate`（預設 96k）。
   - `:語者` 的格式各引擎不同，見下方引擎表。
   - 試聽：另做一份 2 分鐘左右的 `sample.txt`（從口語稿挑：英文術語段、日期數字段、一段圖描述），每個候選聲音 `--run 引擎@sample` 各跑一次、`zip:sample` 下載，請使用者聽完再選；整章的 `--run` 格子放在後面，選定後只跑那一格。
2. **不 mount Drive**：模型、venv、輸出都在 VM 的 `/content/rb`（notebook 本身存在使用者 Drive 沒關係）。每個引擎一個 uv venv，互不衝突；每段已合成就跳過，斷線重跑可續。
3. **上傳與執行**（CDP）：
   - 找分頁：`GET http://127.0.0.1:9222/json/list` → Colab 分頁的 `webSocketDebuggerUrl`；連上後用 `Runtime.evaluate`（`awaitPromise`＋`returnByValue`）讀寫頁面。Colab 元件多包在 shadow DOM，找元素要穿透 `shadowRoot`。
   - 上傳：Colab 首頁「上傳筆記本」（或 Ctrl+O →「上傳」）開出對話框 → 對裡面的 `input[type=file]`（accept=.ipynb）用 `DOM.setFileInputFiles`（傳 `objectId`，不開系統檔案選擇器）；上傳完分頁網址會變成 `/drive/<id>`。
   - 確認執行階段是 GPU（metadata 已指定 L4；T4 不支援 bf16，Breeze 類模型會出問題）。
   - 執行：點一下打包格 → `Input.dispatchKeyEvent` 送 **Ctrl+F8**（執行它**前面**所有格，不含打包格本身）→ 等 `RB_DONE` → 設好下載落點（見下一步）→ 對打包格送 Ctrl+Enter。
   - 監看：每格 `.cell` 的 class 有 `pending`／`running`，輸出文字在格內 `.output`；引擎跑完會印 `RB_DONE <引擎>`。格子停了卻沒有 `RB_DONE`＝失敗，去看該格輸出或 `/content/rb/log_<tag>.txt` 的 Traceback。長的別死等，隔幾分鐘看一次。
4. **收成**：執行打包格**之前**先用 CDP `Browser.setDownloadBehavior`（`allow`、`downloadPath`＝`.browser/tmp/<名>`、`eventsEnabled`）把下載落點改進專案，同一條連線等 `Browser.downloadProgress` 的 `completed`（別落到使用者的 `~/Downloads`）。打包格會 `files.download()`。zip 裡是 `<引擎tag>/<工作>/…` 兩層（可能有好幾個聲音）：先解到 `.browser/tmp/<名>/`，**只取選定聲音那一夾**的 mp3＋manifest，攤平放進 `output/<語言>/audio/ch<n>/`；試聽檔放 `tmp/<書>/audio/`。
   - 佇列還在跑、想先拿已完成的聲音 → 不必中斷：左側「檔案」面板（`colab-file-tree`）展開 `rb/out/<引擎>/<工作>/`，點檔案列的「⋮」（aria-label「可對檔案「…」執行的其他動作」）→「下載」，一樣先設好下載落點。⚠️ 同一列還有 Gemini（spark）按鈕，別點錯；新資料夾要先按重新整理才看得到。

### 引擎（2026-12 的選擇；這領域換代很快，換新模型時更新這段＋`narrate.py` 的 `ENGINES`）
| 引擎 | 特色 | `:語者` 格式 | 授權／注意 |
|---|---|---|---|
| `bluemagpie` | 台灣口音、中英夾雜（OpenFormosa／台大） | 內附語者 id：`female_voice`（預設）、`hung_yi_lee` | 權重 Apache-2.0；**內附語者與其輸出僅限研究／非商用** |
| `breeze` | Breeze TTS 2（3B）；voice design 生參考音後整章 clone | 中文聲音描述（不給就用預設描述） | 權重與輸出**非商用**；需 bf16（L4 以上） |
| `ming` | Ming-3.0-tts-0.5B（inclusionAI） | `VM 上的參考音路徑\|逐字稿`；不給就用 repo 內附的範例聲音 | MIT |
- 新增引擎：`colab/eng_<名>.py` 實作 `synth(text) -> (wav, sr)` 後呼叫 `run_job(...)`；`narrate.py` 的 `ENGINES` 加一項（`title`、`install`、`default_voice`），venv 要裝 `soundfile`、`numpy`（`t2s=True` 時再加 `opencc`）。
- breeze、ming 的官方範例都是簡體，送進模型前先轉簡體（`t2s=True`）；轉換可能把字併掉（例：乾→干），抽聽到唸錯時也要看轉換後的文字。bluemagpie 不轉。

## 5. 驗收
- **口語稿**：merge 錯誤 0；散文改動逐條確認；每張圖都有「圖 X 中描述了」。
- **音檔**：`manifest.json` 段數＝口語稿合併後的段數（`stats` 目前每個【標題】算一段，連續標題會比 manifest 多）；每段秒數 ≈ 字數 ÷ 估計語速（`narrate.py` 的 `CPM`，每分鐘約 260 字；差很多＝漏唸、卡住或重複）；**抽聽**開頭、一段圖描述、一段英文術語密集處。發現破音字唸錯 → 記進 `narration-style.md` 的發音清單，下一輪改寫法（例：改用同音詞）——散文改 `draft.txt`、口述改 `fills.md`，再重跑 merge；別直接改 `ch<n>.txt`（下次 merge 會蓋掉）。

## 6. 收尾
- `progress.md` 記「audio ch<n>：口語稿完成／音檔完成（引擎、語者、長度）」。
- 清可重建的過程檔：`.browser/tmp/<名>/` 的下載 zip 與解壓暫存、`tmp/<書>/audio/` 的試聽暫存。`fills.md` 是手寫的、**不可重建，別清**；`draft.txt` 可留著方便重做。回報清了什麼、留了什麼。
- **版權**：有聲版跟譯本一樣只供自己聽，不分享、不上傳公開空間。
