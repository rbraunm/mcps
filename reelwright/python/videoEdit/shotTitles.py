"""Titles: text as a shot's picture.

How text is drawn. The glyphs come from ffmpeg's drawtext, which lays text out with FreeType and HarfBuzz; nothing
else here draws a letter. The text reaches it through a file read with expansion none, so no character of it is
syntax: an apostrophe, a colon, a percent sign, a backslash and a brace are drawn as they are. drawtext is used,
and not libass, for that reason and for placement: a subtitle script has its own syntax inside the text and lays
lines out by rules of its own, while drawtext puts a text where it is told to the pixel. What drawtext lacks, a soft
shadow and exact edges between colours, is made here: drawtext is asked for four grey planes, each how much of every
pixel one thing covers (the letters; the letters with their outline, drawn by FreeType's stroker; the same moved by
the shadow's offset and blurred by ffmpeg's gblur; the box), and the picture is put together from them in whole
colours:

  with a = coverage / 255 * opacity, for the box, the shadow, the outline and the letters in that order,
  alpha' = alpha * (1 - a) + a        colour' = (colour * alpha * (1 - a) + own colour * a) / alpha'

worked out in double precision and rounded to the nearest level. So a pixel the letters cover wholly has the
letters' colour at alpha 255, and an edge between letters and outline holds their mix, never the black of a
canvas.

Where it lies. The text is drawn on a picture of the timeline's frame, transparent elsewhere. A line is as tall as
its font says (ascent plus descent at that size), whatever letters it holds, and as wide as its letters' advances;
the lines stand under one another, their left ends, middles or right ends in line by align. The point (x, y) of the
frame is where the left end, the middle or the right end of the widest line lies across, and the top of the first
line, the middle of the lines or the bottom of the last line down, each to the whole pixel at or before it. The box
is the lines' rectangle grown by boxPadding on every side.

What size means. size is the font's size in pixels of the timeline's frame: the height of its em square, of which
capital letters fill about seven tenths. Every number of a title (size, outline, shadow offsets, padding) is
rounded to a whole pixel of the picture the text is drawn on, a half upwards, so a size that is keyframed grows in
steps of a pixel; the shot's transform scales a title evenly. That picture is the timeline's frame, or a whole
number of times it where the shot's transform shows the title larger, and is brought to the size a render needs by
ffmpeg's scaler averaging areas: a draft shows the lines where the final render has them.

A font is a family of this machine's fonts by name, with bold and italic choosing among its faces, or a font file
named through the media roots and known by its content. A family this machine does not have is refused, and so is
a character the font has no glyph for: FreeType would draw an empty box in its place without a word. Of a font
collection the first face is used, the only one drawtext opens."""
import dataclasses
import functools
import os
import struct
import tempfile
from fractions import Fraction

import numpy

from videoEdit import keyframes
from videoEdit.mediaTools import MediaError, ownRender
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import titleValues

fontExtensions = (".ttf", ".otf", ".ttc")
# What goes into the key of every piece a title is in: the rule by which the planes are drawn and put together.
drawingRule = 1
# The most bytes of pictures one piece of one title is drawn as, at four bytes a pixel.
mostTitleBytes = 1 << 30
planes = ("letters", "outlined", "shadow", "box")


@dataclasses.dataclass(frozen=True)
class Face:
  """The first face of a font file: its family and style as its name table states them, whether it is the bold
  and the italic face of its family, and the (first code, last code, first glyph) runs of its character map, or
  for the older kind of map the segments as the file holds them."""
  path: str
  family: str
  style: str
  bold: bool
  italic: bool
  groups: tuple
  segments: tuple

  def hasGlyph(self, code):
    for first, last, glyph in self.groups:
      if first <= code <= last:
        return glyph + code - first != 0
    for first, last, delta, glyphs in self.segments:
      if first <= code <= last:
        return ((code + delta) & 0xFFFF if glyphs is None else glyphs[code - first]) != 0
    return False


