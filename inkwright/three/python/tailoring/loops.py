import math
from mathutils.geometry import convex_hull_2d

denseCount = 360


def convexLoop(points):
  """The convex outline of (x, y) points, counter-clockwise seen from above."""
  if len(points) < 3:
    raise ValueError("a loop needs at least three points")
  loop = [points[index] for index in convex_hull_2d(points)]
  area = sum(first[0] * second[1] - second[0] * first[1] for first, second in zip(loop, loop[1:] + loop[:1]))
  if area < 0:
    loop.reverse()
  return loop


def perimeter(loop):
  return sum(math.dist(first, second) for first, second in zip(loop, loop[1:] + loop[:1]))


def frontStart(loop):
  """Arc length along a loop at which it crosses x = 0 on its front (lowest y) side."""
  travelled = 0
  best = None
  for first, second in zip(loop, loop[1:] + loop[:1]):
    length = math.dist(first, second)
    if first[0] <= 0 < second[0]:
      fraction = -first[0] / (second[0] - first[0])
      y = first[1] + (second[1] - first[1]) * fraction
      if best is None or y < best[0]:
        best = (y, travelled + length * fraction)
    travelled += length
  if best is None:
    raise ValueError("the loop does not cross x = 0 going left")
  return best[1]


def resample(loop, fractions, start=0):
  """Points at rising fractions of the arc length round a closed loop, counted from the arc length start."""
  lengths = [math.dist(first, second) for first, second in zip(loop, loop[1:] + loop[:1])]
  total = sum(lengths)
  samples = []
  edge = 0
  edgeStart = 0
  for along in fractions:
    target = (start + total * along) % total
    if target < edgeStart:
      edge = 0
      edgeStart = 0
    while edge < len(lengths) - 1 and edgeStart + lengths[edge] < target:
      edgeStart += lengths[edge]
      edge += 1
    fraction = (target - edgeStart) / lengths[edge] if lengths[edge] > 0 else 0
    first = loop[edge]
    second = loop[(edge + 1) % len(loop)]
    samples.append((first[0] + (second[0] - first[0]) * fraction, first[1] + (second[1] - first[1]) * fraction))
  return samples


def grown(loop, distance):
  """A dense convex loop moved outward by a distance."""
  moved = []
  count = len(loop)
  for index, point in enumerate(loop):
    before = loop[index - 1]
    after = loop[(index + 1) % count]
    tangentX = after[0] - before[0]
    tangentY = after[1] - before[1]
    length = math.hypot(tangentX, tangentY)
    moved.append((point[0] + tangentY / length * distance, point[1] - tangentX / length * distance))
  return moved


def evenly(count):
  return [index / count for index in range(count)]


def ringOfGirth(outline, girth, fractions, leastClearance):
  """Points at fractions of the way from the front centre round a convex outline grown until its perimeter is the girth."""
  dense = resample(outline, evenly(denseCount))
  distance = (girth - perimeter(dense)) / (2 * math.pi)
  if distance < leastClearance:
    raise ValueError(f"a girth of {girth:.3f} leaves {distance:.3f} round a body of {perimeter(dense):.3f}; the least is {leastClearance:.3f}")
  wide = grown(dense, distance)
  return resample(wide, fractions, frontStart(wide))
