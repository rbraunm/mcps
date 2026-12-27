"""The film played from its stages: inkwright plays every planned shot as a small film, played/<slot>.mp4 of the folder its stages lie in, with
what its eye does beside it (<slot>.json); here they are joined to the song as the plan lays them, and the whole is looked at as
nobody would choose to: a third of a second apart from the first frame to the last, how much of each slot stands still, how even it moves."""
import dataclasses
import json
import os
import re
import subprocess

import cv2
import numpy

from videoEdit import shotPlan, songMap
from videoEdit.projectFiles import ProjectError

playedFolder, cuesFile = "played", "cues.json"
changesPerSecond = 12
mostlyFlat = 0.93
sheetColumns, tileSize, sheetTiles = 8, (240, 135), 96
beside = (300, 169)
text = lambda picture, said, spot, size=0.42, colour=(0, 255, 255): cv2.putText(picture, said, spot, 0, size, colour, 1, cv2.LINE_AA)


def writeCues(projectFolder, timeline, folder):
  """What is sung in each slot on which of its frames, and its beats, for the stages to name them by."""
  song, rate = songMap.loadSong(projectFolder), timeline.frameRate
  words = [(word, span[0]) for line in song.lyrics or () if line.words for word, span in zip(line.text.split(), line.words)]
  beats, told = song.beatMap.beats if song.beatMap else [], {}
  for _, entry in shotPlan.slots(timeline):
    inside = lambda time: entry.start <= int(time * rate) < entry.start + entry.length
    told[entry.plan.name] = {"length": entry.length, "words": [[word, int(time * rate) - entry.start] for word, time in words if inside(time)],
      "beats": [int(time * rate) - entry.start for time in beats if inside(time)]}
  with open(os.path.join(folder, cuesFile), "w", encoding="utf-8", newline="\n") as file:
    json.dump({"shots": told}, file, ensure_ascii=False, indent=1)
  return {"cues": os.path.join(folder, cuesFile), "slots": len(told)}


def filesOf(played, slots):
  """The played films of each slot in turn: its own, and after it those whose names no slot has, as 5.4 after 5.3; 5.3b is another staging of
  5.3 and stays out."""
  names = sorted((file[:-4] for file in os.listdir(played) if file.endswith(".mp4")), key=inOrder)
  held, last, strays = {}, None, []
  for name in names:
    if name in slots:
      held[name], last = [name], name
    elif last is not None and not name[-1].isalpha():
      held[last].append(name)
      strays.append(name)
  return held, strays


def inOrder(name):
  """2 before 10, and numbers after letters."""
  return [(1, "", int(part)) if part.isdigit() else (0, part, 0) for part in re.findall(r"\d+|[^\d.]+", name)]


def framesOf(path):
  film = cv2.VideoCapture(path)
  while (read := film.read())[0]:
    yield read[1]
  film.release()


class Watched:
  """What the film does at every twelfth of a second: is it cut, does nothing change, does it only slide, or is something moved in it."""

  def __init__(self):
    self.before, self.kinds, self.changed, self.flat = None, [], [], []

  def look(self, picture):
    grey = cv2.GaussianBlur(cv2.resize(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), (320, 180), interpolation=cv2.INTER_AREA), (0, 0), 1).astype(numpy.float32)
    # Eight levels of each colour: how much of the picture is of one of them, and what that is.
    small = cv2.resize(picture, (160, 90), interpolation=cv2.INTER_NEAREST).reshape(-1, 3) // 32
    names, counts = numpy.unique(small @ (64, 8, 1), return_counts=True)
    most = int(names[counts.argmax()])
    self.flat.append((float(counts.max()) / len(small), "black" if most == 0 else "white" if most == 511 else "one colour"))
    kind, changed = "first", 0.0
    if self.before is not None:
      changed = float((numpy.abs(grey - self.before) > 7).mean())
      spread = [cv2.calcHist([held.astype(numpy.uint8)], [0], None, [32], [0, 256]) for held in (self.before, grey)]
      if changed > 0.45 and cv2.compareHist(*spread, cv2.HISTCMP_CORREL) < 0.75 or changed > 0.75:
        kind = "cut"
      elif changed < 0.004:
        kind = "still"
      else:
        kind = "slides" if self.slides(grey) else "moves"
    self.before = grey
    self.kinds.append(kind)
    self.changed.append(changed)

  def slides(self, grey):
    before, now = self.before.astype(numpy.uint8), grey.astype(numpy.uint8)
    points = cv2.goodFeaturesToTrack(before, 200, 0.01, 6)
    if points is None or len(points) <= 25:
      return False
    there, found, _ = cv2.calcOpticalFlowPyrLK(before, now, points, None)
    found = found.ravel() == 1
    if found.sum() <= 20:
      return False
    _, inside = cv2.estimateAffinePartial2D(points[found], there[found], ransacReprojThreshold=0.6)
    return inside is not None and inside.mean() > 0.8 and numpy.abs(there[found] - points[found]).mean() > 0.12


