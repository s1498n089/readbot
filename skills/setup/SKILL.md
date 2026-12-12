---
name: setup
description: 安裝/設定 Readbot（讀書機器人）的執行環境：經套件管理器（macOS Homebrew / Windows Scoop）裝 uv 與 Node（nvm，Node 24 LTS）→ uv sync → 裝 Codex CLI 並登入（截圖必備）→ 備 CDP 瀏覽器（選配：有聲書在 Colab 推論用；複製啟動腳本、登入要操作的網站）→ 預核准常用指令（免每次跳權限框）。觸發詞（含口語與失敗情境）：「幫我設定環境 / 安裝 / 裝環境 / 初始化 / 環境準備 / 配置環境 / 把環境裝好 / 第一次使用要準備什麼 / 我要開始用 / 怎麼開始 / 怎麼跑起來 / 準備 CDP 環境 / 裝 codex / setup / install」；以及遇到「缺 uv / 沒裝 uv / 缺 Node 或 npx / 缺 codex / codex 沒登入 / uv sync 失敗 / 連不到 CDP 瀏覽器 / serve 提示缺工具」等狀況時，也觸發本 skill。
---

# setup

把 Readbot 的執行環境一次備好。**會安裝軟體**，每個安裝動作前先簡短告知使用者、徵得同意再跑。

> 要備的環境：
> - **看板**（`/readbot:serve`）：只需要 **uv** 與專案相依（步驟 3b、4）。
> - **截圖**（`/readbot:digitize-book`）：**一定要 Codex CLI＋登入**（步驟 5）——裁切、譯圖一律由本機 `codex exec` 跑 Python(Pillow)，沒有它就不能截圖。
> - **有聲書**（`/readbot:audiobook`，選配）：Node（跑 CDP 腳本）＋ **CDP 瀏覽器**（步驟 3c、6）——用 CDP 接管一台使用者已登入的 Chrome 去操作 Colab 跑 TTS 推論。

## 步驟

### 1. 取得 plugin 根目錄
系統會在開頭給「**Base directory for this skill**」（即 `<plugin>/skills/setup`）。
**plugin 根 = 該 base 的上兩層**（`<skill base>/../..`），解析成絕對路徑，後續用。不靠 cwd 或 `$CLAUDE_PLUGIN_ROOT`。

### 2. 問使用者的作業系統
直接問使用者：作業系統是 **Windows / macOS / Linux** 哪一個？依回答走對應分支。

### 3. 裝好工具鏈：uv ＋ Node（都走套件管理器，一次備齊）
**統一走套件管理器**（brew/scoop），有就跳過、絕不重裝。先確保管理器在，再裝 uv 與 Node。

**3a. 套件管理器**（沒有才裝）：
- **macOS** Homebrew（互動要密碼，請使用者用 `!` 前綴自己跑）：
  ```bash
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  ```
  **Apple Silicon 裝完，請使用者把 brew 加進 PATH**（新開的 shell 才找得到 `brew`）：
  ```bash
  echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
  eval "$(/opt/homebrew/bin/brew shellenv)"
  ```
  Claude 後續在**新的 bash 呼叫**裡跑 brew 仍要用完整路徑 `/opt/homebrew/bin/brew`（每次 bash 不共用 shell 狀態、PATH 不會帶過來）。
- **Windows** Scoop（PowerShell；`Set-ExecutionPolicy` 會問 Y/N，請使用者自己跑或按確認）：
  ```powershell
  # 允許執行從網路下載、具數位簽章的 PowerShell 腳本
  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
  # 安裝 scoop
  Invoke-RestMethod -Uri https://get.scoop.sh | Invoke-Expression
  ```
- **Linux**（無 brew/scoop 文化，下面 uv/nvm 改用官方安裝器）。

**3b. uv**（看板必備）：`uv --version` 有 → 跳過；否則 `brew install uv`／`scoop install uv`（Linux：`curl -LsSf https://astral.sh/uv/install.sh | sh`）。macOS Apple Silicon 若由 Claude 跑，`brew` 要用完整路徑 `/opt/homebrew/bin/brew`（見 3a 註）。

**3c. Node（用 nvm 裝 Node 24 LTS）**——渲染驗收、有聲書的 CDP 腳本（`node …`）都要 Node；`.mcp.json` 內建的 Playwright MCP 也靠 `npx` 啟動。
`node --version` 與 `npx --version` 都有且 Node ≥ 22（內建 WebSocket，CDP 腳本要用）→ 跳過；**沒有 Node 時才裝**，裝就裝 24 LTS、用 nvm（依 OS）：
- **Windows**（Scoop 裝 nvm-windows）：
  ```powershell
  scoop install nvm
  nvm install 24
  nvm use 24
  ```
  （新版 nvm-windows `nvm install 24` 會解析成最新 24.x；舊版只吃完整版號就改 `nvm install lts` 或 `nvm install 24.x.x`。）
