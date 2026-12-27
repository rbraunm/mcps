"""Which source time a shot shows on each of its frames. A shot's speed is a keyframed value: source seconds per
second of the timeline, on each frame of the shot. Frame 0 of the shot shows its take's place in the source, and
every frame after it the time of the frame before plus that frame's speed over the timeline's frame rate:

  time(0) = in        time(k + 1) = time(k) + speed(k) / frameRate

in exact fractions, so time(k) is in plus the sum of speed(0) to speed(k - 1), over the frame rate. The same step
holds before the shot's first frame and after its last, where a transition shows frames of the shot beyond its own.
A speed of 0 holds the picture, a speed below 0 plays the source backwards, and one that changes over the shot is a
speed ramp. The source frame shown is the one on screen at that time."""
from fractions import Fraction

from videoEdit import keyframes


def offsets(speed, first, end, frameRate):
  """How much later than on a shot's first frame the source time is on each of its frames first to end - 1, frame 0
  being the shot's first."""
  if not keyframes.isKeyed(speed) and not keyframes.isDriven(speed):
    return [frame * speed / frameRate for frame in range(first, end)]
  low = min(first, 0)
  sums = [Fraction(0)]
  for level in keyframes.valuesOver(speed, low, max(end, 1)):
    sums.append(sums[-1] + level)
  return [(sums[frame - low] - sums[-low]) / frameRate for frame in range(first, end)]


def sign(value):
  return (value > 0) - (value < 0)


def turns(times):
  """The places among a list of times at which their direction turns: each the number of the first time that goes
  the other way than the times before it did. Times that stand still turn nothing."""
  found, direction = [], 0
  for place in range(1, len(times)):
    step = sign(times[place] - times[place - 1])
    if step and direction and step != direction:
      found.append(place)
    direction = step or direction
  return found


def direction(times):
  """1 for times that never fall, -1 for times that never rise and do fall."""
  steps = {sign(later - earlier) for earlier, later in zip(times, times[1:])} - {0}
  if len(steps) > 1:
    raise ValueError("the times rise and fall")
  return -1 if steps == {-1} else 1