def tablesOf(fontFile, path):
  """{tag: (offset, length)} of the tables of a font file's first face."""
  start = fontFile.read(12)
  if start[:4] == b"ttcf":
    # A collection: after its tag, version and count come the places of its faces, the first of which is read.
    fontFile.seek(struct.unpack(">I", fontFile.read(4))[0])
    start = fontFile.read(12)
  if len(start) < 12 or start[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
    raise ProjectError(f"{path} is not a TrueType or OpenType font")
  count = struct.unpack(">H", start[4:6])[0]
  records = fontFile.read(16 * count)
  return {records[at:at + 4]: struct.unpack(">II", records[at + 8:at + 16]) for at in range(0, len(records) - 15, 16)}


def tableOf(fontFile, tables, tag, path):
  if tag not in tables:
    raise ProjectError(f"{path} has no {tag.decode('ascii')} table, which a font needs to be used here")
  fontFile.seek(tables[tag][0])
  return fontFile.read(tables[tag][1])


def namesOf(table):
  """{name number: text} of a font's name table, the Windows names in English first."""
  count, strings = struct.unpack(">HH", table[2:6])
  found = {}
  for at in range(6, 6 + 12 * count, 12):
    platform, encoding, language, number, length, offset = struct.unpack(">6H", table[at:at + 12])
    text = table[strings + offset:strings + offset + length]
    if platform == 3 and encoding in (1, 10):
      rank, decoded = (0 if language == 0x409 else 1), text.decode("utf-16-be", errors="replace")
    elif platform == 1 and encoding == 0:
      rank, decoded = 2, text.decode("mac_roman", errors="replace")
    else:
      continue
    if number not in found or rank < found[number][0]:
      found[number] = (rank, decoded)
  return {number: text for number, (_, text) in found.items()}


def characterMap(table, path):
  """(groups, segments) of a font's Unicode character map, as Face holds them."""
  count = struct.unpack(">H", table[2:4])[0]
  offsets = {struct.unpack(">HH", table[at:at + 4]): struct.unpack(">I", table[at + 4:at + 8])[0]
    for at in range(4, 4 + 8 * count, 8)}
  for kind in ((3, 10), (0, 4), (0, 6), (3, 1), (0, 3), (0, 2), (0, 1), (0, 0)):
    if kind not in offsets:
      continue
    at = offsets[kind]
    form = struct.unpack(">H", table[at:at + 2])[0]
    if form == 12:
      groupCount = struct.unpack(">I", table[at + 12:at + 16])[0]
      return tuple(struct.unpack(">III", table[at + 16 + 12 * group:at + 28 + 12 * group])
        for group in range(groupCount)), ()
    if form == 4:
      segmentCount = struct.unpack(">H", table[at + 6:at + 8])[0] // 2
      read = lambda start, signed=False: struct.unpack(f">{segmentCount}{'h' if signed else 'H'}",
        table[start:start + 2 * segmentCount])
      ends, starts = read(at + 14), read(at + 16 + 2 * segmentCount)
      deltas, ranges = read(at + 16 + 4 * segmentCount, True), read(at + 16 + 6 * segmentCount)
      segments = []
      for place, (first, last, delta, offset) in enumerate(zip(starts, ends, deltas, ranges)):
        if offset == 0:
          segments.append((first, last, delta, None))
        else:
          held = at + 16 + 6 * segmentCount + 2 * place + offset
          glyphs = struct.unpack(f">{last - first + 1}H", table[held:held + 2 * (last - first + 1)])
          segments.append((first, last, delta, tuple((glyph + delta) & 0xFFFF if glyph else 0 for glyph in glyphs)))
      return (), tuple(segments)
  raise ProjectError(f"{path} has no Unicode character map (a symbol font names its glyphs by numbers of its own), "
    "so no text can be drawn with it")


@functools.lru_cache(maxsize=None)
def readFace(path, size, modified, withMap):
  with open(path, "rb") as fontFile:
    tables = tablesOf(fontFile, path)
    names = namesOf(tableOf(fontFile, tables, b"name", path))
    style = struct.unpack(">H", tableOf(fontFile, tables, b"head", path)[44:46])[0]
    groups, segments = characterMap(tableOf(fontFile, tables, b"cmap", path), path) if withMap else ((), ())
  if 1 not in names:
    raise ProjectError(f"{path} does not name its family")
  return Face(path, names[1], names.get(2, ""), bool(style & 1), bool(style & 2), groups, segments)


def faceOf(path, withMap=True):
  """The first face of a font file, read once for as long as the file stays as it is."""
  try:
    found = os.stat(path)
  except OSError as error:
    raise ProjectError(f"the font file {path} is not there") from error
  try:
    return readFace(path, found.st_size, found.st_mtime_ns, withMap)
  except (struct.error, IndexError) as error:
    raise ProjectError(f"{path} cannot be read as a font: its tables end before they should") from error


def machineFaces(tools):
  """{(family in lower case, bold, italic): Face without its character map} of the fonts in this machine's font
  folders; a file that is no font of a kind read here is left out."""
  faces = {}
  for folder in tools.fontFolders:
    for fileName in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
      if fileName.lower().endswith(fontExtensions):
        try:
          face = faceOf(os.path.join(folder, fileName), False)
        except ProjectError:
          continue
        faces.setdefault((face.family.lower(), face.bold, face.italic), face)
  return faces


def styleName(bold, italic):
  return " ".join(word for word, said in (("bold", bold), ("italic", italic)) if said) or "regular"


def resolvedFont(tools, roots, projectFolder, font):
  """(the Face a title's font is on this machine, the SHA-256 of its file): a family's face found among the
  machine's fonts, or a font file checked to hold what it held when it was set."""
  if font.file is not None:
    path = roots.resolve(projectFolder, font.file.file)
    remedy = "set the font again (setTitle with fontFile) or put the file back"
    if not os.path.isfile(path):
      raise ProjectError(f"the font file {path} is not there; {remedy}")
    sha256, _ = tools.cache.contentOf(path)
    if sha256 != font.file.sha256:
      raise ProjectError(f"{path} does not hold the font that was set: that had the SHA-256 {font.file.sha256}, and "
        f"the file has {sha256}; {remedy}")
    return faceOf(path), sha256
  faces = machineFaces(tools)
  wanted = (font.family.lower(), font.bold, font.italic)
  if wanted not in faces:
    own = [face for (family, _, _), face in sorted(faces.items()) if family == wanted[0]]
    if own:
      raise ProjectError(f"this machine's {own[0].family} has the faces "
        f"{[styleName(face.bold, face.italic) for face in own]} and no {styleName(font.bold, font.italic)} one")
    families = sorted({face.family for face in faces.values()}, key=str.lower)
    raise ProjectError(f"this machine has no font family named {font.family!r}; a font is one of its families by "
      "name, or a font file given by its path (fontFile), which works on every machine. The families here: "
      + ", ".join(families))
  face = faceOf(faces[wanted].path)
  return face, tools.cache.contentOf(face.path)[0]


def requireGlyphs(face, title):
  """Stops unless the font has a glyph for every character of a title's text."""
  missing = sorted({character for line in title.lines for character in line if not face.hasGlyph(ord(character))})
  if missing:
    raise ProjectError(f"the font {face.family} {face.style} ({os.path.basename(face.path)}) has no glyph for "
      + ", ".join(f"{character!r} (U+{ord(character):04X})" for character in missing[:12])
      + (f" and {len(missing) - 12} more" if len(missing) > 12 else "")
      + "; it would draw an empty box there, so the title is refused: choose a font that holds them")


def numbersOn(title, frame):
  """A title's keyframed values on a frame of its shot, in the order of titleValues."""
  return tuple(keyframes.valueAt(getattr(title, name), frame) for name in titleValues)


def numbersOver(title, first, end):
  return list(zip(*(keyframes.valuesOver(getattr(title, name), first, end) for name in titleValues)))


def changes(title, first, end):
  """Whether a title's own numbers change over frames first to end - 1 of its shot."""
  return len(set(numbersOver(title, first, end))) > 1


def rounded(value):
  return int((Fraction(value) + Fraction(1, 2)) // 1)


def levelsOf(colour):
  return tuple(int(colour[place:place + 2], 16) for place in (1, 3, 5))


def escaped(path):
  """A path as it stands between single quotes as an option of a filter in a graph: the colon is escaped for the
  filter's options, and for an apostrophe the quoting is closed, the apostrophe escaped once for the graph and once
  for the options, and the quoting opened again."""
  return path.replace("\\", "/").replace(":", "\\:").replace("'", "'\\\\\\''")


def coverage(tools, face, title, numbers, frame, times, size):
  """The four grey planes of a title with its numbers as on one frame, [4, height, width] in the order of
  `planes`, for a picture of a size that shows the timeline's frame drawn `times` times as large."""
  values = dict(zip(titleValues, numbers))
  width, height = frame[0] * times, frame[1] * times
  across = {"left": "0", "centre": "text_w/2", "right": "text_w"}[title.align]
  down = {"top": "0", "middle": "text_h/2", "bottom": "text_h"}[title.verticalAlign]
  lineUp = {"left": "left", "centre": "center", "right": "right"}[title.align]
  moved = [rounded(values[name] * times) for name in ("shadowX", "shadowY")]
  outline, padding = rounded(values["outline"] * times), rounded(values["boxPadding"] * times)
  with tempfile.TemporaryDirectory() as folder:
    textFile = os.path.join(folder, "title.txt")
    with open(textFile, "w", encoding="utf-8", newline="\n") as text:
      text.write(title.text)

    def drawn(moveX, moveY, more):
      return (f"drawtext=fontfile='{escaped(face.path)}':textfile='{escaped(textFile)}':expansion=none:"
        f"fontsize={max(1, rounded(values['size'] * times))}:fontcolor=white:y_align=font:text_align={lineUp}:"
        f"x='floor({rounded(title.x * times) + moveX}-{across})':y='floor({rounded(title.y * times) + moveY}-{down})'{more}")
    canvas = f"color=c=black:s={width}x{height}:r=1,format=gray"
    border = f":borderw={outline}:bordercolor=white" if outline else ""
    # A blur of under a hundredth of a pixel is none.
    sigma = float(values["shadowBlur"] * times)
    blur = f",gblur=sigma={sigma!r}" if sigma >= 0.01 else ""
    fitted = "" if (width, height) == tuple(size) else f",scale={size[0]}:{size[1]}:flags=area"
    chains = [f"{canvas},{drawn(0, 0, '')}{fitted}[letters]", f"{canvas},{drawn(0, 0, border)}{fitted}[outlined]",
      f"{canvas},{drawn(*moved, border)}{blur}{fitted}[shadow]",
      f"{canvas},{drawn(0, 0, f':box=1:boxcolor=white:boxborderw={padding}')}{fitted}[box]",
      "".join(f"[{plane}]" for plane in planes) + f"vstack=inputs={len(planes)}[title]"]
    graph = os.path.join(folder, "graph.txt")
    with open(graph, "w", encoding="utf-8", newline="\n") as graphFile:
      graphFile.write(";\n".join(chains))
    output, _ = tools.runFFmpeg(["-/filter_complex", graph, "-map", "[title]", "-frames:v", "1", "-f", "rawvideo",
      "-pix_fmt", "gray", "-"], reads=ownRender)
  if len(output) != len(planes) * size[0] * size[1]:
    raise MediaError(f"ffmpeg drew a title as {len(output)} bytes where {len(planes)} planes of {size[0]} by {size[1]} "
      "were asked for")
  return numpy.frombuffer(output, dtype=numpy.uint8).reshape(len(planes), size[1], size[0])


def composed(covered, title, numbers):
  """A title's picture from its four planes, as levels [height, width, 4] of red, green, blue and alpha: the box,
  the shadow, the outline and the letters laid on one another in that order, by the rule in this module's
  docstring."""
  values = dict(zip(titleValues, numbers))
  layers = ((covered[3], title.boxColour, float(values["boxOpacity"])),
    (covered[2], title.shadowColour, float(values["shadowOpacity"])), (covered[1], title.outlineColour, 1.0),
    (covered[0], title.colour, 1.0))
  alpha = numpy.zeros(covered.shape[1:], dtype=numpy.float64)
  light = numpy.zeros((*covered.shape[1:], 3), dtype=numpy.float64)
  for plane, colour, opacity in layers:
    if opacity == 0:
      continue
    share = plane.astype(numpy.float64) / 255 * opacity
    light = light * (1 - share)[..., None] + numpy.array(levelsOf(colour), dtype=numpy.float64) * share[..., None]
    alpha = alpha * (1 - share) + share
  shown = alpha > 0
  colours = numpy.zeros_like(light)
  colours[shown] = light[shown] / alpha[shown][:, None]
  picture = numpy.concatenate([colours, 255 * alpha[..., None]], axis=2)
  return numpy.floor(picture + 0.5).astype(numpy.uint8)


def timesLarger(frame, size):
  """How many times as large as the timeline's frame a title is drawn for a picture of a size: the smallest whole
  number at which the picture is not enlarged."""
  return max(1, -(-size[0] // frame[0]), -(-size[1] // frame[1]))


def picture(tools, face, title, numbers, frame, size):
  """A title's picture with its numbers as on one frame, at a size that shows the timeline's frame: levels
  [height, width, 4] of red, green, blue and alpha."""
  return composed(coverage(tools, face, title, numbers, frame, timesLarger(frame, size), size), title, numbers)


def inkBox(picture):
  """(left, top, right, bottom) of the pixels of a title's picture that hold anything, the right and bottom being
  the first column and row beyond them; None for a picture that holds nothing."""
  rows = numpy.flatnonzero(picture[..., 3].any(axis=1))
  columns = numpy.flatnonzero(picture[..., 3].any(axis=0))
  if not len(rows):
    return None
  return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1
