"""Motion tracks: where a thing in a logged clip lies on each of the clip's frames, measured with OpenCV.

A motion track belongs to its source (motion/<source>.json), not to a shot: it is a measurement of the clip's own
pixels, like the clip's analysis, so every shot, take and timeline that shows the clip can use it, and no edit of
a shot (a slip, a trim, another speed) changes it. It holds for the content it was measured on: the file states
that content's hash, and tracks of a clip that was logged again from other content are refused.

Coordinates are pixels of the source's upright picture at its display size, x to the right and y down from the top
left corner, a pixel's centre lying half a pixel in, kept to a thousandth of a pixel. The frames a track is
measured on are decoded as every picture of a source is (sourceFrames.provenPixels): each is proven by its
timestamp and by the checksum it was logged with before a pixel of it is used, so a track's frame n is the frame n
that every render proves.

A point track follows the square of `size` pixels about a point, by pyramidal Lucas-Kanade optical flow on the
frames' brightness (the mean of red, green and blue as OpenCV weighs them). A plane track follows the flat thing
inside four corners: up to planeFeatures corner features are found inside them on the start frame, followed the
same way, and a homography is fitted to where they went (RANSAC, planeReach pixels); the corners go with it. Either
is measured `against` the start frame (each frame's place is matched against the start frame's own pixels, from
where the frame before had it: errors do not add up, and a thing that changes its look is lost) or against the
previous frame (each frame against the one before: a thing that turns or changes is followed, and errors add up).

Each frame has an error and a confidence. A point's error is how far, in pixels, the match comes back from where it
started when it is followed back the other way (the forward-backward error); its confidence is how alike the square
about it is to the start frame's square (normalised cross-correlation of their brightness, 1 for alike). A plane's
error is the root mean square distance, in pixels, of its agreeing features from where the fitted homography puts
them; its confidence is the share of the followed features that agree. Against the start frame a plane's picture
is first brought back by the motion found so far, its turn and scale undone, and the start frame's features are
found in that, so a plane that turns and grows is still matched against the start frame's own pixels. A track ends, and says where and why, on
the first frame whose error is above errorLimit, whose confidence is under leastConfidence, where the flow finds
no match, where a point leaves the picture or a plane keeps fewer than fewestFeatures features: it is never carried
on by guessing. From the start frame the clip is followed forwards to lastFrame and backwards to firstFrame.

Following. followMotion writes a track into a shot as ordinary keyframes, one a frame. The track is mapped into the
timeline's frame through the shot that shows the clip (its source frame on each frame of the timeline, the fitted
picture's place and the shot's transform); on the first frame followed the value keeps what it held, and on every
later frame it is moved as the tracked thing moved since: by the point's displacement, or for a plane by the
similarity (a move, a turn and one scale) that best fits its four corners in the least squares sense. A shot's
transform has no corner pin, so a plane's perspective is not carried: the result states how far the corners lie
from the similarity."""
import math
import os
from fractions import Fraction
from typing import Self

import cv2
import numpy
from pydantic import model_validator

from videoEdit import keyframes
from videoEdit.exactTime import ExactRatio, formatTime
from videoEdit.keyframes import Keyframe
from videoEdit.projectFiles import (ProjectError, changeModel, isPlainName, makingDerived, readModel, requirePlainName,
  reviewFolder, unfinished)
from videoEdit.sourceFrames import clipOf, displaySize, provenPixels
from videoEdit.sourceProbe import Identity
from videoEdit.strictModel import StrictModel

motionFolderName = "motion"
kinds = ("point", "plane")
againstChoices = ("start", "previous")
squareSides = (9, 401)
usualSquare = 41
usualErrorLimit = Fraction(1)
usualConfidence = {"point": Fraction(6, 10), "plane": Fraction(1, 2)}
mostTrackedFrames = 20000
# Halvings of the picture a flow without a guess starts from. Each doubles the motion it can find and the part of the
# picture its square takes in: with more, a square of 81 pixels took in a quarter of a 1920 by 1080 frame at the
# top, and what lay around the thing decided where the flow went. A flow from a guess starts at the picture itself.
flowLevels = 2
flowSteps = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 50, 0.001)
planeFeatures = 400
fewestFeatures = 12
planeWindow = 21
planeReach = 2.0
thousandth = Fraction(1, 1000)
lostColour, heldColour = (40, 40, 255), (0, 220, 255)


class TrackedFrame(StrictModel):
  frame: int
  points: list[list[ExactRatio]]
  error: ExactRatio
  confidence: ExactRatio


class Lost(StrictModel):
  frame: int
  reason: str


