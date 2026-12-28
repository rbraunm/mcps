"""A staged slot as an exposure sheet: everybody whose head is drawn stands in it as that drawing, laid where the stage sees his head, with the
face the stage gives him by each frame. What comes out is an ordinary shot, to be changed like any other."""
import numpy

from artwork.curves import DrawingError
from stage.hanging import between, farthestOff, seenFrom
from stage.playing import Shot
from stage.shots import readCues
from stage.staging import taken

filmFrame = (0, 0, 1920, 1080)
nearest = 0.3
# How far a move may stray from what the stage has before it gets a key of its own: pixels, a share of the size, degrees.
strays = {"x": 0.75, "y": 0.75, "scale": 0.003, "turn": 0.2}
sides = (("the right", "the left"), ("above", "below"), ("behind him", "before him"))


def strongest(face):
  """The word of a face, and how much it trembles."""
  if isinstance(face, str):
    return face, 0.0
  words = {word: share for word, share in face.items() if word != "trembles"}
  if not words:
    raise DrawingError("a face that only trembles has no word")
  return max(words, key=words.get), face.get("trembles", 0.0)


def facesOver(keys):
  """From which frame on each face stands: half way into the time he takes to come to it."""
  told = []
  for index, key in enumerate(keys):
    if index == 0:
      begins = 0
    else:
      over = key.over if key.over is not None else key.at - keys[index - 1].at if key.way == "slow" else min(taken[key.way], key.at - keys[index - 1].at)
      begins = max(told[-1][0] + 1, round(key.at - over / 2))
    word, trembles = strongest(key.face)
    if not told or told[-1][1] != word:
      told.append((begins, word, trembles))
    else:
      told[-1] = (told[-1][0], word, max(told[-1][2], trembles))
  return told


def fewKeys(frames, values, stray):
  """Keys a straight line between which stays within stray of every value."""
  kept, waiting = {0, len(frames) - 1}, [(0, len(frames) - 1)]
  while waiting:
    first, last = waiting.pop()
    if last - first < 2:
      continue
    between = values[first] + (values[last] - values[first]) * (frames[first + 1:last] - frames[first]) / (frames[last] - frames[first])
    off = numpy.abs(values[first + 1:last] - between)
    worst = int(off.argmax())
    if off[worst] > stray:
      kept.add(first + 1 + worst)
      waiting += [(first, first + 1 + worst), (first + 1 + worst, last)]
  return [{"frame": int(frames[index]), "value": round(float(values[index]), 4), "way": "even"} for index in sorted(kept)]


def lightTold(toward):
  """Where the light comes from, in words: x to the picture's right, y up, z away from us."""
  return ", ".join(words[0 if value > 0 else 1] for value, words in zip(toward, sides) if abs(value) > 0.3) or "nowhere in particular"


def headFor(name, person, seen):
  """Of his drawn heads the one that looks most nearly as he is seen through the slot, and on which frames he is seen too far off it."""
  heads = [part for part in person.drawn if part.shows == "head"]
  if not heads:
    return None, []
  off = lambda head: [between(side, rise, head.faces, head.rise) for _, _, _, _, side, rise, _ in seen]
  head = min(heads, key=lambda head: float(numpy.median(off(head))))
  return head, [frame for (frame, *_), away in zip(seen, off(head)) if away > farthestOff]


def runs(frames, every):
  """Frames as stretches: 0 to 12, 30 to 44."""
  told, first = [], None
  for index, frame in enumerate(frames):
    first = frame if first is None else first
    if index + 1 == len(frames) or frames[index + 1] - frame > every:
      told.append(f"{first} to {frame}" if frame > first else str(first))
      first = None
  return ", ".join(told)


def exposed(library, folder, change):
  """The shot of a staged slot as a value, and what is to be told of it."""
  staged = Shot(folder, change.places, change.stage, readCues(folder).shots.get(change.stage))
  played, (_, _, width, height) = staged.played, filmFrame
  frames = sorted({*range(0, staged.length, change.every), staged.length - 1})
  columns, told = [], []
  for name, somebody in played.somebodies.items():
    seen = []
    for frame in frames:
      _, spots, eye = staged.seen(frame)
      (x, y, far), = eye.seen(spots[f"{name}.neck"], width, height)
      if far > nearest:
        seen.append((frame, x, y, eye.focal(height) / far * played.personAt(name, frame).look.face.size, *seenFrom(eye, spots, name)))
    head, off = headFor(name, played.people[name], seen)
    if head is None:
      told.append(f"{name} has no drawn head (people.{somebody.who}.drawn) and is not in the shot")
      continue
    if len(seen) < 2:
      told.append(f"{name} is not before the eye in this slot and is not in the shot")
      continue
    if off:
      told.append(f"{name} is seen more than {farthestOff} degrees off the side his head {head.part} is drawn from ({head.faces:g}) on the frames {runs(off, change.every)}: "
        "he needs a head drawn from there")
    standIns, drawings, trembles = change.standIns.get(name, {}), [], 0.0
    faces = facesOver(played.keys[name])
    absent = sorted({word for _, word, _ in faces if word not in head.says and word not in standIns})
    if absent:
      raise DrawingError(f"{name}'s head {head.part} has no pose for {', '.join(absent)}; its sheet says {', '.join(head.says) or 'nothing yet'}. Draw them and name them "
        f"in people.{somebody.who}.drawn, or say in standIns which word is shown in their place")
    for begins, word, shakes in faces:
      shown = word if word in head.says else standIns[word]
      if shown not in head.says:
        raise DrawingError(f"{name}: {word} is to be shown as {shown}, for which his head {head.part} has no pose either")
      if shown != word:
        told.append(f"{name}: {word} from frame {begins} is shown as {shown}")
      pose = library.pose(head.says[shown])
      drawings.append({"frame": begins, "part": pose.part, "poses": [head.says[shown]], "set": dict(head.set)})
      trembles = max(trembles, shakes)
    at = numpy.array([one[0] for one in seen], float)
    moves = {"x": numpy.array([one[1] for one in seen]), "y": numpy.array([one[2] for one in seen]),
      "scale": numpy.array([one[3] for one in seen]) / head.unitsPerHead, "turn": numpy.array([one[6] for one in seen]) - head.points}
    columns.append({"id": name, "pivot": list(head.joint), "on": 1, "drawings": drawings, "moves": {move: fewKeys(at, values, strays[move] * (values.mean() if move == "scale" else 1))
      for move, values in moves.items()}, **({"palette": head.palette} if head.palette else {}), **({"redrawn": 2} if trembles >= 0.3 else {})})
    if somebody.threads and "threads" not in library.part(head.part).controls:
      told.append(f"{name} has black threads in his eyes in this slot; his head {head.part} has no control threads")
    if not head.said:
      told.append(f"the owner has not yet spoken of {name}'s head {head.part}")
  toward, colour, dark = staged.lightAt(0)
  told.append(f"the light comes from {lightTold(toward)}, {'#%02x%02x%02x' % tuple(int(round(float(value))) for value in numpy.clip(colour * 255, 0, 255))}, dark {dark:g}; "
    "a drawn head keeps the light it was drawn in")
  told.append("bodies, hands, things and the place are not drawn by this")
  shot = {"about": f"slot {change.stage}, exposed from its stage. " + " ".join(f"{line}." for line in told), "frame": list(filmFrame), "length": staged.length,
    **({"ground": change.ground} if change.ground else {}), "columns": columns}
  return shot, told
