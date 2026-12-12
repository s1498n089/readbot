---
name: setup
description: 安裝/設定 Readbot（讀書機器人）的執行環境：經套件管理器（macOS Homebrew / Windows Scoop）裝 uv 與 Node（nvm，Node 24 LTS）→ uv sync → 裝 Codex CLI 並登入（截圖必備）→ 備 CDP 瀏覽器（有聲書在 Colab 推論必備、數位化渲染驗收也會用；複製啟動腳本、登入要操作的網站）→ 預核准常用指令（免每次跳權限框）。觸發詞（含口語與失敗情境）：「幫我設定環境 / 安裝 / 裝環境 / 初始化 / 環境準備 / 配置環境 / 把環境裝好 / 第一次使用要準備什麼 / 我要開始用 / 怎麼開始 / 怎麼跑起來 / 準備 CDP 環境 / 裝 codex / setup / install」；以及遇到「缺 uv / 沒裝 uv / 缺 Node / 缺 codex / codex 沒登入 / uv sync 失敗 / 連不到 CDP 瀏覽器 / serve 提示缺工具」等狀況時，也觸發本 skill。
---

# setup

把 Readbot 的執行環境一次備好。**會安裝軟體**，每個安裝動作前先簡短告知使用者、徵得同意再跑。

> 要備的環境：
> - **看板**（`/readbot:serve`）：只需要 **uv** 與專案相依（步驟 3b、4）。
> - **截圖**（`/readbot:digitize-book`）：**一定要 Codex CLI＋登入**（步驟 5）——裁切、譯圖一律由本機 `codex exec` 跑 Python(Pillow)，沒有它就不能截圖。
> - **CDP 瀏覽器＋Node**（步驟 3c、6）：用 CDP 接管一台使用者已登入的 Chrome。**有聲書**（`/readbot:audiobook`）一定要（操作 Colab 跑 TTS）；**數位化的渲染驗收**也會用（沒有就請使用者自己看一眼）。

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

**3c. Node（用 nvm 裝 Node 24 LTS）**——渲染驗收、有聲書的 CDP 腳本（`node …`）都要 Node。
`node --version` 有且 ≥ 22（內建 WebSocket，CDP 腳本要用）→ 跳過。**沒有 Node** → 用 nvm 裝 24 LTS（依 OS，見下）。**有 Node 但低於 22** → 先問使用者：用 nvm 另裝 24 並切過去，或自己升級（Windows 已有 MSI 版 Node 時，再裝 nvm-windows 可能衝突，先講清楚）。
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
  NVM_PREFIX="$(brew --prefix nvm)"   # Apple Silicon 是 /opt/homebrew/opt/nvm，Intel 是 /usr/local/opt/nvm
  cat >> ~/.zshrc << EOF

  export NVM_DIR="\$HOME/.nvm"
  [ -s "$NVM_PREFIX/nvm.sh" ] && \. "$NVM_PREFIX/nvm.sh"
  EOF
  source ~/.zshrc
  nvm install 24 && nvm use 24
  ```
- **Linux**（官方 nvm 安裝器）：
  ```bash
  curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
  export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh"; nvm install 24 && nvm use 24
  ```
裝完用 `node --version`（應為 v24.x）確認。

> uv 與 nvm 統一走套件管理器，移除也乾淨（`brew/scoop uninstall uv nvm`），勿改成各平台官方安裝器（Linux 例外）。Codex CLI 照官方建議的方式裝（步驟 5）。
> 剛裝好的工具，同一個 session 的新 Bash 呼叫不一定吃得到 PATH——驗證時用完整路徑，或請使用者重開 Claude Code。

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

### 6. 備 CDP 瀏覽器（有聲書必備；數位化的渲染驗收也會用）
`audiobook` 用 CDP 接管一台**使用者已登入**的 Chrome 去操作 Colab（上傳 notebook、執行、下載音檔）；`digitize-book` 用它打開看板檢查本文渲染。Claude 直接寫 CDP 腳本下指令，不必另外裝東西，但那台 Chrome 要本機備好：

1. **把啟動腳本放進「使用者專案」的 `.browser/`**（登入態是使用者資產、不放 plugin 內）。只複製這台 OS 用的那一份（Windows＝`.bat`，macOS／Linux＝`.sh`）：
   - **目的檔不存在** → 建資料夾、複製，並放一個只有 `*` 的 `.gitignore`，讓整個 `.browser/`（含 Google 登入 cookie）不會被使用者專案 commit：
     ```bash
     mkdir -p "$(pwd)/.browser" && printf '*\n' > "$(pwd)/.browser/.gitignore"
     cp "<PLUGIN_DIR>/templates/launch-chrome-cdp.bat" "$(pwd)/.browser/"   # Windows（macOS／Linux 換 .sh）
     ```
   - **目的檔已存在** → **先比對、別直接覆蓋**（這份是複製後就分家的個人副本，使用者可能改過 `CHROME` 路徑）：
     ```bash
     diff "<PLUGIN_DIR>/templates/launch-chrome-cdp.bat" "$(pwd)/.browser/launch-chrome-cdp.bat"
     ```
     相同就跳過；不同就把 diff 給使用者看，**徵得同意再更新**——含他的客製就只把 template 的新內容併進去。`.browser/.gitignore` 不存在也補上。
2. **由「Claude」幫使用者啟動那台 Chrome**（不必使用者手動雙擊——Claude 跑腳本＝等同人親手雙擊）：
   - Windows：`cmd //c "$(pwd)/.browser/launch-chrome-cdp.bat"`
   - macOS／Linux：`bash "$(pwd)/.browser/launch-chrome-cdp.sh"`
   會開出一台帶 9222 埠的 Chrome（背景、不阻塞）。確認 `curl -s http://127.0.0.1:9222/json/version` 有回應。
