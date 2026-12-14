---
name: setup
description: 安裝／設定 Readbot 的執行環境：uv、Node 24（nvm）、Codex CLI（裁圖、譯圖必備）、CDP 瀏覽器（有聲書、渲染驗收），並預核准常用指令。觸發詞（含口語與失敗情境）：「幫我設定環境 / 安裝 / 裝環境 / 初始化 / 第一次使用要準備什麼 / 我要開始用 / 準備 CDP 環境 / 裝 codex / setup / install」；遇到「缺 uv / 缺 Node / 缺 codex / codex 沒登入 / uv sync 失敗 / 連不到 CDP 瀏覽器」時也觸發。
---

# setup

把 Readbot 的執行環境一次備好。**會安裝軟體：每個安裝動作先跟使用者說、徵得同意再跑。** 已經裝好的一律跳過。

> 🔧 剛裝好的工具，這次 session 吃不到新的 PATH（環境變數只在新開的程式生效）→ setup 期間一律用完整路徑呼叫（以安裝程式印出的位置為準，或 `ls` 確認）。全部做完再請使用者重開 Claude Code 一次。

## 0. 前置
- `<PLUGIN_DIR>`＝這個 skill 的 Base directory 往上兩層（plugin 根）。
- 判斷作業系統（Windows／macOS／Linux），判斷不了再問。

## 1. 套件管理器
- **Windows**：Scoop。在 PowerShell 先 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`，再 `irm get.scoop.sh | iex`。
- **macOS**：Homebrew。
  - 安裝要輸入密碼：請使用者在自己的終端機跑官方安裝指令。
  - Apple Silicon 裝完：把 `eval "$(/opt/homebrew/bin/brew shellenv)"` 寫進 `~/.zprofile`。
- **Linux**：不用，下面直接用各工具的官方安裝方式。

## 2. uv ＋ 專案相依（看板必備）
1. 裝 uv：
   - Windows：`scoop install uv`
   - macOS：`brew install uv`
   - Linux：官方安裝腳本
2. `uv sync --project "<PLUGIN_DIR>"`

## 3. Node 24（用 nvm）
1. 裝 nvm：
   - Windows：`scoop install nvm`
   - macOS：`brew install nvm`
   - Linux：官方安裝腳本
2. `nvm install 24`，再 `nvm use 24`。

macOS／Linux 的 nvm 是 shell 函式：要寫進 `~/.zshrc`（或 `~/.bashrc`）。這次 session 則在同一個 Bash 呼叫裡先載入 `nvm.sh` 再用。

## 4. Codex CLI ＋ 登入（裁圖、譯圖必備）
1. 安裝：
   - Windows：`powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"`
   - macOS：`brew install --cask codex`
   - Linux：`curl -fsSL https://chatgpt.com/codex/install.sh | sh`
2. 登入只有使用者能做：請他跑 `! codex login`（用 ChatGPT 帳號）。`codex login status` 顯示已登入才算好。
3. 沒裝好或沒登入，就明講「裁圖、譯圖做不了」。

## 5. CDP 瀏覽器（有聲書必備，渲染驗收也會用）
1. 使用者專案裡沒有 `.browser/` 就先建立，再把啟動腳本從 `<PLUGIN_DIR>/templates/` 複製進去：
   - Windows：`launch-chrome-cdp.bat`
   - macOS／Linux：`launch-chrome-cdp.sh`
   - `.browser/` 已經有腳本：先跟範本 diff，不同再問使用者要不要更新（他可能改過 Chrome 路徑）。
2. 在 `.browser/` 放一個內容只有 `*` 的 `.gitignore`：裡面會有 Google 登入 cookie，不能進版控。
3. 幫使用者啟動那台 Chrome：
   - Windows（從 Git Bash）：`cmd //c ".browser/launch-chrome-cdp.bat"`
   - macOS／Linux：`bash .browser/launch-chrome-cdp.sh`
4. 用 `curl -s http://127.0.0.1:9222/json/version` 確認有回應。
5. 請使用者在那台 Chrome 登入要操作的網站（有聲書＝Colab）。登入只有使用者能做，Claude 不碰帳密。登一次會記住。

## 6. 預核准常用指令（先徵得同意）
合併寫進使用者專案的 `.claude/settings.local.json`：
- 做法：讀現有 → 去重合併 → 原子寫回。現有檔讀不了就停下回報，不要覆寫。
- 要加的指令：`Bash(uv run:*)`、`Bash(uv sync:*)`、`Bash(codex exec:*)`、`Bash(codex login status)`、`Bash(node:*)`、`Bash(curl:*)`、`Bash(mkdir:*)`、`Bash(ls:*)`
- 要加的寫入路徑：`Write`／`Edit` 的 `book/**`、`tmp/**`、`.browser/tmp/**`
- 不預核准：`rm`、`taskkill`。
- 跟使用者講清楚：`uv run`、`node`、`codex exec` 本身能跑任意程式，放行＝信任這些工具。

## 7. 回報＋請使用者重開 Claude Code
回報裝了什麼、版本多少，然後**請使用者重開 Claude Code 一次**（新的 PATH 和權限設定重開後才生效）。重開後可以：
- `/readbot:serve` —— 開看板
- `/readbot:digitize-book` —— 數位化／翻譯一本書
- `/readbot:audiobook` —— 把做好的章節做成有聲書
