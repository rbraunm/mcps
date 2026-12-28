"""Where cloth is black. Not by its facets but in pointed shapes: slivers that run slanting round an arm, a leg or the trunk where they bend, and
long wedges along what hangs."""
import math

import numba
import numpy

kinds = ("none", "upperArm", "forearm", "trunk", "skirt", "cloak", "thigh", "shin", "boot", "smooth", "shawl")
# How many degrees from the light a piece is lit.
ends = numpy.array([83, 74, 74, 82, 84, 84, 66, 62, 50, 82, 84.0])
# Slivers, broad where they spring from a joint and pointed at their end: where along the piece one begins, at which angle round it, how many degrees it runs on, how far to either side it is
# broad, and how far along the piece it has come at its end.
sliversOf = {"upperArm": [(0.1, 20, 130, 0.055, 0.22), (0.12, -30, -130, 0.055, 0.2), (0.34, 160, 120, 0.04, 0.16), (0.5, -20, -110, 0.032, -0.12), (0.88, 0, 120, 0.06, -0.24), (0.9, -5, -125, 0.06, -0.26), (0.72, 170, 110, 0.035, -0.15)],
  "forearm": [(0.06, 0, 125, 0.06, 0.24), (0.08, -5, -120, 0.06, 0.26), (0.3, 20, 110, 0.04, 0.25), (0.36, -30, -110, 0.035, 0.2), (0.2, 180, 120, 0.04, 0.2), (0.84, 60, 100, 0.035, -0.14), (0.86, -70, -100, 0.035, -0.12)],
  "trunk": [(0.32, 95, -72, 0.022, 0.1), (0.31, -95, 68, 0.024, 0.13), (0.48, -100, 58, 0.02, 0.1), (0.8, 100, -72, 0.035, -0.22), (0.82, -100, 74, 0.035, -0.26), (0.86, 105, 62, 0.03, -0.32), (0.88, -108, -60, 0.03, -0.34)],
  "thigh": [(0.05, 0, 140, 0.05, 0.24), (0.07, -10, -130, 0.045, 0.22), (0.3, 30, 120, 0.04, 0.3), (0.45, -40, -110, 0.035, 0.25), (0.92, 10, 120, 0.05, -0.18), (0.93, -10, -120, 0.05, -0.2), (0.75, 180, 120, 0.035, -0.2)],
  "shin": [(0.1, 0, 130, 0.07, 0.24), (0.12, -10, -130, 0.07, 0.26), (0.7, 20, 120, 0.07, -0.24), (0.76, -30, -120, 0.06, -0.24), (0.4, 180, 120, 0.06, 0.2)], "boot": [(0.3, 30, 110, 0.04, 0.12), (0.8, -40, -110, 0.05, -0.16)],
  "shawl": [(0.2, 12, 120, 0.05, 0.22), (0.45, 8, 135, 0.06, 0.2), (0.7, 10, 120, 0.06, 0.12), (0.22, -10, -125, 0.05, 0.2), (0.5, -12, -130, 0.06, 0.18), (0.74, -8, -115, 0.05, 0.1), (0.3, 180, 80, 0.06, 0.2), (0.6, -170, -75, 0.06, 0.16)]}
