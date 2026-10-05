import csv
import html
import json
import os
import re
import statistics
import sys
from pathlib import Path

import jiwer
import librosa
import torch
from faster_whisper import WhisperModel
from speechbrain.inference.speaker import EncoderClassifier
from speechbrain.utils.fetching import LocalStrategy

root = Path("S:/Research/voicewright")
plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
runFolder = root / "runs" / plan["runID"]
werPassThreshold = 0.2
modelCache = Path(os.environ["LOCALAPPDATA"]) / "voicewright" / "qaModels"

rows = list(csv.DictReader((runFolder / "results.csv").open(encoding="utf-8")))
whisper = WhisperModel("medium.en", device="cpu", compute_type="int8", download_root=str(modelCache / "whisper"))
encoder = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb",
                                         savedir=str(modelCache / "spkrec-ecapa-voxceleb"), run_opts={"device": "cpu"},
                                         local_strategy=LocalStrategy.COPY)
normalize = jiwer.Compose([jiwer.ToLowerCase(), jiwer.RemovePunctuation(), jiwer.RemoveMultipleSpaces(), jiwer.Strip(),
                           jiwer.ReduceToListOfListOfWords()])
embeddings = {}


def embeddingOf(path):
  if path not in embeddings:
    signal = torch.from_numpy(librosa.load(path, sr=16000, mono=True)[0])
    embeddings[path] = encoder.encode_batch(signal.unsqueeze(0)).squeeze()
  return embeddings[path]


def similarity(first, second):
  return float(torch.nn.functional.cosine_similarity(embeddingOf(first), embeddingOf(second), dim=0))


def auditionPath(npcID, candidate):
  return str(root / "voices" / npcID / "candidates" / f"cand_{candidate}.wav")


for row in rows:
  segments, _ = whisper.transcribe(librosa.load(row["path"], sr=16000, mono=True)[0], beam_size=5, language="en")
  transcript = " ".join(segment.text.strip() for segment in segments)
  row["transcript"] = transcript
  row["wer"] = round(jiwer.wer(row["spokenText"], transcript, reference_transform=normalize,
                               hypothesis_transform=normalize), 3)
  if row["mode"] == "clone":
    row["speakerSimilarity"] = round(similarity(row["path"], auditionPath(row["npcID"], row["candidate"])), 3)
  elif row["mode"] == "designOnly":
    scores = [similarity(row["path"], auditionPath(row["npcID"], c)) for c in range(1, plan["candidates"] + 1)]
    row["speakerSimilarity"] = round(max(scores), 3)
    row["notes"] = "similarity to the closest audition"
  row["status"] = "qa_pass" if row["wer"] <= werPassThreshold else "qa_fail"
  print(f"{row['npcID']} {row['mode']} c{row['candidate']} {row['lineID']} t{row['take']} wer {row['wer']} "
        f"sim {row['speakerSimilarity']}", flush=True)

npcIDs = [npc["npcID"] for npc in plan["npcs"]]
crossScores = []
for row in rows:
  if row["mode"] == "clone":
    for otherID in npcIDs:
      if otherID != row["npcID"]:
        crossScores += [similarity(row["path"], auditionPath(otherID, c)) for c in range(1, plan["candidates"] + 1)]
sameScores = [row["speakerSimilarity"] for row in rows if row["mode"] == "clone"]
calibration = {
  "sameVoiceSimilarity": {"mean": round(statistics.mean(sameScores), 3), "min": round(min(sameScores), 3)},
  "otherVoiceSimilarity": {"mean": round(statistics.mean(crossScores), 3), "max": round(max(crossScores), 3)},
  "designOnlySimilarity": {"mean": round(statistics.mean(r["speakerSimilarity"] for r in rows if r["mode"] == "designOnly"), 3)},
}

best = {}
for row in rows:
  if row["mode"] != "clone":
    continue
  key = (row["npcID"], row["candidate"], row["lineID"])
  rank = (row["status"] == "qa_pass", -row["wer"], row["speakerSimilarity"])
  if key not in best or rank > best[key][0]:
    best[key] = (rank, row["path"])
bestPaths = {path for _, path in best.values()}
suggested = {}
for npcID in npcIDs:
  candidateScores = {}
  for candidate in range(1, plan["candidates"] + 1):
    takes = [r for r in rows if r["mode"] == "clone" and r["npcID"] == npcID and r["candidate"] == str(candidate)]
    candidateScores[candidate] = (statistics.mean(r["wer"] for r in takes), -statistics.mean(r["speakerSimilarity"] for r in takes))
  suggested[npcID] = min(candidateScores, key=candidateScores.get)

columns = list(rows[0].keys())
with (runFolder / "results.csv").open("w", newline="", encoding="utf-8") as resultsFile:
  writer = csv.DictWriter(resultsFile, fieldnames=columns)
  writer.writeheader()
  writer.writerows(rows)
