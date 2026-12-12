"""BlueMagpie-TTS（OpenFormosa；台灣口音、中英夾雜）。RB_VOICE＝內附語者 id：female_voice（預設）／hung_yi_lee。
內附語者向量與用它合成的聲音僅限研究／非商用（模型卡）；自己聽沒問題、不要散布。"""
import os
import sys

import torch
from huggingface_hub import snapshot_download
from transformers import PreTrainedTokenizerFast

sys.path.insert(0, "/content/rb")
from common import run_job  # noqa: E402
from bluemagpie import BlueMagpieModel  # noqa: E402

VOICE = os.environ.get("RB_VOICE") or "female_voice"
model_dir = snapshot_download("OpenFormosa/BlueMagpie-TTS")
tok = PreTrainedTokenizerFast(tokenizer_file=os.path.join(model_dir, "tokenizer.json"))
model = BlueMagpieModel.from_local(model_dir, tokenizer=tok, training=False, device="cuda")
table = torch.load(os.path.join(model_dir, "checkpoints", "speaker_centroids.pt"), map_location="cpu", weights_only=True)
print("內附語者：", table["speaker_ids"], "／取樣率", model.sample_rate, flush=True)
centroid = table["centroids"][table["speaker_ids"].index(VOICE)]
GEN = dict(cfg_value=2.0, inference_timesteps=10, retry_badcase=True, stop_threshold=0.65, stop_consecutive=2)


def synth(text):
    try:
        audio = model.generate(target_text=text, speaker_centroid=centroid, max_chars=None, **GEN)
    except TypeError:  # 舊版沒有 max_chars／stop_* 參數
        audio = model.generate(target_text=text, speaker_centroid=centroid, cfg_value=2.0, inference_timesteps=10)
    return audio.squeeze().float().cpu().numpy(), model.sample_rate


run_job(synth, engine="bluemagpie", voice=VOICE, maxlen=80, t2s=False)
