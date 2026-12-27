"""reviewCut: a whole cut looked at, listened to and held together, and what of it is worth a look, by how sure and how
serious: certain faults, likely faults, things to look at, matters of taste, and what cannot be known from any
measurement, which is said every time.

It calls nothing good. A measure that finds no fault has found that it finds none; the first line says so. What a
review found is kept with the project, each finding under the state of the pictures or sound it was found in, so the
next review can say which are gone, which are new, and which stand on pictures that have changed since."""
import difflib
import json
import os

from videoEdit import earAccount, eyeAccount, eyeAndEar, timelineChecks
from videoEdit.evidence import Finding, Line, act, answered, certain, clock, likely, taste, toLookAt
from videoEdit.exactTime import formatTime
from videoEdit.modelRunner import whatIsMissing
from videoEdit.perceivedMedia import SeenCut
from videoEdit.projectFiles import ProjectError, makingDerived, reviewFolder, unfinished

longestReviewed = 900
answerLimit = 15000
unknowable = ("whether it moves anyone, is funny, frightens or bores", "whether the rhythm feels right: a cut off the beat can be the best one in the piece",
  "whether faces express what is meant and whether a performance is true", "whether the story is understood by someone who sees it once",
  "whether voice, music and effects sound pleasant, and whether a sung line is sung well", "whether what stands out was meant")
kindOrder = (certain, likely, toLookAt, taste)
severalOf = {certain: "certain faults", likely: "likely faults", toLookAt: "things to look at", taste: "matters of taste"}


def timelineFindings(subject):
  """What the timeline's own checks say that a viewer would meet: frames no shot covers, media that is not there, joins on
  which a picture plays twice, and titles that a render cannot draw or that leave the frame."""
  parts, start = [], 0
  while start is not None:
    parts.append(timelineChecks.checkTimeline(subject.context, subject.timeline, start))
    start = parts[-1].get("nextFirstFrame")
  told = {name: [one for part in parts for one in part[name]] for name in ("gaps", "doubledJoins", "sourceProblems", "mediaProblems")}
  point = lambda **more: Finding(**{"method": "timeline", "sureness": "certain: from the timeline itself", "isA": act, "kind": certain, **more})
  for gap in told["gaps"]:
    yield point(found="gap", text=f"no shot covers frames {gap['firstFrame']} to {gap['lastFrame']}: black", weight=62, first=gap["firstFrame"], end=gap["lastFrame"] + 1,
      kind=likely if gap["firstFrame"] == 0 or gap["lastFrame"] == subject.count - 1 else certain)
  for join in told["doubledJoins"]:
    frame = join["cutFrame"]
    yield point(found="doubledJoin", text=f"at frame {frame} a picture plays twice: the later shot starts with {join['doubledFrames']} frame(s) the earlier one ended on (mendJoin mends it)",
      weight=64, first=max(0, frame - 1), end=min(subject.count, frame + 1), kind=likely)
  for text in dict.fromkeys(problem["problem"] for problem in [*told["sourceProblems"], *told["mediaProblems"]]):
    yield point(found="mediaProblem", text=text, weight=99)


