"""The cut the render and review tests start from, and what each of its frames shows."""
from fractions import Fraction

from syntheticMedia import frameHeight, frameWidth
from videoEdit import timelineEdits as edits
from videoEdit.timelineModel import changeTimeline, createTimeline

sources = {"plain": "plain.mp4", "ntsc": "ntsc.mp4", "late": "late.mkv", "jitter": "jitter.mp4", "wide": "wide.mp4"}
# (track, first frame, length, source, sourceIn, speed), at 30 frames a second. Shots are numbered in this order.
shots = [("V1", 0, 15, "plain", "1/3", "1"), ("V1", 15, 30, "late", "1", "1"), ("V1", 45, 12, "jitter", "0.3", "1"),
  ("V1", 57, 10, "plain", "121/60", "1"), ("V1", 67, 12, "late", "3", "2"), ("V1", 84, 10, "plain", "8/3", "1"),
  ("V1", 94, 12, "late", "3.5", "1/2"), ("V1", 106, 3, "plain", "89/30", "1/4"), ("V2", 5, 6, "ntsc", "0", "1")]
black = (0, 0)
# What each frame of that cut shows as (clip number, frame number), by the rule: the source frame on screen at
# in + k * speed / 30. Frames 79 to 83 are covered by no shot.
expected = ([(1, 10 + k) for k in range(5)] + [(2, frame) for frame in (0, 0, 1, 2, 3, 4)] + [(1, 21 + k) for k in range(4)]
  + [(3, 24 + 4 * k // 5) for k in range(30)] + [(4, frame) for frame in (9, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19)]
  + [(1, 60 + k) for k in range(10)] + [(3, 72 + 8 * k // 5) for k in range(12)] + [black] * 5
  + [(1, 80 + k) for k in range(10)] + [(3, 84 + 2 * k // 5) for k in range(12)] + [(1, 89)] * 3)
# The shots that show on each frame, from the bottom layer up: one, or none.
shotOnFrame = ([[1]] * 5 + [[9]] * 6 + [[1]] * 4 + [[2]] * 30 + [[3]] * 12 + [[4]] * 10 + [[5]] * 12 + [[]] * 5 + [[6]] * 10
  + [[7]] * 12 + [[8]] * 3)


def build(project, placed=shots, frameRate="30", songStart=0, name="main", size=(frameWidth, frameHeight)):
  """Writes a timeline holding the given shots, each on its own change of the file."""
  createTimeline(project, name, Fraction(frameRate), size[0], size[1], songStart)
  for track in dict.fromkeys(shot[0] for shot in placed):
    changeTimeline(project, name, lambda cut: edits.addTrack(cut, track))
  for track, start, length, source, sourceIn, speed in placed:
    changeTimeline(project, name, lambda cut: edits.placeShot(cut, track, start, length,
      edits.newTake("a", source, Fraction(sourceIn), False), Fraction(speed), "place", "track"))
