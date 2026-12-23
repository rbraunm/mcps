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
canvas. An outline whose width is no whole pixel of the drawing (0, or under half a pixel) is none: its layer is
left out, and a letter's edge holds the letters' colour alone at the letters' own coverage.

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

Lines that break themselves. A title with a width has every line that is wider broken between words. A line's width
is that of its words with a space between each two: their letters' advance widths as the font's file states them
(its hmtx table, at the size the letters are drawn at, without kerning and before hinting). Such a line is put into
the fewest lines that hold it with none wider than the width (a word that is wider than the width by itself stands
on a line of its own, which the check then names). Of all the ways to do that, the balanced break is the one whose
widest line is narrowest. A break after punctuation is worth 2 after the end of a sentence (a word that ends in a
full stop, an exclamation mark, a question mark or an ellipsis) and 1 after the end of a clause (a comma, a
semicolon, a colon or a dash), closing quotes and brackets after the mark not counted. Breaks after punctuation are
taken within reason, which is exactly this: among the ways in which no line is narrower than half the widest line of
the balanced break, the one whose breaks are worth most together is taken, and of several worth the same the one
whose widest line is narrowest; where no such way has a break after punctuation, the balanced break is taken, and of
ways equal in all of this the one whose earlier lines hold more words. The space at a break is not drawn. A size
that is keyframed breaks the lines as its largest keyframe needs. A line feed in the text always starts a line, and
a no-break space (U+00A0) is drawn as a space and is no place to break.

The frame a title is laid out in. A render of the timeline as itself lays a title out in the timeline's frame, by
the title's own numbers. A render of one of the timeline's outputs lays it out again in that output's frame, after
the output's window has been taken out of the picture, so no window crops or shrinks a text. With W by H the
timeline's frame and w by h the output's:

  the point (x, y) lies at (x * w / W, y * h / H): the same share of the way across and down the frame;
  the width that lines are broken to is width * w / W: the same share of the frame's width;
  size, outline, the shadow's offsets and blur, and the box's padding are multiplied by h / H, so the letters keep
  their share of the frame's height, and the lines are broken again for the new size and width.

A title's layout for an output states any of x, y and width, in that output's pixels, in place of what the rule
gives, and a scale that multiplies the lengths further.

A font is a family of this machine's fonts by name, with bold and italic choosing among its faces, or a font file
named through the media roots and known by its content. A family this machine does not have is refused, and so is
a character the font has no glyph for: FreeType would draw an empty box in its place without a word. Of a font
collection the first face is used, the only one drawtext opens."""
import dataclasses
import functools
import itertools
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
drawingRule = 2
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
  unitsPerEm: int
  advances: tuple

  def glyphOf(self, code):
    """The number of the glyph a character is drawn with; 0, the glyph for a missing one, where the font has
    none."""
    for first, last, glyph in self.groups:
      if first <= code <= last:
        return glyph + code - first
    for first, last, delta, glyphs in self.segments:
      if first <= code <= last:
        return (code + delta) & 0xFFFF if glyphs is None else glyphs[code - first]
    return 0

  def hasGlyph(self, code):
    return self.glyphOf(code) != 0

  def advance(self, text):
    """How wide a run of characters is, in ems: the advance widths of its glyphs as the font's file states them,
    one after another. The glyphs beyond the last the file gives a width share that one's."""
    return Fraction(sum(self.advances[min(self.glyphOf(ord(character)), len(self.advances) - 1)] for character in text),
      self.unitsPerEm)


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
    head = tableOf(fontFile, tables, b"head", path)
    style, unitsPerEm = struct.unpack(">H", head[44:46])[0], struct.unpack(">H", head[18:20])[0]
    groups, segments, advances = (), (), ()
    if withMap:
      groups, segments = characterMap(tableOf(fontFile, tables, b"cmap", path), path)
      measured = struct.unpack(">H", tableOf(fontFile, tables, b"hhea", path)[34:36])[0]
      widths = tableOf(fontFile, tables, b"hmtx", path)
      advances = tuple(struct.unpack(">H", widths[place:place + 2])[0] for place in range(0, 4 * measured, 4))
      if not advances or unitsPerEm == 0:
        raise ProjectError(f"{path} states no widths for its glyphs, so no line of it can be measured")
  if 1 not in names:
    raise ProjectError(f"{path} does not name its family")
  return Face(path, names[1], names.get(2, ""), bool(style & 1), bool(style & 2), groups, segments, unitsPerEm, advances)


def faceOf(path, withMap=True):
  """The first face of a font file, read once for as long as the file stays as it is."""
  try:
    found = os.stat(path)
  except FileNotFoundError as error:
    raise ProjectError(f"the font file {path} is not there") from error
  except OSError as error:
    raise ProjectError(f"the font file {path} cannot be read: {error}") from error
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
    sha256, size = tools.cache.contentOf(path)
    if (sha256, size) != (font.file.sha256, font.file.size):
      raise ProjectError(f"{path} does not hold the font that was set: that had the SHA-256 {font.file.sha256} and "
        f"{font.file.size} bytes, and the file has {sha256} and {size}; {remedy}")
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


sentenceEnds, clauseEnds = ".!?\u2026", ",;:\u2013\u2014"
closingMarks = "\"')]}\u2019\u201d\u00bb"


