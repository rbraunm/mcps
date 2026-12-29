import numpy
from . import sliders


def smoothNormals(figure):
  """Evens the head's normals out over a few edges, so the one hard shadow edge runs in large sure shapes instead of following every small bump."""
  rounds = int(round(figure.who.sliders["shadeSmooth"]))
  mesh = figure.body.data
  count = len(mesh.vertices)
  normals = numpy.empty(count * 3)
  mesh.vertices.foreach_get("normal", normals)
  normals = normals.reshape(-1, 3)
  edges = numpy.array(sorted(figure.topology.edgeFaces), dtype=numpy.int64)
  frame = sliders.FaceFrame(figure.shape)
  share = numpy.clip(frame.head * 1.5, 0.0, 1.0)[:, None]
  smoothed = normals.copy()
  for _ in range(rounds):
    gathered = smoothed.copy()
    numpy.add.at(gathered, edges[:, 0], smoothed[edges[:, 1]])
    numpy.add.at(gathered, edges[:, 1], smoothed[edges[:, 0]])
    lengths = numpy.linalg.norm(gathered, axis=1)[:, None]
    smoothed = numpy.where(lengths > 1e-9, gathered / numpy.maximum(lengths, 1e-9), smoothed)
  blended = normals * (1.0 - share) + smoothed * share
  blended /= numpy.linalg.norm(blended, axis=1)[:, None]
  mesh.normals_split_custom_set_from_vertices(blended.tolist())
