"""Breeze TTS 2（BreezeBlue，3B；權重與自己跑出來的音檔限研究／非商用）。
聲音（narrate.py colab 會設好環境變數）：
  RB_REF_AUDIO＋RB_REF_TEXT  參考音錄音＋逐字稿檔 → 直接複製這個聲音
  RB_VOICE                   中文聲音描述 → 先用 voice design 生一段參考音，整章都複製它（音色才一致）
  都沒給                      用預設描述
參考音依聲音分開存在 /content/rb/ref/，不同聲音不共用。
官方範例是簡體，送進模型前先轉簡體（t2s，只影響字形、不影響讀音）。"""
import hashlib
import os
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from huggingface_hub import snapshot_download

REPO = "/content/rb/src/breeze-tts"
sys.path.insert(0, REPO)
sys.path.insert(0, "/content/rb")
os.chdir(REPO)
from common import run_job  # noqa: E402
from breeze_infer.runtime import load_runtime, resolve_device, set_all_seeds, update_generation_config_for_breeze  # noqa: E402
from breeze_infer.templates import get_template, prepare_inputs, select_template_name  # noqa: E402
from models.fast_streaming import FastBreezeStreamingRuntime, FastStreamingConfig  # noqa: E402
from opencc import OpenCC  # noqa: E402

t2s = OpenCC("t2s").convert
ckpt = snapshot_download("BreezeBlue/Breeze-TTS-2", local_dir="/content/rb/models/breeze-tts-2")
tokenizer, model, audio_tokenizer = load_runtime(Path(ckpt), device=resolve_device(), attn_implementation="eager")
update_generation_config_for_breeze(model)
# 品質優先：不開官方的快速模式（fast_all），走保守的計算路徑
cfg = FastStreamingConfig(max_new_tokens=1500, max_seq_len=2048, fast_all=None, fast_text_encoder=False,
                          fast_backbone_prefill=False, fast_backbone_decode=False, fast_depth_decoder=False,
                          fast_codec=False, repetition_penalty=1.1)
runtime = FastBreezeStreamingRuntime(model, audio_tokenizer, cfg, tokenizer=tokenizer)
print("取樣率", runtime.sample_rate, flush=True)


def gen(req, cfg_scale, seed=42):
    set_all_seeds(seed)
    inputs = prepare_inputs(tokenizer, audio_tokenizer, model, [req], get_template(select_template_name(req)),
                            guidance_scale=cfg_scale, guidance_scale_ref=None, guidance_scale_ins=None)
    return np.concatenate([c.audio for c in runtime.iter_audio_chunks(inputs, request_id=req["id"], seed=seed)])


DEFAULT_VOICE = "一位說話帶台灣口音的女性有聲書旁白，聲音溫暖清楚，語速平穩適中，像在錄製一本科技書的有聲書。"
if os.environ.get("RB_REF_AUDIO"):
    REF = os.environ["RB_REF_AUDIO"]
    REF_TEXT = t2s(open(os.environ["RB_REF_TEXT"], encoding="utf-8").read().strip())
    LABEL = "錄音（參考音）"
else:
    LABEL = os.environ.get("RB_VOICE") or DEFAULT_VOICE
    INSTR = t2s(LABEL)
    REF_TEXT = t2s("歡迎收聽這本書的有聲版本。接下來，我會用平穩清楚的語速，帶你一步一步讀完每一章。")
    REF = f"/content/rb/ref/design_{hashlib.sha1(INSTR.encode('utf-8')).hexdigest()[:8]}.wav"
    if not os.path.exists(REF):
        os.makedirs(os.path.dirname(REF), exist_ok=True)
        sf.write(REF, gen({"id": "ref", "text": REF_TEXT, "speaker": "S0", "instruction": INSTR}, cfg_scale=4.0),
                 runtime.sample_rate)
        print("參考音已生成：", REF, flush=True)


def synth(text):
    req = {"id": "seg", "text": text, "speaker": "S0", "ref_audio_path": REF, "ref_text": REF_TEXT}
    return gen(req, cfg_scale=1.0), runtime.sample_rate


run_job(synth, engine="breeze", voice=LABEL, maxlen=80, t2s=True)