@dataclasses.dataclass
class Piece:
  """A stretch of the film: a slot in a version of it, its films, how many of their frames are passed over, where it lies and how long."""
  slot: str
  files: list
  skipped: int
  start: int
  length: int
  whole: int


def piecesOf(entries, played, versions, first, end):
  """The slots between two frames of the film, once for each version, one version after the other. A version holds only what is unlike in it."""
  pieces, at = {}, 0
  usual, strays = filesOf(played, entries)
  for version in versions:
    folder = os.path.join(played, version) if version else played
    if not os.path.isdir(folder):
      raise ProjectError(f"{folder} is not there: inkwright's playStages makes it")
    own = filesOf(folder, entries)[0] if version else usual
    for slot, entry in entries.items():
      start, stop = max(entry.start, first), min(entry.start + entry.length, end)
      if start < stop:
        files = [os.path.join(folder, name) for name in own[slot]] if slot in own else [os.path.join(played, name) for name in usual.get(slot, [])]
        pieces[f"{slot}, {version}" if version else slot] = Piece(slot, files, start - entry.start, at, stop - start, entry.length)
        at += stop - start
  return pieces, strays


def joined(context, name, folder, into, concepts=None, start=None, end=None, versions=("",)):
  """Joins what is played to one film with the song, and tells and shows what it does. versions: folders in played, "" for the usual one."""
  timeline, played = context.timeline(name), os.path.join(folder, playedFolder)
  entries = {entry.plan.name: entry for _, entry in shotPlan.slots(timeline)}
  if not entries:
    raise ProjectError(f"timeline {name} has no plan")
  if not os.path.isdir(played):
    raise ProjectError(f"{played} is not there: inkwright's playStages makes it")
  _, songFile = songMap.verifiedSong(context.tools, context.roots, context.folder)
  rate, whole = timeline.frameRate, max(entry.start + entry.length for entry in entries.values())
  first, last = 0 if start is None else round(start * rate), whole if end is None else min(round(end * rate), whole)
  if not 0 <= first < last:
    raise ProjectError(f"the film runs from 0 to {float(whole / rate):.2f} seconds")
  pieces, strays = piecesOf(entries, played, versions, first, last)
  refused = [name for name, piece in pieces.items() if any(notesOf(file).get("refused") for file in piece.files)]
  if refused:
    into = f"{os.path.splitext(into)[0]}, NOT WHOLE.mp4"
  size, every = sizeOf(pieces), int(rate) // changesPerSecond
  watched, tiles, middles, wrong = Watched(), [], {}, []
  os.makedirs(os.path.dirname(into), exist_ok=True)
  again = range(len(versions))
  sound = f"[1:a]asplit={len(versions)}{''.join(f'[s{index}]' for index in again)};" + "".join(
    f"[s{index}]atrim={float(first / rate):.4f}:{float(last / rate):.4f},asetpts=PTS-STARTPTS[t{index}];" for index in again) + "".join(f"[t{index}]" for index in again) + f"concat=n={len(versions)}:v=0:a=1[a]"
  writer = subprocess.Popen([context.tools.ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}", "-r", str(rate), "-i", "-", "-i", songFile,
    "-filter_complex", sound, "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
    "-movflags", "+faststart", "-shortest", into], stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
  black, at = numpy.zeros((size[1], size[0], 3), numpy.uint8), 0
  try:
    for name, piece in pieces.items():
      pictures, held, given = (picture for file in piece.files for picture in framesOf(f"{file}.mp4")), black, 0
      for frame in range(piece.skipped + piece.length):
        picture = next(pictures, None)
        given, held = given + (picture is not None), held if picture is None else fitted(picture, size)
        if frame < piece.skipped:
          continue
        writer.stdin.write(held.tobytes())
        if at % every == 0:
          watched.look(held)
        if at % int(rate / 3) == 0:
          tiles.append(tile(held, name if frame < piece.skipped + rate / 3 else "", at / float(rate)))
        if frame == piece.skipped + piece.length // 2:
          middles[name] = held
        at += 1
      more = sum(1 for _ in pictures) if piece.skipped + piece.length == piece.whole else 0
      if not piece.files:
        wrong.append(f"{name} is not played and stays black")
      elif given < piece.skipped + piece.length or more:
        wrong.append(f"{name} is played {given + more} frames long, its slot has {piece.whole}: {'its last picture is held' if given < piece.whole else 'the rest is cut off'}")
  except OSError:
    pass
  _, errors = writer.communicate()
  if writer.returncode:
    raise ProjectError(f"ffmpeg could not write the film: {errors.decode(errors='replace').strip()[-400:]}")
  stem = os.path.splitext(into)[0]
  numbers = numbersOf(pieces, watched, every)
  return {**({"NOT WHOLE, refused": refused} if refused else {}), "film": into, "strips": sheets(tiles, f"{stem}, strips"), "movement": lineOf(watched, pieces, every, f"{stem}, movement.png"),
    **({"besideConcepts": besideConcepts(middles, concepts, f"{stem}, beside the concepts")} if concepts else {}),
    "whole": {kind: round(100 * watched.kinds.count(kind) / len(watched.kinds)) for kind in ("still", "slides", "moves", "cut")},
    **({"nothingToSee": empty} if (empty := emptyIn(pieces, watched, every)) else {}), "weakest": weakest(numbers), "slots": numbers, **({"wrong": wrong} if wrong else {}),
    **({"playedWithoutSlot": strays} if strays else {})}


