"""findMoments: moments of the logged footage and sound by a description in words, by a picture, or by what is said.

Every clip has an index of its own, kept on this machine by its content: a description of its picture once every
indexStep seconds and at least three times, one of its sound every second, and the words said in it. A search asks the
index and no clip; a clip without an index is given one when it is first searched, so the first search of a library
takes as long as looking through it, and is done a clip at a time: what a call has no time for is counted, and the
next call goes on.

Each moment has how well it fits, and each way of searching has a measure of its own for that, with a line from which a
fit means something (`fits`): on a library of drawn footage descriptions of what was there reached 0.105 to 0.156 and
descriptions of what was not at most 0.092. Where nothing reaches the line, the answer says that it is likely not
there."""
import dataclasses
import difflib
import re
import time

import numpy

from videoEdit import earAccount, earParts, earWords, eyePictures, sourceLibrary
from videoEdit.drawing import Pen, captioned, headed, ink, kept, quiet, series, tiled, turned
from videoEdit.evidence import Line, clock, sizeOf
from videoEdit.exactTime import parseTime
from videoEdit.modelRunner import modelOf, models, requireModels, runner
from videoEdit.perceivedMedia import Kept, subjectOf
from videoEdit.projectFiles import ProjectError

finderRule = 2
indexStep = 1.0
kinds = ("picture", "sound", "words")
# From where a moment fits what was asked: the cosine of picture and words, that of two pictures, the likelihood of a
# sound, the share of the words said.
fits = {"picture": 0.10, "like": 0.88, "sound": 0.5, "words": 0.6}
longestIndexing = 240
mostFound = 24
answerLimit = 6000


@dataclasses.dataclass
class Moment:
  source: str
  time: float
  score: float
  said: str = ""


