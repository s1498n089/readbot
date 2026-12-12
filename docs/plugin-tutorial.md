# Claude Code plugin 製作筆記（readbot）

readbot 怎麼包成 plugin、skill 怎麼跑包內程式、怎麼發版。官方文件：
- [Create plugins](https://code.claude.com/docs/en/plugins)
- [Plugins reference](https://code.claude.com/docs/en/plugins-reference)
- [Plugin marketplaces](https://code.claude.com/docs/en/plugin-marketplaces)

---

## 1. 目錄結構

```
readbot/
├── .claude-plugin/
│   ├── plugin.json          # plugin 清單（name、version…）
│   └── marketplace.json     # 讓 repo 自己當 marketplace（source: "./"）
├── skills/<名>/SKILL.md     # digitize-book、tutor、audiobook、serve、setup（自動探索）
├── server.py、index.html、frontend/   # 夾帶的看板（Flask + Vue）
├── templates/               # setup 複製到使用者專案的檔（CDP 啟動腳本）
├── docs/
├── pyproject.toml / uv.lock
└── README.md / CLAUDE.md
```

- `.claude-plugin/` 只放這兩份清單；skills 與其他檔都在 repo 根。
- skill 的唯一來源是 `skills/`。開發時用 `--plugin-dir` 直接載入（§5），不要另外維護一份「開發版」skill；`.claude/` 不進版控。

## 2. Skill 寫法

```markdown
---
name: serve
description: 何時用這個 skill（觸發情境、口語說法、失敗情境）
---

# …skill 指示…
```

- 本 repo 約定 `name` 與資料夾同名；安裝後變成 `/readbot:<name>`。
- `description` 是 Claude 決定何時自動載入的依據，觸發情境要寫清楚。
- `disable-model-invocation: true` 可讓 skill 只能由使用者手動觸發。readbot 的 setup **刻意不加**：缺 uv／codex 時要能自動觸發，改成「每個安裝動作先徵得使用者同意」。

## 3. Skill 跑包內程式（最大的坑）

- skill 觸發的 Bash，**cwd 是使用者的專案**，不是 plugin 安裝處——不能假設 `./server.py` 找得到。
- 不依賴 `$CLAUDE_PLUGIN_ROOT`：實測在 skill 觸發的 Bash 裡曾是空值。
- ✅ **用 skill 的 Base directory 推 plugin 根**：skill 被呼叫時，系統會在開頭給
  ```
  Base directory for this skill: <…>/skills/serve
  ```
  這是 **skill 資料夾**的絕對路徑，往上兩層就是 plugin 根（各 SKILL.md 寫成 `<PLUGIN_DIR>` 佔位，Claude 代入實際路徑）。
- 每次 Bash 呼叫是獨立 shell，變數不會留到下一次——直接把絕對路徑寫進指令。
- Python 一律 `uv run --project "<PLUGIN_DIR>"`：用 plugin 自己的 venv（Flask／PyMuPDF／Pillow 都在那）。第一次 `uv sync --project` 會在 plugin 根建 `.venv`。

serve 的啟動指令就是這樣組的：
```bash
uv run --project "<PLUGIN_DIR>" python "<PLUGIN_DIR>/server.py" --book-dir "$(pwd)/book" --host 0.0.0.0 --port 5050
```

## 4. 程式在 plugin、資料在使用者專案

| 東西 | 位置 |
|---|---|
| 看板前端靜態檔 | plugin 根（`server.py` 的 `ROOT`） |
| 書庫 | 使用者專案的 `book/`（server 用 `--book-dir` 指定，預設 `cwd/book`） |
| 過程檔 | 使用者專案的 `tmp/<書>/` |
| 瀏覽器登入態、CDP 腳本、下載暫存 | 使用者專案的 `.browser/`（腳本與下載放 `.browser/tmp/`） |
| 個人風格檔 | 使用者專案根（`tutorial-style.md`、`narration-style.md`） |

plugin 目錄除了 `.venv` 不寫任何東西——`/plugin update` 會把它整個換掉。

## 5. 開發與測試

| 方式 | 指令 | 驗到什麼 |
|---|---|---|
| 開發 | 在 repo 根 `claude --plugin-dir .` | skills 變 `/readbot:*`，cwd＝repo 最省事 |
| 真安裝 | `/plugin marketplace add <本機路徑或 帳號/repo>` → `/plugin install readbot@readbot` | Base directory 推根、cwd＝使用者專案的情境 |

- 會被執行的進入點**一定要實際跑一次**：`import server`／`py_compile` 只驗語法，抓不到 `__main__` 裡的 NameError。
- 改後端的驗法見 CLAUDE.md（用臨時 `--book-dir` 打真端點）。

## 6. 發版與更新

1. bump `.claude-plugin/plugin.json` 的 `version`。版號沒變，使用者端會當成同一版、不套用新碼。
2. 合進 `main` 並 push。marketplace 預設追 repo 的預設分支，只 push 個人分支 `<name>_dev` 不會被抓到。
3. 使用者端：`/plugin marketplace update` → `/plugin` 更新（或開 auto-update）。

- `marketplace.json` 的 `metadata.version` 和 `pyproject.toml` 的 `version` 不影響更新，只是標籤（可順手對齊）。
- 目前三處都是 `0.0.0`，還沒發過版。

## 7. 常用指令

```text
/plugin marketplace add <帳號>/<repo>         # 加入 marketplace（可加 #<ref> 釘分支／tag）
/plugin marketplace update [名稱]             # 刷新商店目錄
/plugin install readbot@readbot               # 安裝
/plugin uninstall readbot                     # 解除安裝
/plugin marketplace remove readbot            # 移除商店
/reload-plugins                               # 改動後重新載入
claude --plugin-dir .                         # 開發：直接把 repo 當 plugin 載入
```

解除安裝只移除 plugin 和商店登錄；setup 在使用者專案建的 `.browser/`、權限設定、書庫都會留著。

## 8. 檢查清單

- [ ] `plugin.json` 的 `name` ＝ 安裝後的 `/<name>:`
- [ ] `marketplace.json` 的 `source: "./"`
- [ ] skill 的 `name` ＝ 資料夾名，`description` 寫清楚觸發情境
- [ ] 要跑包內程式 → 用 Base directory 推 plugin 根，不靠 `$CLAUDE_PLUGIN_ROOT`／cwd
- [ ] 寫檔只寫使用者專案（§4）
- [ ] 真的用 `--plugin-dir` 或真安裝跑過一輪，不只 import
- [ ] 發版：bump `plugin.json` 的 `version` ＋ 合進 `main`