def sizeOf(pieces):
  first = next((file for piece in pieces.values() for file in piece.files), None)
  if first is None:
    raise ProjectError("nothing of this is played")
  picture = next(framesOf(f"{first}.mp4"))
  return picture.shape[1], picture.shape[0]


def fitted(picture, size):
  return picture if picture.shape[1::-1] == size else cv2.resize(picture, size, interpolation=cv2.INTER_AREA)


def tile(picture, slot, seconds):
  small = cv2.resize(picture, tileSize, interpolation=cv2.INTER_AREA)
  text(small, f"{int(seconds // 60)}:{seconds % 60:04.1f}", (4, 129))
  if slot:
    cv2.rectangle(small, (0, 0), (12 + 9 * len(slot), 18), (0, 0, 0), -1)
    text(small, slot, (5, 14), 0.5, (255, 255, 255))
  return small


def sheets(tiles, stem):
  paths = []
  for start in range(0, len(tiles), sheetTiles):
    part = tiles[start:start + sheetTiles]
    part += [numpy.zeros_like(part[0])] * (-len(part) % sheetColumns)
    paths.append(written(f"{stem} {start // sheetTiles + 1}.jpg", numpy.vstack([numpy.hstack(part[row:row + sheetColumns]) for row in range(0, len(part), sheetColumns)])))
  return paths


def written(path, picture):
  done, content = cv2.imencode(os.path.splitext(path)[1], picture)
  if not done:
    raise ProjectError(f"{path} could not be written")
  with open(path, "wb") as file:
    file.write(content.tobytes())
  return path


