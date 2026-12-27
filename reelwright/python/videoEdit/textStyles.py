"""Text styles: how a project's text looks, said once. A style is a font, the letters' colour, an outline, a shadow
and a box; a title names a style and takes from it whatever it does not state itself, so the titles and the lyric
lines of a project share one look and a change of the style changes them all.

A style's lengths are shares of the size of the text that takes them: an outline of 1/24 is a twenty-fourth of the
font's size wide on a title of any size, so one style serves a title and a caption alike. They become the title's
own numbers, in pixels of the timeline's frame, where the title is laid out (shotTitles.laidOut takes the styled
title): outline, shadowX, shadowY, shadowBlur and boxPadding are the style's share times the title's size on each
frame; the opacities, the colours and the font are the style's as they are.

The styles are a file of the project, textStyles.json, by name. The style named project is the one a title takes
unless it names another: it always exists, as `usual` has it until setTextStyle changes it, and the file holds a
style only once it was set."""
import os
from fractions import Fraction
from typing import Self

from pydantic import model_validator

from videoEdit import keyframes
from videoEdit.exactTime import ExactRatio, formatTime
from videoEdit.projectFiles import ProjectError, changeModel, isFile, isPlainName, plainNameRule, readModel
from videoEdit.strictModel import StrictModel
from videoEdit.timelineModel import TitleFont, colourText, loadTimeline, timelineNames, titleColours

stylesFileName = "textStyles.json"
projectStyle = "project"
# What of a title's look a style holds: its font, its colours, the lengths that are shares of the title's size, each
# with the range it is held to, and the opacities.
styleShares = {"outline": (0, Fraction(1, 2)), "shadowX": (-2, 2), "shadowY": (-2, 2), "shadowBlur": (0, 2),
  "boxPadding": (0, 4)}
styleOpacities = ("shadowOpacity", "boxOpacity")
styleFields = ("font", *titleColours, *styleShares, *styleOpacities)


class TextStyle(StrictModel):
  font: TitleFont
  colour: str
  outline: ExactRatio
  outlineColour: str
  shadowX: ExactRatio
  shadowY: ExactRatio
  shadowBlur: ExactRatio
  shadowOpacity: ExactRatio
  shadowColour: str
  boxPadding: ExactRatio
  boxOpacity: ExactRatio
  boxColour: str

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    for name in titleColours:
      if not colourText.match(getattr(self, name)):
        raise ValueError(f"a text style's {name} is #RRGGBB, got {getattr(self, name)[:20]!r}")
    for name, (lowest, highest) in {**styleShares, **{name: (0, 1) for name in styleOpacities}}.items():
      if not lowest <= getattr(self, name) <= highest:
        raise ValueError(f"a text style's {name} is from {lowest} to {highest}"
          + (", as a share of the text's size" if name in styleShares else "") + f", got {formatTime(getattr(self, name))}")
    return self


class TextStyles(StrictModel):
  styles: dict[str, TextStyle]

  @model_validator(mode="after")
  def namesArePlain(self) -> Self:
    if not all(isPlainName(name) for name in self.styles):
      raise ValueError(f"a text style's name is {plainNameRule}, got {[name[:100] for name in self.styles]}")
    return self


def usual():
  """The style named project of a project that has not set it: Franklin Gothic Medium in a warm white, a thin
  outline that is nearly black, and a soft black shadow straight below the letters; no box."""
  return TextStyle(font=TitleFont(family="Franklin Gothic Medium", bold=False, italic=False, file=None),
    colour="#F5F0E6", outline=Fraction(1, 24), outlineColour="#14110F", shadowX=Fraction(0), shadowY=Fraction(1, 18),
    shadowBlur=Fraction(1, 9), shadowOpacity=Fraction(7, 10), shadowColour="#000000", boxPadding=Fraction(1, 4),
    boxOpacity=Fraction(0), boxColour="#000000")


def stylesPath(projectFolder):
  return os.path.join(projectFolder, stylesFileName)


def loadStyles(projectFolder):
  """{name: style} of a project's text styles, the style named project among them."""
  held = readModel(stylesPath(projectFolder), TextStyles).styles if isFile(stylesPath(projectFolder)) else {}
  return {projectStyle: usual(), **held}


def usedBy(projectFolder, name):
  """[(timeline, shot)] of the titles of a project that name a style."""
  return [(timeline, entry.shot) for timeline in timelineNames(projectFolder)
    for entry in loadTimeline(projectFolder, timeline).allEntries for take in entry.takes
    if take.title is not None and take.title.style == name]


def setStyle(projectFolder, name, given):
  """Sets a text style of a project, {field: value} of what is stated in place of what the style held; a new
  style starts as the project's own is. Returns the style."""
  def changed(held):
    styles = {} if held is None else dict(held.styles)
    start = styles[name] if name in styles else styles.get(projectStyle, usual())
    styles[name] = TextStyle.model_validate(start.model_copy(update=given).model_dump(mode="json"))
    return TextStyles(styles=styles)
  return changeModel(projectFolder, stylesPath(projectFolder), TextStyles, changed)[1].styles[name]


def removeStyle(projectFolder, name):
  """Takes a text style off a project; the style named project is then as `usual` has it again. A style that a
  title still names stays."""
  def changed(held):
    if held is None or name not in held.styles:
      raise ProjectError(f"the project has no text style named {name!r:.120} that was set; it has "
        f"{sorted(loadStyles(projectFolder))}" + ("" if name != projectStyle else ", and its style project is as it "
        "is when nothing was set"))
    users = [] if name == projectStyle else usedBy(projectFolder, name)
    if users:
      raise ProjectError(f"the text style {name} is still the style of shot {users[0][1]} of the timeline {users[0][0]}"
        + (f" and of {len(users) - 1} more titles" if len(users) > 1 else "")
        + "; give its titles another (changeTitle with textStyle) first")
    return TextStyles(styles={other: style for other, style in held.styles.items() if other != name})
  changeModel(projectFolder, stylesPath(projectFolder), TextStyles, changed)


def styled(title, style):
  """A title with everything it leaves to its style stated: the style's font, colours and opacities, and for each
  length the style's share of the title's size, on every frame."""
  taken = {name: getattr(style, name) for name in ("font", *titleColours, *styleOpacities) if getattr(title, name) is None}
  shares = {name: keyframes.scaled(title.size, getattr(style, name)) for name in styleShares if getattr(title, name) is None}
  return title.model_copy(update={**taken, **shares})


def described(style):
  """A style for a result: its font, and each number as text."""
  font = style.font
  return {"font": {"family": font.family, "bold": font.bold, "italic": font.italic} if font.file is None
    else {"file": font.file.model_dump(mode="json")},
    **{name: formatTime(getattr(style, name)) if name in styleShares or name in styleOpacities else getattr(style, name)
      for name in styleFields[1:]}}
