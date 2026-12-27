"""Operations on text: titles, their styles and lyric lines."""
import os
from fractions import Fraction
from typing import Literal

import pydantic
from pydantic import ConfigDict

from editSurface.registry import Exact, operation
from editSurface.timingOperations import startFrame
from videoEdit import shotTitles, songMap, textStyles, timelineEdits as edits, timelineModel
from videoEdit.projectFiles import ProjectError

fontWords = ("font", "fontFile", "bold", "italic")


class Style(pydantic.BaseModel):
  """How a text looks and stands. font: a family of this machine by name, with bold and italic, or fontFile, a full path;
  colours #RRGGBB; size, outline, shadowX, shadowY, shadowBlur, boxPadding, x, y, width in pixels of the timeline's frame."""
  model_config = ConfigDict(extra="forbid", strict=True)
  font: str | None = None
  fontFile: str | None = None
  bold: bool | None = None
  italic: bool | None = None
  size: Exact | None = None
  colour: str | None = None
  outline: Exact | None = None
  outlineColour: str | None = None
  shadowX: Exact | None = None
  shadowY: Exact | None = None
  shadowBlur: Exact | None = None
  shadowOpacity: Exact | None = None
  shadowColour: str | None = None
  boxPadding: Exact | None = None
  boxOpacity: Exact | None = None
  boxColour: str | None = None
  x: Exact | None = None
  y: Exact | None = None
  width: Exact | None = None
  align: Literal["left", "centre", "right"] | None = None
  verticalAlign: Literal["top", "middle", "bottom"] | None = None

  @property
  def fields(self):
    return {name: getattr(self, name) for name in type(self).model_fields if name not in fontWords and getattr(self, name) is not None}

  @property
  def ofFont(self):
    return [getattr(self, name) for name in fontWords]


class Layout(pydantic.BaseModel):
  model_config = ConfigDict(extra="forbid", strict=True)
  x: Exact | None = None
  y: Exact | None = None
  width: Exact | None = None
  scale: Exact | None = None

  @property
  def stated(self):
    return {name: value for name in edits.layoutValues if (value := getattr(self, name)) is not None}


def styleNamed(edit, name):
  styles = textStyles.loadStyles(edit.folder)
  if name not in styles:
    raise ProjectError(f"the project has no text style named {name!r:.120}; it has {sorted(styles)}, and setTextStyle makes one")
  return styles[name]


def fontOf(edit, held, font, fontFile, bold, italic):
  """The font a text was given, or None where none is named: a family, a file, or the family held with another bold or italic."""
  if font is not None and fontFile is not None:
    raise ProjectError("a font is a family by name (font) or a font file by its path (fontFile), not both")
  if fontFile is not None:
    if bold or italic:
      raise ProjectError("a font file is one face; bold and italic choose among the faces of a family")
    if not os.path.isfile(fontFile):
      raise ProjectError(f"{fontFile} is not a file; fontFile is the full path of a .ttf, .otf or .ttc font")
    shotTitles.faceOf(fontFile)
    sha256, size = edit.tools.cache.contentOf(fontFile)
    return timelineModel.TitleFont(file=timelineModel.FontFile(file=edit.roots.referenceFor(edit.folder, fontFile), sha256=sha256, size=size))
  if font is None and bold is None and italic is None:
    return None
  family = font if font is not None else held.family
  if family is None:
    raise ProjectError("the font so far is a font file, which is one face; name a family (font) for bold or italic")
  was = held if held.file is None else None
  return timelineModel.TitleFont(family=family, bold=(was.bold if was else False) if bold is None else bold,
    italic=(was.italic if was else False) if italic is None else italic)