class MotionTrack(StrictModel):
  """A thing's place on consecutive frames of a clip: one point a frame, or a plane's four corners in the order
  they were given. lostBefore and lostAfter name the frame on which following stopped short of the frames asked
  for, and why."""
  kind: str
  startFrame: int
  size: int | None
  against: str
  errorLimit: ExactRatio
  leastConfidence: ExactRatio
  frames: list[TrackedFrame]
  lostBefore: Lost | None
  lostAfter: Lost | None

  @property
  def first(self):
    return self.frames[0].frame

  @property
  def last(self):
    return self.frames[-1].frame

  def on(self, frame):
    """The tracked frame of a frame of the clip, or None where the track does not reach."""
    return self.frames[frame - self.first] if self.first <= frame <= self.last else None

  @model_validator(mode="after")
  def framesFollowOneAnother(self) -> Self:
    if self.kind not in kinds or self.against not in againstChoices:
      raise ValueError(f"a motion track's kind is one of {list(kinds)} and it is measured against one of "
        f"{list(againstChoices)}, got {self.kind!r} and {self.against!r}")
    if not self.frames or [found.frame for found in self.frames] != list(range(self.first, self.last + 1)):
      raise ValueError("a motion track holds consecutive frames of its clip, at least one")
    if not self.first <= self.startFrame <= self.last or self.first < 0 or len(self.frames) > mostTrackedFrames:
      raise ValueError(f"a motion track holds its start frame, and at most {mostTrackedFrames} frames from 0 on")
    count = 1 if self.kind == "point" else 4
    if any(len(found.points) != count or any(len(point) != 2 for point in found.points) for found in self.frames):
      raise ValueError(f"every frame of a {self.kind} track holds {count} [x, y]")
    if (self.size is None) != (self.kind == "plane"):
      raise ValueError("a point track has the size of the square it follows, and a plane track none")
    return self


class SourceMotion(StrictModel):
  measuredFrom: Identity
  tracks: dict[str, MotionTrack]

  @model_validator(mode="after")
  def namesArePlain(self) -> Self:
    if not all(isPlainName(name) for name in self.tracks):
      raise ValueError(f"a motion track's name is a plain name, got {[name[:100] for name in self.tracks]}")
    return self


def motionPath(projectFolder, source):
  requirePlainName(source, "a source's name")
  return os.path.join(projectFolder, motionFolderName, f"{source}.json")


def tracksOf(context, source):
  """{name: track} of a source's motion tracks; those measured on other content than the source now names are
  refused."""
  path = motionPath(context.folder, source)
  if not os.path.exists(path):
    return {}
  held = readModel(path, SourceMotion)
  if held.measuredFrom != context.source(source).measured.identity:
    raise ProjectError(f"the motion tracks of {source} were measured on other content than the clip now logged under "
      "that name, so they are not of it; track it again (trackMotion)")
  return held.tracks


def trackNamed(context, source, name):
  tracks = tracksOf(context, source)
  if name not in tracks:
    raise ProjectError(f"{source} has no motion track named {name!r:.120}; it has {sorted(tracks)}, and trackMotion "
      "makes one")
  return tracks[name]


def brightness(pixels):
  return cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)


def flow(before, after, points, size, guesses=None):
  """(where points of one picture lie in another, whether each was found): Lucas-Kanade over squares of size
  pixels, pyramidal without guesses and from the guesses where given. Points are [n, 2] in OpenCV's coordinates."""
  given = numpy.ascontiguousarray(points, dtype=numpy.float32).reshape(-1, 1, 2)
  started = None if guesses is None else numpy.ascontiguousarray(guesses, dtype=numpy.float32).reshape(-1, 1, 2).copy()
  found, status, _ = cv2.calcOpticalFlowPyrLK(before, after, given, started, winSize=(size, size),
    maxLevel=flowLevels if guesses is None else 0, criteria=flowSteps,
    flags=0 if guesses is None else cv2.OPTFLOW_USE_INITIAL_FLOW)
  return found.reshape(-1, 2).astype(numpy.float64), status.reshape(-1).astype(bool)


def squareAbout(picture, point, size):
  return cv2.getRectSubPix(picture, (size, size), (float(point[0]), float(point[1])))


def likeness(square, other):
  """The normalised cross-correlation of two squares of brightness; 0 where either is flat."""
  if float(square.std()) == 0 or float(other.std()) == 0:
    return 0.0
  return max(0.0, float(cv2.matchTemplate(square, other, cv2.TM_CCOEFF_NORMED)[0, 0]))


