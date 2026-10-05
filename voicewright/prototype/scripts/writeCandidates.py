import json
from pathlib import Path

root = Path("S:/Research/voicewright")
research = json.loads((root / "research" / "npcResearch.json").read_text(encoding="utf-8"))
groups = [(group["research"], group["verdict"]) for group in research["fixed"]]
groups.append((research["extras"]["research"], research["extras"]["verdict"]))

proposedCast = ["firionaVie", "trakanon", "dainFrostreaverIV", "fippyDarkpaw", "saryrn", "captainNalot"]
proposedLines = {
  "firionaVie": ["kithicorBegins", "kithicorPortent", "costOfBalance", "geomanticShout", "lanysFailed", "fatherCry",
                 "tofsThanks", "conceptRally", "conceptDreezilTease"],
  "trakanon": ["hailDismissal", "troublesomeNews", "felbaneThanks", "willNotEvade", "lairAwakening", "rotLament",
               "furyRoar", "poisonBark", "deathRattle"],
  "dainFrostreaverIV": ["welcomeChallenge", "tormaxVengeance", "noTankardUnfilled", "weakestHour", "spiesWarning",
                        "conceptHallAggro", "conceptGnomeLaugh", "conceptDeath"],
  "fippyDarkpaw": ["homelandShout", "solitude", "thatLush", "finalGrave", "scalpsAndTeeth", "gateTriumph", "dyingYelp",
                   "guardFear"],
  "saryrn": ["sorrowsongSing", "filthChallenge", "weakenedState", "impossibleBegone", "dyingMinions", "conceptWelcome",
             "conceptMarrGrief", "conceptBark"],
  "captainNalot": ["hailInsult", "noBoat", "wereMean", "beNice", "whatMap", "conceptBloodmaw", "conceptRealShip",
                   "conceptBark"],
}
conceptFixes = {
  "trakanon.lairAwakening": "Another thief crawls down into Sebilis. Look well upon me. The Iksar gave me this rot, and I have outlived their empire.",
  "trakanon.rotLament": "My scales fall away like leaves, and still this heart will not be still. The Ring of Scale has forgotten me. Veeshan has forgotten me.",
  "trakanon.furyRoar": "Sebilis is mine! You think your trinkets will finish what an empire could not?",
  "fippyDarkpaw.gateTriumph": "Grrr-hah! Past the gate! I am past the gate! Run, pinkskins, run! The Darkpaw are inside Qeynos!",
  "fippyDarkpaw.dyingYelp": "Not... again. I... will... be back.",
  "fippyDarkpaw.guardFear": "So many guards. Why always so many guards? I am not afraid. I am... thinking.",
  "fippyDarkpaw.blackburrowGrief": "In Blackburrow the pups ask where their fathers went. I tell them: to the gates of Qeynos. I do not tell them the rest.",
  "saryrn.conceptMarrGrief": "I was a wife once. He knelt to Mithaniel Marr every dawn, and every night I listened for his lies. Pain is the only thing that has never lied to me.",
  "kingTormax.conceptAxe": "My grandfather's axe sits heavy in my hand. Some nights it hums, as though it still remembers the taste of dragon, and wants more.",
}
droppedConcepts = {
  "firionaVie.conceptDrained": "too close to her real Tower of Frozen Shadow tells",
  "firionaVie.conceptKelethinPraise": "Kithicor ended in catastrophe; a proud victory speech contradicts it",
}


def verdictsFor(verdict):
  lineVerdicts, profileIssues, conceptIssues = {}, {}, {}
  for npcVerdict in (verdict or {}).get("npcVerdicts", []):
    for lineVerdict in npcVerdict["lineVerdicts"]:
      lineVerdicts[lineVerdict["lineID"]] = lineVerdict
    profileIssues.setdefault(npcVerdict["npcID"], []).extend(npcVerdict["profileIssues"])
    for issue in npcVerdict["conceptIssues"]:
      conceptIssues.setdefault(issue["lineID"], []).append(issue)
  return lineVerdicts, profileIssues, conceptIssues


def shortID(npcID, lineID):
  return lineID[len(npcID) + 1:] if lineID.startswith(npcID + ".") else lineID


