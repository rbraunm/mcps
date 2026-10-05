import csv
import importlib.metadata
import json
import platform
import sys
import time
from pathlib import Path

import soundfile
from voxcpm import VoxCPM

root = Path("S:/Research/voicewright")
performances = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
modelPath = sys.argv[2]
modelVersion = sys.argv[3]
npcID = performances["npcID"]
reference = root / performances["reference"]
outputFolder = root / "voices" / npcID / "performances"
outputFolder.mkdir(parents=True, exist_ok=True)
manifestPath = outputFolder / "performances.csv"
columns = ["npcID", "lineID", "situation", "spokenText", "direction", "reference", "engine", "modelVersion", "backend",
           "host", "seed", "take", "path", "renderSeconds", "audioSeconds"]
isNewManifest = not manifestPath.exists()
manifestFile = manifestPath.open("a", newline="", encoding="utf-8")
manifest = csv.DictWriter(manifestFile, fieldnames=columns)
if isNewManifest:
  manifest.writeheader()

model = VoxCPM.from_pretrained(modelPath, load_denoiser=False, optimize=False)
sampleRate = model.tts_model.sample_rate
for line in performances["lines"]:
  for take in range(1, line["takes"] + 1):
    path = outputFolder / f"{line['lineID']}_t{take}.wav"
    if path.exists():
      continue
    started = time.perf_counter()
    audio = model.generate(text=f"({line['direction']}){line['spokenText']}", reference_wav_path=str(reference),
                           cfg_value=2.0, inference_timesteps=10, seed=take)
    renderSeconds = time.perf_counter() - started
    soundfile.write(path, audio, sampleRate)
    manifest.writerow({"npcID": npcID, "lineID": line["lineID"], "situation": line["situation"],
                       "spokenText": line["spokenText"], "direction": line["direction"],
                       "reference": performances["reference"], "engine": "voxcpm2",
                       "modelVersion": f"{modelVersion}; voxcpm {importlib.metadata.version('voxcpm')}",
                       "backend": f"voxcpm-pytorch-cuda-{model.tts_model.config.dtype}-eager", "host": platform.node(),
                       "seed": take, "take": take, "path": str(path), "renderSeconds": round(renderSeconds, 2),
                       "audioSeconds": round(len(audio) / sampleRate, 2)})
    manifestFile.flush()
    print(f"{path.name} {renderSeconds:.1f}s", flush=True)
manifestFile.close()
