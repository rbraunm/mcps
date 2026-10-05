import html
import json
import sys
from pathlib import Path

npcFolder = Path(sys.argv[1])
name = sys.argv[2]
performances = json.loads((npcFolder / "performances.json").read_text(encoding="utf-8"))
picks = json.loads((npcFolder / "picks.json").read_text(encoding="utf-8"))
heard = {}
for check in json.loads((npcFolder / "wordChecks.json").read_text(encoding="utf-8")):
  heard[(check["lineID"], check["take"], check["kind"])] = check
designParagraphs = (npcFolder / "design.md").read_text(encoding="utf-8")


def player(relativePath, label):
  return (f'<div class="player"><span>{html.escape(label)}</span>'
          f'<audio controls preload="none" src="{html.escape(relativePath)}"></audio></div>')


cards = []
for line in performances["lines"]:
  lineID = line["lineID"]
  pick = picks[lineID]["take"]
  check = heard[(lineID, pick, "designed")]
  others = "".join(player(f"lines/{lineID}_t{take}.wav", f"take {take}") for take in range(1, line["takes"] + 1)
                   if take != pick)
  cards.append(f"""<section class="card">
<h2>{html.escape(lineID)}</h2>
<p class="situation">{html.escape(line['situation'])}</p>
<p class="text">&ldquo;{html.escape(line['spokenText'])}&rdquo;</p>
<p class="direction">performance direction: <em>{html.escape(line['direction'])}</em></p>
<div class="main">{player(f"lines/{lineID}_t{pick}.wav", f"designed (take {pick})")}{player(f"performances/{lineID}_t{pick}.wav", "raw TTS, same take")}</div>
<p class="why">Take {pick}: {html.escape(picks[lineID]['why'])}. Whisper heard: &ldquo;{html.escape(check['heard'])}&rdquo;</p>
<details><summary>other takes</summary>{others}</details>
</section>""")

page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(name)} voice</title>
<style>
:root {{ --background: #f6f4ef; --card: #fffdf8; --text: #1f1f1f; --muted: #6b6b6b; --line: #e2ddd2; --accent: #4a6b3a; }}
@media (prefers-color-scheme: dark) {{ :root {{ --background: #161816; --card: #1f221f; --text: #e8e8e4; --muted: #a0a39c; --line: #343a33; --accent: #9cc584; }} }}
body {{ background: var(--background); color: var(--text); font: 15px/1.5 system-ui, sans-serif; margin: 0 auto; padding: 16px; max-width: 980px; }}
h1 {{ margin-bottom: 4px; }} .card {{ background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 12px 16px; margin: 14px 0; }}
.card h2 {{ margin: 0; font-size: 17px; color: var(--accent); }} .situation, .direction, .why {{ color: var(--muted); margin: 4px 0; }}
.text {{ font-size: 16px; margin: 8px 0; }} .main {{ display: flex; flex-wrap: wrap; gap: 12px; }}
.player {{ display: flex; flex-direction: column; font-size: 12px; color: var(--muted); }} audio {{ width: 300px; max-width: 100%; }}
details {{ margin-top: 6px; }} details .player {{ display: inline-flex; margin-right: 10px; }}
pre {{ white-space: pre-wrap; background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 12px; font: 13px/1.5 system-ui, sans-serif; }}
</style></head><body>
<h1>{html.escape(name)}</h1>
<p>Each line is performed for its situation, then run through the voice design. The design is the same throat, chest, rot and venom in every
line; the performance and the room change with the moment.</p>
{''.join(cards)}
<h2>Design</h2>
<pre>{html.escape(designParagraphs)}</pre>
</body></html>"""
(npcFolder / "review.html").write_text(page, encoding="utf-8")
print("wrote", npcFolder / "review.html")