def numbersOf(pieces, watched, every):
  """For each piece: what share of it stands still, how many seconds at the longest, and in what share of it the eye moves."""
  told = {}
  for slot, entry in pieces.items():
    first, end = -(-entry.start // every), -(-(entry.start + entry.length) // every)
    kinds, longest, run = watched.kinds[first:end], 0, 0
    # Its first look is held against the slot before, which is a cut and not a movement of its own.
    for kind in kinds[1:]:
      run = run + 1 if kind == "still" else 0
      longest = max(longest, run)
    told[slot] = {"still": round(100 * kinds[1:].count("still") / max(1, len(kinds) - 1)), "longestStill": round(longest / changesPerSecond, 1)}
    steps = [step for file in entry.files for step in notesOf(file).get("eyeMoves", [])]
    if steps:
      told[slot]["eyeMoves"] = round(100 * sum(step > 0.002 for step in steps) / max(1, len(steps)))
  return told


def emptyIn(pieces, watched, every):
  """Where one flat colour fills the picture for half a second or more: the eye is in or behind something, or nothing is there."""
  told = []
  for slot, entry in pieces.items():
    first, end, run = -(-entry.start // every), -(-(entry.start + entry.length) // every), 0
    for index in range(first, end + 1):
      if index < min(end, len(watched.flat)) and watched.flat[index][0] > mostlyFlat:
        run += 1
        continue
      if run >= changesPerSecond / 2:
        since = index - run
        told.append(f"{slot} from {max(0, since * every - entry.start)} on, {run / changesPerSecond:.1f} s: {watched.flat[since][1]}")
      run = 0
  return told


def notesOf(file):
  """What the playing noted of a film; one that was brought from elsewhere has no notes."""
  path = f"{file}.json"
  if not os.path.isfile(path):
    return {}
  with open(path, encoding="utf-8") as file:
    return json.load(file)


def weakest(slots):
  """The two in which least happens: most of them stands still, and longest."""
  return sorted(slots, key=lambda slot: (-slots[slot]["still"], -slots[slot]["longestStill"]))[:2]


def lineOf(watched, pieces, every, path):
  """The film from left to right in three rows: how much of the picture changes at each moment, still stretches red, cuts and slots marked."""
  across, high, rows = 1500, 190, 3
  changed = numpy.array([0 if kind == "cut" else much for kind, much in zip(watched.kinds, watched.changed)])
  picture, part = numpy.full((rows * (high + 34), across, 3), 24, numpy.uint8), -(-len(changed) // rows)
  for row in range(rows):
    foot = row * (high + 34) + high
    for index in range(row * part, min((row + 1) * part, len(changed))):
      left, right = (int((place - row * part) * across / part) for place in (index, index + 1))
      if watched.kinds[index] == "still":
        cv2.rectangle(picture, (left, foot), (right, foot + 6), (60, 60, 230), -1)
      cv2.rectangle(picture, (left, foot - int(min(1, changed[index] / 0.6) * (high - 24))), (right, foot), (210, 170, 90), -1)
    for slot, entry in pieces.items():
      start = -(-entry.start // every)
      if row * part <= start < (row + 1) * part:
        left = int((start - row * part) * across / part)
        cv2.line(picture, (left, foot - high + 4), (left, foot + 6), (110, 110, 110), 1)
        text(picture, slot, (left + 2, foot + 22), 0.38, (230, 230, 230))
  return written(path, picture)


def besideConcepts(middles, concepts, stem):
  """The middle frame of each slot with the pictures that hold for it under it."""
  with open(concepts, encoding="utf-8") as file:
    held, cells = json.load(file), []
  for name, picture in middles.items():
    pictures = [cv2.imdecode(numpy.fromfile(path, numpy.uint8), cv2.IMREAD_COLOR) for path in held.get(name.partition(",")[0], [])]
    if pictures:
      under = numpy.hstack([placedIn(each, (beside[0] // len(pictures), beside[1])) for each in pictures])
      under = numpy.hstack([under, numpy.zeros((beside[1], beside[0] - under.shape[1], 3), numpy.uint8)])
      cells.append(text(numpy.vstack([placedIn(picture, beside), under, numpy.zeros((8, beside[0], 3), numpy.uint8)]), name, (5, 16), 0.5))
  paths, across, down = [], 6, 3
  for start in range(0, len(cells), across * down):
    part = cells[start:start + across * down]
    part += [numpy.zeros_like(part[0])] * (-len(part) % across)
    paths.append(written(f"{stem} {start // (across * down) + 1}.jpg", numpy.vstack([numpy.hstack(part[row:row + across]) for row in range(0, len(part), across)])))
  return paths


def placedIn(picture, size):
  """The whole picture in the middle of a room."""
  share = min(size[0] / picture.shape[1], size[1] / picture.shape[0])
  small, room = cv2.resize(picture, None, fx=share, fy=share, interpolation=cv2.INTER_AREA), numpy.zeros((size[1], size[0], 3), numpy.uint8)
  top, left = (size[1] - small.shape[0]) // 2, (size[0] - small.shape[1]) // 2
  room[top:top + small.shape[0], left:left + small.shape[1]] = small
  return room
