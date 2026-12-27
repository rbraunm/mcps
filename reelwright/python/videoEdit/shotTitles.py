"""Titles: text as a shot's picture.

How text is drawn. HarfBuzz lays a line's letters out and gives their outlines (textOutlines.py), and the engine draws them as
shapes at whatever size they are shown (titleShapes.py), so no size, no scaling and no motion of a letter goes by whole
pixels, and no character of a text is syntax: an apostrophe, a colon, a percent sign and a brace are drawn as they are.

Where it lies. The text is drawn on a picture of the timeline's frame, transparent elsewhere. A line is as tall as
its font says (ascent plus descent at that size), whatever letters it holds, and as wide as its letters carry it on;
the lines stand under one another, their left ends, middles or right ends in line by align. The point (x, y) of the
frame is where the left end, the middle or the right end of the widest line lies across, and the top of the first
line, the middle of the lines or the bottom of the last line down. The box
is the lines' rectangle grown by boxPadding on every side.

What size means. size is the font's size in pixels of the timeline's frame: the height of its em square, of which
capital letters fill about seven tenths.

Lines that break themselves. A title with a width has every line that is wider broken between words. A line's width
is that of its words, each as its letters are laid out, with a space between each two. Such a line is put into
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
a character the font has no glyph for, in whose place an empty box would stand. Of a font collection the first face is
used."""
import dataclasses
import functools
import itertools
import os
import struct
from fractions import Fraction

from videoEdit import keyframes, textOutlines
from videoEdit.projectFiles import ProjectError
from videoEdit.timelineModel import titleValues

fontExtensions = (".ttf", ".otf", ".ttc")


@dataclasses.dataclass(frozen=True)
class Face:
  """The first face of a font file: its family and style as its name table states them, and whether it is the bold and the
  italic face of its family."""
  path: str
  family: str
  style: str
  bold: bool
  italic: bool

  def hasGlyph(self, character):
    return textOutlines.hasGlyph(self.path, character)

  def advance(self, text):
    """How wide a run of characters is, in ems."""
    return Fraction(textOutlines.shaped(self.path, text).width)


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


@functools.lru_cache(maxsize=None)
def readFace(path, size, modified):
  with open(path, "rb") as fontFile:
    tables = tablesOf(fontFile, path)
    names = namesOf(tableOf(fontFile, tables, b"name", path))
    style = struct.unpack(">H", tableOf(fontFile, tables, b"head", path)[44:46])[0]
  if 1 not in names:
    raise ProjectError(f"{path} does not name its family")
  return Face(path, names[1], names.get(2, ""), bool(style & 1), bool(style & 2))


def faceOf(path):
  """The first face of a font file, read once for as long as the file stays as it is."""
  try:
    found = os.stat(path)
  except FileNotFoundError as error:
    raise ProjectError(f"the font file {path} is not there") from error
  except OSError as error:
    raise ProjectError(f"the font file {path} cannot be read: {error}") from error
  try:
    return readFace(path, found.st_size, found.st_mtime_ns)
  except (struct.error, IndexError) as error:
    raise ProjectError(f"{path} cannot be read as a font: its tables end before they should") from error


def machineFaces(tools):
  """{(family in lower case, bold, italic): Face} of the fonts in this machine's font
  folders; a file that is no font of a kind read here is left out."""
  faces = {}
  for folder in tools.fontFolders:
    for fileName in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
      if fileName.lower().endswith(fontExtensions):
        try:
          face = faceOf(os.path.join(folder, fileName))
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
  missing = sorted({character for line in title.lines for character in line if not face.hasGlyph(character)})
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
  limit = width / size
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


def levelsOf(colour):
  return tuple(int(colour[place:place + 2], 16) for place in (1, 3, 5))
