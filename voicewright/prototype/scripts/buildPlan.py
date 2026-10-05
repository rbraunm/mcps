import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import writeCandidates

runID = "20261004_voxcpm2"
auditionText = ("Travelers pass through here every day, and most of them never stop to listen. "
                "Sit a while, and I will tell you what I have seen in all my years.")
picks = {
  "firionaVie": [("kithicorPortent", "sudden terror, voice rising, breathless"),
                 ("costOfBalance", "quiet grief, soft and slow")],
  "trakanon": [("willNotEvade", "predatory menace, low and cold"),
               ("lairAwakening", "cold gloating, slow and cavernous")],
  "dainFrostreaverIV": [("welcomeChallenge", "regal warmth, measured, grave at the end"),
                        ("conceptHallAggro", "sudden roaring fury")],
  "fippyDarkpaw": [("homelandShout", "furious barking battle shout, comic bravado"),
                   ("solitude", "startled, defensive, wounded")],
  "saryrn": [("sorrowsongSing", "cruel, playful amusement, unhurried"),
             ("impossibleBegone", "shocked disbelief turning to fury")],
  "captainNalot": [("hailInsult", "mocking glee, cackling pirate bluster"),
                   ("beNice", "deflated, sheepish, hesitant")],
  "kingTormax": [("dismissLesser", "booming contemptuous threat"),
                 ("madnessWakes", "dazed, wounded bewilderment, slow")],
  "sirLucanDLere": [("alayleTraitor", "silky, amused contempt, sardonic"),
                    ("lostMessageFury", "disbelief rising to a roar")],
  "ladyShae": [("pancakes", "catty amusement, deadpan"),
               ("teirDalWhisper", "frightened urgent whisper")],
}

npcs = []
for npcID, lineChoices in picks.items():
  npc, _, _, _ = writeCandidates.cast[npcID]
  available = {}
  for line in npc["lines"]:
    available[writeCandidates.shortID(npcID, line["lineID"])] = {
      "kind": "real", "displayText": line["text"], "spokenText": line["spokenText"], "context": line["context"],
      "emotion": line["emotion"]}
  for concept in npc["scriptConcepts"]:
    text = writeCandidates.conceptFixes.get(concept["lineID"], concept["text"])
    available[writeCandidates.shortID(npcID, concept["lineID"])] = {
      "kind": "new", "displayText": text, "spokenText": text, "context": concept["context"], "emotion": concept["emotion"]}
  lines = [{"lineID": lineID, "direction": direction, **available[lineID]} for lineID, direction in lineChoices]
  npcs.append({"npcID": npcID, "name": npc["name"], "designPrompt": npc["designPrompt"], "lines": lines})

plan = {"runID": runID, "auditionText": auditionText, "candidates": 3, "takes": 2, "npcs": npcs}
planPath = writeCandidates.root / "test-set" / f"{runID}.json"
planPath.parent.mkdir(exist_ok=True)
planPath.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
print("wrote", planPath, sum(len(n["lines"]) for n in npcs), "lines")