# Wedges: at which angle from the front to the left, how broad to either side, where along the piece the broad end is and where the point.
wedgesOf = {"trunk": [(82, 20, 0.92, 0.36), (-84, 20, 0.92, 0.34), (60, 5, 0.24, 0.58), (-52, 6, 0.24, 0.62), (150, 9, 0.3, 0.84), (-155, 10, 0.3, 0.88), (178, 5, 0.95, 0.42), (118, 6, 0.24, 0.6), (-122, 6, 0.24, 0.56)],
  "skirt": [(14, 7, 1.0, 0.12), (-22, 6, 1.0, 0.3), (43, 8, 1.0, 0.05), (-55, 9, 1.0, 0.16), (76, 6, 1.0, 0.36), (-86, 9, 1.0, 0.04), (104, 10, 1.0, 0.2), (-118, 6, 1.0, 0.4), (134, 7, 1.0, 0.1), (-146, 9, 1.0, 0.14), (166, 6, 1.0, 0.34),
    (-172, 7, 1.0, 0.06), (30, 5, 0.0, 0.5), (-38, 4, 0.0, 0.42), (90, 6, 0.0, 0.55), (-102, 5, 0.0, 0.5), (150, 5, 0.0, 0.46), (-160, 5, 0.0, 0.6)],
  "cloak": [(8, 6, 1.0, 0.18), (-12, 5, 1.0, 0.34), (27, 7, 1.0, 0.1), (-32, 8, 1.0, 0.14), (48, 6, 1.0, 0.3), (-55, 7, 1.0, 0.08), (69, 7, 1.0, 0.16), (-76, 6, 1.0, 0.26), (90, 8, 1.0, 0.12), (-97, 7, 1.0, 0.2), (111, 6, 1.0, 0.3),
    (-114, 6, 1.0, 0.1), (17, 4, 0.02, 0.5), (-21, 4, 0.02, 0.42), (38, 4, 0.02, 0.36), (-44, 5, 0.02, 0.55), (60, 4, 0.02, 0.45), (-66, 4, 0.02, 0.38), (82, 4, 0.02, 0.5), (-88, 4, 0.02, 0.44)]}


def table(told, columns):
  most = max(map(len, told.values()))
  result = numpy.full((len(kinds), most, columns), numpy.nan)
  for name, rows in told.items():
    result[kinds.index(name), :len(rows)] = rows
  return result


slivers, wedges = table(sliversOf, 5), table(wedgesOf, 4)


def wrapped(kind, rings, turns, segments):
  """For each spot of a grid what kind of cloth it is, which way round the piece and how far along it lies."""
  along = numpy.linspace(0, 1, rings) if isinstance(rings, int) else numpy.asarray(rings, float)
  rows = numpy.repeat(along, segments)
  angles = numpy.tile(turns, len(along))
  return numpy.column_stack([numpy.cos(angles), numpy.sin(angles), rows, numpy.full(len(rows), kinds.index(kind), float)])


@numba.njit(cache=True, nogil=True)
def lay(which, faces, shares, shine, cloth, colours, glows, tint, dark, ends, slivers, wedges, paint, painted):
  """Paints what is cloth: its colour where it is lit, black where it is not or lies in a fold."""
  rows, columns = which.shape
  for row in range(rows):
    for column in range(columns):
      index = which[row, column]
      if index < 0 or glows[index] >= 1 or painted[row, column]:
        continue
      a, b, c = faces[index]
      kind = int(cloth[a, 3])
      if kind == 0:
        continue
      u, v = shares[row, column, 0], shares[row, column, 1]
      w = 1 - u - v
      turn = math.degrees(math.atan2(u * cloth[a, 1] + v * cloth[b, 1] + w * cloth[c, 1], u * cloth[a, 0] + v * cloth[b, 0] + w * cloth[c, 0]))
      along, off = u * cloth[a, 2] + v * cloth[b, 2] + w * cloth[c, 2], math.degrees(math.acos(min(1.0, max(-1.0, shine[row, column]))))
      black = off > ends[kind]
      if not black:
        for sliver in range(slivers.shape[1]):
          start, first, runs, half, comes = slivers[kind, sliver]
          if not half > 0:
            break
          share = ((turn - first) * math.copysign(1.0, runs)) % 360 / abs(runs)
          if share < 1 and abs(along - start - comes * share) < 1.3 * half * min(share / 0.12, 1.0) * (1 - share):
            black = True
            break
      if not black:
        for wedge in range(wedges.shape[1]):
          middle, broad, begin, end = wedges[kind, wedge]
          if not broad > 0:
            break
          share = (along - end) / (begin - end)
          if 0 < share <= 1.02:
            # A fold does not hang quite straight.
            aside = abs((turn - middle - 5 * math.sin(along * 5 + middle) + 180) % 360 - 180)
            if aside < broad * share ** 1.25:
              black = True
              break
      for channel in range(3):
        paint[row, column, channel] = colours[index, channel] * (dark if black else tint[channel])
      painted[row, column] = 1
