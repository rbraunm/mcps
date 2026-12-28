"""What is drawn on the heads of a stage once they are solid: light and shadow as shapes of a face and not of its facets, the shadows
that nose, jaw and hair throw, and eyes, brows and mouth as strokes and filled shapes that lie on the skin."""
import math

import cv2
import numpy

ink = numpy.array([14.0, 12, 18], numpy.float32)
# By height: where the front of a face turns into its side, and how far the front looks up there.
edgeOf = numpy.array([(-0.12, 0.07), (-0.06, 0.1), (0.0, 0.125), (0.08, 0.14), (0.17, 0.155), (0.25, 0.2), (0.32, 0.262), (0.37, 0.25), (0.42, 0.222), (0.5, 0.2), (0.62, 0.215), (0.75, 0.2), (0.9, 0.12)])
risesOf = numpy.array([(-0.1, -0.35), (-0.06, 0.0), (0.0, 0.08), (0.04, -0.1), (0.09, 0.0), (0.2, 0.0), (0.3, 0.06), (0.36, 0.08), (0.41, 0.0), (0.46, -0.2), (0.5, 0.1), (0.6, 0.22), (0.75, 0.5), (0.9, 1.0)])
jawOf = numpy.array([(-0.3, 0.1), (-0.1, 0.2), (0.07, 0.24), (0.29, 0.19), (0.36, 0.1), (0.42, 0.0)])
litFrom = 0.24


def towards(toLight, toEye, normals, least):
  """The way the light falls on a head: as it is, or turned to the eye just so far that a share of what is seen is lit."""
  toEye = toEye / numpy.linalg.norm(toEye)
  shown = normals[normals @ toEye > 0.1]
  if not len(shown):
    return toLight
  way = lambda much: (toLight + toEye * much) / max(1e-6, numpy.linalg.norm(toLight + toEye * much))
  lit = lambda much: (shown @ way(much) > litFrom).mean() >= least
  if lit(0):
    return toLight
  low, high = 0.0, 3.0
  for _ in range(7):
    middle = (low + high) / 2
    low, high = (low, middle) if lit(middle) else (middle, high)
  return way(high)


def planes(up, aside, soft):
  """How a face looks there, told in planes: its front, its side and a narrow turn between them."""
  edge = numpy.interp(up, *edgeOf.T) + 0.03 * soft
  turn = numpy.radians(numpy.interp(numpy.abs(aside) - edge, [-0.2, -0.025, 0.02, 0.1, 0.25], [0, 22, 62, 80, 90]))
  rises = numpy.interp(up, *risesOf.T)
  normals = numpy.stack([numpy.cos(turn), rises, numpy.sin(turn) * numpy.sign(aside)], -1)
  return normals / numpy.linalg.norm(normals, axis=-1)[..., None]


def stroke(points, widths):
  """The outline of a line that swells and thins, in pixels."""
  along = numpy.gradient(points, axis=0)
  along /= numpy.maximum(numpy.linalg.norm(along, axis=1), 1e-6)[:, None]
  across = numpy.column_stack([-along[:, 1], along[:, 0]]) * widths[:, None] / 2
  return numpy.concatenate([points + across, (points - across)[::-1]])


def tonesOf(tint, dim):
  """Skin keeps its warmth in any light: a blue one cools it only by a part, and its shadow is a darker, redder brown."""
  shade = min(0.66, 0.42 + 0.9 * dim)
  return 0.62 + 0.38 * tint, shade, shade * numpy.array([1, 0.8, 0.74], numpy.float32) * (0.75 + 0.25 * tint)


