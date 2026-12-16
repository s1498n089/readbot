---
name: voice
description: 新增有聲書的說書人聲音：使用者給一段錄音＋逐字稿，放進 voices/，在 Colab 用 Breeze TTS 2 合成一段試聽給使用者聽，確認後 audiobook 就能選它。觸發詞（含口語）：「新增聲音 / 加一個說書人 / 用我的聲音唸 / 用某某的聲音當說書人 / 錄一段聲音 / 換說書人 / 試聽聲音 / add voice」等。
---

# voice

新增一個說書人聲音，之後做有聲書（audiobook skill）時就能選它。一個聲音＝專案根 `voices/` 裡同名的幾個檔：
- `<名字>.<副檔名>`：錄音，當參考音（m4a、wav 都可以）。
- `<名字>.txt`：錄音的逐字稿，一字不差。
- `<名字>.direction.txt`（選用）：語氣、咬字的指示，audiobook 用這個聲音時會帶上。

`<PLUGIN_DIR>`、`narrate.py <子命令>` 的寫法和 Colab 的操作，都跟 audiobook 一樣，見 `<PLUGIN_DIR>/skills/audiobook/SKILL.md`。

## 1. 收錄音
- 請使用者錄 10～20 秒：
  - 在安靜的地方，用有聲書想要的語氣唸。手機錄的 m4a 也可以。
  - 放進 `voices/`，檔名就是這個聲音的名字（英數、底線、連字號）。
- 請使用者給一字不差的逐字稿，Claude 存成同名 `.txt`。
- `voices/` 不能進版控：沒有 `voices/.gitignore` 就建一個，內容一行 `*`。
- 先告訴使用者兩件事：
  - 錄音會內嵌進 notebook，notebook 會存在他的 Drive。
  - 用別人的聲音要先取得本人同意。

## 2. 寫試聽稿
- 約 2 分鐘，照 `narration-style.md` 的口吻寫，存成 `tmp/voices/<名字>/trial.txt`。
- 內容挑容易唸壞的：英文術語、數字、公式、程式講解、圖的講解。
  - 使用者有指定書或章，而且那章已經有口語稿：從口語稿摘這類段落，挑那章實際有的。
  - 沒指定：Claude 自己寫一段，上面幾種各放一些。
- 稿子格式、讀稿機清單（存成同一夾的 `trial_pieces.py`）的規則跟 audiobook 第 3、4 節一樣，跑 `narrate.py check` 到錯誤 0。

## 3. 在 Colab 試聽
照 audiobook 第 5 節的第 1～3 步和第 5 步跑，只有這幾處不同：
- 產 notebook：
  ```
  narrate.py colab tmp/voices/<名字>/readbot_voice_<名字>.ipynb --job trial=tmp/voices/<名字>/trial.txt --ref-audio voices/<名字>.<副檔名> --ref-text voices/<名字>.txt
  ```
- 第一次先不加 `--direction`。
- 收到 zip（`rb_out_trial_….zip`）時，不跑 unpack、不進 output：
  1. 下載後移到 `tmp/voices/<名字>/`，再解壓。
  2. 關閉執行階段（audiobook 第 5 節第 5 步）。
  3. 把解出來的整段音檔 `<聲音>/trial/trial.mp3` 的完整路徑給使用者聽。

## 4. 使用者聽過之後
- 滿意：完成。之後 audiobook 問用哪個聲音時，這個名字會在選項裡。
- 不像本人，或咬字不好：
  - 重錄（更安靜的地方、唸清楚一點），回第 1 步。
  - 或加 `--direction "<指示>"` 調語氣、咬字，再試一次。會比較慢，也可能變得比較不像本人。使用者選定的指示存成 `voices/<名字>.direction.txt`。
- 不要這個聲音了：刪掉 `voices/<名字>.*`。
- 收尾：使用者聽完後清掉 `tmp/voices/<名字>/`，回報清了什麼。
