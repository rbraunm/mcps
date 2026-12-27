"""A check of the cut with its findings sorted: what is wrong, what is worth a look, and what follows from the edit."""
from editSurface import past
from videoEdit import timelineChecks

faults, toLookAt, expected = "faults", "toLookAt", "expected"
mostOfAKind = 10


def found(project, timeline, cut, first, end):
  """[(which of the three, kind, text)] of a stretch of a cut, and how far the check went."""
  told, facts = [], timelineChecks.checkTimeline(project, cut, first, end, None)
  add = lambda sort, kind, text, frames=None, shot=None: told.append((sort, kind, {"text": text, **({} if shot is None else {"shot": shot}),
    **({} if frames is None else {"frames": frames})}))
  mattes = {matte: entry.shot for entry in cut.entries for matte in entry.matteShots}
  fading = {entry.shot for entry in cut.entries if timelineChecks.isKeyed(entry.opacity)}
  for problem in facts["mediaProblems"]:
    add(faults, "media", problem["problem"])
  for problem in facts["sourceProblems"]:
    add(faults if problem["isActive"] else toLookAt, "source", problem["problem"], shot=problem["shot"])
  for shown in facts["nested"]:
    for problem in shown["problems"]:
      add(faults, "nested", f"in {shown['timeline']}: {problem['problem']}", shot=shown["shot"])
  for output in facts["outputs"]:
    for text in output["textProblems"]:
      add(faults, "outputText", f"{output['output']}: {text}")
    for frames in output["framesReachingBeyondTheFrame"]:
      add(toLookAt, "outputBlack", f"the window of {output['output']} reaches beyond the frame: black there", frames)
    if output["mostPixelsOfTheOutputPerPixelOfTheFrame"] > 1.5:
      add(toLookAt, "outputEnlarged", f"{output['output']} enlarges the frame {output['mostPixelsOfTheOutputPerPixelOfTheFrame']} times at most")
    for lost in output["trackedOutsideTheWindow"]:
      add(toLookAt, "outOfTheWindow", f"what the track {lost['motion']} follows leaves the window of {output['output']}", lost["framesOutsideTheWindow"], lost["shot"])
  for title in facts["titles"]:
    if title.get("reachesFrameEdge"):
      add(faults, "titleCutOff", f"the title {title['text'][:40]!r} reaches the frame's edge", shot=title["shot"])
    if title.get("problem"):
      add(faults, "title", title["problem"], shot=title["shot"])
    for output in title.get("outputs", []):
      if output["reachesFrameEdge"]:
        add(faults, "titleCutOff", f"the title {title['text'][:40]!r} reaches the edge of {output['output']}", shot=title["shot"])
  for part in facts["unpainted"]:
    add(faults, "unpainted", f"the camera looks past the {' and '.join(part['edges'])} edge of the painting: nothing is painted there", part["frames"], part["shot"])
  for gap in facts["gaps"]:
    add(toLookAt, "gap", f"{gap['frames']} frames without a shot, black", [gap["firstFrame"], gap["lastFrame"]])
  for part in facts["hidden"]:
    under = part["under"]
    add(toLookAt if part["framesHidden"] == part["frames"] else expected, "hidden", f"{part['framesHidden']} of its {part['frames']} frames lie under "
      f"shot {', '.join(str(shot) for shot in dict.fromkeys(cover['shot'] for cover in under))}", [under[0]["firstFrame"], under[-1]["lastFrame"]], part["shot"])
  for part in facts["unseen"]:
    isMatte = part["shot"] in mattes
    isFade = part["why"] == "opacity" and part["shot"] in fading and not part["wholeShot"]
    add(expected if isMatte or isFade else toLookAt, "unseen", f"nothing of it reaches a pixel ({part['why']})", part["frames"][0], part["shot"])
  for flag in facts["flaggedFrames"]:
    add(toLookAt, "flaggedInTheClip", f"{flag['source']}: {flag['kind']} on its frames {flag['sourceFrames']}", flag["cutFrames"], flag["shot"])
  for join in facts["doubledJoins"]:
    add(toLookAt, "doubledJoin", f"{join['doubledFrames']} frames play twice at this cut (mendJoin)", [join["cutFrame"], join["cutFrame"]], join["to"])
  for part in facts["outsideUsableRanges"]:
    if part["shot"] not in mattes:
      add(toLookAt, "outsideUsableRange", f"shows {part['source']} from {part['shows'][0]} to {part['shows'][1]}, beyond what was called usable", shot=part["shot"])
  for transition in facts["transitions"]:
    if transition["flaggedInHandles"] or transition["shorterShots"] or transition.get("framesShowingOneSourceFrameOnBothSides"):
      add(toLookAt, "transition", "; ".join([*(["its handles reach frames the analysis marked"] if transition["flaggedInHandles"] else []),
        *([f"longer than shot {transition['shorterShots']}"] if transition["shorterShots"] else []),
        *(["shows one source frame on both sides"] if transition.get("framesShowingOneSourceFrameOnBothSides") else [])]),
        [transition["firstFrame"], transition["lastFrame"]], transition["shot"])
  sound = facts["sound"]
  if "problem" in sound:
    add(faults, "sound", sound["problem"])
  for frames in sound["framesOverFullScale"] if cut.loudness is None else ():
    add(faults, "clipping", "the mix goes beyond full scale", frames)
  for heard in sound["shots"]:
    if "silent" in heard:
      add(toLookAt, "silent", f"makes no sound: {heard['silent']}", shot=heard["shot"])
  for problem in sound["problems"]:
    add(faults if problem["isActive"] else toLookAt, "sound", problem["problem"], shot=problem["shot"])
  for kind, text in (("keyframesOutsideTheirShot", "keyframes before or after their shot shape it"), ("conform", "a source of another rate, size or shape than the timeline"),
      ("blendedOntoBlack", "the lowest layer blends with black"), ("retimed", "a shot at another speed than 1")):
    for part in facts[kind]:
      add(expected, kind, text, shot=part.get("shot"))
  unknown = [*([f"{len(facts['sourcesNotAnalysed'])} clips were not analysed: {facts['sourcesNotAnalysed'][:8]}"] if facts["sourcesNotAnalysed"] else []),
    "how it moves and how it sounds: nothing here watched or listened"]
  return told, unknown, facts


def withoutFrames(said):
  return {name: value for name, value in said.items() if name != "frames"}


def sortedFindings(project, timeline, cut, first, end, sinceEdit):
  told, unknown, facts = found(project, timeline, cut, first, end)
  if sinceEdit is not None:
    before = past.timelineAt(project.folder, sinceEdit, timeline)
    known = [] if before is None else [(kind, withoutFrames(said)) for _, kind, said in found(project, timeline, before, None, None)[0]]
    told = [(sort, kind, said) for sort, kind, said in told if (kind, withoutFrames(said)) not in known]
  answer, counts = {"timeline": timeline, "frames": [facts["firstFrame"], facts["lastFrame"]], "shots": len(cut.entries)}, {}
  for sort in (faults, toLookAt):
    kinds = {}
    for held, kind, said in told:
      if held == sort:
        kinds.setdefault(kind, []).append(said)
    answer[sort] = {kind: {"count": len(these), "first": these[:mostOfAKind]} if len(these) > mostOfAKind else these for kind, these in kinds.items()}
  for held, kind, _ in told:
    if held == expected:
      counts[kind] = counts.get(kind, 0) + 1
  return {**answer, **({"since": sinceEdit} if sinceEdit is not None else {}), "expected": counts, "notAssessed": unknown}