@operation("text", "text caption lower third credit write words on screen")
def placeTitle(edit, track: str, text: str, length: int, start: int | None = None, atSongTime: Exact | None = None, textStyle: str = "project",
    style: Style | None = None, fadeIn: int = 0, fadeOut: int = 0):
  """Places a title: a shot whose picture is text on a transparent frame, a layer with everything a shot has. Returns its number as
  shot. text: lines parted by line feeds, every character drawn as it is. It looks as the project's textStyle says
  (setTextStyle), and style states what this title has of its own. Left out, it stands in the middle of the frame, a twelfth
  of its height in size, and breaks its lines at nine tenths of the frame's width (width 0: never). align and verticalAlign say
  which edge of the text lies on x and y. fadeIn, fadeOut: frames, as keyframes of opacity. In every output it is laid out
  again by its share of that frame. pictures: title shows it across its life."""
  cut, style = edit.cut, style or Style()
  shot = cut.nextShot
  font = fontOf(edit, styleNamed(edit, textStyle).font, *style.ofFont)
  edits.placeTitle(cut, track, startFrame(cut, start, atSongTime), length, edits.titleWith(cut, text, font, {**style.fields, "style": textStyle}), fadeIn, fadeOut)
  return {"shot": shot}


@operation("text", "edit text font size position colour of a title")
def changeTitle(edit, shot: int, text: str | None = None, textStyle: str | None = None, style: Style | None = None, follow: list[str] | None = None,
    fadeIn: int | None = None, fadeOut: int | None = None, replace: bool = False):
  """Changes a title; what is left out stays. style: what it states of its own; follow: the names of what it leaves to its text
  style again (font, colour, outline, outlineColour, shadowX ... boxOpacity). fadeIn, fadeOut write its opacity anew;
  replace: keyframes the opacity or a number has may go."""
  held = edit.cut.located(shot)[1].title
  if held is None:
    raise ProjectError(f"shot {shot} shows no title; placeTitle places one")
  style = style or Style()
  fields = {**style.fields, **({} if textStyle is None else {"style": textStyle})}
  keyed = [name for name in fields if edits.keyframes.isKeyed(getattr(held, name, None))]
  opacity = edit.cut.located(shot)[1].opacity
  if keyed or ((fadeIn is not None or fadeOut is not None) and edits.keyframes.isKeyed(opacity)):
    edit.losing(replace, f"the keyframes of {', '.join([*keyed, *(['opacity'] if fadeIn is not None or fadeOut is not None else [])])} of shot {shot}")
  base = held.font if held.font is not None else styleNamed(edit, fields.get("style", held.style)).font
  edits.changeTitle(edit.cut, shot, text, fontOf(edit, base, *style.ofFont), fields, fadeIn, fadeOut, follow or ())


@operation("text", "title in vertical version position per output")
def layoutTitle(edit, shot: int, output: str, layout: Layout | None = None):
  """Gives a title a place of its own in one output: layout with x, y and width in pixels of that output's frame and scale, by which
  its size is multiplied there. Without layout it follows the rule there again."""
  edits.setTitleLayout(edit.cut, shot, output, {} if layout is None else layout.stated)


@operation("project", "font default text look restyle all titles")
def setTextStyle(edit, textStyle: str = "project", style: Style | None = None, remove: bool = False):
  """Sets how the project's text looks, once: every title and lyric line takes its textStyle (project unless it names another) for
  whatever it does not state itself, in every timeline and output. Here outline, shadowX, shadowY, shadowBlur and boxPadding are
  shares of the text's size (an outline of 0.04), so one style serves large and small; size and place are each title's own. A
  new style starts as the project's. remove takes one off that no title names; project then is as it was at first."""
  edit.settle()
  if remove:
    textStyles.removeStyle(edit.folder, textStyle)
    return
  styles, style = textStyles.loadStyles(edit.folder), style or Style()
  held = styles.get(textStyle, styles[textStyles.projectStyle])
  given, font = style.fields, fontOf(edit, held.font, *style.ofFont)
  strays = sorted(set(given) & {"size", "x", "y", "width", "align", "verticalAlign"})
  if strays or not (given or font):
    raise ProjectError(f"a text style holds font, colours, outline, shadow and box; {strays or 'nothing'} is each title's own")
  given.update({} if font is None else {"font": font})
  users = textStyles.usedBy(edit.folder, textStyle)
  face = shotTitles.resolvedFont(edit.tools, edit.roots, edit.folder, held.model_copy(update=given).font)[0]
  for timeline, shot in users:
    title = timelineModel.loadTimeline(edit.folder, timeline).located(shot)[1].title
    if title is not None and title.font is None:
      shotTitles.requireGlyphs(face, title)
  textStyles.setStyle(edit.folder, textStyle, given)
  edit.context = None
  return {"titlesRestyled": len(users)}


