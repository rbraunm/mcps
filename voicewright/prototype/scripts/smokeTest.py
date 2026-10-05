import json
import sys
import time
from pathlib import Path

import soundfile
import torch
from voxcpm import VoxCPM

outputFolder = Path(sys.argv[1])
optimize = sys.argv[2] == "optimize"
outputFolder.mkdir(parents=True, exist_ok=True)
results = {"torch": torch.__version__, "cuda": torch.version.cuda, "optimize": optimize}

torch.cuda.reset_peak_memory_stats()
started = time.perf_counter()
model = VoxCPM.from_pretrained(sys.argv[3] if len(sys.argv) > 3 else "openbmb/VoxCPM2", load_denoiser=False, optimize=optimize)
results["loadSeconds"] = round(time.perf_counter() - started, 2)
results["dtype"] = model.tts_model.config.dtype
sampleRate = model.tts_model.sample_rate
results["sampleRate"] = sampleRate


def render(name, **arguments):
  started = time.perf_counter()
  audio = model.generate(cfg_value=2.0, inference_timesteps=10, seed=42, **arguments)
  seconds = time.perf_counter() - started
  path = outputFolder / f"{name}.wav"
  soundfile.write(path, audio, sampleRate)
  audioSeconds = len(audio) / sampleRate
  results[name] = {"renderSeconds": round(seconds, 2), "audioSeconds": round(audioSeconds, 2),
                   "realTimeFactor": round(seconds / audioSeconds, 2), "path": str(path)}
  print(name, results[name], flush=True)
  return path


sentence = "The engine is warming up. If you can hear this clearly, the first test has passed."
render("designWarmup", text="(A middle-aged man, calm, clear and even voice)" + sentence)
designPath = render("design", text="(A middle-aged man, calm, clear and even voice)" + sentence)
render("clone", text="(slightly faster, cheerful)A second sentence, spoken from the voice made a moment ago.",
       reference_wav_path=str(designPath))
results["peakVRAMGigabytes"] = round(torch.cuda.max_memory_allocated() / 2 ** 30, 2)
results["peakReservedGigabytes"] = round(torch.cuda.max_memory_reserved() / 2 ** 30, 2)
(outputFolder / "results.json").write_text(json.dumps(results, indent=2))
print(json.dumps(results, indent=2))
