import numpy
from . import skinDecal

control = "furrowLit"
# What a light from in front finds between lowered brows, seen from the front, in half eye distances.
patches = (
  ((-0.66, 0.44), (-0.42, 0.66), (-0.33, 0.47), (-0.21, 0.6), (-0.185, 0.3), (-0.3, 0.29)),
  ((-0.09, 0.42), (-0.05, 0.24), (-0.08, 0.06), (-0.13, 0.2)),
  ((0.05, 0.06), (0.09, 0.22), (0.2, 0.44), (0.15, 0.2)),
)
rings = 4
lift = 0.0016
# At rest a patch waits this much smaller and this deep under the skin: shrunk to a point it would have no normals, and a moving brow would pull specks out of it.
restShare, restDepth = 0.4, 0.004


def build(figure):
  """Small lit patches in a furrowed brow; nothing at rest, they grow as the rig's control says. Returns the object and its full shape."""
  own = figure.own
  thin, full, faces = [], [], []
  for patch in patches:
    outline = numpy.array(patch)
    middle = outline.mean(axis=0)
    dense = numpy.concatenate([start + (end - start) * numpy.linspace(0.0, 1.0, 5)[:-1, None] for start, end in zip(outline, numpy.roll(outline, -1, axis=0))])
    first, count = len(full), len(dense)
    for share in numpy.linspace(0.0, 1.0, rings + 1)[1:]:
      for place in middle + (dense - middle) * share:
        point, normal = own.fromFront(*place)
        full.append(point + normal * lift)
        under, inward = own.fromFront(*(middle + (place - middle) * restShare))
        thin.append(under - inward * restDepth)
    faces.append(tuple(reversed(range(first, first + count))))
    for ring in range(rings - 1):
      for corner in range(count):
        low, following = first + ring * count, (corner + 1) % count
        faces.append((low + corner, low + following, low + count + following, low + count + corner))
  item = skinDecal.meshObject(f"{figure.who.name}.{control}", thin, faces, [figure.paint("skinLight")], figure.collections(), figure.rig)
  item["ink"] = "none"
  # Turned from every light, the paint shows its darker tone, which is the skin's lit one.
  item.data.normals_split_custom_set_from_vertices([(0.0, 1.0, 0.0)] * len(thin))
  item.vertex_groups.new(name="head").add(list(range(len(thin))), 1.0, "REPLACE")
  figure.followers.append((item, figure.skin.bind(full, figure.coordinates())))
  return item, numpy.array(full)