3. **唯一需要「使用者」親手做的事：在那台 Chrome 登入要操作的網站**（有聲書＝有 Colab 額度的 Google 帳號）。登入無法自動化、只有真人能做；Claude 可以幫忙打開登入頁，但**不碰帳密**。登一次就好，profile 會記住、下次免登。
4. 登入後即可直接用，不必重啟 Claude Code。port 固定 9222；要換的話，啟動腳本和臨場寫的 CDP 腳本都要一起改。

### 7. 預核准常用指令（免每次跳權限框）
流程會反覆跑 `uv run`、`codex exec`、`node` 等指令，預設**每次都會問權限**，一次流程十幾、二十框很煩。**徵得使用者同意後**，把這些預先核准。

> ⚠️ 這步會**修改使用者專案的 `.claude/settings.local.json`**（本機級、Claude Code 預設 gitignore、不進使用者專案的版控）。動手前先講清楚、徵得同意；用「合併」不覆蓋。

跑這個小腳本（讀現有→合併去重→原子寫回；只 append、不刪別人的設定；現有檔讀不了就停下回報、不覆寫。帶 `--project` 用 plugin venv——使用者專案不一定有 pyproject，裸 `uv run` 會失敗）：
```bash
uv run --project "<PLUGIN_DIR>" python - <<'PY'
import json, os
d = os.path.join(os.getcwd(), ".claude"); os.makedirs(d, exist_ok=True)
p = os.path.join(d, "settings.local.json")
cfg = {}
if os.path.isfile(p):
    try: cfg = json.load(open(p, encoding="utf-8-sig"))   # utf-8-sig：PowerShell 寫的檔可能帶 BOM
    except Exception as e: raise SystemExit(f"[x] 讀不了現有的 {p}（{e}），先別動它、回報使用者")
perms = cfg.setdefault("permissions", {})
allow = perms.setdefault("allow", [])
for x in ["Bash(uv run:*)", "Bash(uv sync:*)", "Bash(codex exec:*)", "Bash(codex login status)", "Bash(node:*)",
          "Bash(curl:*)", "Bash(mkdir:*)", "Bash(ls:*)",
          "Write(book/**)", "Edit(book/**)", "Write(tmp/**)", "Edit(tmp/**)", "Write(.browser/tmp/**)", "Edit(.browser/tmp/**)"]:
    if x not in allow: allow.append(x)
tmp = p + ".tmp"; json.dump(cfg, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2); os.replace(tmp, p)
print("[ok] merged permissions into", p)
PY
```
- `uv run`／`uv sync`（跑 server／腳本）、`codex exec`（截圖）、`codex login status`（自檢）、`node`（渲染驗收、CDP 腳本）、`curl`（探看板與 CDP 埠）、`mkdir`、`ls`，以及寫入 `book/**`、`tmp/**`、`.browser/tmp/**`（產物、過程檔、CDP 腳本與下載）。
- ⚠️ 跟使用者講清楚：`uv run`、`node`、`codex exec`（加上 `--sandbox danger-full-access`）本身都能執行任意程式，放行它們＝信任這些工具，不是只放行某幾個動作。
- `rm`／`taskkill`、啟動 Chrome 的 `cmd`／`bash` **不預核准**，照樣跳權限框。
- 設定在**新 session 才生效**；這個 session 內若還會問，重開 Claude Code。

### 8. 回報
環境就緒。接著可：
- `/readbot:serve` —— 開看板：檢視產物、新增／刪除書、切換任務。
- `/readbot:digitize-book` —— 數位化／翻譯書籍（截圖用本機 codex，見步驟 5）。
- `/readbot:audiobook` —— 把做好的章節做成有聲書（Colab 推論要步驟 6 的 CDP 瀏覽器）。
