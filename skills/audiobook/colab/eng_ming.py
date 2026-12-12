"""Ming-3.0-tts-0.5B（螞蟻集團 inclusionAI，MIT；Artificial Analysis 發音穩健度榜首）。
預設 clone repo 內附的 lingguang.wav（README 的範例語者）；RB_VOICE 可給「參考音路徑|參考音逐字稿」換聲音。
README 的中文範例是簡體，所以送進模型前先轉簡體（t2s）。"""
import os
import sys

import soundfile as sf
from huggingface_hub import snapshot_download

REPO = "/content/rb/src/Ming-3.0-tts"
sys.path.insert(0, REPO)
sys.path.insert(0, "/content/rb")
os.chdir(REPO)
from common import run_job  # noqa: E402
from ming_tts import MingTTS  # noqa: E402

mdir = snapshot_download("inclusionAI/Ming-3.0-tts-0.5B", local_dir="/content/rb/models/ming-3.0-tts-0.5b")
model = MingTTS(mdir)
PROMPT_WAV, PROMPT_TEXT = os.path.join(REPO, "data/voice_presets/voice_audio/lingguang.wav"), "诶，你今天有空吗？我们能不能聊聊这件事啊？"
if os.environ.get("RB_VOICE") and "|" in os.environ["RB_VOICE"]:
    PROMPT_WAV, PROMPT_TEXT = os.environ["RB_VOICE"].split("|", 1)
TMP = "/content/rb/_ming_tmp.wav"


def synth(text):
    model.synthesize(task="TTS", language_id="Chinese", text=text, prompt_wav_path=PROMPT_WAV,
                     prompt_text=PROMPT_TEXT, use_spk_emb=True, output_path=TMP)
    wav, sr = sf.read(TMP, dtype="float32")
    return wav, sr


run_job(synth, engine="ming", voice=os.path.basename(PROMPT_WAV), maxlen=80, t2s=True)
