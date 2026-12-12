@echo off
rem ===================================================================
rem  Launch a real Chrome with remote-debugging-port 9222 so Claude can
rem  drive it via CDP (e.g. Colab for audiobook TTS, board render checks).
rem  Re-run it whenever that Chrome window has been closed.
rem  After it opens: log in to the site you need (e.g. colab.research.google.com)
rem  in that Chrome window and keep it open. No need to restart Claude Code.
rem  Login is kept in the sibling .chrome_cdp profile, so you only log in once.
rem  Keep .browser/ out of git (setup puts a .gitignore in it).
rem  -- This is a template: setup copies it into YOUR project's .browser/.
rem  (ASCII-only on purpose: avoids garbled output on non-UTF-8 consoles.)
rem ===================================================================
setlocal
set "PROFILE=%~dp0.chrome_cdp"

set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" (
  echo [x] chrome.exe not found. Edit this .bat and set CHROME to your Chrome path.
  pause
  exit /b 1
)

start "" "%CHROME%" --remote-debugging-port=9222 --user-data-dir="%PROFILE%"
echo [ok] Chrome launched with CDP debug port 9222
echo      profile: %PROFILE%
echo.
echo  Next: log in to the site you need (e.g. colab.research.google.com)
echo        in that Chrome window and keep it open.
rem  Use ping instead of timeout: timeout fails when stdin is redirected
rem  (e.g. launched non-interactively via cmd //c).
ping -n 5 127.0.0.1 >nul
