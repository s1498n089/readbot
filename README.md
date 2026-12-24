# Readbot — 讀書機器人（Claude Code plugin）

把 Claude Code 裝上這包 plugin，就變身讀書機器人：**把書數位化（可選翻譯）、陪讀問答、做成有聲書**。
核心是 `digitize-book`：把書（PDF／EPUB／照片）**逐頁轉圖 → 多模態讀 → 翻成繁中或原文照錄 → 產出 jupyter（ipynb）＋ 截出插圖**（EPUB 直接讀內文和圖檔）；使用者再用看板檢視、用 `tutor` 陪讀。

## 安裝

```text
/plugin marketplace add <帳號>/<repo>    # 加入 marketplace
/plugin install readbot@readbot         # 安裝
```

（想直接在 repo 原始碼上跑、或要改這包 → 見文末「[開發者：直接在 repo 跑](#開發者直接在-repo-跑)」。）

## 開始使用

裝好 plugin 後，第一次照這個順序走：

1. **`/readbot:setup`** —— 首次備環境：
   - 裝 uv ＋ Node。
   - 裝 **Codex CLI** 並 `codex login`（裁圖／譯圖一律靠它）。
   - 備一台 **CDP 瀏覽器**：有聲書要用它操作 Colab（要登入 Colab），數位化的渲染驗收也會用（原理見下方「為什麼要 CDP」）。
2. **`/readbot:serve`** —— 開看板（http://localhost:5050；同一個 Wi-Fi 的手機也能看），用「＋ 新增書」建書資料夾（會一併生成 `config.json`／`progress.md`）。
3. **放書進 `book/<書名>/src/`**（一個 PDF 或 EPUB，或逐頁照片 `src/*.jpg`）。
4. **`/readbot:digitize-book`** —— 跟 Claude 說要做第幾章、選任務（翻譯／原文照錄）。做完重新整理看板就看得到。
5. **`/readbot:tutor`** —— 陪讀做好的章節：Claude 回答你對章節的問題。
6. **`/readbot:audiobook`** —— 做成有聲書：先寫口語稿（照你的口述風格，例：像老師說書），再用 Colab 的 GPU 跑 Breeze TTS 2 出 mp3（要你的 Google 帳號登入 Colab）。
7. **`/readbot:voice`** —— 新增說書人聲音：給一段錄音和逐字稿，Claude 在 Colab 合成一段試聽給你聽，之後做有聲書就能選它。

## 為什麼要 CDP

有聲書（`audiobook`）會用 CDP 接管一台**使用者已登入**的 Chrome 去操作 Colab（上傳 notebook、跑 TTS、下載音檔）——用使用者的登入與 Colab 額度、不另外打 API；Claude 直接寫 CDP 腳本下指令。數位化（`digitize-book`）的渲染驗收也用同一台 Chrome 打開看板檢查本文（沒有就請你自己看一眼）。不懂 CDP？看 **[docs/cdp-基本觀念.md](docs/cdp-基本觀念.md)**。

---

**以下是參考**——第一次上手看完上面就夠了，想深入或要改這包再往下看。

## 專案內容

| 項目 | 說明 |
|---|---|
| `.claude-plugin/` | `plugin.json` + `marketplace.json`（repo 自己當 marketplace，`source: "./"`） |
| `skills/digitize-book` | **核心**：把 `book/<書>/src` 數位化／翻成 `output/` 的 ipynb ＋ 插圖 |
| `skills/tutor` | 陪讀：回答使用者的章節問題（不改本文） |
| `skills/audiobook` | 有聲書：本文 → 口語稿 `ch<n>.txt`＋讀稿機清單 → Colab 上跑 Breeze TTS 2（CDP 接管、不 mount Drive）→ 下載回來放進 `output/<語言>/audio/` |
| `skills/voice` | 新增說書人聲音：錄音＋逐字稿放進 `voices/`，在 Colab 合成一段試聽給你聽 |
| `skills/serve` | 開看板 → http://localhost:5050（看 `book/` 清單與各書 `output/`） |
| `skills/setup` | 裝環境：uv ＋ Node ＋ **Codex CLI**（裁圖、譯圖必備）＋ CDP 瀏覽器（有聲書、渲染驗收） |
| `server.py`／`index.html`／`frontend/` | Flask + Vue 3（CDN）看板：檢視產物＋建書／改任務／刪書；設計系統 `theme.css` |
| `templates/` | CDP 啟動腳本範本（setup 複製到使用者專案的 `.browser/`） |
| `docs/` | plugin 製作筆記、CDP 入門、有聲書 TTS 選型紀錄與教學、`ModernDarkDesignPrompt.xml`（看板 UI 風格的 prompt；改 UI 時參考，實際樣式以 `frontend/theme.css` 為準） |

## 資料模型

```
book/<書>/
  src/                              原始 PDF、EPUB，或逐頁照片 1.jpg 2.jpg…（看板不顯示）
  config.json                       每本書設定（task=翻譯/數位化 ＋ 書卡 title/author/cover）
  progress.md                       進度（口語記錄）
  output/cover.png                  封面圖（書卡 icon，抽自書第 1 頁）
  output/zh_tw/ipynb/ch3/ch3.ipynb       本文（翻譯或數位化）
  output/zh_tw/ipynb/ch3/images/         插圖：figX-Y.png 原裁切；翻譯時，圖內有文字的說明圖另有 figX-Y.zh_tw.png 譯圖（截圖、照片不做；看板可切原圖／譯圖）
  output/zh_tw/audio/ch3/                有聲書：ch3.txt 口語稿、ch3_pieces.py 讀稿機清單、ch3-NN.mp3 每段、ch3.mp3 整章、manifest.json（看板的 audio 格式可邊看邊聽）
```
語言層：翻譯寫 `zh_tw/`；原文照錄寫原書語言（例 `zh_cn/`）。本文一律 ipynb，有聲書在 `audio/`。

### `config.json` schema

每本書一份；缺檔／缺欄／非法值都安全——server 讀取時自動補預設、正規化（`_read_config`），手動編輯壞了也不會掛。表外的欄位 server 讀取時略過，看板改任務寫回時原樣保留。

| 欄位 | 型別 | 目前支援值 | 預設 | 誰寫入 |
|---|---|---|---|---|
| `task` | str | `"translate"` \| `"transcribe"` | `"translate"` | 使用者（看板或 digitize-book 對話中選） |
| `title`／`author` | str | 自由字串 | `""` | digitize-book（抽自書的前幾頁） |
| `cover` | str \| null | 檔名（相對 `output/`） | `null` | digitize-book（通常 `"cover.png"`） |

### 個人風格檔（專案根）

放在**專案根**、因人而異、不進版控（readbot repo 已 gitignore；裝成 plugin 用時，請在你自己專案的 `.gitignore` 加上這兩個檔和 `book/`、`tmp/`、`.browser/`、`voices/`）：

- `tutorial-style.md` —— 你要的**陪讀助教風格**（`tutor` 陪讀前先讀、照它教）。
- `narration-style.md` —— 你要的**有聲書口述風格**（例：照書唸，或像老師說書），`audiobook` 寫口語稿前先讀。

**沒有時 skill 會先問你**「想怎麼被陪讀／有聲書要用什麼口述風格」，再照你說的做（可順手幫你存成該檔，之後不必再問）。

## 開發者：直接在 repo 跑

需求：[**uv**](https://docs.astral.sh/uv/)。

```bash
uv sync                        # 建 .venv + 裝相依（Flask、PyMuPDF、Pillow）
uv run python server.py        # 看板 → http://localhost:5050（讀 ./book；參數見下表）
claude --plugin-dir ./         # 以 plugin 形式載入 skills（/readbot:<skill>）
```

上面是「**cwd 剛好在 repo 根**」的簡寫。**cwd 不在 repo**（或想指定別的書庫）就把路徑寫全——`--project` 指 **plugin 根**（才吃得到 plugin 的 venv，裡面才有 Flask／PyMuPDF），`server.py` 與 `--book-dir` 都給絕對路徑：

```bash
# 從任何位置都能跑（三個路徑都換成你的實際絕對路徑）
uv run --project <readbot 根> python <readbot 根>/server.py --book-dir <書庫目錄>
```

（Windows 路徑：PowerShell 用反斜線 `C:\…\readbot` 或正斜線皆可；Git Bash 請用正斜線或加引號。）

`server.py` 的參數：

| 參數 | 說明 | 預設 |
|---|---|---|
| `--book-dir` | 書庫目錄（其下一本書一個資料夾） | `<cwd>/book`；也可用 `BOOK_DIR` 環境變數 |
| `--port` | 服務 port | `5050`；也可用 `PORT` 環境變數（預設避開 macOS AirPlay 佔用的 5000） |
| `--reload` | 開發用：改 `server.py` 存檔就自動重啟 | 關閉 |
| `--host` | 綁定位址 | `127.0.0.1`（只本機）。設 `0.0.0.0` 讓同區網／手機連（`/readbot:serve` 預設就這樣開）——⚠️ 同區網的裝置都能開看板、讀書庫，也能用無認證的管理端點（建／改／刪書），只在信任的網路用 |

看板刪書要先輸入密碼（防誤觸，不是資安），預設 `3333`，可用 `DELETE_PASSWORD` 環境變數改。

（平常用 `/readbot:serve` 開看板即可，這段是要手動跑或除錯時用。）

plugin 的製作機制、發版流程與踩坑見 **[docs/plugin-tutorial.md](docs/plugin-tutorial.md)**。