- **macOS**（Homebrew 裝 nvm；把 nvm 寫進 `~/.zshrc` 才持久，請使用者自己跑）：
  ```bash
  brew install nvm
  mkdir -p ~/.nvm
  cat >> ~/.zshrc << 'EOF'

  export NVM_DIR="$HOME/.nvm"
  [ -s "/opt/homebrew/opt/nvm/nvm.sh" ] && \. "/opt/homebrew/opt/nvm/nvm.sh"
  [ -s "/opt/homebrew/opt/nvm/etc/bash_completion.d/nvm" ] && \. "/opt/homebrew/opt/nvm/etc/bash_completion.d/nvm"
  EOF
  source ~/.zshrc
  nvm install 24 && nvm use 24
  ```
- **Linux**（官方 nvm 安裝器）：
  ```bash
  curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
  export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh"; nvm install 24 && nvm use 24
  ```
裝完用 `node --version`（應為 v24.x）+ `npx --version` 確認。

> 統一走套件管理器，未來新工具同一管道、移除也乾淨（`brew/scoop uninstall uv nvm`）。勿改成各平台官方安裝器（Linux 例外）。

### 4. 安裝專案相依（看板必備）
```bash
uv sync --project "<PLUGIN_DIR>"
```
做完這步就能跑 `/readbot:serve` 開看板了。

### 5. 裝 Codex CLI 並登入（截圖必備）
`digitize-book` 的裁切與譯圖**一律**交給本機 Codex CLI（`codex exec` 讀圖、跑 Pillow、寫圖；做法見 `skills/digitize-book/figure-codex.md`）。
1. **檢查**：`command -v codex && codex --version`。有 → 跳到 3 檢查登入。
2. **安裝**（擇一；官方說明見 github.com/openai/codex，徵得同意再跑）：
   - **macOS**：`brew install --cask codex`（Apple Silicon 由 Claude 跑時用 `/opt/homebrew/bin/brew`）。
   - **Windows**（PowerShell，官方安裝腳本；裝在 `%LOCALAPPDATA%\Programs\OpenAI\Codex\bin`）：
     ```powershell
     powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"
     ```
   - **Linux**：`curl -fsSL https://chatgpt.com/codex/install.sh | sh`
   - 已有 Node 也可：`npm install -g @openai/codex`

   裝完**新開的 shell** 才吃得到 PATH；同一個 session 內先用完整路徑確認 `codex --version`。
3. **登入（只有使用者能做）**：請使用者自己跑 `codex login`（可在 Claude Code 輸入 `! codex login`；或執行 `codex` 後選 **Sign in with ChatGPT**），會開瀏覽器用 ChatGPT 帳號登入。完成後 `codex login status` 要顯示已登入。
4. 回報 codex 版本與登入狀態。**沒裝好或沒登入就明講「截圖做不了」**，別讓後面的 digitize-book 跑到一半才發現。

### 6. 備 CDP 瀏覽器（選配：有聲書在 Colab 推論用）
`audiobook` 用 CDP 接管一台**使用者已登入**的 Chrome 去操作 Colab（上傳 notebook、執行、下載音檔）；Claude 直接寫 CDP 腳本下指令，不必另外裝東西，但那台 Chrome 要本機備好：

1. **把啟動腳本放進「使用者專案」的 `.browser/`**（登入態是使用者資產、不放 plugin 內）：
   ```bash
   mkdir -p "$(pwd)/.browser"
   cp "<PLUGIN_DIR>/templates/launch-chrome-cdp.bat" "$(pwd)/.browser/"   # Windows
   cp "<PLUGIN_DIR>/templates/launch-chrome-cdp.sh"  "$(pwd)/.browser/"   # macOS / Linux
   ```
   提醒使用者把 `.browser/` 加進自己專案的 `.gitignore`（裡面有登入態）。

   ⚠️ **`.browser/` 已經有腳本時別直接跳過，先跟 template 比對**——這份是「複製一次就分家」的個人副本，template 之後改版它不會自動跟上，會一直印過期的指示：
   ```bash
   diff "<PLUGIN_DIR>/templates/launch-chrome-cdp.bat" "$(pwd)/.browser/launch-chrome-cdp.bat"   # Windows（.sh 同理）
   ```
   - **相同** → 跳過，不用動。
   - **不同** → 把 diff 拿給使用者看，並說明兩種可能：① template 更新了；② 他自己改過（最常見是手動把 `CHROME` 指到非預設的 chrome.exe 路徑）。**徵得同意再覆蓋**；若含他的客製就別整份蓋掉，只把 template 的新內容併進去。