def pictureIndex(subject, held):
  """(frames, an embedding of each) of a clip's picture."""
  step = max(1, round(float(subject.frameRate) * indexStep))
  frames = sorted({*range(min(step // 2, subject.count - 1), subject.count, step), 0, subject.count // 2, subject.count - 1})

  def make():
    size = subject.scaled(384)
    found = []
    for place in range(0, len(frames), 64):
      part = frames[place:place + 64]
      pictures = subject.pictures(part, size)
      found.append(runner.run(subject.tools, "look", pictures=[pictures[frame] for frame in part], texts=[])[0])
    return {"signs": numpy.concatenate(found).astype(numpy.float16)}, {}
  arrays, _ = held.get("finder", {"rule": finderRule, "model": models["look"]["revision"], "frames": [len(frames), step], **subject.keyOf(0, subject.count)}, make)
  return frames, arrays["signs"].astype(numpy.float32)


def soundIndex(subject, held):
  """An embedding of each second of a clip's sound."""
  def make():
    seconds, *_ = runner.run(subject.tools, "hearAlike", samples=earWords.forModels(subject.sound(), 48000), descriptions=[])
    return {"signs": seconds.astype(numpy.float16)}, {}
  arrays, _ = held.get("finder", {"rule": finderRule, "model": models["hear"]["revision"], "sound": subject.soundKey}, make)
  return arrays["signs"].astype(numpy.float32)


def wordIndex(subject, held):
  """The lines said in a clip."""
  parts = earParts.partsOf(subject, held)
  if not earParts.whenThere(parts.heard("voice"), earAccount.earMeasures.heardBy(subject, held)):
    return []
  return earWords.writtenDown(subject, held, "voice", lambda: parts.samples["voice"], None)


def likeThis(context, like):
  """The embedding of the picture named as "source" (a still) or "source@seconds"."""
  name, _, at = like.partition("@")
  subject = subjectOf(context, source=name)
  if not subject.hasPicture:
    raise ProjectError(f"{name} is sound without a picture, so nothing can be found that looks like it")
  moment = parseTime(at) if at else 0
  if not 0 <= moment < max(subject.duration, 1 if subject.count == 1 else 0):
    raise ProjectError(f"the time {at} is outside {name}")
  frame = subject.frameAt(moment)
  return name, runner.run(context.tools, "look", pictures=[subject.pictures([frame], subject.scaled(384))[frame]], texts=[])[0][0]


def requireAsked(context, words, like, among, sources, most):
  if (words is None) == (like is None):
    raise ProjectError("say what to find by exactly one of words, a description or what is said, and like, a source or \"source@seconds\" whose picture it is to look like")
  if words is not None and not (words.strip() and len(words) <= 300):
    raise ProjectError("words are a description of 1 to 300 characters, such as \"a red car at night\"")
  if among not in kinds:
    raise ProjectError(f"among is one of {list(kinds)}, got {among!r:.40}")
  if like is not None and among != "picture":
    raise ProjectError("like finds by a picture, so among has to be picture")
  if not 1 <= most <= mostFound:
    raise ProjectError(f"most is 1 to {mostFound}, got {most}")
  logged = sourceLibrary.loggedNames(context.folder)
  names = logged if sources is None else list(dict.fromkeys(sources))
  if missing := [name for name in names if name not in logged]:
    raise ProjectError(f"no source named {missing[0]!r:.80} is logged")
  if not names:
    raise ProjectError("no source is logged in this project, so there is nothing to search")
  return names


def findMoments(context, words, like, among, sources, most):
  """The answer of the tool findMoments."""
  names = requireAsked(context, words, like, among, sources, most)
  requireModels(context.tools, "finding moments by what is in them")
  held, begun, scores, places, waiting = Kept(context.tools), time.monotonic(), {}, {}, []
  asked = None
  if like is not None:
    itself, asked = likeThis(context, like)
  elif among == "picture":
    # The model was trained on whole captions; a bare thing is put into one.
    asked = runner.run(context.tools, "look", pictures=[], texts=[words, f"a photo of {words}", f"a picture showing {words}"])[1]
  elif among == "sound":
    _, asked, scale, shift = runner.run(context.tools, "hearAlike", samples=numpy.zeros(48000, numpy.float32), descriptions=[words])
  said = {}
  for name in names:
    entry = context.source(name)
    if (among == "picture" and entry.measured.video is None) or (among != "picture" and entry.measured.audio is None):
      continue
    if time.monotonic() - begun > longestIndexing:
      waiting.append(name)
      continue
    subject = subjectOf(context, source=name)
    if among == "picture":
      frames, signs = pictureIndex(subject, held)
      places[name], scores[name] = [float(subject.timeOf(frame)) for frame in frames], signs @ asked if like is not None else (signs @ asked.T).max(1)
    elif among == "sound":
      signs = soundIndex(subject, held)
      places[name], scores[name] = [float(place) for place in range(len(signs))], 1 / (1 + numpy.exp(-(signs @ asked[0] * scale + shift)))
    else:
      lines = wordIndex(subject, held)
      places[name] = [line["start"] for line in lines]
      said[name] = [line["text"] for line in lines]
      scores[name] = numpy.array([saidAlike(words, line["text"]) for line in lines])
  if not places:
    raise ProjectError(f"no source searched has {'a picture' if among == 'picture' else 'sound'}" + (f"; {len(waiting)} wait for the next call" if waiting else ""))
  line = fits["like" if like is not None else among]
  found = chosen(scores, places, said, most, line if among == "words" else None)
  if like is not None:
    found = [moment for moment in found if not (moment.source == itself and "@" in like and abs(moment.time - float(parseTime(like.partition("@")[2]))) < 0.5)]
  return told(context, words or f"looks like {like}", among, found, line, sum(len(one) for one in places.values()), len(places), waiting)


def saidAlike(asked, line):
  """How much of what was asked is in a line, in its order: 1 for all of it."""
  plain = lambda text: re.sub(r"[^\w ]", " ", text.lower()).split()
  asked, line = plain(asked), plain(line)
  same = sum(block.size for block in difflib.SequenceMatcher(None, asked, line, autojunk=False).get_matching_blocks())
  return same / max(1, len(asked))


def chosen(ranked, places, said, most, least):
  """The best moments, no two of one source within two seconds."""
  every = sorted(((float(score), name, place) for name, values in ranked.items() for place, score in enumerate(values)), reverse=True)
  found = []
  for score, name, place in every:
    if len(found) == most or (least is not None and score < least):
      break
    moment = places[name][place]
    if all(other.source != name or abs(other.time - moment) >= 2.0 for other in found):
      found.append(Moment(name, moment, score, said[name][place] if said else ""))
  return found


def told(context, asked, among, found, line, looked, clips, waiting):
  lines = []
  if not found or found[0].score < line:
    lines.append("it is likely not there" + (": what follows comes nearest and does not reach the line from which a fit means something" if found else ""))
  for moment in found:
    unit = f"{100 * moment.score:.0f}% of the words" if among == "words" else f"fits by {moment.score:.2f} (it means something from {line:g})"
    lines.append(f"{moment.source} at {clock(moment.time)}: {unit}" + (f", \"{moment.said}\"" if moment.said else ""))
  pictures = []
  shown = [moment for moment in found if context.source(moment.source).measured.video is not None][:12]
  if shown:
    pen, tiles = Pen(context.tools), []
    for moment in shown:
      subject = subjectOf(context, source=moment.source)
      frame = subject.frameAt(parseTime(f"{moment.time:.3f}"))
      picture = subject.pictures([frame], eyePictures.tileSize(subject, 300))[frame]
      tiles.append(captioned(pen, turned(picture), [moment.source, f"{clock(moment.time)}  {moment.score:.2f}"], [ink, series[3] if moment.score >= line else quiet]))
    subject = subjectOf(context, source=shown[0].source)
    subject.name = "library"
    name = "found-" + (re.sub(r"[^a-z0-9]+", "-", asked.lower()).strip("-")[:60] or "asked")
    pictures.append({"file": kept(context, subject, name, headed(pen, tiled(tiles, 4), f"found for: {asked}")), "shows": "the moments found, the best first",
      "why": "whether it is what was meant is for an eye"})
  answer = {"asked": asked, "among": among, "account": lines, "moments": [{"source": moment.source, "seconds": f"{moment.time:.3f}", "fits": round(moment.score, 3)} for moment in found],
    "pictures": pictures, "limits": f"{looked} moments of {clips} sources looked at, {'one a second' if among != 'words' else 'every line that was written down'}"
      + (f"; {len(waiting)} sources wait for their index: call again to go on" if waiting else ""),
    "madeWith": {among: modelOf({"picture": "look", "sound": "hear", "words": "transcribe"}[among])}, "characters": {"most": answerLimit}, **({"waiting": waiting[:20]} if waiting else {})}
  while sizeOf(answer) > answerLimit and len(answer["moments"]) > 1:
    answer["moments"].pop()
    answer["account"].pop()
    answer["leftOut"] = answer.get("leftOut", 0) + 1
  return answer
