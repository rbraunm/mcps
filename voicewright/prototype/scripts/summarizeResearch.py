import json
import sys
from pathlib import Path

output = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
result = output["result"]
Path("S:/Research/voicewright/research/npcResearch.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
groups = [(group["research"], group["verdict"]) for group in result["fixed"]] + [(result["extras"]["research"], result["extras"]["verdict"])]
for research, verdict in groups:
  verdicts = {}
  for npcVerdict in (verdict or {}).get("npcVerdicts", []):
    for lineVerdict in npcVerdict["lineVerdicts"]:
      verdicts[lineVerdict["lineID"]] = lineVerdict
  for npc in research:
    print(f"\n=== {npc['npcID']} | {npc['name']} | {npc['race']} {npc['sex']} | {npc['apparentAge']}")
    print("ROLE:", npc["role"][:300])
    print("VOICE:", npc["designPrompt"])
    print("GAPS:", npc["gaps"][:400])
    for line in npc["lines"]:
      lineVerdict = verdicts.get(line["lineID"], {})
      print(f"  [{lineVerdict.get('verdict', 'NONE')}] {line['lineID']} ({line['speechType']}; {line['emotion']}) {line['spokenText'][:260]}")
      if lineVerdict.get("correctedText"):
        print(f"      CORRECTED: {lineVerdict['correctedText'][:260]}")
    for concept in npc["scriptConcepts"]:
      print(f"  [concept] {concept['lineID']} ({concept['emotion']} / {concept['direction']}) {concept['text'][:220]}")
  for npcVerdict in (verdict or {}).get("npcVerdicts", []):
    for issue in npcVerdict["profileIssues"]:
      print(f"  PROFILE {npcVerdict['npcID']}: {issue['field']}: {issue['issue'][:200]} -> {issue['correction'][:200]}")
    for issue in npcVerdict["conceptIssues"]:
      print(f"  CONCEPT {npcVerdict['npcID']}: {issue['lineID']}: {issue['issue'][:200]}")
print("\nCONSIDERED:")
for considered in result["extras"].get("considered", []):
  print(f"  {considered['name']}: {considered['reason'][:160]}")