2. **由「Claude」幫使用者啟動那台 Chrome**（不必使用者手動雙擊——Claude 跑腳本＝等同人親手雙擊）：
   - Windows：`cmd //c "$(pwd)/.browser/launch-chrome-cdp.bat"`
   - macOS／Linux：`bash "$(pwd)/.browser/launch-chrome-cdp.sh"`
   會開出一台帶 9222 埠的 Chrome（背景、不阻塞）。確認 `curl -s http://127.0.0.1:9222/json/version` 有回應。
3. **唯一需要「使用者」親手做的事：在那台 Chrome 登入要操作的網站**（有聲書＝有 Colab 額度的 Google 帳號）。登入無法自動化、只有真人能做；Claude 可以幫忙打開登入頁，但**不碰帳密**。登一次就好，profile 會記住、下次免登。
4. 登入後即可直接用，不必重啟 Claude Code。換 port 就改啟動參數，並設環境變數 `CDP_URL`（CDP 腳本）／`PLAYWRIGHT_CDP_URL`（內建 Playwright MCP）。

### 7. 預核准常用指令（免每次跳權限框）
流程會反覆跑 `uv run`、`codex exec`、`node` 等指令，預設**每次都會問權限**，一次流程十幾、二十框很煩。**徵得使用者同意後**，把這些預先核准。

> ⚠️ 這步會**修改使用者專案的 `.claude/settings.local.json`**（本機級、Claude Code 預設 gitignore、不進使用者專案的版控）。動手前先講清楚、徵得同意；用「合併」不覆蓋。

跑這個小腳本（讀現有→合併去重→原子寫回；只 append、不刪別人的設定。帶 `--project` 用 plugin venv——使用者專案不一定有 pyproject，裸 `uv run` 會失敗）：
```bash
uv run --project "<PLUGIN_DIR>" python - <<'PY'
import json, os
d = os.path.join(os.getcwd(), ".claude"); os.makedirs(d, exist_ok=True)
p = os.path.join(d, "settings.local.json")
cfg = {}
if os.path.isfile(p):
    try: cfg = json.load(open(p, encoding="utf-8"))
    except Exception: cfg = {}
perms = cfg.setdefault("permissions", {})
allow = perms.setdefault("allow", [])
for x in ["Bash(uv run:*)", "Bash(uv sync:*)", "Bash(codex exec:*)", "Bash(codex login status)", "Bash(node:*)",
          "Bash(curl:*)", "Bash(mkdir:*)", "Bash(ls:*)", "Bash(cmd:*)", "Bash(bash:*)",
          "Write(book/**)", "Edit(book/**)", "Read(book/**)", "Write(tmp/**)", "Edit(tmp/**)", "Read(tmp/**)"]:
    if x not in allow: allow.append(x)
tmp = p + ".tmp"; json.dump(cfg, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2); os.replace(tmp, p)
print("[ok] merged permissions into", p)
PY
```
- `uv run`／`uv sync`（跑 server／腳本）、`codex exec`（截圖）、`codex login status`（自檢）、`node`（渲染驗收、CDP 腳本）、`curl`（探 CDP 埠）、`mkdir`（建暫存夾）、`ls`（列檔）、`cmd`／`bash`（啟動 Chrome 腳本：Windows 用 `cmd` 跑 `.bat`、macOS／Linux 用 `bash` 跑 `.sh`），以及 `Write/Edit/Read(book/** 與 tmp/**)`（讀寫書庫產物與過程檔）。**破壞性的 `rm`／`taskkill` 刻意不放行**，每次問過再做。
- 設定在**新 session 才生效**（這個 session 內若還會問，重啟／`/reload-plugins` 後就不會了）。

### 8. 回報
環境就緒。接著可：
- `/readbot:serve` —— 開看板檢視／新增／編輯／刪除項目。
- `/readbot:digitize-book` —— 數位化／翻譯書籍（截圖用本機 codex，見步驟 5）。
- `/readbot:audiobook` —— 把做好的章節做成有聲書（Colab 推論要步驟 6 的 CDP 瀏覽器）。
