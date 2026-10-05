import csv
import importlib.metadata
import json
import platform
import sys
import time
from pathlib import Path

import soundfile
import torch
from voxcpm import VoxCPM

root = Path("S:/Research/voicewright")
plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
modelPath = sys.argv[2]
modelVersion = sys.argv[3]
runFolder = root / "runs" / plan["runID"]
runFolder.mkdir(parents=True, exist_ok=True)
resultsPath = runFolder / "results.csv"
columns = ["npcID", "lineID", "mode", "candidate", "displayText", "spokenText", "direction", "context", "engine",
           "modelVersion", "backend", "host", "seed", "take", "path", "renderSeconds", "audioSeconds", "wer",
           "speakerSimilarity", "status", "notes"]
isNewResults = not resultsPath.exists()
resultsFile = resultsPath.open("a", newline="", encoding="utf-8")
results = csv.DictWriter(resultsFile, fieldnames=columns)
if isNewResults:
  results.writeheader()

started = time.perf_counter()
model = VoxCPM.from_pretrained(modelPath, load_denoiser=False, optimize=True)
print(f"loaded in {time.perf_counter() - started:.0f}s, dtype {model.tts_model.config.dtype}", flush=True)
sampleRate = model.tts_model.sample_rate
base = {"engine": "voxcpm2", "modelVersion": f"{modelVersion}; voxcpm {importlib.metadata.version('voxcpm')}",
        "backend": f"voxcpm-pytorch-cuda-{model.tts_model.config.dtype}-compiled", "host": platform.node(),
        "wer": "", "speakerSimilarity": "", "status": "rendered", "notes": ""}


def render(path, row, text, seed, referencePath=None):
  if path.exists():
    return
  path.parent.mkdir(parents=True, exist_ok=True)
  arguments = {"reference_wav_path": str(referencePath)} if referencePath else {}
  renderStarted = time.perf_counter()
  audio = model.generate(text=text, cfg_value=2.0, inference_timesteps=10, seed=seed, **arguments)
  renderSeconds = time.perf_counter() - renderStarted
  soundfile.write(path, audio, sampleRate)
  results.writerow({**base, **row, "seed": seed, "path": str(path), "renderSeconds": round(renderSeconds, 2),
                    "audioSeconds": round(len(audio) / sampleRate, 2)})
  resultsFile.flush()
  print(f"{path.relative_to(root)} {renderSeconds:.1f}s", flush=True)


for npc in plan["npcs"]:
  npcID = npc["npcID"]
  voiceFolder = root / "voices" / npcID / "candidates"
  for candidate in range(1, plan["candidates"] + 1):
    auditionPath = voiceFolder / f"cand_{candidate}.wav"
    render(auditionPath, {"npcID": npcID, "lineID": "audition", "mode": "design", "candidate": candidate,
                          "displayText": plan["auditionText"], "spokenText": plan["auditionText"],
                          "direction": npc["designPrompt"], "context": "casting audition", "take": 1},
           f"({npc['designPrompt']}){plan['auditionText']}", 1000 + candidate)
    for line in npc["lines"]:
      for take in range(1, plan["takes"] + 1):
        render(runFolder / npcID / f"cand{candidate}" / f"{line['lineID']}_t{take}.wav",
               {"npcID": npcID, "lineID": line["lineID"], "mode": "clone", "candidate": candidate,
                "displayText": line["displayText"], "spokenText": line["spokenText"], "direction": line["direction"],
                "context": line["context"], "take": take},
               f"({line['direction']}){line['spokenText']}", take, auditionPath)
  for line in npc["lines"]:
    render(runFolder / npcID / "designOnly" / f"{line['lineID']}.wav",
           {"npcID": npcID, "lineID": line["lineID"], "mode": "designOnly", "candidate": "",
            "displayText": line["displayText"], "spokenText": line["spokenText"], "direction": line["direction"],
            "context": line["context"], "take": 1},
           f"({npc['designPrompt']} Delivery: {line['direction']}){line['spokenText']}", 1)
resultsFile.close()
print(f"done in {time.perf_counter() - started:.0f}s", flush=True)