def titlesReadBack(seen):
  """Of a cut, whether each title is read back as it is written: a text no recognizer reads, a viewer may not either."""
  subject = seen.subject
  if not isinstance(subject, SeenCut) or seen.texts is None:
    return
  for track in subject.timeline.tracks:
    for entry in track.entries:
      take = entry.activeTake
      if not take.isTitle or entry.end <= seen.measures.first or entry.start >= seen.measures.end:
        continue
      written = " ".join(take.title.text.split())
      if sum(letter.isalnum() for letter in written) < 2:
        continue
      read = " ".join(run.text for run in sorted((run for run in seen.texts if run.first < entry.end and run.end > entry.start), key=lambda run: run.box[1]))
      share = 0.0 if not read else sum(block.size for block in difflib.SequenceMatcher(None, plain(written), plain(read), autojunk=False).get_matching_blocks()) / len(plain(written))
      if share < 0.8:
        yield Finding(found="titleNotRead", text=f"the title \"{written[:60]}\" (shot {entry.shot}) is read back as \"{read[:60]}\"" if read else f"the title \"{written[:60]}\" (shot {entry.shot}) "
          "is not read by the recognizer at all", weight=58, method="read", sureness=f"{100 * share:.0f}% of its letters were read", isA=act, kind=likely, first=entry.start, end=entry.end,
          shownBy=((entry.start + entry.end) // 2,))


def gathered(findings, shots):
  """The findings with those that are only to be looked at gathered, one a kind and shot: the strongest, saying how many
  more there are and on which frames."""
  kept, groups = [], {}
  for finding in findings:
    shot = next((shot.name for shot in shots if finding.first is not None and shot.first <= finding.first < shot.end), None)
    if finding.kind == toLookAt and shot is not None:
      groups.setdefault((finding.found, shot), []).append(finding)
    else:
      kept.append(finding)
  for (_, shot), ones in groups.items():
    ones.sort(key=lambda one: -one.weight)
    first = ones[0]
    if len(ones) > 1:
      more = ", ".join(str(one.first) for one in sorted(ones[1:7], key=lambda one: one.first))
      first.text += f"; {len(ones) - 1} more of the kind in shot {shot}, from frame {more}"
    kept.append(first)
  return kept


def plain(text):
  return "".join(letter for letter in text.lower() if letter.isalnum())


def recordPath(subject):
  folder = reviewFolder(subject.context.folder, "perception", "".join(letter if letter.isalnum() or letter in "-_" else "-" for letter in subject.name))
  return os.path.join(folder, "findings.json")


def againstLastReview(subject, findings):
  """What became of the last review's findings, in a line, and this one's kept in their place: a finding of last time is
  still there, gone, or, where the frames it was found on have changed, stale and judged anew."""
  path, now = recordPath(subject), [finding.told(subject) for finding in findings if finding.isA == act]
  before = None
  if os.path.exists(path):
    with open(path, encoding="utf-8") as record:
      before = json.load(record)
  with makingDerived(subject.context.folder), unfinished(path) as partial, open(partial, "w", encoding="utf-8") as record:
    json.dump(now, record, ensure_ascii=False, indent=1)
  if before is None:
    return "this is the first review kept of it"
  same = lambda one, other: one["found"] == other["found"] and one["text"] == other["text"]
  gone = [old for old in before if not any(same(old, new) for new in now)]
  new = [one for one in now if not any(same(old, one) for old in before)]
  touched = 0
  for old in before:
    if "frames" in old:
      first, end = old["frames"]["start"], old["frames"]["endExclusive"]
      touched += end > subject.count or subject.stateOf(first, end) != old["state"]
    elif "seconds" in old:
      touched += subject.soundState() != old["state"]
  return (f"against the last review: {len(now) - len(new)} findings are still there, {len(gone)} are gone, {len(new)} are new; {touched} of the last "
    f"{len(before)} stood on pictures or sound that have changed since" + ("" if not gone else ". Gone: " + "; ".join(old["text"][:90] for old in gone[:4])))


def reviewCut(subject, start, end):
  """The answer of the tool reviewCut."""
  if not subject.hasPicture:
    raise ProjectError(f"{subject.name} is sound without a picture; listen tells what is wrong with a sound")
  begin, stop = subject.span(start, end)
  if stop - begin > longestReviewed:
    raise ProjectError(f"a review takes at most {longestReviewed} seconds at once, got {formatTime(stop - begin)}; give start and end")
  first, last = subject.stretch(start, end)
  asks = whatIsMissing(subject.tools) is None
  seen = eyeAccount.sight(subject, first, last, asks)
  findings, used = eyeAccount.eyeFindingsOf(seen), ["flow", "corners", *(["found", "read", "remakes"] if asks else [])]
  lines, tag = [], f"{first:06d}-{last:06d}"
  ear = earAccount.hearing(subject, asks) if subject.hasSound else None
  name = f"review-{tag}"
  pictures = []
  if ear is not None and ear.heard.loudness is not None:
    together = eyeAndEar.togetherOf(seen, ear)
    findings += [*earAccount.earFindingsOf(ear, float(begin), float(stop)), *eyeAndEar.togetherFindings(seen, ear, together)]
    pictures.append({**eyeAndEar.scorePicture(seen, ear, together, f"score-{tag}"), "why": "the whole at one look: read a problem's time here against what else happens then"})
    lines += [Line(text, importance) for text, importance in eyeAndEar.togetherLines(together)]
    lines.append(Line(f"it sounds at {earAccount.loudnessWords(ear)}; {earAccount.countWords(ear.music())}", 6.2))
    used += ["levels", "faults", "music", *(["parts", "words"] if asks else []), "together", "mouths"]
  elif not subject.hasSound or ear.heard.loudness is None:
    lines.append(Line("it is silent", 7.0))
  if isinstance(subject, SeenCut):
    findings += [finding for finding in timelineFindings(subject) if finding.first is None or finding.first < last and finding.end > first]
    used.append("timeline")
  findings += titlesReadBack(seen)
  findings = gathered(findings, seen.shots)
  toAct = [finding for finding in findings if finding.isA == act]
  counts = {kind: sum(finding.kind == kind for finding in toAct) for kind in kindOrder}
  head = [Line(f"{clock(begin)} to {clock(stop)}, {eyeAccount.paceWords(seen)}", 9.6),
    Line("found: " + ", ".join(f"{count} {kind if count == 1 else severalOf[kind]}" for kind, count in counts.items())
      + ". What is not listed was not found by these measures; that is no word on how good it is", 9.5), Line(againstLastReview(subject, findings), 8.5)]
  rank = {kind: 400 - 100 * place for place, kind in enumerate(kindOrder)}
  listed = []
  for finding in toAct:
    finding.weight += rank[finding.kind]
    listed.append(finding)
  pictures += eyeAccount.watchPictures(seen, list(zip(seen.shots, seen.told)), "whole", f"{clock(begin)} to {clock(stop)}", tag)
  ways = {**eyeAccount.ways, **earAccount.ways, **eyeAndEar.ways, "timeline": "checkTimeline"}
  return answered(subject, "whole", [*head, *lines], listed, pictures, eyeAccount.limitsOf(seen).split("; not judged")[0] + ("; no sound" if ear is None else "; every sample of the sound"),
    {name: ways[name] for name in used}, limit=answerLimit, cannotBeKnown=list(unknowable), counts=counts,
    stretch={"start": formatTime(begin), "endExclusive": formatTime(stop), "frames": {"start": first, "endExclusive": last}})
