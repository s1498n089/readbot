# 有聲書 TTS 模型選型（2026-12）

> **結論：有聲書一律用 Breeze TTS 2（BreezeBlue）。** 2026-12-13 試聽四個聲音後選定，其他候選不採納。
> 這份是當時的選型紀錄。TTS 換代很快，想換模型時先看最後的「重新評估的時機」。

## 需求
- 中文長篇朗讀：一章口語稿約 1 萬字、30～40 分鐘。
- 台灣口音，而且技術書夾很多英文術語（中英夾雜）。
- **品質優先**，速度與成本其次。
- 只給自己聽，不商用。
- 本機沒有 NVIDIA 顯示卡：推論放在 Google Colab，不掛 Drive。

## 候選（2026-12-12 調查）
| 模型 | 來源／授權 | 當時的定位 | 結果 |
|---|---|---|---|
| **Breeze TTS 2**（3B） | BreezeBlue。權重與自己跑出來的音檔限研究／非商用 | 排行榜前段的大模型。支援用文字描述設計聲音，也支援參考音複製 | 試聽 → **採用** |
| BlueMagpie-TTS | OpenFormosa。內附語者與其輸出限研究／非商用 | 台灣口音、中英夾雜。內附女聲、李宏毅老師的聲音 | 試聽兩個聲音 → 不採納 |
| Ming-3.0-tts（0.5B） | 螞蟻集團 inclusionAI。MIT | 排行榜前段 | 試聽 → 不採納 |
| BreezyVoice | 聯發科＋台大。Apache 2.0 | 台灣口音，可用注音指定破音字 | 第一輪列入，改成品質優先後拿掉 |
| Qwen3-TTS | Apache 2.0 | 中文社群常推薦 | 第一輪列入，最後沒試聽 |
| CosyVoice 3 | Apache 2.0 | 中文社群常推薦 | 沒試聽 |
| Kokoro-82M v1.1-zh | hexgrad | 很小、CPU 就能跑，但口音偏中國、品質差一截 | 品質不夠，沒試聽 |
| Fish Audio Drama 3 Preview | Fish Audio | 排行榜前段 | 沒試聽 |

過程：第一輪以台灣口音為主，規劃試 BreezyVoice、BlueMagpie、Qwen3-TTS。後來確定品質優先，改試排行榜前段的大模型（Breeze TTS 2、Ming-3.0-tts），保留台灣口音的 BlueMagpie。

## 試聽（2026-12-12，Colab L4）
- 文本：《從零打造推理模型》第 1 章口語稿的一段（1.3 節講 o1 那段＋圖 1.2 的口述），約 2 分鐘。
- 四個聲音唸同一段，直接聽來比。

| 聲音 | 試聽長度 | RTF | 合成整章（約 38 分鐘）估計 | 當時的觀察 |
|---|---|---|---|---|
| BlueMagpie 女聲 | 2.0 分 | ≈1.15 | 約 45 分鐘 | 台灣口音 |
| BlueMagpie 李宏毅 | 1.7 分 | — | 約 45 分鐘 | 台灣口音。內附語者限個人／研究用 |
| **Breeze TTS 2** | 2.2 分 | ≈3.3 | 約 2 小時 | 合成時大量 `Residual tail decode detected` 警告 |
| Ming-3.0-tts | 1.8 分 | ≈2.0 | 約 75 分鐘 | 送進模型前轉簡體，口音可能偏中國 |

RTF＝合成時間 ÷ 音檔長度，越小越快。

## 用 Breeze 要知道的事
- **最慢**：試聽時用保守模式（eager），整章約 2 小時 GPU 時間。官方的快速模式（`--fast-all`）約需 14.4 GiB 顯存、建議 24 GB 顯示卡，L4 剛好 24 GB，值得實測。
- **授權**：權重與自己跑出來的音檔限研究／非商用。有聲書只給自己聽，符合。
- **可以用自己的聲音**：給一段乾淨的錄音＋一字不差的逐字稿就能複製。只能複製自己有權使用的聲音。
- **沒有錄音時**：先用文字描述生一段參考音，整章都複製它，音色才會一致。
- **中文輸入**：官方範例是簡體，送進模型前先轉簡體（只改字形）。轉換可能把字併掉（例：乾、幹 → 干），破音字唸錯時要看轉換後的文字。
- **顯示卡**：需要 bf16，T4 不支援，要 L4 以上。

## 重新評估的時機
- 出現新的台灣口音模型，或 Breeze 出新版。
- Breeze 太慢，快速模式也救不了。
- 想商用（目前的授權不允許）。

## 參考
- Breeze TTS 2：[模型卡](https://huggingface.co/BreezeBlue/Breeze-TTS-2)、[程式](https://github.com/breezeblue-ai/breeze-tts)
- [BlueMagpie-TTS](https://huggingface.co/OpenFormosa/BlueMagpie-TTS)
- [Ming-3.0-tts](https://github.com/inclusionAI/Ming-3.0-tts)
- [BreezyVoice](https://huggingface.co/MediaTek-Research/BreezyVoice-300M)
- [Kokoro-82M v1.1-zh](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh)
- [Qwen3-TTS 開源公告](https://qwen.ai/blog?id=qwen3tts-0115)
- [Artificial Analysis TTS 排行榜](https://artificialanalysis.ai/text-to-speech/leaderboard)