@operation("text", "subtitles karaoke song words captions")
def placeLyrics(edit, track: str, textStyle: str = "project", style: Style | None = None, firstLine: int | None = None, lastLine: int | None = None,
    lead: int = 0, hold: int = 0, fadeIn: int = 3, fadeOut: int = 3, layouts: dict[str, Layout] | None = None, remove: bool = False, replace: bool = False,
    pairs: list[int] = []):
  """Places the song's lyric lines (setSongLyrics) as titles on a track, each over its time in the song, in place of those an
  earlier call put there. A caption unless style says otherwise: an eighteenth of the frame's height in size, at the bottom.
  lead, hold: frames a line shows early and longer, up to the next one. pairs: the first lines of two that stand together, one under the other,
  from the start of the first to the end of the second, where lines sung fast would each be gone before they are read. layouts: {output: layout} of every line there.
  remove takes the track's lyric titles away. replace: lyric titles changed by hand since may go."""
  cut, skipped, style = edit.cut, [], style or Style()
  earlier = [entry for entry in cut.track(track).entries if entry.title is not None and entry.title.lyricLine is not None]
  if remove:
    edits.placeLyrics(cut, track, [], None, 0, 0, 0, 0, skipped)
    return {"removed": len(earlier)}
  song = songMap.loadSong(edit.folder)
  first, last = 1 if firstLine is None else firstLine, len(song.lyrics) if lastLine is None else lastLine
  if not 1 <= first <= last <= len(song.lyrics):
    raise ProjectError(f"the song has {len(song.lyrics)} lyric lines, numbered from 1; got lines {first} to {last}")
  caption = {"size": Fraction(cut.height, 18), "y": Fraction(cut.height * 9, 10), "verticalAlign": "bottom", "style": textStyle, **style.fields}
  font = fontOf(edit, styleNamed(edit, textStyle).font, *style.ofFont)
  strays = [number for number in pairs if not first <= number < last or number - 1 in pairs]
  if strays:
    raise ProjectError(f"a pair is a line and the one after it, both of the lines {first} to {last} and in no other pair; got {strays[:20]}")
  if earlier and not replace:
    own = [entry.shot for entry in earlier if entry.masks or entry.colour != timelineModel.neutralColour() or entry.look != timelineModel.neutralLook()
      or entry.transform != timelineModel.identityTransform() or entry.title.text != "\n".join(line.text for line in
        song.lyrics[entry.title.lyricLine - 1:entry.title.lyricLine + entry.title.text.count("\n")])]
    if own:
      edit.losing(False, f"what was changed by hand of the lyric titles {own[:20]}")
  frameOf = lambda time: cut.songStart + int((time * cut.frameRate + Fraction(1, 2)) // 1)
  lines = []
  for number in range(first, last + 1):
    if number - 1 not in pairs:
      shown = song.lyrics[number - 1:number + (number in pairs)]
      lines.append((number, frameOf(shown[0].start), max(frameOf(shown[-1].end), frameOf(shown[0].start) + 1), "\n".join(line.text for line in shown)))

  def titled(text, number):
    title = edits.titleWith(cut, text, font, caption, lyricLine=number)
    title.layouts = edits.titleLayouts(cut, {name: layout.stated for name, layout in (layouts or {}).items()})
    return title
  edits.placeLyrics(cut, track, lines, titled, lead, hold, fadeIn, fadeOut, skipped)
  placed = [entry for entry in cut.track(track).entries if entry.title is not None and entry.title.lyricLine is not None]
  for entry in placed:
    edit.link("placeLyrics", entry.shot, ["start", "length", "takes"], {"song": "lyrics"}, {"setting": "placeInTheSong"})
  return {"placed": len(placed), "shots": [placed[0].shot, placed[-1].shot] if placed else [], "replaced": len(earlier), **({"skippedLines": skipped} if skipped else {})}
