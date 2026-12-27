"""One drawing that is slid, turned or scaled through the picture unchanged: how cut-out animation moves its parts, where
an animator draws them anew.

Every slideStep seconds the parts of the picture that go as one piece are found: of what can be followed and does not go
with the camera, the similarity (a move, a turn, a scale) that most of it follows, then the next, up to mostParts. A
part is followed on as long as its first look, carried by that movement, still lies on it line for line (`sameDrawing`,
the correlation of the two once both are laid over each other as well as they go). A figure that is drawn anew loses its
first look within a few drawings; a part that is only moved keeps it however far it goes."""
import cv2
import numpy
from scipy import ndimage

from videoEdit.eyeMeasures import Follower, cameraOf, eyeSide, gradientOf, similarity
from videoEdit.perceivedMedia import grey

slidesRule = 3
slideStep = 1 / 6
mostParts = 5
# The least of a part, in percent of the picture that can be followed in it, and what a point may lie off its movement.
leastPart, offReach = 0.4, 0.7
sameDrawing = 0.9
# What a slide comes to at least, for as many seconds: percent of the width, percent of size, degrees.
leastSlide, leastScale, leastTurn, leastSeconds = 1.5, 3.0, 2.0, 0.6


def carried(matrix, other):
  """The movement that is one and then the other, both 2 by 3 about the picture's middle."""
  return numpy.hstack([other[:, :2] @ matrix[:, :2], (other[:, :2] @ matrix[:, 2] + other[:, 2])[:, None]])


def aboutCorner(matrix, middle):
  """A movement about the picture's middle as one of its pixels, for OpenCV."""
  return numpy.hstack([matrix[:, :2], (matrix[:, 2] + middle - matrix[:, :2] @ middle)[:, None]]).astype(numpy.float32)


still = numpy.array([[1.0, 0, 0], [0, 1.0, 0]])


def partsBetween(follower, earlier, later):
  """[(mask of the earlier frame, movement into the later)] of what goes as one piece and not with the camera."""
  way, believed = follower.between(later, earlier)
  camera, (_, reach, _) = cameraOf(follower, way, believed)
  # A thing on an empty ground is followed as if it were the camera; the camera's move reaches the picture's rim.
  if camera is None or reach < 0.3:
    camera = still
  height, width = believed.shape
  middle = numpy.array([(width - 1) / 2, (height - 1) / 2])
  rows, columns = numpy.nonzero(believed[::2, ::2])
  rows, columns = rows * 2, columns * 2
  here = numpy.stack([columns, rows], 1) - middle
  there = here + way[rows, columns]
  free = numpy.hypot(*(here @ camera[:, :2].T + camera[:, 2] - there).T) > offReach
  parts, least = [], leastPart / 100 * width * height / 4
  for _ in range(mostParts):
    if free.sum() < least:
      break
    cv2.setRNGSeed(1)
    matrix, inside = cv2.estimateAffinePartial2D(here[free], there[free], method=cv2.RANSAC, ransacReprojThreshold=offReach, maxIters=400, confidence=0.99, refineIters=0)
    if matrix is None:
      break
    chosen = numpy.flatnonzero(free)[inside.ravel().astype(bool)]
    plane = numpy.zeros((height, width), numpy.uint8)
    plane[rows[chosen], columns[chosen]] = 1
    near = cv2.dilate(plane, numpy.ones((9, 9), numpy.uint8))
    labels, count = ndimage.label(near)
    sizes = ndimage.sum_labels(plane, labels, range(1, count + 1)) if count else []
    if not count or max(sizes) < least:
      free[chosen] = False
      if len(chosen) < least:
        break
      continue
    mask = labels == int(numpy.argmax(sizes)) + 1
    held = chosen[mask[rows[chosen], columns[chosen]]]
    parts.append((mask, similarity(here[held], there[held]), camera))
    free[chosen] = False
  return parts


def likeness(first, now, mask, matrix):
  """How well a part's first look lies on a frame once it is carried there: the correlation, with the movement made exact where it has to be."""
  height, width = mask.shape
  middle = numpy.array([(width - 1) / 2, (height - 1) / 2])
  start = aboutCorner(matrix, middle)
  best = laidOver(first, now, mask, start)
  if best > 0.97:
    return best
  try:
    _, exact = cv2.findTransformECC(first, now, start.copy(), cv2.MOTION_AFFINE, (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 1e-4), mask.astype(numpy.uint8) * 255, 3)
  except cv2.error:
    return best
  return max(best, laidOver(first, now, mask, exact))


def laidOver(first, now, mask, matrix):
  height, width = mask.shape
  laid = cv2.warpAffine(now, matrix, (width, height), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_CONSTANT, borderValue=numpy.nan)
  seen = mask & ~numpy.isnan(laid)
  if seen.sum() < 0.6 * mask.sum():
    return -1.0
  one, other = first[seen] - first[seen].mean(), laid[seen] - laid[seen].mean()
  return float((one * other).sum() / max(1e-6, numpy.sqrt((one ** 2).sum() * (other ** 2).sum())))


def looksOf(pixels):
  """A frame as its lines: grey, with what is broad taken off and what is finer than a pixel."""
  level = cv2.GaussianBlur(grey(pixels).astype(numpy.float32), (0, 0), 0.8)
  return level - cv2.GaussianBlur(level, (0, 0), 6)