(runFolder / "calibration.json").write_text(json.dumps({**calibration, "suggestedCandidates": suggested}, indent=2))
print(json.dumps(calibration, indent=2), suggested)


def player(path):
  relative = Path(path).relative_to(root).as_posix()
  return f'<audio controls preload="none" src="{html.escape(relative)}"></audio>'


def scoreLine(row):
  classes = "score" + (" fail" if row["status"] == "qa_fail" else "")
  return (f'<div class="{classes}">WER {row["wer"]:.2f} &middot; voice {row["speakerSimilarity"]:.2f}</div>'
          f'<div class="heard">heard: {html.escape(row["transcript"])}</div>')


byPath = {row["path"]: row for row in rows}
sections = []
for npc in plan["npcs"]:
  npcID = npc["npcID"]
  header = "".join(f"<th>{html.escape(line['lineID'])}<div class='direction'>{html.escape(line['direction'])}</div>"
                   f"<div class='text'>{html.escape(line['spokenText'])}</div></th>" for line in npc["lines"])
  body = []
  for candidate in range(1, plan["candidates"] + 1):
    cells = [f"<td>{player(auditionPath(npcID, candidate))}</td>"]
    for line in npc["lines"]:
      takes = []
      for take in range(1, plan["takes"] + 1):
        path = str(runFolder / npcID / f"cand{candidate}" / f"{line['lineID']}_t{take}.wav")
        row = byPath[path]
        mark = " best" if path in bestPaths else ""
        takes.append(f'<div class="take{mark}"><span class="label">take {take}</span>{player(path)}{scoreLine(row)}</div>')
      cells.append("<td>" + "".join(takes) + "</td>")
    star = ' <span class="suggested">suggested</span>' if suggested[npcID] == candidate else ""
    body.append(f"<tr><th>voice {candidate}{star}</th>" + "".join(cells) + "</tr>")
  designCells = ["<td><em>no audition</em></td>"]
  for line in npc["lines"]:
    path = str(runFolder / npcID / "designOnly" / f"{line['lineID']}.wav")
    designCells.append(f"<td>{player(path)}{scoreLine(byPath[path])}</td>")
  body.append("<tr class='designOnly'><th>description only</th>" + "".join(designCells) + "</tr>")
  sections.append(f"<section><h2>{html.escape(npc['name'])}</h2><p class='prompt'>{html.escape(npc['designPrompt'])}</p>"
                  f"<table><tr><th></th><th>audition</th>{header}</tr>{''.join(body)}</table></section>")

page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>voicewright review</title>
<style>
:root {{ --background: #f7f5f0; --text: #222; --muted: #666; --line: #ddd; --good: #2e7d32; --bad: #c62828; --accent: #e8f0fe; }}
@media (prefers-color-scheme: dark) {{ :root {{ --background: #1b1b1d; --text: #e6e6e6; --muted: #9a9a9a; --line: #3a3a3e; --good: #81c784; --bad: #ef9a9a; --accent: #23324a; }} }}
body {{ background: var(--background); color: var(--text); font: 14px/1.4 system-ui, sans-serif; margin: 16px; }}
table {{ border-collapse: collapse; width: 100%; }} th, td {{ border: 1px solid var(--line); padding: 6px; vertical-align: top; text-align: left; }}
audio {{ width: 220px; height: 32px; }} .direction {{ color: var(--muted); font-weight: normal; font-style: italic; }}
.text {{ font-weight: normal; max-width: 420px; }} .prompt {{ color: var(--muted); }} .score {{ color: var(--good); font-size: 12px; }}
.score.fail {{ color: var(--bad); }} .heard {{ color: var(--muted); font-size: 11px; max-width: 240px; }}
.take {{ padding: 4px; margin-bottom: 4px; }} .take.best {{ background: var(--accent); border-radius: 4px; }}
.label {{ font-size: 11px; color: var(--muted); display: block; }} .suggested {{ color: var(--good); font-size: 11px; }}
tr.designOnly th {{ font-style: italic; }}
</style></head><body>
<h1>voicewright review: {html.escape(plan['runID'])}</h1>
<p>Each NPC has three designed voices (auditions). Every line is rendered from each voice in two takes; the highlighted take is the
better-scoring one. "Description only" renders the line from the text description alone, with no locked voice.
WER is how far Whisper's transcript is from the line (0 is exact); voice is similarity to that voice's audition (1 is identical).
Same-voice mean {calibration['sameVoiceSimilarity']['mean']}, other-voice mean {calibration['otherVoiceSimilarity']['mean']}
(max {calibration['otherVoiceSimilarity']['max']}), description-only mean {calibration['designOnlySimilarity']['mean']}.</p>
{''.join(sections)}
</body></html>"""
(root / "review.html").write_text(page, encoding="utf-8")
print("wrote", root / "review.html")