out = ["# voicewright: NPC candidates and lines", "",
       "Research output for the proofs of concept. Real lines were found by research agents and each was checked word for "
       "word against its source by a separate checker (verdicts below). Script concepts are original lines written in "
       "each NPC's voice to fill emotional and length gaps. Raw notes with every excerpt: `sources\\<npcID>.md`; "
       "full data: `research\\npcResearch.json`.", "",
       "Marks: **POC** = proposed for the proof of concept; \u2714 confirmed; \u270e corrected (the corrected source text is shown); "
       "\u2718 refuted; ? unverified.", ""]
cast = {}
for npcs, verdict in groups:
  lineVerdicts, profileIssues, conceptIssues = verdictsFor(verdict)
  for npc in npcs:
    cast[npc["npcID"]] = (npc, lineVerdicts, profileIssues.get(npc["npcID"], []), conceptIssues)
ordered = proposedCast + [npcID for npcID in cast if npcID not in proposedCast]
marks = {"confirmed": "\u2714", "corrected": "\u270e", "refuted": "\u2718", "unverified": "?"}
for npcID in ordered:
  npc, lineVerdicts, profileIssues, conceptIssues = cast[npcID]
  status = "proposed cast" if npcID in proposedCast else "alternate"
  chosen = set(proposedLines.get(npcID, []))
  out += [f"## {npc['name']} ({status})", "", f"*{npc['title']}*", "",
          f"- **Who:** {npc['race']}; {npc['sex']}; {npc['apparentAge']}",
          f"- **Role:** {npc['role']}", f"- **Where:** {npc['zone']}", f"- **Appears:** {npc['expansions']}", "",
          npc["description"], "", f"**Personality.** {npc['personality']}", "",
          f"**Voice.** {npc['voiceProfile']}", "", f"**Design prompt.** `{npc['designPrompt']}`", "",
          f"**Elsewhere.** {npc['otherMedia']}", "", f"**Gaps.** {npc['gaps']}", "", "### Real lines", "",
          "| | ID | Type | Emotion | Line | Context | Source |", "|---|---|---|---|---|---|---|"]
  for line in npc["lines"]:
    lineID = shortID(npcID, line["lineID"])
    lineVerdict = lineVerdicts.get(line["lineID"], {"verdict": "unverified", "correctedText": ""})
    text = line["spokenText"]
    if lineVerdict.get("correctedText"):
      text = f"{text}<br>\u270e source: {lineVerdict['correctedText']}"
    flag = ("**POC** " if lineID in chosen else "") + marks[lineVerdict["verdict"]]
    out.append(f"| {flag} | {lineID} | {line['speechType']} | {line['emotion']} | {text} | {line['context']} | "
               f"{line['sourceURL']} ({line['sourceDetail']}) |".replace("\n", " "))
  out += ["", "### Script concepts", "", "| | ID | Emotion | Direction | Line | Purpose |", "|---|---|---|---|---|---|"]
  for concept in npc["scriptConcepts"]:
    lineID = shortID(npcID, concept["lineID"])
    text = conceptFixes.get(concept["lineID"], concept["text"])
    note = ""
    if concept["lineID"] in conceptFixes:
      note = "<br>(revised after review: " + "; ".join(i["issue"][:160] for i in conceptIssues.get(concept["lineID"], [])) + ")"
    if concept["lineID"] in droppedConcepts:
      note = f"<br>(dropped: {droppedConcepts[concept['lineID']]})"
    flag = "**POC**" if lineID in chosen else ""
    out.append(f"| {flag} | {lineID} | {concept['emotion']} | {concept['direction']} | {text}{note} | {concept['purpose']} |"
               .replace("\n", " "))
  out += ["", "### Pronunciations", "", "| Term | Respelling | Note |", "|---|---|---|"]
  out += [f"| {p['term']} | {p['respelling']} | {p['note']} |".replace("\n", " ") for p in npc["pronunciations"]]
  if profileIssues:
    out += ["", "### Checker corrections to the profile", ""]
    out += [f"- **{issue['field']}:** {issue['issue']} \u2192 {issue['correction']}".replace("\n", " ") for issue in profileIssues]
  out.append("")
out += ["## Considered and passed over", ""]
out += [f"- **{c['name']}:** {c['reason']}" for c in research["extras"]["considered"]]
if __name__ == "__main__":
  (root / "CANDIDATES.md").write_text("\n".join(out) + "\n", encoding="utf-8")
  print("wrote", root / "CANDIDATES.md")