class PointFollower:
  """Follows one point from a start picture; step gives (the point, error, confidence) on the next picture, or the
  reason it is lost there."""

  def __init__(self, picture, point, size, against):
    self.start, self.startPoint, self.size, self.against = picture, numpy.array(point, dtype=numpy.float64), size, against
    self.square = squareAbout(picture, point, size)
    if float(self.square.std()) < 1:
      raise ProjectError(f"the square of {size} pixels about the point holds one flat brightness on the start frame: "
        "there is nothing in it to follow; give a point on something with an edge, or a larger size")
    self.before, self.point = picture, self.startPoint

  def step(self, picture):
    guess, found = flow(self.before, picture, [self.point], self.size)
    if not found[0]:
      return "the flow found no match for the square"
    if self.against == "start":
      place, found = flow(self.start, picture, [self.startPoint], self.size, guess)
      back, returned = flow(picture, self.start, place, self.size, [self.startPoint])
      origin = self.startPoint
    else:
      place = guess
      back, returned = flow(picture, self.before, place, self.size, [self.point])
      origin = self.point
    if not (found[0] and returned[0]):
      return "the flow found no match for the square"
    height, width = picture.shape
    if not (0 <= place[0][0] <= width - 1 and 0 <= place[0][1] <= height - 1):
      return "the point left the picture"
    self.before, self.point = picture, place[0]
    return [place[0]], float(numpy.hypot(*(back[0] - origin))), likeness(squareAbout(picture, place[0], self.size), self.square)


def insideCorners(shape, corners):
  mask = numpy.zeros(shape, dtype=numpy.uint8)
  cv2.fillConvexPoly(mask, numpy.round(numpy.array(corners)).astype(numpy.int32), 255)
  return mask


def featuresIn(picture, corners):
  found = cv2.goodFeaturesToTrack(picture, maxCorners=planeFeatures, qualityLevel=0.01, minDistance=5,
    mask=insideCorners(picture.shape, corners))
  return numpy.zeros((0, 2)) if found is None else found.reshape(-1, 2).astype(numpy.float64)


def throughHomography(homography, points):
  return cv2.perspectiveTransform(numpy.array(points, dtype=numpy.float64).reshape(-1, 1, 2), homography).reshape(-1, 2)


