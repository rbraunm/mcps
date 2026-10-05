import json
import os
import sys
from pathlib import Path

import jiwer
import librosa
from faster_whisper import WhisperModel

modelCache = Path(os.environ["LOCALAPPDATA"]) / "voicewright" / "qaModels"
whisper = WhisperModel("medium.en", device="cpu", compute_type="int8", download_root=str(modelCache / "whisper"))
normalize = jiwer.Compose([jiwer.ToLowerCase(), jiwer.RemovePunctuation(), jiwer.RemoveMultipleSpaces(), jiwer.Strip(),
                           jiwer.ReduceToListOfListOfWords()])
checks = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
results = []
for check in checks:
  segments, _ = whisper.transcribe(librosa.load(check["path"], sr=16000, mono=True)[0], beam_size=5, language="en")
  heard = " ".join(segment.text.strip() for segment in segments)
  wer = jiwer.wer(check["text"], heard, reference_transform=normalize, hypothesis_transform=normalize)
  results.append({**check, "heard": heard, "wer": round(wer, 3)})
  print(f"{wer:.2f}  {Path(check['path']).name}  heard: {heard}", flush=True)
Path(sys.argv[2]).write_text(json.dumps(results, indent=1), encoding="utf-8")