def slidesOf(subject, kept, shot):
  """The parts of a shot that are one drawing moved, the longest way first: {"first", "last", "box" at the start in percent,
  "endBox", "right", "down" in percent of the width, "scale" in percent, "turn" in degrees, "positions": in how many places it
  was seen, "same": the least correlation with its first look}."""
  rate = float(subject.frameRate)
  step = max(1, round(rate * slideStep))
  frames = list(range(shot.clearFirst, shot.clearEnd, step))
  if len(frames) < 4:
    return []

  def make():
    return {}, {"slides": slidesIn(subject, frames, rate)}
  _, told = kept.get("slides", {"rule": slidesRule, "step": step, "from": 0, **subject.keyOf(shot.clearFirst, shot.clearEnd)}, make)
  return [{**one, "first": one["first"] + shot.clearFirst, "last": one["last"] + shot.clearFirst} for one in told["slides"]]


def slidesIn(subject, frames, rate):
  size = subject.scaled(eyeSide)
  follower, middle = Follower(size), numpy.array([(size[0] - 1) / 2, (size[1] - 1) / 2])
  wanted, held, before = set(frames), [], None
  tracks, done = [], []
  for frame, pixels in subject.pixels(frames[0], frames[-1] + 1, size):
    if frame not in wanted:
      continue
    level = grey(pixels)
    look = looksOf(pixels)
    if before is not None:
      parts = partsBetween(follower, before[1], level)
      going, used = [], set()
      for track in tracks:
        height, width = level.shape
        now = cv2.warpAffine(track["mask"].astype(numpy.uint8), aboutCorner(track["way"], middle), (width, height)) > 0
        shares = [(numpy.count_nonzero(now & part[0]) / max(1, min(now.sum(), part[0].sum())), place) for place, part in enumerate(parts)]
        share, place = max(shares, default=(0, None))
        move, camera = (parts[place][1], parts[place][2]) if share > 0.5 else (still, still)
        way = carried(track["way"], move)
        same = likeness(track["look"], look, track["mask"], way)
        if same < sameDrawing:
          done.append(track)
          continue
        apart = carried(track["apart"], numpy.hstack([move[:, :2] @ numpy.linalg.inv(camera[:, :2]), (move[:, 2] - camera[:, 2])[:, None]]))
        isMoved = float(numpy.hypot(*(move[:, 2] - camera[:, 2]))) > 0.5 or abs(numpy.hypot(*move[:, 0]) - numpy.hypot(*camera[:, 0])) > 0.002
        track.update(way=way, apart=apart, last=frame, same=min(track["same"], same), positions=track["positions"] + isMoved, moved=frame if isMoved else track["moved"])
        if share > 0.5:
          used.add(place)
        going.append(track)
      for place, (mask, move, camera) in enumerate(parts):
        if place not in used:
          same = likeness(before[2], look, mask, move)
          if same >= sameDrawing:
            going.append({"first": before[0], "last": frame, "moved": frame, "mask": mask, "look": before[2], "way": move, "same": same, "positions": 2,
              "apart": numpy.hstack([move[:, :2] @ numpy.linalg.inv(camera[:, :2]), (move[:, 2] - camera[:, 2])[:, None]])})
      tracks = going
    before = (frame, level, look)
  found = []
  for track in done + tracks:
    rows, columns = numpy.nonzero(track["mask"])
    centre = numpy.array([columns.mean(), rows.mean()]) - middle
    goes, onFrame = ((way[:, :2] @ centre + way[:, 2] - centre) * 100 / size[0] for way in (track["apart"], track["way"]))
    scale, turn = 100 * (numpy.hypot(*track["apart"][:, 0]) - 1), numpy.degrees(numpy.arctan2(track["apart"][1, 0], track["apart"][0, 0]))
    if (track["moved"] - track["first"]) / rate < leastSeconds or track["positions"] < 4:
      continue
    # What stands still in the frame while the camera moves is laid over the picture, as a title is.
    if numpy.hypot(*onFrame) + 50 * abs(numpy.hypot(*track["way"][:, 0]) - 1) < 0.35 * (numpy.hypot(*goes) + abs(scale) / 2):
      continue
    if numpy.hypot(*goes) < leastSlide and abs(scale) < leastScale and abs(turn) < leastTurn:
      continue
    box = [100 * columns.min() / size[0], 100 * rows.min() / size[1], 100 * (columns.max() + 1) / size[0], 100 * (rows.max() + 1) / size[1]]
    found.append({"first": int(track["first"] - frames[0]), "last": int(track["moved"] - frames[0]), "box": [float(side) for side in box], "right": float(goes[0]), "down": float(goes[1]),
      "scale": float(scale), "turn": float(turn), "positions": int(track["positions"]), "same": float(track["same"]), "area": float(100 * track["mask"].mean())})
  return sorted(found, key=lambda one: -wayOf(one))


def wayOf(one):
  """How much a part was moved, turned and scaled, as one number to order by."""
  return float(numpy.hypot(one["right"], one["down"])) + abs(one["scale"]) / 2 + abs(one["turn"]) / 2