class PlaneFollower:
  """Follows the plane inside four corners of a start picture; step gives (the corners, error, confidence) on the
  next picture, or the reason it is lost there."""

  def __init__(self, picture, corners, against):
    self.start, self.corners, self.against = picture, numpy.array(corners, dtype=numpy.float64), against
    self.features = featuresIn(picture, corners)
    if len(self.features) < fewestFeatures:
      raise ProjectError(f"inside the four corners the start frame has {len(self.features)} places with an edge both "
        f"ways, and a plane is followed by at least {fewestFeatures}: the thing is too flat or too small to follow as "
        "a plane; follow a point of it instead")
    self.before, self.beforeFeatures, self.homography = picture, self.features, numpy.eye(3)

  def matched(self, before, picture, features, guesses):
    """(where features of one picture lie in another, which of them were found and come back to within a pixel of
    where they started when followed the other way)."""
    moved, found = flow(before, picture, features, planeWindow, guesses)
    back, returned = flow(picture, before, moved, planeWindow, features)
    return moved, found & returned & (numpy.hypot(*(back - features).T) <= 1)

  def step(self, picture):
    origin = self.beforeFeatures
    moved, kept = self.matched(self.before, picture, origin, None)
    fitted, agreeing = (None, None) if kept.sum() < 4 else cv2.findHomography(origin[kept], moved[kept], cv2.RANSAC, planeReach)
    if fitted is not None and self.against == "start":
      # The step from the frame before is only the guess. The picture is brought back by it to where the start
      # frame had the plane, turn and scale undone, and the start frame's own features are found in that: what is
      # left to fit is small, and it is fitted against the start frame's pixels, so no error is carried on.
      guess = fitted @ self.homography
      origin = self.features
      undone = cv2.warpPerspective(picture, guess, (picture.shape[1], picture.shape[0]),
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
      moved, kept = self.matched(self.start, undone, origin, None)
      fitted, agreeing = (None, None) if kept.sum() < 4 else cv2.findHomography(origin[kept], moved[kept], cv2.RANSAC, planeReach)
      fitted = None if fitted is None else guess @ fitted
    if fitted is None or agreeing.sum() < fewestFeatures:
      count = 0 if fitted is None else int(agreeing.sum())
      return f"{count} of the plane's features agree on where it went, fewer than {fewestFeatures}"
    agreeing = agreeing.reshape(-1).astype(bool)
    homography = fitted if self.against == "start" else fitted @ self.homography
    residual = numpy.linalg.inv(guess) @ fitted if self.against == "start" else fitted
    apart = numpy.hypot(*(throughHomography(residual, origin[kept][agreeing]) - moved[kept][agreeing]).T)
    corners = throughHomography(homography, self.corners)
    if cv2.contourArea(corners.astype(numpy.float32)) < 16 or not cv2.isContourConvex(corners.astype(numpy.float32)):
      return "the plane's corners folded over or shrank to nothing"
    self.before, self.homography = picture, homography
    if self.against == "start":
      self.beforeFeatures = throughHomography(homography, self.features)
    else:
      self.beforeFeatures = moved[kept][agreeing]
      if len(self.beforeFeatures) < planeFeatures // 2:
        fresh = featuresIn(picture, corners)
        self.beforeFeatures = fresh if len(fresh) > len(self.beforeFeatures) else self.beforeFeatures
    return corners, float(numpy.sqrt(numpy.mean(apart ** 2))), float(agreeing.sum() / len(origin))


def kept(number):
  """A measured number as the file keeps it: to a thousandth."""
  return Fraction(round(float(number) * 1000), 1000)


def tracked(tools, clip, kind, startFrame, points, size, against, errorLimit, leastConfidence, firstFrame, lastFrame):
  """A motion track of a clip, followed from points on its start frame forwards to lastFrame and backwards to
  firstFrame, each way until the frame asked for or the frame on which it is lost."""
  half = numpy.array([0.5, 0.5])
  given = numpy.array([[float(x), float(y)] for x, y in points]) - half
  frames = {startFrame: TrackedFrame(frame=startFrame, points=points, error=Fraction(0), confidence=Fraction(1))}
  lost = {}
  for side, end, step in (("lostAfter", lastFrame, 1), ("lostBefore", firstFrame, -1)):
    follower = None
    for index, pixels in provenPixels(tools, clip, range(startFrame, end + step, step)):
      picture = brightness(pixels)
      if follower is None:
        follower = (PointFollower(picture, given[0], size, against) if kind == "point"
          else PlaneFollower(picture, given, against))
        continue
      found = follower.step(picture)
      if not isinstance(found, str):
        places, error, confidence = found
        if error > errorLimit:
          found = f"its error, {error:.2f} pixels, is above the limit of {formatTime(errorLimit)}"
        elif confidence < leastConfidence:
          found = (f"its confidence, {confidence:.2f}, is under the least of {formatTime(leastConfidence)}: "
            + ("the square no longer looks like the start frame's" if kind == "point"
            else "too few of the features agree on one motion"))
      if isinstance(found, str):
        lost[side] = Lost(frame=index, reason=found)
        break
      frames[index] = TrackedFrame(frame=index, points=[[kept(x), kept(y)] for x, y in numpy.array(places) + half],
        error=kept(error), confidence=kept(confidence))
  return MotionTrack(kind=kind, startFrame=startFrame, size=size if kind == "point" else None, against=against,
    errorLimit=errorLimit, leastConfidence=leastConfidence, frames=[frames[index] for index in sorted(frames)],
    lostBefore=lost.get("lostBefore"), lostAfter=lost.get("lostAfter"))


def requireStart(clip, kind, frame, point, corners, size):
  """The points a track starts from, checked: a point, or a plane's four corners, inside the clip's picture."""
  width, height = displaySize(clip.video)
  if not 0 <= frame < clip.frameTimes.count:
    raise ProjectError(f"frame {frame} is outside {clip.name}, which has frames 0 to {clip.frameTimes.count - 1}")
  if kind not in kinds:
    raise ProjectError(f"a motion track's kind is one of {list(kinds)}, got {kind!r:.60}")
  given = [point] if kind == "point" else corners
  if (point is None) == (kind == "point") or (corners is None) == (kind == "plane") or any(len(pair) != 2 for pair in given) or (
      kind == "plane" and len(given) != 4):
    raise ProjectError("a point track starts from point, [x, y], and a plane track from corners, four of [x, y] going "
      "round the plane, in pixels of the source's picture (grabSourceFrame with grid shows them)")
  if any(not (0 <= x <= width and 0 <= y <= height) for x, y in given):
    raise ProjectError(f"a track starts inside the picture of {clip.name}, which is {width} by {height}, got "
      f"{[[formatTime(x)[:20], formatTime(y)[:20]] for x, y in given]}")
  if kind == "point" and (not squareSides[0] <= size <= squareSides[1] or size % 2 == 0):
    raise ProjectError(f"the square followed about a point has an odd side of {squareSides[0]} to {squareSides[1]} "
      f"pixels, got {size}")
  if kind == "plane":
    quad = numpy.array([[float(x), float(y)] for x, y in given], dtype=numpy.float32)
    if not cv2.isContourConvex(quad) or cv2.contourArea(quad) < 256:
      raise ProjectError("a plane's four corners go round a convex shape of at least 256 square pixels")
  return given


def trackMotion(context, source, name, kind, frame, point, corners, size, against, errorLimit, leastConfidence,
    firstFrame, lastFrame):
  """Measures a motion track of a source and keeps it under a name, in place of one of that name."""
  requirePlainName(name, "a motion track's name")
  clip = clipOf(context.tools, context.roots, context.folder, source)
  given = requireStart(clip, kind, frame, point, corners, size)
  if against not in againstChoices:
    raise ProjectError(f"a track is measured against one of {list(againstChoices)}, got {against!r:.60}")
  errorLimit = usualErrorLimit if errorLimit is None else errorLimit
  leastConfidence = usualConfidence[kind] if leastConfidence is None else leastConfidence
  if not 0 < errorLimit <= 100 or not 0 <= leastConfidence <= 1:
    raise ProjectError("a track's errorLimit is above 0 and at most 100 pixels and its leastConfidence from 0 to 1, got "
      f"{formatTime(errorLimit)[:40]} and {formatTime(leastConfidence)[:40]}")
  first, last = 0 if firstFrame is None else firstFrame, clip.frameTimes.count - 1 if lastFrame is None else lastFrame
  if not 0 <= first <= frame <= last < clip.frameTimes.count or last + 1 - first > mostTrackedFrames:
    raise ProjectError(f"a track is followed from firstFrame to lastFrame, frames of the clip (0 to "
      f"{clip.frameTimes.count - 1}) with its start frame {frame} among them, at most {mostTrackedFrames}; got {first} to "
      f"{last}")
  track = tracked(context.tools, clip, kind, frame, [[kept(x), kept(y)] for x, y in given], size, against, errorLimit,
    leastConfidence, first, last)
  identity = context.source(source).measured.identity

  def changed(held):
    tracks = {} if held is None or held.measuredFrom != identity else dict(held.tracks)
    return SourceMotion(measuredFrom=identity, tracks={**tracks, name: track})
  os.makedirs(os.path.join(context.folder, motionFolderName), exist_ok=True)
  changeModel(context.folder, motionPath(context.folder, source), SourceMotion, changed)
  return track


def removeMotion(context, source, name):
  trackNamed(context, source, name)
  changeModel(context.folder, motionPath(context.folder, source), SourceMotion,
    lambda held: SourceMotion(measuredFrom=held.measuredFrom,
      tracks={other: track for other, track in held.tracks.items() if other != name}))


def described(name, track):
  """A track for a result, in short: where it runs, where it was lost, its worst frame."""
  worst = max(track.frames, key=lambda found: found.error)
  least = min(track.frames, key=lambda found: found.confidence)
  place = lambda found: [[formatTime(x), formatTime(y)] for x, y in found.points]
  return {"motion": name, "kind": track.kind, "against": track.against, "startFrame": track.startFrame,
    **({"size": track.size} if track.kind == "point" else {}), "firstFrame": track.first, "lastFrame": track.last,
    "frames": len(track.frames), "lostBefore": None if track.lostBefore is None else track.lostBefore.model_dump(),
    "lostAfter": None if track.lostAfter is None else track.lostAfter.model_dump(),
    "errorLimit": formatTime(track.errorLimit), "leastConfidence": formatTime(track.leastConfidence),
    "largestError": {"frame": worst.frame, "error": formatTime(worst.error)},
    "leastConfidenceFound": {"frame": least.frame, "confidence": formatTime(least.confidence)},
    "atFirstFrame": place(track.frames[0]), "atStartFrame": place(track.on(track.startFrame)),
    "atLastFrame": place(track.frames[-1])}


labelHeight, labelScale = 20, 0.45


def labelled(picture, lines, colour=(255, 255, 255)):
  """A picture with lines of text under it."""
  band = numpy.zeros((labelHeight * len(lines), picture.shape[1], 3), dtype=numpy.uint8)
  for place, line in enumerate(lines):
    cv2.putText(band, line, (4, labelHeight * place + 14), cv2.FONT_HERSHEY_SIMPLEX, labelScale, colour, 1, cv2.LINE_AA)
  return numpy.vstack([picture, band])


def tiled(tiles, columns):
  """Pictures of one size as one, left to right and then down, over black."""
  height, width = tiles[0].shape[:2]
  rows = -(-len(tiles) // columns)
  sheet = numpy.zeros((rows * height, min(columns, len(tiles)) * width, 3), dtype=numpy.uint8)
  for place, tile in enumerate(tiles):
    sheet[place // columns * height:(place // columns + 1) * height, place % columns * width:(place % columns + 1) * width] = tile
  return sheet


def writePNG(picture, path):
  """Writes pixels, [height, width, 3] of blue, green and red, as a PNG that carries its name only once whole."""
  done, encoded = cv2.imencode(".png", picture)
  if not done:
    raise ProjectError(f"OpenCV could not encode the picture for {path}")
  with unfinished(path) as partial:
    with open(partial, "wb") as written:
      written.write(encoded.tobytes())


def spread(first, last, count):
  """At most count frames spread evenly from first to last, both among them."""
  if last - first + 1 <= count:
    return list(range(first, last + 1))
  return list(dict.fromkeys(first + place * (last - first) // (count - 1) for place in range(count)))


def drawnTrack(picture, shown, scale, corner, colour):
  """Draws a tracked frame's point with its square, or its plane's outline, on a picture that shows the source from
  a corner on at a scale."""
  at = lambda point: (int(round((float(point[0]) - corner[0]) * scale)), int(round((float(point[1]) - corner[1]) * scale)))
  if len(shown.points) == 1:
    centre = at(shown.points[0])
    cv2.drawMarker(picture, centre, colour, cv2.MARKER_CROSS, 12, 1, cv2.LINE_AA)
  else:
    cv2.polylines(picture, [numpy.array([at(point) for point in shown.points], dtype=numpy.int32)], True, colour, 1, cv2.LINE_AA)
    cv2.drawMarker(picture, at(shown.points[0]), colour, cv2.MARKER_SQUARE, 8, 1, cv2.LINE_AA)


def squareOf(picture, point, size, scale, corner, colour):
  half = size / 2
  low = (int(round((float(point[0]) - half - corner[0]) * scale)), int(round((float(point[1]) - half - corner[1]) * scale)))
  high = (int(round((float(point[0]) + half - corner[0]) * scale)), int(round((float(point[1]) + half - corner[1]) * scale)))
  cv2.rectangle(picture, low, high, colour, 1, cv2.LINE_AA)


def requirePicture(tiles, tileWidth):
  if not 2 <= tiles <= 16 or not 64 <= tileWidth <= 1920:
    raise ProjectError(f"a picture of a track has 2 to 16 tiles, 64 to 1920 pixels wide, got {tiles} of {tileWidth}")


def motionPicture(context, source, name, tiles, tileWidth):
  """A motion track over a strip of its clip's frames, in two rows: frames spread over the track, each whole with
  the tracked point (a cross in its square) or the plane's outline drawn on it, and under each the place close up,
  a square about the thing brought to the tile's width. Each is labelled with its frame, error and confidence. A
  frame on which the track was lost is shown too, at either end, in red with the reason, the track's last place
  drawn where it stood."""
  track = trackNamed(context, source, name)
  requirePicture(tiles, tileWidth)
  clip = clipOf(context.tools, context.roots, context.folder, source)
  width, height = displaySize(clip.video)
  frames = spread(track.first, track.last, tiles)
  ends = [(lost.frame, lost.reason, track.frames[0 if side == "before" else -1])
    for side, lost in (("before", track.lostBefore), ("after", track.lostAfter)) if lost is not None]
  shownFrames = sorted({*frames, *(frame for frame, _, _ in ends)})
  pictures = dict(provenPixels(context.tools, clip, shownFrames))
  reach = [(float(x), float(y)) for found in track.frames for x, y in found.points]
  side = (track.size if track.kind == "point" else max(max(x for x, _ in reach) - min(x for x, _ in reach),
    max(y for _, y in reach) - min(y for _, y in reach)))
  window = int(min(min(width, height), max(64, 3 * side if track.kind == "point" else 1.5 * side)))
  tileHeight = max(2, round(height * tileWidth / width))
  close = tileWidth / window
  made = []
  for frame in shownFrames:
    lost = next((end for end in ends if end[0] == frame), None)
    shown = track.on(frame) if lost is None else lost[2]
    colour = heldColour if lost is None else lostColour
    pixels = cv2.cvtColor(pictures[frame], cv2.COLOR_RGB2BGR)
    whole = cv2.resize(pixels, (tileWidth, tileHeight), interpolation=cv2.INTER_AREA)
    drawnTrack(whole, shown, tileWidth / width, (0, 0), colour)
    centre = numpy.mean([[float(x), float(y)] for x, y in shown.points], axis=0)
    corner = (min(max(0, int(round(centre[0] - window / 2))), width - window),
      min(max(0, int(round(centre[1] - window / 2))), height - window))
    near = cv2.resize(pixels[corner[1]:corner[1] + window, corner[0]:corner[0] + window], (tileWidth, tileWidth),
      interpolation=cv2.INTER_AREA if close < 1 else cv2.INTER_NEAREST)
    drawnTrack(near, shown, close, corner, colour)
    if track.kind == "point":
      squareOf(near, shown.points[0], track.size, close, corner, colour)
    lines = ([f"f{frame}  error {float(shown.error):.3f}  confidence {float(shown.confidence):.2f}",
      "start frame" if frame == track.startFrame else ""] if lost is None else [f"f{frame}  LOST", lost[1][:tileWidth // 8]])
    made.append(numpy.vstack([labelled(whole, lines, (255, 255, 255) if lost is None else lostColour), near]))
  picture = os.path.join(reviewFolder(context.folder, "sources", source), f"motion-{name}-{len(made)}w{tileWidth}.png")
  with makingDerived(context.folder):
    writePNG(tiled(made, len(made)), picture)
  return {"file": picture, "width": len(made) * tileWidth, "height": int(made[0].shape[0]), "tileWidth": tileWidth,
    "closeUp": {"side": window, "pixelsOfThePicturePerPixelOfTheSource": round(close, 4)},
    "tiles": [{"column": place, "frame": frame, **({"lost": True} if track.on(frame) is None else
      {"error": formatTime(track.on(frame).error), "confidence": formatTime(track.on(frame).confidence)})}
      for place, frame in enumerate(shownFrames)]}


def similarity(reference, moved):
  """(scale, turn in degrees, clockwise on the screen, the reference's centre, the moved points' centre, how far
  the worst point lies from the fit): the move, turn and one scale that take reference points nearest to the
  moved ones in the least squares sense; a single point moves and neither turns nor scales."""
  reference, moved = numpy.array(reference, dtype=numpy.float64), numpy.array(moved, dtype=numpy.float64)
  centre, movedCentre = reference.mean(axis=0), moved.mean(axis=0)
  if len(reference) == 1:
    return 1.0, 0.0, centre, movedCentre, 0.0
  spokes = (reference - centre) @ numpy.array([1, 1j])
  factor = numpy.sum(numpy.conj(spokes) * ((moved - movedCentre) @ numpy.array([1, 1j]))) / numpy.sum(numpy.abs(spokes) ** 2)
  fitted = factor * spokes
  apart = numpy.abs(fitted - (moved - movedCentre) @ numpy.array([1, 1j])).max()
  return float(abs(factor)), math.degrees(math.atan2(factor.imag, factor.real)), centre, movedCentre, float(apart)


def carried(point, fit):
  """A point of the frame moved as a fit moves the tracked thing."""
  scale, turn, centre, movedCentre, _ = fit
  cosine, sine = math.cos(math.radians(turn)), math.sin(math.radians(turn))
  across, down = float(point[0]) - centre[0], float(point[1]) - centre[1]
  return (movedCentre[0] + scale * (cosine * across - sine * down), movedCentre[1] + scale * (sine * across + cosine * down))


def inFrame(layers, entry, track, frame):
  """Where a track's points lie in the timeline's frame on a frame of the timeline, through the shot that shows the
  track's clip: its source frame there, the fitted picture's place and the shot's transform. None where the shot
  shows a frame the track does not reach."""
  timeline = layers.timeline
  if entry.stabilize is not None:
    raise ProjectError(f"shot {entry.shot} is stabilized: its picture is its clip's moved frame by frame by a "
      "transform that vidstab keeps to itself, so where a track of the clip lies in it is not known; follow a "
      "track through a shot of the clip that is not stabilized")
  shown = track.on(layers.framesShown(entry, frame, frame + 1)[0])
  if shown is None:
    return None
  facts = layers.shown(entry)
  width, height, left, top = facts.box
  display = displaySize(facts.source.measured.video)
  positionX, positionY, scale, rotation, anchorX, anchorY = (float(value) for value in layers.placements(entry, frame, frame + 1)[0][:6])
  cosine, sine = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
  pivot = (timeline.width / 2 + anchorX, timeline.height / 2 + anchorY)
  points = []
  for x, y in shown.points:
    across, down = left + float(x) * width / display[0] - pivot[0], top + float(y) * height / display[1] - pivot[1]
    points.append((pivot[0] + positionX + scale * (cosine * across - sine * down),
      pivot[1] + positionY + scale * (sine * across + cosine * down)))
  return points


def tracksAmong(context, entries):
  """{shot: {name: track}} for the shots among entries whose clip has motion tracks that can be mapped into the
  frame: shots that show a logged clip and are not stabilized."""
  found = {}
  for entry in entries:
    source = entry.activeTake.source
    if source is not None and entry.stabilize is None:
      tracks = tracksOf(context, source)
      if tracks:
        found[entry.shot] = tracks
  return found


def centreIn(layers, entry, track, frame):
  """The middle of a track's points in the timeline's frame on a frame of the timeline, through the shot that shows
  its clip; None where the shot shows a frame the track does not reach."""
  points = inFrame(layers, entry, track, frame)
  return None if points is None else (sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points))


def keyed(numbers, first):
  """Keyframes that hold a number a frame from a first frame on, each to a thousandth."""
  return [Keyframe(frame=first + place, value=kept(number), interpolation="linear", bezier=None)
    for place, number in enumerate(numbers)]


def followMotion(layers, timeline, shot, ofShot, name, value, firstFrame, lastFrame):
  """Writes a motion track into a shot's keyframes, by the rule in this module's docstring, and returns (the
  timeline, what was written). shot is the shot whose value follows; ofShot the shot that shows the tracked clip,
  through which the track is mapped into the frame; value is transform, mask<N> or reframe.<output>. The frames
  followed are those of the timeline that both shots lie on, or firstFrame to lastFrame of them; every one of them
  must show a frame of the clip that the track reaches."""
  _, entry = timeline.located(shot)
  _, shown = timeline.located(ofShot)
  take = shown.activeTake
  if take.source is None:
    raise ProjectError(f"shot {ofShot} shows no source, so no clip a motion track was measured on; ofShot names the "
      "shot that shows the tracked clip")
  track = trackNamed(layers.context, take.source, name)
  low, high = max(entry.start, shown.start), min(entry.end, shown.end) - 1
  first, last = low if firstFrame is None else firstFrame, high if lastFrame is None else lastFrame
  if not low <= first <= last <= high:
    raise ProjectError(f"a track is followed over frames of the timeline that shot {shot}" + ("" if shot == ofShot
      else f" and shot {ofShot} both") + f" lie on, which are {low} to {high}, got {first} to {last}")
  places = [inFrame(layers, shown, track, frame) for frame in range(first, last + 1)]
  missing = [frame for frame, place in zip(range(first, last + 1), places) if place is None]
  if missing:
    reached = [frame for frame in range(low, high + 1) if inFrame(layers, shown, track, frame) is not None]
    raise ProjectError(f"on {len(missing)} of the frames {first} to {last}, the first of them {missing[0]}, shot {ofShot} "
      f"shows a frame of {take.source} that the motion track {name} does not reach (it holds frames {track.first} to "
      f"{track.last} of the clip" + "".join(f", lost on frame {lost.frame}: {lost.reason}" for lost in
      (track.lostBefore, track.lostAfter) if lost is not None) + "); "
      + (f"the track reaches the timeline's frames {reached[0]} to {reached[-1]}: give firstFrame and lastFrame within "
      "them" if reached else "it reaches none of these shots' frames") + ", or track the clip further")
  fits = [similarity(places[0], place) for place in places]
  own = first - entry.start
  written = {}
  if value == "transform":
    if entry.isAdjustment or timeline.isSoundTrack(timeline.located(shot)[0]):
      raise ProjectError(f"shot {shot} has no picture of its own to move")
    held = [float(keyframes.valueAt(entry.value(part), own)) for part in ("positionX", "positionY", "scale", "rotation")]
    if keyframes.isKeyed(entry.value("anchorX")) or keyframes.isKeyed(entry.value("anchorY")):
      raise ProjectError(f"shot {shot}'s anchor is keyframed; a shot follows a track about an anchor that stays")
    pivot = (timeline.width / 2 + float(entry.value("anchorX")), timeline.height / 2 + float(entry.value("anchorY")))
    moved = [carried((pivot[0] + held[0], pivot[1] + held[1]), fit) for fit in fits]
    written = {"positionX": [x - pivot[0] for x, _ in moved], "positionY": [y - pivot[1] for _, y in moved]}
    if track.kind == "plane":
      written.update({"scale": [held[2] * fit[0] for fit in fits], "rotation": [held[3] + fit[1] for fit in fits]})
  elif value.startswith("mask") and value[4:].isdigit() and 1 <= int(value[4:]) <= len(entry.masks):
    mask = entry.masks[int(value[4:]) - 1]
    if mask.shape == "matte":
      raise ProjectError(f"mask {value[4:]} of shot {shot} is a matte: it is another shot's picture and has no place of "
        "its own to move")
    if mask.space != "frame":
      raise ProjectError(f"mask {value[4:]} of shot {shot} is drawn on the shot's picture and moves with it; a mask "
        "that follows a track stays in the frame (setMask with space frame)")
    at = lambda part: float(keyframes.valueAt(mask.value(part), own))
    pairs = ([("centreX", "centreY")] if mask.shape != "outline"
      else [(f"x{number}", f"y{number}") for number in range(1, len(mask.points) + 1)])
    for across, down in pairs:
      moved = [carried((at(across), at(down)), fit) for fit in fits]
      written.update({f"{value}.{across}": [x for x, _ in moved], f"{value}.{down}": [y for _, y in moved]})
    if track.kind == "plane" and mask.shape != "outline":
      written.update({f"{value}.width": [at("width") * fit[0] for fit in fits],
        f"{value}.height": [at("height") * fit[0] for fit in fits],
        f"{value}.rotation": [at("rotation") + fit[1] for fit in fits]})
  elif value.startswith("reframe.") and entry.reframe(value[len("reframe."):]) is not None:
    reframe = entry.reframe(value[len("reframe."):])
    moved = [carried((float(keyframes.valueAt(reframe.centreX, own)), float(keyframes.valueAt(reframe.centreY, own))), fit)
      for fit in fits]
    written = {f"{value}.centreX": [x for x, _ in moved], f"{value}.centreY": [y for _, y in moved]}
  else:
    raise ProjectError(f"what follows a track is transform (the shot's position, and for a plane its scale and "
      f"rotation), mask<N> for one of the shot's {len(entry.masks)} masks, or reframe.<output> for one of its reframes "
      f"({[reframe.output for reframe in entry.reframes]}), got {value!r:.80}")
  for part, numbers in written.items():
    entry.setValue(part, keyed(numbers, own))
  return timeline, {"motion": name, "source": take.source, "kind": track.kind, "firstFrame": first, "lastFrame": last,
    "values": sorted(written), "keyframesEach": last + 1 - first,
    "moved": {"x": round(fits[-1][3][0] - fits[0][2][0], 3), "y": round(fits[-1][3][1] - fits[0][2][1], 3)},
    **({"scaleAtEnd": round(fits[-1][0], 6), "turnAtEnd": round(fits[-1][1], 4),
      "cornersFromTheFit": round(max(fit[4] for fit in fits), 3)} if track.kind == "plane" else {})}
