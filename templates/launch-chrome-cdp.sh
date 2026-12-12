#!/usr/bin/env bash
# ===================================================================
#  啟動一台「帶遠端除錯埠 9222」的真 Chrome / Chromium，讓 Claude 透過 CDP 接管（例：有聲書在 Colab 推論）。
#  執行：bash launch-chrome-cdp.sh （或 chmod +x 後直接跑）。
#  之後在開啟的視窗手動登入要操作的網站（例：colab.research.google.com）、保持開著即可；不必重啟 Claude Code。
#  Chrome 視窗被關掉後要再跑一次。登入態存在同層的 .chrome_cdp，下次免再登（.browser/ 別進 git，setup 會放 .gitignore）。
#  ── 這是範本（macOS / Linux 用）：setup 會把它複製到「你的專案」底下的 .browser/。
# ===================================================================
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROFILE="$DIR/.chrome_cdp"

# 依序找常見的 Chrome / Chromium 路徑（macOS 與 Linux）
CANDIDATES=(
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  "/Applications/Chromium.app/Contents/MacOS/Chromium"
  "$(command -v google-chrome || true)"
  "$(command -v google-chrome-stable || true)"
  "$(command -v chromium || true)"
  "$(command -v chromium-browser || true)"
)
CHROME="${CHROME:-}"   # 可先 export CHROME=<瀏覽器路徑> 指定；沒指定就自動找
for c in "${CANDIDATES[@]}"; do
  [ -n "$CHROME" ] && break
  if [ -n "$c" ] && [ -x "$c" ]; then CHROME="$c"; break; fi
done
if [ -z "$CHROME" ]; then
  echo "[x] 找不到 Chrome/Chromium，請用 CHROME=<瀏覽器路徑> bash launch-chrome-cdp.sh 指定。"
  exit 1
fi

"$CHROME" --remote-debugging-port=9222 --user-data-dir="$PROFILE" >/dev/null 2>&1 &
echo "[ok] Chrome launched with CDP debug port 9222"
echo "     profile: $PROFILE"
echo
echo " Next: 在那個視窗登入要操作的網站（例：colab.research.google.com）、保持開著即可。"
