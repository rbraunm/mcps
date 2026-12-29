import math
import numpy
from . import skinDecal

stations = 16
lift = 0.0005
rayStart = 0.3


def build(figure):
  """Drawn brows: one dark shape over each eye, laid on the skin and moving with it."""
  sliders = figure.who.sliders
  coordinates = figure.coordinates()
  vertices = []
  faces = []
  for side, sign in (("L", 1.0), ("R", -1.0)):
    margin = coordinates[figure.topology.lidMargin(side)]
    reach = numpy.abs(margin[:, 0])
    inner = reach.min()
    width = reach.max() - inner
    top = margin[:, 2].max()
    start = len(vertices)
    for station in range(stations):
      along = station / (stations - 1)
      across = sign * (inner - 0.12 * width + along * sliders["browLength"] * width)
      half = sliders["browThickness"] * width / 2.0 * (1.0 if along < 0.45 else 1.0 - 0.88 * (along - 0.45) / 0.55)
      height = top + (sliders["browGap"] + sliders["browThickness"] / 2.0 + sliders["browSlant"] * (along - 0.35)
        + sliders["browArch"] * math.sin(math.pi * along) - 0.12 * max(0.0, along - 0.75) / 0.25) * width
      for row in (-1.0, 0.0, 1.0):
        point, normal = figure.skin.project((across, margin[:, 1].min() - rayStart, height + row * half), (0.0, 1.0, 0.0))
        vertices.append(point + normal * lift)
    for station in range(stations - 1):
      for row in range(2):
        low = start + station * 3 + row
        quad = (low, low + 3, low + 4, low + 1)
        faces.append(quad if sign > 0 else quad[::-1])
  item = skinDecal.meshObject(f"{figure.who.name}.brows", vertices, faces, [figure.paint("brow")], figure.collections(), figure.rig)
  item.vertex_groups.new(name="head").add(list(range(len(vertices))), 1.0, "REPLACE")
  figure.followers.append((item, figure.skin.bind(vertices, coordinates)))
  return item