def breakWorth(word):
  """What a break after a word is worth: 2 after the end of a sentence, 1 after the end of a clause, else 0."""
  bare = word.rstrip(closingMarks)
  return 2 if bare.endswith(tuple(sentenceEnds)) else 1 if bare.endswith(tuple(clauseEnds)) else 0


def partition(count, lineCount, fits, costOf):
  """count words put into lineCount lines at the least cost: (the cost, where each line ends), or None where no
  such lines exist. fits(first, end) says whether the words first to end - 1 may be a line as far as their width
  goes, and with them every shorter line that ends there; costOf(first, end) is such a line's (worth of the break
  after it, width), or None where it may not be a line. Lines cost (minus the sum of their worths, the widest's
  width); of equals the one whose earlier lines hold more words is taken."""
  held = {0: ((0, 0), ())}
  for line in range(lineCount):
    following = {}
    for end in range(line + 1, count + 1):
      for first in range(end - 1, -1, -1):
        if not fits(first, end):
          break
        if first in held and (found := costOf(first, end)) is not None:
          (worth, widest), ends = held[first]
          cost = (worth - found[0], max(widest, found[1]))
          if end not in following or cost < following[end][0]:
            following[end] = (cost, (*ends, end))
    held = following
  return held.get(count)


def brokenLine(words, wide, space, limit):
  """The lines of one line of words that is wider than a limit, by the rule in this module's docstring; wide are
  the words' widths and space a space's, in the limit's units."""
  count = len(words)
  sums = [0, *itertools.accumulate(wide)]
  span = lambda first, end: sums[end] - sums[first] + (end - first - 1) * space
  fits = lambda first, end: end - first == 1 or span(first, end) <= limit
  lineCount, first = 0, 0
  while first < count:
    first = max(end for end in range(first + 1, count + 1) if fits(first, end))
    lineCount += 1
  (_, widest), balanced = partition(count, lineCount, fits, lambda first, end: (0, span(first, end)))
  worth = lambda first, end: None if 2 * span(first, end) < widest else (
    breakWorth(words[end - 1]) if end < count else 0, span(first, end))
  atPunctuation = partition(count, lineCount, fits, worth)
  ends = atPunctuation[1] if atPunctuation is not None and atPunctuation[0][0] < 0 else balanced
  return [" ".join(words[first:end]) for first, end in zip((0, *ends), ends)]


def broken(face, text, size, width):
  """A text with every line that is wider than a width, at a font size, broken between words, by the rule in this
  module's docstring; the text itself where width is None."""
  if width is None:
    return text
  limit = width / max(1, rounded(size))
  space = face.advance(" ")
  lines = []
  for line in text.split("\n"):
    words = line.split(" ")
    lines += brokenLine(words, [face.advance(word) for word in words], space, limit)
  return "\n".join(lines)


lengths = ("size", "outline", "shadowX", "shadowY", "shadowBlur", "boxPadding")


def laidOut(title, face, frame, into=None, output=None):
  """A title as it is drawn in a frame: its lines broken to its width, and every number in that frame's pixels.
  frame is the timeline's frame, whose pixels the title's numbers count; into the frame it is laid out in, the
  timeline's own unless given, and output the name of the output whose frame that is, for the layout the title
  may have of its own there. The rule is in this module's docstring. What comes back has no width and no layouts
  left: laid out again in its own frame it stays as it is."""
  into = frame if into is None else into
  own = None if output is None else title.layout(output)
  across, down = Fraction(into[0], frame[0]), Fraction(into[1], frame[1])
  scale = down * (1 if own is None or own.scale is None else own.scale)
  placed = lambda name, ruled: ruled if own is None or getattr(own, name) is None else getattr(own, name)
  numbers = {name: keyframes.scaled(getattr(title, name), scale) for name in lengths}
  width = placed("width", None if title.width is None else title.width * across)
  return title.model_copy(update={**numbers, "x": placed("x", title.x * across), "y": placed("y", title.y * down),
    "text": broken(face, title.text, max(keyframes.levelsOf(numbers["size"])), width), "width": None, "layouts": []})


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


def composed(covered, title, numbers, times=1):
  """A title's picture from its four planes, drawn `times` times as large as the timeline's frame, as levels
  [height, width, 4] of red, green, blue and alpha: the box, the shadow, the outline and the letters laid on one
  another in that order, by the rule in this module's docstring."""
  values = dict(zip(titleValues, numbers))
  layers = ((covered[3], title.boxColour, float(values["boxOpacity"])),
    (covered[2], title.shadowColour, float(values["shadowOpacity"])),
    (covered[1], title.outlineColour, 1.0 if rounded(values["outline"] * times) > 0 else 0.0),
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
  times = timesLarger(frame, size)
  return composed(coverage(tools, face, title, numbers, frame, times, size), title, numbers, times)


def inkBox(picture):
  """(left, top, right, bottom) of the pixels of a title's picture that hold anything, the right and bottom being
  the first column and row beyond them; None for a picture that holds nothing."""
  rows = numpy.flatnonzero(picture[..., 3].any(axis=1))
  columns = numpy.flatnonzero(picture[..., 3].any(axis=0))
  if not len(rows):
    return None
  return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1
