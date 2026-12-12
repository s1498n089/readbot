---
name: tutor
description: 陪使用者「唸」一本已數位化／翻譯好的書——回答使用者對某章內容的問題、把難懂處講通。只回答、絕不改翻譯／數位化本文。觸發詞（含口語）：「陪我唸 / 陪讀 / 教我這章 / 講解第 N 章 / 我對這段有問題 / 這是什麼意思 / 幫我複習這章 / tutor me / explain this chapter」等。前提：該書該章已有本文 output，還沒有就先用 digitize-book。
---

# tutor

陪使用者**唸一本已經數位化／翻譯好的書**：回答使用者對某章的問題、把難懂的點講通。
這是 `digitize-book` 的下游夥伴——digitize-book 把書**做出來**，tutor 陪使用者**讀進去**。

> 🎯 **只回答、不碰本文。** 翻譯／數位化的本文是 digitize-book 的產物、要保持忠實；tutor 不改它。

## 0. 取得 plugin 根目錄
系統會在開頭給「**Base directory for this skill**」（= `<plugin>/skills/tutor`）。**plugin 根 = 該 base 的上兩層**（`<base>/../..`），解析成絕對路徑 `<PLUGIN_DIR>`，需要跑包內 python 時帶 `--project "<PLUGIN_DIR>"`。`book/` 相對使用者目前 cwd；過程檔進 `tmp/`，**勿污染 project root**。

## 1. 確認要陪讀哪本、哪一章
- **哪本書／哪一章** → 對到 `book/<書>/`。先讀 `config.json`（語言）與 `progress.md`（哪些章已做好），不夠再問使用者。
- **前提檢查**：該章要已有本文 `output/<語言>/ipynb/ch<n>/ch<n>.ipynb`。**還沒有 → 先請使用者用 `/readbot:digitize-book` 做那一章**（tutor 不負責產出本文）。

## 2. 載入該章本文（教對的前提）
用 **Read** 把該章**本文**讀進來當依據——手上有完整章節脈絡，才能講對、才不會跟書打架。
- 本文：`book/<書>/output/<語言>/ipynb/ch<n>/ch<n>.ipynb`
- 使用者問到某個詞／某段時，**先回本文找到原句**（必要時 `grep` 該章 ipynb）再解釋，確保講的跟書一致；書上沒有、屬延伸知識，就明說是補充。

## 3. 陪讀：照 `tutorial-style.md` 把難懂處講通
回答使用者對某章的問題時，**教法、切角、口味＝完全照使用者專案根的 `tutorial-style.md`**（陪讀風格是使用者的個人偏好、由它定義；skill 不寫死）。
> 🛡️ **防呆：陪讀前先確認 `tutorial-style.md` 在。** 不在就**先問使用者**「想怎麼被陪讀？（怎麼解釋、有什麼背景可對接、要多細）」，照他回答教、並可順手幫他把偏好存成 `tutorial-style.md`。
- ⚠️ **無論什麼風格，這條是不變的安全底線**：**誠實**——不確定就說不確定、回去翻本文或查證；**英文較弱的讀者無法自己抓錯**，寧可標註疑點、別自信地講錯。

## 注意
- **與 digitize-book 分工**：digitize-book＝產出本文／插圖（重活、長時間）；tutor＝陪讀問答（輕量、可隨時來一段）。需要新的一章還沒做 → 回 digitize-book。
- 所有包內 python 走 `uv run --project "<PLUGIN_DIR>"`；過程檔只進 `tmp/`。