class Drawn:
  """The heads of one picture, painted at its samples: colours, and where they hold."""

  def __init__(self, eye, seen, which, depths, shine, owners, colours, glows, tint, dim, shade):
    self.eye, self.seen, self.which, self.depths, self.shine = eye, seen, which, depths, shine
    self.owners, self.colours, self.glows, self.tint = owners, colours, glows, tint
    self.light, self.shade, self.shaded = tonesOf(tint, dim)
    self.shaded = self.shaded * shade
    self.high, self.wide = which.shape
    self.paint, self.painted = numpy.zeros((self.high, self.wide, 3), numpy.float32), numpy.zeros((self.high, self.wide), numpy.uint8)

  def skins(self, owners):
    rows, columns = numpy.nonzero(numpy.isin(numpy.where(self.which >= 0, self.owners[self.which], -1), owners))
    faces = self.which[rows, columns]
    shaped = (self.glows[faces] < 1) & (self.painted[rows, columns] == 0)
    rows, columns, faces = rows[shaped], columns[shaped], faces[shaped]
    self.paint[rows, columns] = self.colours[faces] * numpy.where(self.shine[rows, columns][:, None] > 0.12, self.light, self.shaded)
    self.painted[rows, columns] = 1

  def head(self, head, toLight, faceNormals):
    spots = self.seen[head["from"]:head["to"]]
    if (spots[:, 2] < 0.2).any():
      return
    left, top = numpy.maximum(numpy.floor(spots[:, :2].min(0)).astype(int) - 2, 0)
    right, bottom = numpy.ceil(spots[:, :2].max(0)).astype(int) + 2
    away = float(numpy.median(spots[:, 2]))
    self.focal = self.eye.focal(self.high)
    self.scale = self.focal / away
    bottom += int(self.scale * 0.45)
    self.box = numpy.s_[top:min(bottom, self.high), left:min(right, self.wide)]
    which = self.which[self.box]
    if min(which.shape) < 2 or self.scale < 12:
      return
    self.corner = numpy.array([left, top])
    owner = numpy.where(which >= 0, self.owners[which], -1)
    glowing = (which >= 0) & (self.glows[which] >= 1)
    skin, neck = (owner == head["owner"]) & ~glowing, (owner == head["neck"]) & ~glowing
    cap, first, last = head["hair"]
    hair = ((owner == cap) | (owner >= first) & (owner < last)) & ~glowing
    if not skin.any() and not hair.any():
      return
    self.lay(head, which, skin, neck, hair, toLight, faceNormals)

  def lay(self, head, which, skin, neck, hair, toLight, faceNormals):
    paint, painted, depths = self.paint[self.box], self.painted[self.box], self.depths[self.box]
    if hair.any():
      # White hair is white wherever a little light comes, dark hair black but for a few pieces.
      own = self.colours[which[hair]]
      tones = numpy.where(self.shine[self.box][hair] > 0.3 - 0.5 * (own.mean(1) / 255) ** 2, 1.0, 0.1)[:, None] * self.light
      paint[hair], painted[hair] = own * tones, 1
    body = skin | neck
    if not body.any():
      return
    frame, root = head["frame"], head["root"]
    rows, columns = numpy.nonzero(body)
    far = depths[rows, columns].astype(float)
    x = (columns + self.corner[0] + 0.5 - self.wide * (0.5 + self.eye.aside)) / self.focal * far
    y = (self.high / 2 - rows - self.corner[1] - 0.5) / self.focal * far
    local = (self.eye.position + numpy.column_stack([x, y, far]) @ self.eye.matrix - root) @ frame.T / head["size"]
    ofFace, faces = skin[rows, columns], which[rows, columns]
    ahead, up, aside = local.T
    soft, wide = head["soft"], head["wide"]
    normals = planes(up, aside / wide, soft)
    real = faceNormals[faces] @ frame.T
    onNose = ofFace & (numpy.abs(aside) < 0.075) & (up > 0.19) & (up < 0.46) & (ahead > head["skinAt"](up) + 0.016)
    side = onNose & (numpy.abs(aside) > 0.013)
    normals[side] = numpy.column_stack([numpy.full(side.sum(), 0.5), numpy.full(side.sum(), 0.0), numpy.sign(aside[side]) * 0.86])
    normals[onNose & ~side] = (0.98, 0.17, 0)
    # Below a line from the ear to the chin the jaw looks down, and so does what of the neck is right under it.
    below = numpy.where(ofFace, up - head["jaw"] * numpy.interp(ahead, [0.0, 0.3], [0.2, 1]) < numpy.interp(ahead, [0.0, 0.25, 0.36, 0.42], [0.0, -0.035, -0.075, -0.12]), up > head["jaw"] * numpy.interp(ahead, [0.0, 0.3], [0.2, 1]) - numpy.interp(ahead, [-0.12, 0.0, 0.25, 0.42], [-0.05, 0.03, 0.16, 0.24]))
    under = ofFace & below | onNose & (up < 0.226)
    normals[~ofFace] = real[~ofFace]
    normals[under] = (0.2, -0.98, 0)
    toEye = frame @ (self.eye.position - root)
    light = towards(frame @ toLight, toEye, normals[ofFace & ~under][::7], 0.42)
    lit = (normals * light).sum(1) > numpy.where(ofFace, litFrom, 0.12)
    lit &= ~((under | below) & ((frame @ toLight)[1] > 0))
    deep = ~ofFace & below & ((frame @ toLight)[1] > 0)
    # What the nose keeps the light from: where the way to the light goes through its ridge or its foot.
    if abs(light[2]) > 0.05:
      way = -aside / light[2]
      at, height = ahead + light[0] * way, up + light[1] * way
      lit &= ~(ofFace & ~onNose & (way > 0) & (numpy.abs(aside) < 0.24) & (height > 0.215) & (height < 0.45) & (at < numpy.interp(height, *head["ridge"].T)) & (at > 0.36))
    if abs(light[2]) > 0.2 and light[0] > -0.2:
      # On the side away from the light a triangle of it is left on the cheek.
      side = -numpy.sign(light[2]) * aside / wide
      lit |= ofFace & (up < 0.325) & (up > 0.16) & (side > 0.095 + 0.35 * numpy.maximum(0.2 - up, 0)) & (side < 0.205 - 0.45 * (0.325 - up))
    if light[1] > 0.05:
      way = (0.216 - up) / light[1]
      at, beside = ahead + light[0] * way, aside + light[2] * way
      lit &= ~(ofFace & (way > 0) & (up > 0.13) & (at > 0.38) & (at < head["ridge"][:, 1].max()) & (numpy.abs(beside) < 0.062 * (0.58 - at) / 0.17 + 0.008))
      # What the jaw keeps from the neck: one shape that falls away from the light and leaves the side it comes from open.
      way = (-0.05 - up) / light[1]
      at, beside = ahead + light[0] * way, aside + light[2] * way
      under_ = ~ofFace & (way > 0) & (at > -0.3) & (at < 0.4) & (numpy.abs(beside) < numpy.interp(at, *jawOf.T))
      # Right under the jaw it is black, a wedge that ends in a point on the side the light comes from.
      far = 0.16 / (abs(light[2]) + 0.12) - aside * numpy.sign(light[2])
      deep |= under_ & (-0.05 + head["jaw"] * numpy.clip(ahead / 0.3, 0.2, 1) - up < 0.09 + 0.45 * far) & (far > 0)
    # The hair throws its own outline on the skin.
    for reach, where in ((0.1, ofFace & (up > 0.3)), (0.2, ~ofFace)):
      moved = self.eye.seen((local[where] + light * reach) * head["size"] @ frame + root, self.wide, self.high)[:, :2] - self.corner
      column, row = (numpy.clip(moved[:, axis].astype(int), 0, hair.shape[1 - axis] - 1) for axis in (0, 1))
      lit[where] &= ~hair[row, column]
    colour = self.colours[faces]
    shaded = colour * self.shaded
    paint[rows, columns] = numpy.where(deep[:, None], colour * 0.09, numpy.where(lit[:, None], colour * self.light, shaded))
    painted[rows, columns] = 1
    tone = numpy.zeros(skin.shape, numpy.float32)
    tone[rows, columns] = numpy.where(lit & ~deep, 1, self.shade + 0.15)
    nose = numpy.zeros(skin.shape, bool)
    nose[rows, columns] = onNose
    shades = numpy.zeros((*skin.shape, 3), numpy.float32)
    shades[rows, columns] = shaded
    self.strokes(head, skin, nose, tone, shades, light)

  def strokes(self, head, skin, nose, tone, shades, light):
    """The shapes that lie on the skin, one over the other, each only where it is not hidden."""
    paint, depths, known = self.paint[self.box], self.depths[self.box], {}
    for shape in head["drawn"]:
      if shape.get("hollow") and light[1] < -0.12:
        continue
      if shape.get("shaded", 0) * light[2] > 0:
        continue
      seen = self.eye.seen(shape["places"], self.wide, self.high)
      points, mask = seen[:, :2] - self.corner, numpy.zeros(skin.shape, numpy.uint8)
      if shape["width"] is not None:
        widths = shape["width"] * head["size"] * self.focal / float(seen[:, 2].mean())
        if widths.max() < 0.7:
          continue
        points = stroke(points, numpy.maximum(widths, 0.9 * (widths > 0.25 * widths.max())))
      cv2.fillPoly(mask, [(points * 16).round().astype(numpy.int32)], 1, cv2.LINE_8, 4)
      here = (mask > 0) & skin & (numpy.abs(depths - float(seen[:, 2].mean())) < 0.17)
      if shape["beside"]:
        here &= ~nose
      if shape.get("within") is not None:
        inside = known.get(shape["within"])
        if inside is None:
          continue
        here &= inside
      if shape.get("called") is not None:
        known[shape["called"]] = here
      if not here.any():
        continue
      colour = shape["colour"]
      if colour is None:
        paint[here] = shades[here]
      elif shape["glows"]:
        paint[here] = colour
      else:
        paint[here] = colour * (0.35 + 0.65 * tone[here])[:, None] * self.light
