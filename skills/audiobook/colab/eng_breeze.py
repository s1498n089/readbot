"""Breeze TTS 2（BreezeBlue，3B；權重與自己跑出來的音檔限研究／非商用）——合成程式。
notebook 的等待格把它放在背景跑：載入模型一次，再交給 common.run_queue 依序做工作佇列。
每個工作自帶聲音設定（工作裡的 voice）：
  ref_text                有錄音 → 用錄音當參考音，直接複製這個聲音。錄音在 /content/rb/ref/<ref>.wav（notebook 的參考音格寫的），
                          或內嵌在工作檔的 ref_audio（narrate.py job 產生的工作檔會附上）。
  desc                    中文聲音描述 → 先用描述生一段參考音（voice design），整章都複製它，音色才一致。
  兩個都沒有               用預設的聲音描述。
  direction（可選）        再加一句指示（Voice Direction，引導強度 4）調整語氣、咬字，聲音還是同一個。
參考音依聲音分開存在 /content/rb/ref/，不同聲音不共用。文字送進模型前會轉簡體（common.t2s；Breeze 官方範例是簡體）。
整個程式掛掉（例：Breeze 沒裝好、模型載不起來）時，在 /content 放 RB_FAILED.txt（錯誤訊息）。"""

import base64
import hashlib
import os
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = "/content/rb"
REPO = f"{ROOT}/src/breeze-tts"
DROP = os.environ.get(
    "RB_DROP", "/content"
)  # 跟 common.DROP 一樣；寫在這裡，連 common 都匯入不了時也能留下 RB_FAILED.txt
DEFAULT_VOICE = "一位說話帶台灣口音的女性有聲書旁白，聲音溫暖清楚，語速平穩適中。"
DESIGN_TEXT = "歡迎收聽這本書的有聲版本。接下來，我會用平穩清楚的語速，帶你一步一步讀完每一章。"


def write_ref(key, ref_audio):
    """工作檔內嵌的錄音（{"ext", "b64"}）→ 原檔照存，再用 ffmpeg 轉成單聲道 24 kHz 的 ref/<key>.wav。
    先轉到暫存檔再改名：轉到一半失敗，不會留下殘缺的參考音被當成可用。"""
    os.makedirs(f"{ROOT}/ref", exist_ok=True)
    src = f"{ROOT}/ref/{key}_src{ref_audio.get('ext') or '.wav'}"
    with open(src, "wb") as f:
        f.write(base64.b64decode(ref_audio["b64"]))
    wav, part = f"{ROOT}/ref/{key}.wav", f"{ROOT}/ref/{key}.part.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", "24000", part], check=True)
    os.replace(part, wav)
    print("參考音", wav, os.path.getsize(wav), "bytes（從工作檔取出）", flush=True)
    return wav


def main():
    sys.path.insert(0, REPO)
    sys.path.insert(0, ROOT)
    os.chdir(REPO)
    import numpy as np
    import soundfile as sf
    from breeze_infer.runtime import load_runtime, resolve_device, set_all_seeds, update_generation_config_for_breeze
    from breeze_infer.templates import get_template, prepare_inputs, select_template_name
    from common import run_queue, t2s
    from huggingface_hub import snapshot_download
    from models.fast_streaming import FastBreezeStreamingRuntime, FastStreamingConfig

    ckpt = snapshot_download("BreezeBlue/Breeze-TTS-2", local_dir=f"{ROOT}/models/breeze-tts-2")
    tokenizer, model, audio_tokenizer = load_runtime(Path(ckpt), device=resolve_device(), attn_implementation="eager")
    update_generation_config_for_breeze(model)
    # 品質優先：不開官方的快速模式（fast_all），走保守的計算路徑
    cfg = FastStreamingConfig(
        max_new_tokens=1500,
        max_seq_len=2048,
        fast_all=None,
        fast_text_encoder=False,
        fast_backbone_prefill=False,
        fast_backbone_decode=False,
        fast_depth_decoder=False,
        fast_codec=False,
        repetition_penalty=1.1,
    )
    runtime = FastBreezeStreamingRuntime(model, audio_tokenizer, cfg, tokenizer=tokenizer)
    print("取樣率", runtime.sample_rate, flush=True)

    def gen(req, cfg_scale, seed=42):
        set_all_seeds(seed)
        inputs = prepare_inputs(
            tokenizer,
            audio_tokenizer,
            model,
            [req],
            get_template(select_template_name(req)),
            guidance_scale=cfg_scale,
            guidance_scale_ref=None,
            guidance_scale_ins=None,
        )
        chunks = [c.audio for c in runtime.iter_audio_chunks(inputs, request_id=req["id"], seed=seed)]
        # 沒產出音訊：交給 common.say 判定無效、重唸
        return np.concatenate(chunks) if chunks else np.zeros(0, np.float32)

    voices = {}  # tag → (synth, 說明)：同一種聲音只準備一次

    def make_synth(v):
        tag = v["tag"]
        if tag in voices:
            return voices[tag]
        if v.get("ref_text"):
            key = v.get("ref") or tag  # 錄音檔名：加了指示的聲音，輸出資料夾名不同，錄音還是同一個
            ref = f"{ROOT}/ref/{key}.wav"
            if not os.path.exists(ref):
                if not v.get("ref_audio"):
                    raise RuntimeError(
                        f"這台 VM 上沒有聲音 {key} 的錄音：工作檔要用 narrate.py job 加 --ref-audio 產生（會附上錄音）"
                    )
                write_ref(key, v["ref_audio"])
            ref_text = t2s(v["ref_text"])
            label = f"錄音（{key}）"
        else:
            label = v.get("desc") or DEFAULT_VOICE
            instr = t2s(label)
            ref_text = t2s(DESIGN_TEXT)
            ref = f"{ROOT}/ref/design_{hashlib.sha1(instr.encode('utf-8')).hexdigest()[:8]}.wav"
            if not os.path.exists(ref):
                os.makedirs(os.path.dirname(ref), exist_ok=True)
                part = ref[:-4] + ".part.wav"  # 先寫暫存檔再改名，理由同 write_ref
                sf.write(
                    part,
                    gen({"id": "ref", "text": ref_text, "speaker": "S0", "instruction": instr}, cfg_scale=4.0),
                    runtime.sample_rate,
                )
                os.replace(part, ref)
                print("參考音已生成：", ref, flush=True)
        direction = (v.get("direction") or "").strip()
        if direction:
            label += f"／指示：{direction}"

        def synth(text, seed=42):
            req = {"id": "seg", "text": text, "speaker": "S0", "ref_audio_path": ref, "ref_text": ref_text}
            if direction:
                req["instruction"] = t2s(direction)
                return gen(req, cfg_scale=4.0, seed=seed), runtime.sample_rate
            return gen(req, cfg_scale=1.0, seed=seed), runtime.sample_rate

        voices[tag] = (synth, label)
        return voices[tag]

    run_queue(make_synth, engine="breeze")


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        with open(os.path.join(DROP, "RB_FAILED.txt"), "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        raise
