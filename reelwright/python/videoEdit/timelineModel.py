"""The timeline: a project's timelines/<name>.json. Tracks hold entries; an entry is a slot of whole frames on the
timeline (start and length) filled from one of its takes. Every number of frames counts frames of the timeline's
own rate, frame 0 being its first; a time on the timeline is frame / frameRate.

Shots are numbered once and keep their number for life: a number is never given to another entry.

A take shows a logged source, or another timeline of the project as if it were a clip (its frames are that
timeline's frames as a render has them, at its own frame rate and size, opaque, without its sound), from a place
in it. An unsynced take names that place (sourceIn, the source time shown on
the entry's first frame); a synced take follows the song by its source's measured sync offset, so moving the entry
moves the take's place with it. An entry's speed is a keyframed value, source seconds per second of the timeline on
each of its frames: every frame shows the source time of the frame before it plus that frame's speed over the frame
rate (shotTime.py), and the source frame shown is the one on screen at that time. With inBetweens "blend" or
"motion" the frames whose time falls between two source frames are pictures generated from the frames around them.

Tracks are layers, listed from the bottom. A track and an entry each have an opacity; an entry has a transform; and
each is laid over what is below with a blend mode, the entry's own or, where it names none, its track's. Opacity
and every value of a transform are keyframed values (keyframes.py): an entry's count frames from its own first
frame, a track's frames of the timeline.

A transform places the picture of an entry, which is first fitted inside the frame, centred. Its numbers are pixels
of the timeline's frame, x to the right and y down. The anchor is a point of the fitted picture, counted from the
picture's centre. The picture is scaled by scale and turned by rotation degrees clockwise about its anchor, and the
anchor is put position away from where it lay. crop takes pixels of the fitted picture off its four sides.

A take may show one colour in place of a source (fill): every pixel of the frame, opaque, on every frame of its
shot, which is then a layer like any other.

A take that shows none of these is an adjustment: its entry has no picture of its own, and its
colour settings, masks, opacity and blend mode apply to the frame as the layers below it have built it.

An entry and a track each have colour settings (shotColour.py): four keyframed numbers, curves and the table of a
.cube file, applied to the entry's picture, the entry's own first and then its track's.

An entry's masks say where its picture shows (shotMasks.py): each a shape drawn in pixels of the timeline's frame, or
the picture of another shot of the timeline used as a matte, combined in the order they are listed.

A take may show a title in place of a source: text drawn in a font (shotTitles.py) on a picture of the timeline's
frame that is transparent wherever nothing is drawn. Such a shot is a layer like any other: it has its slot, its
opacity, transform, masks, colour settings, blend mode and transitions.

Sound (cutSound.py). Beside the tracks of pictures a timeline has sound tracks, whose shots play the sound of a
logged source and show nothing, and a shot of a picture track may have its own source's sound on. Either is the
shot's `sound`: a gain in decibels and a pan, the frames over which it fades in and out, and what is done to it, in order
(soundFilters.py). A track has a gain, a pan and filters too, the song and the whole mix have filters, the song or a track may
duck under others, and the whole mix may be brought to a loudness. The values of sounds are keyframed at any time, not on whole
frames alone.

Looks (shotLooks.py). An entry and a track each have a look: a blur, a sharpening, a glow, film grain, a vignette
and a key, each with keyframed numbers, applied to the entry's picture after its colour settings, the entry's own
and then its track's; an adjustment's look works on the frame below it.

Outputs (cutOutputs.py). A timeline is rendered as itself, or as one of its named outputs: a frame of another
size or shape that shows a window of the timeline's frame, encoded and with sound as the output states. Where the
window lies is keyframed, for the whole output on the timeline's frames, and for a shot, which then decides on its
own frames, as one of the shot's reframes.

The file leaves out every field that is as its default here says, and has one line for every shot, so that an edit writes
anew the lines of the shots it touched. A timeline that was read is held: an edit works on opened(), which shares with it
every shot until one is asked for by located() or mine(), and settle() then checks what it touched and no more."""
import bisect
import copy
import dataclasses
import json
import os
import re
import unicodedata
from fractions import Fraction
from typing import Self

from pydantic import PrivateAttr, ValidationError, model_validator

from videoEdit.blendModes import blendModes
from videoEdit.drawings import Drawing, shapeValues
from videoEdit.exactTime import ExactRatio, ExactTime, formatTime, parseTime
from videoEdit.expressions import limits
from videoEdit.keyframes import Animated, AnimatedSound, ofSound, easings, isDriven, isKeyed, levelsOf, mostFrames
from videoEdit.layerEffects import Effect, kinds
from videoEdit.mediaRoots import MediaReference
from videoEdit.projectFiles import (ProjectError, changeModel, isPlainName, lights, namesIn, plainNameRule, problemsOf, readModel,
  requirePlainName, running)
from videoEdit.sceneSpace import Camera, Depth
from videoEdit.strictModel import StrictModel, hold
from videoEdit.textMotion import TextMotion

timelinesFolderName = "timelines"
# What a field is when a timeline's file leaves it out; the texts parsed later give these very objects.
nought, one = parseTime("0"), parseTime("1")
frameSides = (64, 8192)
frameRates = (1, 240)
# An MP4 counts time in whole ticks of a 32-bit time scale, and a render's time scale is a multiple of the rate's
# numerator.
largestRateNumerator = 2 ** 31 - 1
# The most 16 by 16 blocks a frame of the highest H.264 level (6.2) holds: 8192 by 4320 fits, either way up.
largestFrameBlocks = 139264
largestScale = 64
# How far, in pixels of the frame, a picture's anchor may lie from its centre and the anchor be moved: eight times
# the largest frame's side, far beyond where any of a picture is still in the frame.
largestOffset = 8 * frameSides[1]
# Ten thousand turns either way.
largestRotation = 3600000
# Source seconds per second of the timeline: an hour of source in a twenty-fifth of a second.
largestSpeed = 90000
# A take's place in its source, in seconds either side of the source's start: as far as the longest timeline runs
# at one frame a second. A clip holds no time before its start; a still holds its one frame at every time.
largestSourceTime = mostFrames
cropSides = ("cropLeft", "cropTop", "cropRight", "cropBottom")
shotValues = ("opacity", "positionX", "positionY", "scale", "rotation", "anchorX", "anchorY", *cropSides, "speed")
inBetweenKinds = ("none", "blend", "motion")
# How the edge of a wipe travels: to the right means that the incoming shot is uncovered from the left.
wipeKinds = ("wipeRight", "wipeLeft", "wipeDown", "wipeUp", "lumaWipe")
transitionKinds = ("crossfade", "dipToBlack", "dipToWhite", *wipeKinds)
transitionPlaces = ("centred", "endsAtCut", "startsAtCut")
handleKinds = ("source", "hold")
colourValues = ("exposure", "contrast", "saturation", "warmth", "tint", "hue", "vibrance", "highlights", "shadows")
# What each number of a colour's settings is when it changes nothing, and the range it is held to.
colourRanges = {"exposure": (0, -8, 8), "contrast": (1, 0, 8), "saturation": (1, 0, 8), "warmth": (0, -4, 4),
  "tint": (0, -4, 4), "hue": (0, -180, 180), "vibrance": (0, -1, 4), "highlights": (0, -1, 1), "shadows": (0, -1, 1)}
# The wheels of a colour's settings, each a number for red, green and blue: what changes nothing, and the range.
wheelRanges = {"lift": (0, -1, 1), "gamma": (1, Fraction(1, 10), 10), "gain": (1, 0, 8)}
wheelChannels = ("red", "green", "blue")
# What a range of colour is changed by, each keyframed: what changes nothing, and the range it is held to.
changeRanges = {name: colourRanges[name] for name in ("exposure", "warmth", "tint", "hue", "saturation")}
mostColourRanges = 16
rangeValue = re.compile(r"\Arange([1-9][0-9]?)\.([a-z]+)\Z")
curveNames = ("master", "red", "green", "blue")
curvePoints = (2, 64)
# A gain in decibels: 96 down is under the last bit of 16-bit sound, 24 up is sixteen times the level.
gainRange = (-96, 24)
trackKinds = ("picture", "sound")
# What can be done to a sound (soundFilters.py): per filter its numbers, each keyframed, as (what it is when nothing else is
# said, least, most), and its settings, which stay. Frequencies are hertz, levels and gains decibels, times seconds.
allFrequencies = (10, 20000)
soundNumbers = {"highPass": {"frequency": (80, *allFrequencies)}, "lowPass": {"frequency": (8000, *allFrequencies)},
  "lowShelf": {"frequency": (150, *allFrequencies), "gain": (0, -48, 24), "resonance": (Fraction(7, 10), Fraction(1, 10), 10)},
  "highShelf": {"frequency": (5000, *allFrequencies), "gain": (0, -48, 24), "resonance": (Fraction(7, 10), Fraction(1, 10), 10)},
  "bell": {"frequency": (1000, *allFrequencies), "gain": (0, -48, 24), "resonance": (1, Fraction(1, 10), 60)},
  "notch": {"frequency": (50, *allFrequencies), "resonance": (30, Fraction(1, 2), 200)},
  "gate": {"threshold": (-45, -96, 0), "floor": (-60, -96, 0), "attack": (Fraction(1, 500), 0, 1), "hold": (Fraction(1, 10), 0, 5),
    "release": (Fraction(3, 20), 0, 5)},
  "expander": {"threshold": (-40, -96, 0), "ratio": (2, 1, 20), "floor": (-24, -96, 0), "attack": (Fraction(1, 200), 0, 1), "release": (Fraction(1, 5), 0, 5)},
  "compressor": {"threshold": (-20, -96, 0), "ratio": (3, 1, 100), "attack": (Fraction(1, 100), 0, 1), "release": (Fraction(3, 20), 0, 5), "knee": (6, 0, 40),
    "makeup": (0, -48, 48)},
  "limiter": {"ceiling": (-1, -60, 0), "release": (Fraction(2, 25), 0, 5)},
  "deEsser": {"frequency": (6000, 1000, 16000), "threshold": (-35, -96, 0), "most": (10, 0, 48)},
  "denoise": {"amount": (12, 0, 60)}, "declick": {}, "declip": {},
  "drive": {"amount": (6, 0, 48)}, "gain": {"amount": (0, -96, 48)}, "width": {"amount": (1, 0, 4)},
  "echo": {"delay": (Fraction(3, 10), Fraction(1, 1000), 3), "feedback": (Fraction(3, 10), 0, Fraction(19, 20)), "wet": (-10, -96, 12), "frequency": (6000, *allFrequencies)}}
soundSettings = {"highPass": {"slope": (24, 12, 48)}, "lowPass": {"slope": (24, 12, 48)}, "notch": {"harmonics": (1, 1, 20)},
  "denoise": {"noiseStart": (None, 0, 86400), "noiseEnd": (None, 0, 86400)}, "declick": {"sensitivity": (Fraction(1, 2), 0, 1)}, "declip": {"level": (None, -60, 0)},
  "echo": {"ring": (1, 0, 1)}}
mostFilters = 16
retimeKinds = ("keepPitch", "withPitch")
duckingKinds = ("shots", "level")
maskShapes = ("rectangle", "ellipse", "outline", "matte")
# How a mask changes what the masks before it left of the picture; the levels are 0 to 255, m the mask's own and M
# what was left: add max(M, m), subtract min(M, 255 - m), intersect min(M, m).
maskCombines = ("add", "subtract", "intersect")
# picture: the mask is drawn on the shot as it lies in the frame without its transform, and moves with it. frame:
# the mask stays where it is drawn in the frame, whatever the shot's transform.
maskSpaces = ("picture", "frame")
matteChannels = ("brightness", "alpha")
boxValues = ("centreX", "centreY", "width", "height", "rotation")
outlinePoints = (3, 64)
maskValue = re.compile(r"\Amask([1-9][0-9]{0,2})\.([a-zA-Z]+)([1-9][0-9]?)?\Z")
# A title's keyframed values, each with the range it is held to: the font size, the width of the outline and the
# shadow's offsets in pixels of the timeline's frame, how far the shadow is blurred (the standard deviation, in
# those pixels), how far the box reaches beyond the text, and the opacities of shadow and box.
titleRanges = {"size": (4, 2048), "outline": (0, 256), "shadowX": (-2048, 2048), "shadowY": (-2048, 2048),
  "shadowBlur": (0, 256), "shadowOpacity": (0, 1), "boxPadding": (0, 2048), "boxOpacity": (0, 1)}
titleValues = tuple(titleRanges)
titleColours = ("colour", "outlineColour", "shadowColour", "boxColour")
titleAligns = ("left", "centre", "right")
titleVerticalAligns = ("top", "middle", "bottom")
longestTitle = 2000
mostTitleLines = 40
colourText = re.compile(r"\A#[0-9a-fA-F]{6}\Z")
# The keyframed numbers of a look's parts, each with the range it is held to. Lengths are pixels of the timeline's
# frame: a blur's and a glow's radius are the standard deviation of a Gaussian blur.
lookRanges = {"blur": (0, 256), "sharpen": (0, 8)}
glowRanges = {"strength": (0, 4), "threshold": (0, Fraction(99, 100)), "radius": (0, 256)}
grainRanges = {"amount": (0, 64)}
vignetteRanges = {"amount": (0, 1), "radius": (0, 2), "softness": (Fraction(1, 100), 2)}
keyRanges = {"tolerance": (Fraction(1, 1000), 1), "softness": (0, 1), "despill": (0, 1)}
# What cleans a clip's own frames (shotCleaning.py), each a number that stays over the shot, with its range; 0 is none.
cleanRanges = {"deblock": (0, 10), "denoise": (0, 40), "deband": (0, 32), "lines": (0, 4), "deflicker": (0, 1)}
lookParts = {"glow": glowRanges, "grain": grainRanges, "vignette": vignetteRanges, "key": keyRanges}
glowBlends = ("screen", "add")
keyKinds = ("chroma", "luma")
grainSizes = (1, 64)
largestSeed = 2 ** 31 - 1
# How an output's frame takes the timeline's when its zoom is 1: all of it, with bars where the shapes differ
# (fit), or as much as fills it, the rest cropped away (fill).
outputFramings = ("fit", "fill")
framingValues = ("centreX", "centreY", "zoom")
# The scalers, by the names and the weights of ffmpeg's (imageWeights.py), that are offered for bringing the timeline's frame to an output's size.
outputScalers = ("bicubic", "lanczos", "spline", "bilinear")
# The presets of x264 that reorder at most two frames, as the join of a render's pieces counts on.
outputPresets = ("veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow")
outputPixelFormats = ("yuv420p", "yuv422p", "yuv444p", "yuv420p10le", "yuv422p10le", "yuv444p10le")
qualityRange = (0, 51)
# Kilobits a second: of the picture, and of the sound in AAC.
bitrateRange = (100, 400000)
soundBitrateRange = (32, 512)


class FontFile(StrictModel):
  """A font file of a title: where it lies, and the SHA-256 and size of what it held when it was set."""
  file: MediaReference
  sha256: str
  size: int


class TitleFont(StrictModel):
  """The font of a title: a family of this machine's fonts by its name, with whether its bold and its italic face
  is meant, or a font file, known by its content."""
  family: str | None = None
  bold: bool = False
  italic: bool = False
  file: FontFile | None = None

  @model_validator(mode="after")
  def isNamedOnce(self) -> Self:
    if (self.family is None) == (self.file is None):
      raise ValueError("a title's font is a family of this machine's fonts or a font file, one of the two")
    if self.file is not None and (self.bold or self.italic):
      raise ValueError("a font file is one face: bold and italic choose among the faces of a family")
    if self.family is not None and (not self.family.strip() or len(self.family) > 100 or not self.family.isprintable()):
      raise ValueError(f"a font family's name is 1 to 100 printable characters, got {self.family[:120]!r}")
    return self


class TitleLayout(StrictModel):
  """Where a title stands in one output's frame, in place of what the rule gives it there (shotTitles.py): the
  point x, y and the widest a line may be, width, each in pixels of that output's frame, and scale, by which the
  title's size and its other lengths are multiplied there. What is null follows the rule."""
  output: str
  x: ExactRatio | None = None
  y: ExactRatio | None = None
  width: ExactRatio | None = None
  scale: ExactRatio | None = None

  @model_validator(mode="after")
  def statesSomething(self) -> Self:
    stated = (self.x, self.y, self.width, self.scale)
    if all(number is None for number in stated):
      raise ValueError(f"a title's layout for the output {self.output[:100]} states at least one of x, y, width and "
        "scale; one that states none is no layout")
    if any(place is not None and abs(place) > largestOffset for place in (self.x, self.y)) or (
        self.width is not None and not 0 < self.width <= largestOffset) or (self.scale is not None
        and not Fraction(1, largestScale) <= self.scale <= largestScale):
      raise ValueError(f"a title's layout for an output has x and y within {largestOffset} pixels of the frame's "
        f"corner, a width above 0 and up to {largestOffset} pixels, and a scale from 1/{largestScale} to "
        f"{largestScale}; got {[None if number is None else formatTime(number) for number in stated]}")
    return self


class Title(StrictModel):
  """Text as a shot's picture. text holds the lines, parted by line feeds; every other character is drawn as it
  is. x and y are a point of the timeline's frame, in its pixels from the top left corner: the lines' left ends,
  their middles or their right ends lie on x by align, and the top of the first line, the middle of the lines or
  the bottom of the last lies on y by verticalAlign, a line being as tall as its font says whatever letters it
  holds. size is the font's size in pixels of the timeline's frame: the height of the font's em square. Colours are
  #RRGGBB, the levels of red, green and blue as layers are laid on one another. width is the widest a line may be,
  in pixels of the timeline's frame: a line that is wider is broken between words (shotTitles.py), and null leaves
  every line as it is written. layouts holds what the title has of its own in single outputs. lyricLine is the
  number, from 1, of the song's lyric line a title was placed for by placeLyrics, and null for any other. style
  names a text style of the project (textStyles.py): the font, the colours, the outline, the shadow and the box
  are the style's wherever the title holds null for them, and its own where it states them."""
  text: str
  style: str = "project"
  font: TitleFont | None = None
  size: Animated
  colour: str | None = None
  outline: Animated | None = None
  outlineColour: str | None = None
  shadowX: Animated | None = None
  shadowY: Animated | None = None
  shadowBlur: Animated | None = None
  shadowOpacity: Animated | None = None
  shadowColour: str | None = None
  boxPadding: Animated | None = None
  boxOpacity: Animated | None = None
  boxColour: str | None = None
  x: ExactRatio
  y: ExactRatio
  width: ExactRatio | None = None
  align: str = "centre"
  verticalAlign: str = "middle"
  layouts: list[TitleLayout] = []
  lyricLine: int | None = None
  motion: TextMotion | None = None

  @property
  def lines(self):
    return self.text.split("\n")

  @property
  def ownValues(self):
    """The names of the keyframed values the title states itself; the others are its style's."""
    return tuple(name for name in titleValues if getattr(self, name) is not None)

  def layout(self, output):
    """The title's layout of its own for an output, by the output's name, or None."""
    return next((layout for layout in self.layouts if layout.output == output), None)

  @model_validator(mode="after")
  def canBeDrawn(self) -> Self:
    lines = self.lines
    unprinted = sorted({f"U+{ord(character):04X}" for line in lines for character in line
      if unicodedata.category(character) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")})
    if not 1 <= len(self.text) <= longestTitle or len(lines) > mostTitleLines or not self.text.strip() or unprinted:
      raise ValueError(f"a title's text is 1 to {longestTitle} characters in at most {mostTitleLines} lines parted by "
        "line feeds, with at least one character that is not a space and none that has no picture (a tab, a carriage "
        f"return, another control or format character); got {len(self.text)} characters in {len(lines)} lines"
        + (f", among them {unprinted[:8]}" if unprinted else ""))
    if not isPlainName(self.style):
      raise ValueError(f"a title's style is a text style of the project by its name, which is {plainNameRule}, got "
        f"{self.style[:120]!r}")
    for name, (lowest, highest) in titleRanges.items():
      if getattr(self, name) is not None:
        requireLevels(f"a title's {name}", getattr(self, name), lowest, highest, f"from {lowest} to {highest}")
    for name in titleColours:
      if getattr(self, name) is not None and not colourText.match(getattr(self, name)):
        raise ValueError(f"a title's {name} is #RRGGBB, got {getattr(self, name)[:20]!r}")
    if self.align not in titleAligns or self.verticalAlign not in titleVerticalAligns:
      raise ValueError(f"a title's align is one of {list(titleAligns)} and its verticalAlign one of "
        f"{list(titleVerticalAligns)}, got {self.align!r} and {self.verticalAlign!r}")
    if any(abs(place) > largestOffset for place in (self.x, self.y)):
      raise ValueError(f"a title's x and y lie within {largestOffset} pixels of the frame's corner, got "
        f"{formatTime(self.x)} and {formatTime(self.y)}")
    if self.width is not None and not 0 < self.width <= largestOffset:
      raise ValueError(f"a title's width is the widest a line may be, above 0 and up to {largestOffset} pixels, or "
        f"null for lines that are never broken; got {formatTime(self.width)}")
    named = [layout.output for layout in self.layouts]
    if len(set(named)) != len(named):
      raise ValueError(f"a title has one layout an output, got {[output[:100] for output in named]}")
    sung = None if self.motion is None or self.motion.sung is None else self.motion.sung.starts
    sungTo = None if self.motion is None or self.motion.sung is None else self.motion.sung.ends
    if sungTo is not None and (sung is None or len(sungTo) != len(sung) or any(end < start for start, end in zip(sung, sungTo))):
      raise ValueError("the frames on which words end to be sung (ends) go with those on which they start (starts), one for each, none before its start")
    if sung is not None and len(sung) != len(self.text.split()):
      raise ValueError(f"the title {self.text[:40]!r} has {len(self.text.split())} words and is told {len(sung)} frames on which one "
        "starts to be sung; there is one for each word")
    if self.lyricLine is not None and not 1 <= self.lyricLine <= mostFrames:
      raise ValueError(f"a title's lyricLine is the number of a lyric line, from 1, got {self.lyricLine}")
    return self


# How far a shot of a film's plan is: a stand-in for want of better, a rough drawing held for its length, its layout played, the shot drawn
# as it moves; or nothing said, which is a shot like any other.
takeStages = ("", "standIn", "held", "layout", "moving")
# What a board calls a take of each step that is made for its slot.
stageWords = {"held": "rough drawing", "layout": "layout", "moving": "moving"}


def standing(entry):
  """What stands in a slot: moving, a layout, a rough drawing, or what kind of stand-in; final for a take that is neither."""
  take = entry.activeTake
  return stageWords[take.stage] if take.stage in stageWords else "final" if take.stage == "" else "card" if take.title is not None else take.note or "stand-in"


class Take(StrictModel):
  name: str
  source: str | None = None
  timeline: str | None = None
  title: Title | None = None
  fill: str | None = None
  drawing: Drawing | None = None
  synced: bool = False
  sourceIn: ExactTime | None = None
  rejected: bool = False
  stage: str = ""
  note: str = ""
  verdict: str = ""

  @property
  def isTitle(self):
    return self.title is not None

  @property
  def isFill(self):
    """Whether the take shows one colour, the whole frame of it."""
    return self.fill is not None

  @property
  def isAdjustment(self):
    return self.source is None and self.timeline is None and self.title is None and self.fill is None and self.drawing is None

  @property
  def kind(self):
    """What a take that shows no source and no timeline is called."""
    return "a title" if self.isTitle else "a colour" if self.isFill else "a drawing" if self.drawing is not None else "an adjustment"

  @property
  def showsMedia(self):
    """Whether the take shows a logged source or a timeline: what has frames of its own in time."""
    return self.source is not None or self.timeline is not None

  @model_validator(mode="after")
  def placeIsStatedOnce(self) -> Self:
    if not isPlainName(self.name):
      raise ValueError(f"a take's name is {plainNameRule}, got {self.name!r}")
    if self.stage not in takeStages:
      raise ValueError(f"a take is at one of the stages {list(takeStages)}, got {self.stage!r:.40}")
    if sum(shown is not None for shown in (self.source, self.timeline, self.title, self.fill, self.drawing)) > 1:
      raise ValueError(f"take {self.name} shows a logged source, another timeline of the project, a title, a colour or a drawing, "
        "one of them; one that names none is an adjustment, which has no picture of its own")
    if self.fill is not None and not colourText.match(self.fill):
      raise ValueError(f"take {self.name}'s colour is #RRGGBB, got {self.fill[:20]!r}")
    if not self.showsMedia:
      if self.synced or self.sourceIn != 0:
        raise ValueError(f"take {self.name} is {self.kind}, which shows no source: its sourceIn is 0 and it is not "
          "synced")
      return self
    shown = self.timeline if self.source is None else self.source
    if not isPlainName(shown):
      raise ValueError(f"take {self.name} names its source as the library does, and a timeline by its name, which is "
        f"{plainNameRule}, got {shown!r}")
    if self.timeline is not None and self.synced:
      raise ValueError(f"take {self.name} shows the timeline {self.timeline}, which has no place against the song of "
        "its own; a take is synced through its source's measured offset")
    if self.synced == (self.sourceIn is not None):
      raise ValueError(f"take {self.name} must be synced or have a sourceIn, not both and not neither")
    if self.sourceIn is not None and abs(self.sourceIn) > largestSourceTime:
      raise ValueError(f"take {self.name} has a sourceIn within {largestSourceTime} seconds of its source's start, "
        f"got {formatTime(self.sourceIn)}")
    return self


def requireLevels(what, value, lowest, highest, rule):
  if any(not lowest <= level <= highest for level in levelsOf(value)):
    raise ValueError(f"{what} is {rule}, got {[formatTime(level) for level in levelsOf(value)]}")


def requireOpacity(what, keyframes):
  requireLevels(f"{what}'s opacity", keyframes, 0, 1, "from 0 to 1")


def requireLight(what, light):
  if light is not None and light not in lights:
    raise ValueError(f"{what}'s light is one of {list(lights)}, or null for what stands over it, got {light!r}")


def requireBlend(what, blend):
  if blend not in blendModes:
    raise ValueError(f"{what}'s blend mode is one of {list(blendModes)}, got {blend!r}")


class Transform(StrictModel):
  positionX: Animated = nought
  positionY: Animated = nought
  scale: Animated = one
  rotation: Animated = nought
  anchorX: Animated = nought
  anchorY: Animated = nought
  cropLeft: Animated = nought
  cropTop: Animated = nought
  cropRight: Animated = nought
  cropBottom: Animated = nought

  @model_validator(mode="after")
  def valuesAreInRange(self) -> Self:
    requireLevels("a scale", self.scale, Fraction(1, largestScale), largestScale,
      f"from 1/{largestScale} to {largestScale}")
    for side in cropSides:
      requireLevels(f"{side}", getattr(self, side), 0, frameSides[1], f"from 0 to {frameSides[1]} pixels")
    for name in ("positionX", "positionY", "anchorX", "anchorY"):
      requireLevels(f"{name}", getattr(self, name), -largestOffset, largestOffset,
        f"from -{largestOffset} to {largestOffset} pixels")
    requireLevels("a rotation", self.rotation, -largestRotation, largestRotation,
      f"from -{largestRotation} to {largestRotation} degrees")
    return self


class Curves(StrictModel):
  """Per channel and for all three (master), the points of a curve: each (in, out) in levels from 0 to 255, in
  rising order of in; between two points the curve is the straight line, or with smooth the monotone cubic through
  the points (colourFormulas.py); before the first and after the last it is flat."""
  master: list[list[ExactRatio]]
  red: list[list[ExactRatio]]
  green: list[list[ExactRatio]]
  blue: list[list[ExactRatio]]
  smooth: bool = False

  @model_validator(mode="after")
  def pointsRise(self) -> Self:
    for name in curveNames:
      points = getattr(self, name)
      if not curvePoints[0] <= len(points) <= curvePoints[1] or any(len(point) != 2 or not 0 <= point[0] <= 255
          or not 0 <= point[1] <= 255 for point in points) or any(later[0] <= earlier[0] for earlier, later
          in zip(points, points[1:])):
        raise ValueError(f"the {name} curve is {curvePoints[0]} to {curvePoints[1]} points (in, out) in levels from 0 "
          f"to 255, in rising order of in, got {[[formatTime(level) for level in point] for point in points[:8]]}")
    return self


straightCurve = [[Fraction(0), Fraction(0)], [Fraction(255), Fraction(255)]]


class ColourTable(StrictModel):
  """The .cube file of a colour's settings: where it lies, and the SHA-256 and size of what it held when it was
  set."""
  file: MediaReference
  sha256: str
  size: int


class Channels(StrictModel):
  red: Animated
  green: Animated
  blue: Animated


class Wheels(StrictModel):
  """Lift, gamma and gain of red, green and blue: what is done to the dark, the middle and the bright of a picture,
  each with a colour of its own where the three numbers differ."""
  lift: Channels
  gamma: Channels
  gain: Channels

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    for wheel, (_, lowest, highest) in wheelRanges.items():
      requireRanges(f"a colour's {wheel} of", getattr(self, wheel), {name: (lowest, highest) for name in wheelChannels})
    return self


def neutralWheels():
  return Wheels(**{wheel: Channels(**{name: Fraction(neutral) for name in wheelChannels})
    for wheel, (neutral, _, _) in wheelRanges.items()})


class Change(StrictModel):
  """What a range of colour is changed by."""
  exposure: Animated = nought
  warmth: Animated = nought
  tint: Animated = nought
  hue: Animated = nought
  saturation: Animated = one


class ColourRange(StrictModel):
  """One range of colour that is changed alone: the colours whose hue lies within hueWidth degrees about hue (360 for
  every hue), whose saturation lies between the two saturations and whose brightness between the two brightnesses, each
  0 to 1, with edges that fall off over softness."""
  hue: ExactRatio
  hueWidth: ExactRatio
  saturations: list[ExactRatio]
  brightnesses: list[ExactRatio]
  softness: ExactRatio
  change: Change

  @model_validator(mode="after")
  def boundsAreInRange(self) -> Self:
    if not 0 <= self.hue < 360 or not 0 < self.hueWidth <= 360 or not 0 <= self.softness <= 1:
      raise ValueError("a range of colour has a hue from 0 up to 360 degrees, a hueWidth above 0 and up to 360 and a softness "
        f"from 0 to 1, got {formatTime(self.hue)}, {formatTime(self.hueWidth)} and {formatTime(self.softness)}")
    for what, bounds in (("saturations", self.saturations), ("brightnesses", self.brightnesses)):
      if len(bounds) != 2 or not 0 <= bounds[0] <= bounds[1] <= 1:
        raise ValueError(f"a range's {what} are the lowest and the highest, 0 to 1, got {[formatTime(level) for level in bounds]}")
    for name, (_, lowest, highest) in changeRanges.items():
      requireLevels(f"a range's {name}", getattr(self.change, name), lowest, highest, f"from {lowest} to {highest}")
    return self


class Colour(StrictModel):
  """Colour settings (colourFormulas.py has the formulas and their order). grade names a grade of the project
  (colourGrades.py), whose settings apply before these."""
  grade: str | None = None
  exposure: Animated = nought
  contrast: Animated = one
  saturation: Animated = one
  warmth: Animated = nought
  tint: Animated = nought
  hue: Animated = nought
  vibrance: Animated = nought
  highlights: Animated = nought
  shadows: Animated = nought
  curves: Curves | None = None
  wheels: Wheels | None = None
  ranges: list[ColourRange] = []
  lut: ColourTable | None = None

  @property
  def valueNames(self):
    """The names of the keyframed numbers: the plain ones, those of the wheels, as gain.red, and those of each range
    of colour, as range1.hue."""
    return (*colourValues, *(f"{wheel}.{name}" for wheel in (wheelRanges if self.wheels is not None else ())
      for name in wheelChannels), *(f"range{place}.{name}" for place in range(1, len(self.ranges) + 1) for name in changeRanges))

  def owned(self, name):
    """(what holds one of the settings' keyframed numbers, its name there), or None for a name that is none of them."""
    if name in colourValues:
      return self, name
    if not isinstance(name, str) or name not in self.valueNames:
      return None
    if found := rangeValue.match(name):
      return self.ranges[int(found.group(1)) - 1].change, found.group(2)
    wheel, channel = name.split(".")
    return getattr(self.wheels, wheel), channel

  def value(self, name):
    holder, own = self.owned(name)
    return holder.value(own) if isinstance(holder, (Effect, SoundFilter)) else getattr(holder, own)

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    for name, (_, lowest, highest) in colourRanges.items():
      requireLevels(f"a colour's {name}", getattr(self, name), lowest, highest, f"from {lowest} to {highest}")
    if len(self.ranges) > mostColourRanges:
      raise ValueError(f"colour settings change at most {mostColourRanges} ranges of colour alone, got {len(self.ranges)}")
    if self.grade is not None and not isPlainName(self.grade):
      raise ValueError(f"a colour's grade is one of the project's by its name, which is {plainNameRule}, got {self.grade[:120]!r}")
    return self


def neutralColour():
  return Colour()


def requireRanges(what, part, ranges):
  for name, (lowest, highest) in ranges.items():
    requireLevels(f"{what} {name}", getattr(part, name), lowest, highest,
      f"from {formatTime(Fraction(lowest))} to {formatTime(Fraction(highest))}")


class Glow(StrictModel):
  """The bright parts of a picture spread and laid back on it: what of each channel lies above threshold, of
  full scale, times strength, blurred by radius, laid on by screen or add."""
  strength: Animated
  threshold: Animated
  radius: Animated
  blend: str

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    requireRanges("a glow's", self, glowRanges)
    if self.blend not in glowBlends:
      raise ValueError(f"a glow is laid back by one of {list(glowBlends)}, got {self.blend!r}")
    return self


class Grain(StrictModel):
  """Film grain: on every frame another field of numbers about 0, added to red, green and blue alike. amount is
  their standard deviation in levels of 255, size the side of one grain in pixels of the timeline's frame, and
  seed, with the timeline's frame number, decides the field."""
  amount: Animated
  size: ExactRatio
  seed: int

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    requireRanges("a grain's", self, grainRanges)
    if not grainSizes[0] <= self.size <= grainSizes[1] or not 0 <= self.seed <= largestSeed:
      raise ValueError(f"a grain's size is {grainSizes[0]} to {grainSizes[1]} pixels and its seed a whole number from 0 "
        f"to {largestSeed}, got {formatTime(self.size)} and {self.seed}")
    return self


class Vignette(StrictModel):
  """A darkening towards the frame's corners: by amount of the level where it is full, half way there at radius
  (0 the frame's centre, 1 its corners), over softness of that distance."""
  amount: Animated
  radius: Animated
  softness: Animated

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    requireRanges("a vignette's", self, vignetteRanges)
    return self


class Key(StrictModel):
  """What of a picture is taken away by its colour (chroma) or by its brightness (luma): colour is what goes,
  tolerance how far from it a pixel is still taken away whole, softness the further distance over which it comes
  back, and despill how much of the key colour is taken out of what stays."""
  kind: str
  colour: str
  tolerance: Animated
  softness: Animated
  despill: Animated

  @model_validator(mode="after")
  def partsAgree(self) -> Self:
    if self.kind not in keyKinds or not colourText.match(self.colour):
      raise ValueError(f"a key's kind is one of {list(keyKinds)} and its colour #RRGGBB, got {self.kind!r} and "
        f"{self.colour[:20]!r}")
    requireRanges("a key's", self, keyRanges)
    red, green, blue = (int(self.colour[place:place + 2], 16) for place in (1, 3, 5))
    if any(level != 0 for level in levelsOf(self.despill)) and (self.kind == "luma" or red >= max(green, blue)):
      raise ValueError("despill takes green out of what a green key leaves, or blue out of what a blue key leaves: it "
        f"goes with a chroma key whose colour holds more green or more blue than red, got a {self.kind} key of "
        f"{self.colour}")
    return self


class Clean(StrictModel):
  """What is done to a clip's own frames before anything else (shotCleaning.py): deblock and denoise, in levels,
  deband, in levels, lines, how many times drawn lines are sharpened, and deflicker, the share of the clip's pulse
  that is taken out. 0 is none; at least one is above it."""
  deblock: ExactRatio = nought
  denoise: ExactRatio = nought
  deband: ExactRatio = nought
  lines: ExactRatio = nought
  deflicker: ExactRatio = nought

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    requireRanges("a cleaning's", self, cleanRanges)
    if not any(getattr(self, name) for name in cleanRanges):
      raise ValueError("a cleaning does something: one of its numbers is above 0")
    return self


class Look(StrictModel):
  """What is done to a picture after its colour settings, in this order: blur (the standard deviation of a Gaussian
  blur, in pixels of the timeline's frame), sharpen (how many times the difference from a slightly blurred picture
  is added back), glow, vignette and grain. key is applied before all of them, and before the colour settings, and
  clean before anything else, to the clip's own frames."""
  blur: Animated = nought
  sharpen: Animated = nought
  glow: Glow | None = None
  grain: Grain | None = None
  vignette: Vignette | None = None
  key: Key | None = None
  clean: Clean | None = None

  @property
  def valueNames(self):
    """The names of the look's keyframed numbers: blur, sharpen, and those of the parts it has, as glow.radius."""
    return (*lookRanges, *(f"{part}.{name}" for part, ranges in lookParts.items() if getattr(self, part) is not None
      for name in ranges))

  def owned(self, name):
    """(what holds one of the look's keyframed numbers, its name there), or None for a name that is none of them."""
    if name in lookRanges:
      return self, name
    part, _, own = name.partition(".") if isinstance(name, str) else ("", "", "")
    if part in lookParts and own in lookParts[part] and getattr(self, part) is not None:
      return getattr(self, part), own
    return None

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    requireRanges("a look's", self, lookRanges)
    return self


def neutralLook():
  return Look()


def requireFraming(what, framing):
  """Stops unless the keyframed numbers of a framing are in range: the point of the timeline's frame that lies in
  the middle of the output's, and the zoom."""
  for name in ("centreX", "centreY"):
    requireLevels(f"{what}'s {name}", getattr(framing, name), -largestOffset, largestOffset,
      f"from -{largestOffset} to {largestOffset} pixels of the timeline's frame")
  requireLevels(f"{what}'s zoom", framing.zoom, Fraction(1, largestScale), largestScale,
    f"from 1/{largestScale} to {largestScale}")


class Reframe(StrictModel):
  """Where the window of one output lies on a shot's frames, in place of the output's own framing: the point of
  the timeline's frame, in its pixels, that lies in the middle of the output's frame, and the zoom, each keyframed
  on the shot's own frames."""
  output: str
  centreX: Animated
  centreY: Animated
  zoom: Animated

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    requireFraming(f"a reframe for {self.output[:100]}", self)
    return self


class Output(StrictModel):
  """A named way to render a timeline: a frame of width by height that shows a window of the timeline's frame.
  With the zoom 1 the window is the whole frame, with bars where the shapes differ (fit), or the largest part of
  it that has the output's shape (fill); the zoom makes it smaller, and centreX and centreY are the point of the
  timeline's frame, in its pixels, in the window's middle; the three are keyframed on the timeline's frames. The
  picture is H.264 at a quality (x264's constant rate factor) or at a bitrate in kilobits a second, one of the
  two, with a preset of x264 and a pixel format; the sound is AAC at soundBitrate kilobits a second, brought to
  loudness, or to the timeline's own target where the output states none."""
  name: str
  width: int
  height: int
  framing: str
  centreX: Animated
  centreY: Animated
  zoom: Animated
  scaler: str
  quality: ExactRatio | None = None
  bitrate: int | None = None
  preset: str
  pixelFormat: str
  soundBitrate: int
  loudness: Loudness | None = None

  def value(self, name):
    if name not in framingValues:
      raise ProjectError(f"the keyframed values of the output {self.name} are {list(framingValues)}, got {name!r}")
    return getattr(self, name)

  @model_validator(mode="after")
  def partsAgree(self) -> Self:
    if not isPlainName(self.name):
      raise ValueError(f"an output's name is {plainNameRule}, got {self.name[:120]!r}")
    if any(not frameSides[0] <= side <= frameSides[1] or side % 2 for side in (self.width, self.height)) or (
        -(-self.width // 16) * -(-self.height // 16) > largestFrameBlocks):
      raise ValueError(f"an output's width and height are even, from {frameSides[0]} to {frameSides[1]} pixels, and no "
        f"larger than 8192 by 4320 either way up, got {self.width} by {self.height}")
    if self.framing not in outputFramings or self.scaler not in outputScalers or self.preset not in outputPresets or (
        self.pixelFormat not in outputPixelFormats):
      raise ValueError(f"an output's framing is one of {list(outputFramings)}, its scaler one of {list(outputScalers)}, "
        f"its preset one of {list(outputPresets)} and its pixelFormat one of {list(outputPixelFormats)}, got "
        f"{self.framing!r}, {self.scaler!r}, {self.preset!r} and {self.pixelFormat!r}")
    requireFraming(f"the output {self.name}", self)
    if (self.quality is None) == (self.bitrate is None) or (self.quality is not None and not
        qualityRange[0] <= self.quality <= qualityRange[1]) or (self.bitrate is not None and not
        bitrateRange[0] <= self.bitrate <= bitrateRange[1]):
      raise ValueError(f"an output's picture is encoded at a quality, {qualityRange[0]} to {qualityRange[1]} (x264's "
        f"constant rate factor: lower is better), or at a bitrate, {bitrateRange[0]} to {bitrateRange[1]} kilobits a "
        f"second, one of the two; got {None if self.quality is None else formatTime(self.quality)} and {self.bitrate}")
    if not soundBitrateRange[0] <= self.soundBitrate <= soundBitrateRange[1]:
      raise ValueError(f"an output's sound is encoded at {soundBitrateRange[0]} to {soundBitrateRange[1]} kilobits a "
        f"second, got {self.soundBitrate}")
    return self


class MaskPoint(StrictModel):
  x: Animated
  y: Animated


class Mask(StrictModel):
  """Where a shot's picture shows. A rectangle or an ellipse has its centre, width, height and the degrees it is
  turned clockwise; an outline is the closed shape through its points, by straight lines or, curved, by a smooth
  curve; a matte is the picture of another shot of the timeline, its brightness or its alpha. Every number of a
  shape is a keyframed value in pixels of the timeline's frame, x to the right and y down from the frame's top
  left corner, and feather is the width in those pixels over which the shape's edge goes from nothing to all."""
  shape: str
  combine: str = "add"
  inverted: bool = False
  space: str | None = None
  feather: Animated | None = None
  centreX: Animated | None = None
  centreY: Animated | None = None
  width: Animated | None = None
  height: Animated | None = None
  rotation: Animated | None = None
  points: list[MaskPoint] | None = None
  curved: bool | None = None
  matteShot: int | None = None
  matteChannel: str | None = None

  @property
  def valueNames(self):
    """The names of the mask's keyframed values: feather and a box's five, or feather and x1, y1, x2, ... of an
    outline's points; a matte has none."""
    if self.shape == "matte":
      return ()
    if self.shape == "outline":
      return ("feather", *(f"{axis}{number}" for number in range(1, len(self.points) + 1) for axis in "xy"))
    return ("feather", *boxValues)

  def value(self, name):
    if name not in self.valueNames:
      raise ProjectError(f"the keyframed values of this {self.shape} mask are {list(self.valueNames)}, got {name!r}")
    return getattr(self.points[int(name[1:]) - 1], name[0]) if self.shape == "outline" and name != "feather" else getattr(
      self, name)

  def setValue(self, name, keyframes):
    self.value(name)
    if self.shape == "outline" and name != "feather":
      setattr(self.points[int(name[1:]) - 1], name[0], keyframes)
    else:
      setattr(self, name, keyframes)

  @model_validator(mode="after")
  def partsBelongToTheShape(self) -> Self:
    if self.shape not in maskShapes or self.combine not in maskCombines:
      raise ValueError(f"a mask's shape is one of {list(maskShapes)} and its combine one of {list(maskCombines)}, got "
        f"{self.shape!r} and {self.combine!r}")
    isBox, isOutline, isMatte = self.shape in ("rectangle", "ellipse"), self.shape == "outline", self.shape == "matte"
    for names, needed, what in ((boxValues, isBox, "a rectangle and an ellipse have"),
        (("points", "curved"), isOutline, "an outline has"), (("matteShot", "matteChannel"), isMatte, "a matte has"),
        (("space", "feather"), not isMatte, "a drawn shape has")):
      if any((getattr(self, name) is not None) != needed for name in names):
        raise ValueError(f"{what} {list(names)}, and no other mask has; this {self.shape} has "
          f"{[name for name in names if getattr(self, name) is not None]}")
    if isMatte:
      if self.matteChannel not in matteChannels or self.matteShot < 1:
        raise ValueError(f"a matte names a shot of the timeline and one of {list(matteChannels)}, got shot "
          f"{self.matteShot} and {self.matteChannel!r}")
      return self
    if self.space not in maskSpaces:
      raise ValueError(f"a mask's space is one of {list(maskSpaces)}, got {self.space!r}")
    requireLevels("a mask's feather", self.feather, 0, frameSides[1], f"from 0 to {frameSides[1]} pixels")
    if isOutline and not outlinePoints[0] <= len(self.points) <= outlinePoints[1]:
      raise ValueError(f"an outline has {outlinePoints[0]} to {outlinePoints[1]} points, got {len(self.points)}")
    for name in self.valueNames[1:]:
      if name in ("width", "height"):
        requireLevels(f"a mask's {name}", self.value(name), 0, largestOffset, f"from 0 to {largestOffset} pixels")
      elif name == "rotation":
        requireLevels("a mask's rotation", self.rotation, -largestRotation, largestRotation,
          f"from -{largestRotation} to {largestRotation} degrees")
      else:
        requireLevels(f"a mask's {name}", self.value(name), -largestOffset, largestOffset,
          f"from -{largestOffset} to {largestOffset} pixels")
    return self


def transitionReach(place, frames):
  """(how many frames before its cut, how many after) a transition of a number of frames lies at a place about the
  cut; of an odd number about the cut, the one more lies after it."""
  if place not in transitionPlaces:
    raise ProjectError(f"a transition's place is one of {list(transitionPlaces)}, got {place!r}")
  before = {"centred": frames // 2, "endsAtCut": frames, "startsAtCut": 0}[place]
  return before, frames - before


class Transition(StrictModel):
  """How a shot comes in from the shot before it on its track, fromShot, which ends where it starts: over frames
  frames, lying about that cut by place. The transition takes frames of each shot beyond the cut: before the cut
  the incoming shot is shown before its own first frame, after it the outgoing shot beyond its own last; a handle
  says what a shot shows there, its source going on at its own speed (source) or its edge frame held (hold), and
  is None for a shot of which the transition's place needs nothing beyond its own frames."""
  fromShot: int
  kind: str
  frames: int
  place: str = "centred"
  easing: str = "linear"
  softness: ExactRatio | None = None
  pattern: str | None = None
  outgoingHandle: str | None = None
  incomingHandle: str | None = None

  @property
  def before(self):
    return transitionReach(self.place, self.frames)[0]

  @property
  def after(self):
    return transitionReach(self.place, self.frames)[1]

  @model_validator(mode="after")
  def partsAgree(self) -> Self:
    if self.kind not in transitionKinds or self.place not in transitionPlaces or self.easing not in easings:
      raise ValueError(f"a transition's kind is one of {list(transitionKinds)}, its place one of "
        f"{list(transitionPlaces)} and its easing one of {list(easings)}, got {self.kind!r}, {self.place!r} and "
        f"{self.easing!r}")
    if not 1 <= self.frames <= mostFrames:
      raise ValueError(f"a transition lasts at least one frame and at most {mostFrames}, got {self.frames}")
    if (self.softness is not None) != (self.kind in wipeKinds) or (self.softness is not None
        and not 0 <= self.softness <= 1):
      raise ValueError(f"a wipe has a softness from 0 to 1 and no other transition has one; this {self.kind} has "
        f"{None if self.softness is None else formatTime(self.softness)}")
    if (self.pattern is not None) != (self.kind == "lumaWipe") or (self.pattern is not None
        and not isPlainName(self.pattern)):
      raise ValueError("a lumaWipe names the logged still that is its pattern, as the library names it, and no other "
        f"transition names one; this {self.kind} has {self.pattern!r}")
    for what, handle, needed in (("outgoing", self.outgoingHandle, self.after), ("incoming", self.incomingHandle,
        self.before)):
      if (handle is None) != (needed == 0) or (handle is not None and handle not in handleKinds):
        raise ValueError(f"a transition's {what}Handle is one of {list(handleKinds)} where the transition shows the "
          f"{what} shot beyond its own frames and null where it does not; this one shows {needed} such frames and "
          f"has {handle!r}")
    return self


def identityTransform():
  return Transform()


class SoundFilter(StrictModel):
  """One thing done to a sound: its kind, its numbers that are not as usual, each keyframed at any time, and its settings."""
  kind: str
  numbers: dict[str, AnimatedSound] = {}
  settings: dict[str, ExactRatio] = {}

  def value(self, name):
    if name not in soundNumbers[self.kind]:
      raise ProjectError(f"the numbers of the filter {self.kind} are {list(soundNumbers[self.kind])}, got {name!r:.60}")
    return self.numbers.get(name, Fraction(soundNumbers[self.kind][name][0]))

  def setValue(self, name, value):
    self.value(name)
    self.numbers = {**self.numbers, name: value}

  def setting(self, name):
    usual = soundSettings[self.kind][name][0]
    return self.settings.get(name, None if usual is None else Fraction(usual))

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    if self.kind not in soundNumbers:
      raise ValueError(f"a filter of a sound is one of {list(soundNumbers)}, got {self.kind!r:.60}")
    for held, ranges in ((self.numbers, soundNumbers[self.kind]), (self.settings, soundSettings.get(self.kind, {}))):
      for name, value in held.items():
        if name not in ranges:
          raise ValueError(f"the filter {self.kind} has the numbers {list(soundNumbers[self.kind])} and the settings {list(soundSettings.get(self.kind, {}))}, "
            f"got {name!r:.60}")
        requireLevels(f"the {name} of a {self.kind}", value, *ranges[name][1:], f"from {formatTime(Fraction(ranges[name][1]))} to {formatTime(Fraction(ranges[name][2]))}")
    if self.settings.get("slope", 24) not in (12, 24, 48) or self.settings.get("harmonics", Fraction(1)).denominator != 1:
      raise ValueError("a slope is 12, 24 or 48 decibels an octave, and harmonics a whole number")
    if ("noiseStart" in self.settings) != ("noiseEnd" in self.settings):
      raise ValueError("a stretch of nothing but noise has a noiseStart and a noiseEnd, in seconds of the source")
    return self


def requireFilters(what, filters):
  if len(filters) > mostFilters:
    raise ValueError(f"{what} has at most {mostFilters} filters, got {len(filters)}")


filterValue = re.compile(r"\A(filter|songFilter|mixFilter)([1-9][0-9]?)\.([a-zA-Z]+)\Z")


def isOfSound(name):
  """Whether a value is one of a sound, whose keyframes may lie between two frames."""
  return name in ("gain", "pan", "pitch", "songGain") or filterValue.match(name) is not None


def filterNames(prefix, filters):
  return tuple(f"{prefix}{number}.{name}" for number, held in enumerate(filters, 1) for name in soundNumbers[held.kind])


def filterNamed(lists, name):
  """(the filter, the name of its number) that a value's name means among {prefix: filters}, or None."""
  found = filterValue.match(name) if isinstance(name, str) else None
  if found is None or found.group(1) not in lists or not int(found.group(2)) <= len(lists[found.group(1)]):
    return None
  return lists[found.group(1)][int(found.group(2)) - 1], found.group(3)


def setSoundOr(holder, name, value):
  """Sets a value of what holds it: of a sound, whose keyframes may lie between two frames, or of anything else."""
  if isinstance(holder, SoundFilter):
    holder.setValue(name, ofSound(value))
  else:
    setattr(holder, name, ofSound(value) if isinstance(holder, Sound) or name in ("gain", "pan", "songGain") else value)


class Sound(StrictModel):
  """The sound of a shot: its gain in decibels and where it lies from left (-1) to right (1), keyframed values counted from the
  shot's first frame; the frames over which it comes in from silence at its start and goes out to silence at its end; what is
  done to it, in order; how a shot that does not play at speed 1 sounds, at its own pitch (keepPitch) or with the pitch going
  along (withPitch); and by how many semitones its pitch is moved."""
  gain: AnimatedSound = nought
  pan: AnimatedSound = nought
  fadeIn: int = 0
  fadeOut: int = 0
  filters: list[SoundFilter] = []
  retime: str | None = None
  pitch: AnimatedSound = nought

  @property
  def isWorked(self):
    return bool(self.filters) or self.retime is not None or self.pitch != 0

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    requireLevels("a sound's gain", self.gain, *gainRange, f"from {gainRange[0]} to {gainRange[1]} decibels")
    requireLevels("a sound's pan", self.pan, -1, 1, "from -1, left, to 1, right")
    requireLevels("a sound's pitch", self.pitch, -36, 36, "from -36 to 36 semitones")
    requireFilters("a sound", self.filters)
    if self.retime is not None and self.retime not in retimeKinds:
      raise ValueError(f"a sound is played at another speed by one of {list(retimeKinds)}, got {self.retime!r:.60}")
    if not 0 <= self.fadeIn <= mostFrames or not 0 <= self.fadeOut <= mostFrames:
      raise ValueError(f"a sound fades in and out over 0 to {mostFrames} frames, got {self.fadeIn} and {self.fadeOut}")
    return self


def plainSound():
  return Sound()


class Ducking(StrictModel):
  """What is ducked (the song, or other tracks by name) goes down by amount decibels under the tracks named: under every shot with
  sound on them (by shots), or while they are heard over threshold (by level). It falls there over the fall frames before and
  rises again over the rise frames after."""
  tracks: list[str]
  amount: ExactRatio
  fall: int
  rise: int
  by: str = "shots"
  threshold: ExactRatio = parseTime("-40")
  ducked: list[str] = ["song"]

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    if not self.tracks or len(set(self.tracks)) != len(self.tracks) or not self.ducked or len(set(self.ducked)) != len(self.ducked):
      raise ValueError(f"the song or a track ducks under one or more tracks, each named once, got {self.ducked[:8]} under {self.tracks[:8]}")
    if set(self.ducked) & set(self.tracks):
      raise ValueError(f"a track does not duck under itself, got {self.ducked[:8]} under {self.tracks[:8]}")
    if not 0 < self.amount <= -gainRange[0] or not 0 <= self.fall <= mostFrames or not 0 <= self.rise <= mostFrames:
      raise ValueError(f"a ducking is by more than 0 and at most {-gainRange[0]} decibels, falling and rising over 0 "
        f"to {mostFrames} frames, got {formatTime(self.amount)}, {self.fall} and {self.rise}")
    if self.by not in duckingKinds or not -96 <= self.threshold <= 0:
      raise ValueError(f"a ducking is by {' or '.join(duckingKinds)}, with a threshold from -96 to 0 decibels, got {self.by!r:.40} and {formatTime(self.threshold)}")
    return self


class Loudness(StrictModel):
  """What the mix is brought to: an integrated loudness in LUFS, by one gain for the whole cut, with a limiter that takes down
  only the peaks the gain would lift above truePeak, in decibels of full scale."""
  target: ExactRatio
  truePeak: ExactRatio

  @model_validator(mode="after")
  def numbersAreInRange(self) -> Self:
    if not -70 <= self.target <= 0 or not -20 <= self.truePeak <= 0:
      raise ValueError("a loudness target is -70 to 0 LUFS and a true peak limit -20 to 0 decibels of full scale, got "
        f"{formatTime(self.target)} and {formatTime(self.truePeak)}")
    return self


stabilizeEdges = ("zoom", "keep")
# The longest run of a clip's frames that is stabilized as one.
mostStabilizedFrames = 20000


class Stabilize(StrictModel):
  """A shot whose camera is steadied by ffmpeg's vidstab (shotStabilizing.py): the run of its clip's frames,
  firstFrame to lastFrame, that is steadied as one, how shaky the detection takes the clip to be and how closely it
  looks, over how many frames either side the camera's path is smoothed (0 holds the camera still), what is done at
  the edges, and a zoom in percent on top."""
  firstFrame: int
  lastFrame: int
  shakiness: int
  accuracy: int
  smoothing: int
  edges: str
  zoom: ExactRatio

  @model_validator(mode="after")
  def settingsAreInRange(self) -> Self:
    if not 0 <= self.firstFrame < self.lastFrame < self.firstFrame + mostStabilizedFrames or self.lastFrame > mostFrames:
      raise ValueError(f"a stabilized run is two to {mostStabilizedFrames} frames of a clip, from firstFrame to "
        f"lastFrame, got {self.firstFrame} to {self.lastFrame}")
    if not 1 <= self.shakiness <= 10 or not self.shakiness <= self.accuracy <= 15 or not 0 <= self.smoothing <= 1000:
      raise ValueError("a stabilizing's shakiness is 1 to 10, its accuracy from its shakiness to 15 and its smoothing "
        f"0 to 1000 frames, got {self.shakiness}, {self.accuracy} and {self.smoothing}")
    if self.edges not in stabilizeEdges or not -50 <= self.zoom <= 50:
      raise ValueError(f"a stabilizing's edges is one of {list(stabilizeEdges)} and its zoom -50 to 50 percent, got "
        f"{self.edges!r:.60} and {formatTime(self.zoom)[:40]}")
    return self


mostEffects = 24
plannedStates = ("firm", "waiting", "draft")
plannedNames = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9.-]{0,15}\Z")


class PlannedPoint(StrictModel):
  """A frame inside a planned shot, counted from its first, on which something happens."""
  frame: int
  says: str


class Planned(StrictModel):
  """What a shot is in the plan of the film: its name there, what it is to show, the words sung or said over it, how it is
  staged and animated, what happens on which of its frames, which shots or framings it is made like, whether it is firm, waits for a decision or is a draft, and
  whether its first frame is still open."""
  name: str
  shows: str
  words: str = ""
  staging: str = ""
  animation: str = ""
  points: list[PlannedPoint] = []
  like: list[str] = []
  state: str = "draft"
  isStartOpen: bool = False

  @model_validator(mode="after")
  def isStated(self) -> Self:
    if not plannedNames.match(self.name) or not self.shows.strip() or (
        max(map(len, (self.shows, self.words, self.staging, self.animation, *self.like))) > 2000) or len(self.like) > 20 or (
        any(not 0 <= point.frame <= mostFrames or len(point.says) > 2000 for point in self.points)):
      raise ValueError(f"a planned shot has a name of 1 to 16 letters, digits, dots and dashes, and up to 2000 characters of what it shows; got {self.name!r:.40}")
    if self.state not in plannedStates:
      raise ValueError(f"a planned shot is one of {list(plannedStates)}, got {self.state!r:.40}")
    return self


def effectValues(effects):
  return tuple(f"effect{place}.{name}" for place, effect in enumerate(effects, 1) for name in effect.values)


def effectOf(effects, name, whose):
  """(the effect that holds a value named as effect2.amount, the value's own name)."""
  found = re.match(r"\Aeffect([1-9][0-9]?)\.(.+)\Z", name)
  if found is None or int(found.group(1)) > len(effects):
    raise ProjectError(f"the effects of {whose} have the values {list(effectValues(effects))}, got {name[:60]!r}")
  effects[int(found.group(1)) - 1].value(found.group(2))
  return effects[int(found.group(1)) - 1], found.group(2)


def withinOf(owner, name):
  """(the lowest, the highest) a value may be that an expression gives, or None."""
  own = name.rsplit(".", 1)[-1]
  if name.startswith("effect"):
    held = kinds[owner.owned(name)[0].kind].values.get(own)
    return None if held is None else held[1:]
  return shapeValues[own][1:] if name.startswith("drawing.") and own in shapeValues else limits.get(own)


class Entry(StrictModel):
  # Of a held shot, line is the shot as its timeline's file has it, and isBound whether it is bound to other shots: by a
  # transition, by a matte, or as an adjustment.
  __slots__ = ("line", "isBound")
  shot: int
  start: int
  length: int
  speed: Animated = one
  inBetweens: str = "none"
  takes: list[Take]
  active: str
  opacity: Animated = one
  blend: str | None = None
  light: str | None = None
  transform: Transform = Transform()
  transition: Transition | None = None
  masks: list[Mask] = []
  colour: Colour = Colour()
  look: Look = Look()
  sound: Sound | None = None
  reframes: list[Reframe] = []
  stabilize: Stabilize | None = None
  effects: list[Effect] = []
  parent: int | None = None
  depth: Depth | None = None
  shutter: Animated = nought
  step: int = 1
  plan: Planned | None = None

  @property
  def end(self):
    return self.start + self.length

  def movedTo(self, start):
    """The shot on another first frame: a copy that shares all else with it."""
    if not 0 <= start <= mostFrames - self.length:
      raise ProjectError(f"shot {self.shot} would start at frame {start}; a shot starts at frame 0 or later and ends by frame "
        f"{mostFrames}")
    head = f'{{"shot":{self.shot},"start":{self.start},'
    moved = Entry.__new__(Entry)
    # What model_copy does, without what it costs over thousands of shots.
    for name, value in (("__dict__", {**self.__dict__, "start": start}), ("__pydantic_fields_set__", self.model_fields_set),
        ("__pydantic_extra__", None), ("__pydantic_private__", None), ("isBound", self.isBound), ("held", True),
        ("line", f'{{"shot":{self.shot},"start":{start},{self.line[len(head):]}')):
      object.__setattr__(moved, name, value)
    return moved

  @classmethod
  def ofLine(cls, line):
    """A held shot from its line."""
    entry = cls.model_validate_json(line)
    object.__setattr__(entry, "line", line)
    object.__setattr__(entry, "isBound", entry.transition is not None or bool(entry.matteShots) or
      entry.takes[0].isAdjustment or entry.parent is not None or bool(entry.effectShots))
    return hold(entry)

  @property
  def isAdjustment(self):
    return self.activeTake.isAdjustment

  @property
  def activeTake(self):
    return next(take for take in self.takes if take.name == self.active)

  @property
  def title(self):
    """The title the shot shows, or None for a shot that shows none."""
    return self.activeTake.title

  @property
  def playsAsItIs(self):
    """Whether the shot plays at the speed 1 on every frame."""
    return all(level == 1 for level in levelsOf(self.speed))

  def take(self, name):
    found = [take for take in self.takes if take.name == name]
    if not found:
      raise ProjectError(f"shot {self.shot} has no take named {name}; it has {[take.name for take in self.takes]}")
    return found[0]

  @property
  def valueNames(self):
    """The names of the shot's keyframed values: its own, and those of its masks, as mask1.feather."""
    return (*shotValues, *self.colour.valueNames, *self.look.valueNames, *(f"mask{number}.{name}"
      for number, mask in enumerate(self.masks, 1) for name in mask.valueNames),
      *(f"title.{name}" for name in (self.title.ownValues if self.title is not None else ())),
      *(("gain", "pan", "pitch", *filterNames("filter", self.sound.filters)) if self.sound is not None else ()), "shutter", *effectValues(self.effects),
      *(f"depth.{name}" for name in (self.depth.valueNames if self.depth is not None else ())),
      *(f"drawing.{name}" for name in (self.activeTake.drawing.valueNames if self.activeTake.drawing is not None else ())),
      *(f"reframe.{reframe.output}.{name}" for reframe in self.reframes for name in framingValues))

  def reframe(self, output):
    """The shot's reframe for an output, by the output's name, or None."""
    return next((reframe for reframe in self.reframes if reframe.output == output), None)

  def owned(self, name):
    """(what holds one of the shot's keyframed values, the value's name there)."""
    if self.colour.owned(name) is not None:
      return self.colour.owned(name)
    if name in ("gain", "pan", "pitch") or (isinstance(name, str) and name.startswith("filter")):
      if self.sound is None:
        raise ProjectError(f"shot {self.shot} has no sound on, so no {name}; setSound turns its own sound on")
      if (found := (self.sound, name) if not name.startswith("filter") else filterNamed({"filter": self.sound.filters}, name)) is not None:
        return found
    if name in shotValues or name == "shutter":
      return (self if name in ("opacity", "speed", "shutter") else self.transform), name
    if isinstance(name, str) and name.startswith("effect"):
      return effectOf(self.effects, name, f"shot {self.shot}")
    for part, holder in (("depth.", self.depth), ("drawing.", self.activeTake.drawing)):
      if isinstance(name, str) and name.startswith(part) and holder is not None:
        holder.value(name[len(part):])
        return holder, name[len(part):]
    if self.look.owned(name) is not None:
      return self.look.owned(name)
    if isinstance(name, str) and name.startswith("reframe.") and name.rsplit(".", 1)[1] in framingValues and (
        self.reframe(name[len("reframe."):].rsplit(".", 1)[0]) is not None):
      return self.reframe(name[len("reframe."):].rsplit(".", 1)[0]), name.rsplit(".", 1)[1]
    if self.title is not None and isinstance(name, str) and name.startswith("title.") and name[6:] in titleValues:
      if name[6:] not in self.title.ownValues:
        raise ProjectError(f"shot {self.shot}'s title leaves its {name[6:]} to its text style, {self.title.style}, "
          f"where it is a share of the title's size; changeTitle with {name[6:]} in its style gives the title a number of its own, "
          "which can then be keyframed")
      return self.title, name[6:]
    found = maskValue.match(name) if isinstance(name, str) else None
    if found is None or not 1 <= int(found.group(1)) <= len(self.masks):
      raise ProjectError(f"the keyframed values of shot {self.shot} are {list(self.valueNames)}, got {name!r}")
    return self.masks[int(found.group(1)) - 1], name.split(".", 1)[1]

  def value(self, name):
    """One of the shot's keyframed values: a number or keyframes."""
    holder, own = self.owned(name)
    return holder.value(own) if isinstance(holder, (Mask, Effect, Depth, Drawing, SoundFilter)) else getattr(holder, own)

  def setValue(self, name, keyframes):
    holder, own = self.owned(name)
    if isinstance(holder, (Mask, Effect, Depth, Drawing)):
      holder.setValue(own, keyframes)
    else:
      setSoundOr(holder, own, keyframes)

  @property
  def effectShots(self):
    """The other shots its effects work by."""
    return [shot for effect in self.effects for name in ("map", "shot") if (shot := effect.options.get(name)) is not None]

  @property
  def matteShots(self):
    return [mask.matteShot for mask in self.masks if mask.shape == "matte"]

  @model_validator(mode="after")
  def slotAndTakesAgree(self) -> Self:
    if self.start < 0 or self.length < 1 or self.end > mostFrames:
      raise ValueError(f"shot {self.shot} must start at frame 0 or later, last at least one frame and end by frame "
        f"{mostFrames}, the most a timeline runs for; it starts at {self.start} and lasts {self.length}")
    requireLevels(f"shot {self.shot}'s speed", self.speed, -largestSpeed, largestSpeed,
      f"from -{largestSpeed} to {largestSpeed}")
    if self.inBetweens not in inBetweenKinds:
      raise ValueError(f"shot {self.shot}'s inBetweens is one of {list(inBetweenKinds)}, got {self.inBetweens!r}")
    names = [take.name for take in self.takes]
    if not names or len(set(names)) != len(names):
      raise ValueError(f"shot {self.shot} needs at least one take and no two of one name, got {names}")
    if self.active not in names:
      raise ValueError(f"shot {self.shot}'s active take {self.active} is not one of {names}")
    if self.activeTake.rejected:
      raise ValueError(f"shot {self.shot}'s active take {self.active} is marked rejected")
    if not self.playsAsItIs and any(take.synced for take in self.takes):
      raise ValueError(f"shot {self.shot} has a synced take, which plays at speed 1, and speed "
        f"{' to '.join(formatTime(level) for level in dict.fromkeys(levelsOf(self.speed)))}")
    requireOpacity(f"shot {self.shot}", self.opacity)
    requireLevels(f"shot {self.shot}'s shutter", self.shutter, 0, 1, "the share of a frame it stays open, from 0 to 1")
    if isDriven(self.speed):
      raise ValueError(f"shot {self.shot}'s speed follows an expression: a speed is a number or keyframes, since which frames a "
        "clip has to hold follows from it")
    if not 1 <= self.step <= 24:
      raise ValueError(f"shot {self.shot} holds each of its pictures for 1 to 24 frames (step), got {self.step}")
    if len(self.effects) > mostEffects:
      raise ValueError(f"shot {self.shot} has {len(self.effects)} effects; the most is {mostEffects}")
    if self.blend is not None:
      requireBlend(f"shot {self.shot}", self.blend)
    requireLight(f"shot {self.shot}", self.light)
    if any(take.isAdjustment for take in self.takes):
      plain = identityTransform()
      if len(self.takes) > 1 or not self.playsAsItIs or self.inBetweens != "none" or self.transition is not None or any(
          isKeyed(getattr(self.transform, name)) or getattr(self.transform, name) != getattr(plain, name)
          for name in Transform.model_fields):
        raise ValueError(f"shot {self.shot} is an adjustment: it has no picture of its own, so it has one take, the "
          "speed 1, no pictures between frames, no transform and no transition; its colour, look, masks, opacity and "
          "blend mode are what it does to the frame below it")
      if any(effect.space != "frame" or effect.kind == "trails" for effect in self.effects) or self.parent is not None or self.depth is not None or (
          self.step != 1) or levelsOf(self.shutter) != [0]:
        raise ValueError(f"shot {self.shot} is an adjustment: it has no picture of its own, so its effects work in the space frame, "
          "none of them is trails, and it has no link, no depth, no shutter and holds no pictures")
      if self.look.key is not None:
        raise ValueError(f"shot {self.shot} is an adjustment: it has no picture of its own to key; a key goes on the "
          "shot or the track whose picture is to be taken away by its colour")
    if self.look.clean is not None and any(take.source is None for take in self.takes):
      raise ValueError(f"shot {self.shot} shows no logged clip: a cleaning (deblock, denoise, deband, lines, deflicker) "
        "works on a clip's own frames; a track's cleans the clips of the shots on it that show one")
    if self.sound is not None:
      if self.sound.fadeIn + self.sound.fadeOut > self.length:
        raise ValueError(f"shot {self.shot} is {self.length} frames long, and its sound fades in over "
          f"{self.sound.fadeIn} and out over {self.sound.fadeOut}; the two fades lie inside the shot, one after the other")
      if self.activeTake.source is None:
        raise ValueError(f"shot {self.shot} has its sound on and shows no logged source: a title, an adjustment and "
          "a timeline shown as a clip have no sound")
      if not self.playsAsItIs and self.sound.retime is None:
        raise ValueError(f"shot {self.shot} has its sound on and does not play at speed 1: setSound with retime says how it sounds then, "
          "keepPitch (stretched at its own pitch) or withPitch (as a tape run faster or slower), or turns it off")
      if self.sound.retime == "keepPitch" and any(level < 0 for level in levelsOf(self.speed)):
        raise ValueError(f"shot {self.shot} runs backwards: its sound does so with its pitch (retime withPitch)")
    if self.stabilize is not None and (len(self.takes) > 1 or self.activeTake.source is None or self.inBetweens != "none"):
      raise ValueError(f"shot {self.shot} is stabilized: it is the run of one clip's frames steadied as one, so it has "
        "one take, of a logged clip, and no pictures generated between its frames")
    named = [reframe.output for reframe in self.reframes]
    if len(set(named)) != len(named):
      raise ValueError(f"shot {self.shot} has one reframe an output, got {[output[:100] for output in named]}")
    if any(take.isTitle or take.isFill or take.drawing is not None for take in self.takes) and (not self.playsAsItIs
        or self.inBetweens != "none"):
      raise ValueError(f"shot {self.shot} has a take that shows a title, a colour or a drawing"
        ", which has no time of its own: it has the speed 1 and no pictures between frames; what changes "
        "over its frames is keyframed")
    return self


class Track(StrictModel):
  name: str
  opacity: Animated = one
  blend: str = "normal"
  light: str | None = None
  colour: Colour = Colour()
  look: Look = Look()
  gain: AnimatedSound = nought
  pan: AnimatedSound = nought
  filters: list[SoundFilter] = []
  effects: list[Effect] = []
  entries: list[Entry] = []

  @property
  def valueNames(self):
    return ("opacity", *self.colour.valueNames, "gain", "pan", *filterNames("filter", self.filters), *self.look.valueNames, *effectValues(self.effects))

  def owned(self, name):
    if name in ("opacity", "gain", "pan"):
      return self, name
    if (found := filterNamed({"filter": self.filters}, name)) is not None:
      return found
    if self.colour.owned(name) is not None:
      return self.colour.owned(name)
    if isinstance(name, str) and name.startswith("effect"):
      return effectOf(self.effects, name, f"track {self.name}")
    if self.look.owned(name) is None:
      raise ProjectError(f"the keyframed values of track {self.name} are {list(self.valueNames)}, got {name!r}")
    return self.look.owned(name)

  def value(self, name):
    holder, own = self.owned(name)
    return holder.value(own) if isinstance(holder, (Effect, SoundFilter)) else getattr(holder, own)

  def setValue(self, name, keyframes):
    holder, own = self.owned(name)
    holder.setValue(own, keyframes) if isinstance(holder, Effect) else setSoundOr(holder, own, keyframes)

  def opened(self):
    return self.model_copy(update={"entries": list(self.entries), "colour": self.colour.model_copy(deep=True),
      "look": self.look.model_copy(deep=True), "effects": copy.deepcopy(self.effects), "filters": copy.deepcopy(self.filters)})

  @model_validator(mode="after")
  def layerIsValid(self) -> Self:
    if len(self.effects) > mostEffects:
      raise ValueError(f"track {self.name} has {len(self.effects)} effects; the most is {mostEffects}")
    requireOpacity(f"track {self.name}", self.opacity)
    requireBlend(f"track {self.name}", self.blend)
    requireLight(f"track {self.name}", self.light)
    requireLevels(f"track {self.name}'s pan", self.pan, -1, 1, "from -1, left, to 1, right")
    requireFilters(f"track {self.name}", self.filters)
    requireLevels(f"track {self.name}'s gain", self.gain, *gainRange, f"from {gainRange[0]} to {gainRange[1]} decibels")
    return self


@dataclasses.dataclass(frozen=True)
class TimelineChange:
  """What edits made of a held timeline: the shots they added, changed, only moved along and removed, by their numbers;
  windows, the stretch (track, first place, end place) of every track's list in which it differs; former and latter, the
  shots of those stretches before and after, {shot: (track, entry)}."""
  before: object
  after: object
  added: list
  changed: list
  moved: list
  removed: list
  windows: list
  former: dict
  latter: dict

  @classmethod
  def between(cls, before, after):
    former, windows, latter = {}, [], {}
    held = {track.name: track for track in before.allTracks}
    for track in after.allTracks:
      onBefore, now = held.pop(track.name, None), track.entries
      was = [] if onBefore is None else onBefore.entries
      first = next((place for place, (one, other) in enumerate(zip(was, now)) if one is not other), min(len(was), len(now)))
      if first == len(was) == len(now):
        continue
      ends = zip(reversed(was[first:]), reversed(now[first:]))
      same = next((place for place, (one, other) in enumerate(ends) if one is not other), min(len(was), len(now)) - first)
      former |= {entry.shot: (onBefore, entry) for entry in was[first:len(was) - same]}
      latter |= {entry.shot: (track, entry) for entry in now[first:len(now) - same]}
      windows.append((track, first, len(now) - same))
    former |= {entry.shot: (track, entry) for track in held.values() for entry in track.entries}
    added, changed, moved = [], [], []
    for shot, (track, entry) in latter.items():
      onBefore, was = former.get(shot, (None, None))
      if was is None:
        added.append(shot)
      elif onBefore.name != track.name or (entry is not was and entry.line != was.line):
        # Whatever is changed of a shot but its place, its takes are then a copy of their own.
        (moved if onBefore.name == track.name and entry.takes is was.takes else changed).append(shot)
    return cls(before, after, added, changed, moved, sorted(former.keys() - latter.keys()), windows, former, latter)

  @property
  def isNothing(self):
    return not (self.added or self.changed or self.moved or self.removed) and self.settings(self.before) == self.settings(
      self.after)

  @staticmethod
  def settings(timeline):
    return timeline.model_dump_json(exclude_defaults=True, exclude=onlySettings)


onlySettings = {"tracks": {"__all__": {"entries"}}, "soundTracks": {"__all__": {"entries"}}}


class Timeline(StrictModel):
  __slots__ = ("own",)
  frameRate: ExactRatio
  width: int
  height: int
  songStart: int = 0
  nextShot: int = 1
  tracks: list[Track] = []
  soundTracks: list[Track] = []
  songGain: AnimatedSound = nought
  songFilters: list[SoundFilter] = []
  mixFilters: list[SoundFilter] = []
  ducking: Ducking | None = None
  loudness: Loudness | None = None
  outputs: list[Output] = []
  camera: Camera | None = None
  _folder: str | None = PrivateAttr(None)
  _beats: object = PrivateAttr(None)
  _bound: object = PrivateAttr(None)
  _driven: list = PrivateAttr(default_factory=list)

  @property
  def entries(self):
    """The shots of the picture tracks."""
    return [entry for track in self.tracks for entry in track.entries]

  @property
  def allTracks(self):
    return [*self.tracks, *self.soundTracks]

  @property
  def allEntries(self):
    return [entry for track in self.allTracks for entry in track.entries]

  @property
  def soundShots(self):
    """The numbers of the shots that lie on sound tracks."""
    return {entry.shot for track in self.soundTracks for entry in track.entries}

  def isSoundTrack(self, track):
    return any(track is other for other in self.soundTracks)

  def isOnSound(self, entry):
    return entry.sound is not None and any(entry.shot == other.shot for track in self.soundTracks for other in track.entries)

  @property
  def length(self):
    return max((track.entries[-1].end for track in self.allTracks if track.entries), default=0)

  def track(self, name):
    found = [track for track in self.allTracks if track.name == name]
    if not found:
      raise ProjectError(f"the timeline has no track named {name}; it has {[track.name for track in self.allTracks]}")
    return found[0]

  def output(self, name):
    found = [output for output in self.outputs if output.name == name]
    if not found:
      raise ProjectError(f"the timeline has no output named {name!r:.120}; it has "
        f"{[output.name for output in self.outputs]}, and setOutput makes one")
    return found[0]

  @property
  def valueNames(self):
    """The names of the timeline's own keyframed values: the song's gain, and each output's framing, as
    output.vertical.centreX."""
    return ("songGain", *filterNames("songFilter", self.songFilters), *filterNames("mixFilter", self.mixFilters), *(f"output.{output.name}.{name}" for output in self.outputs for name in framingValues),
      *(f"camera.{name}" for name in (self.camera.valueNames if self.camera is not None else ())))

  def owned(self, name):
    if name == "songGain":
      return self, name
    if (found := filterNamed({"songFilter": self.songFilters, "mixFilter": self.mixFilters}, name)) is not None:
      return found
    if name not in self.valueNames:
      raise ProjectError(f"the timeline's own keyframed values are {list(self.valueNames)}, got {name!r:.120}; name a "
        "shot or a track for theirs" + (" (the timeline has no camera yet)" if str(name).startswith("camera.") else ""))
    if name.startswith("camera."):
      return self.camera, name[len("camera."):]
    return self.output(name[len("output."):].rsplit(".", 1)[0]), name.rsplit(".", 1)[1]

  def value(self, name):
    holder, own = self.owned(name)
    return holder.value(own) if isinstance(holder, (Effect, SoundFilter)) else getattr(holder, own)

  def setValue(self, name, keyframes):
    holder, own = self.owned(name)
    holder.setValue(own, keyframes) if isinstance(holder, Effect) else setSoundOr(holder, own, keyframes)

  def songPlace(self, kind, frame, every=1.0):
    """How far the song has gone on a moment of the timeline from its last beat, or bar, to its next, 0 to 1, or over every
    so many of them."""
    if self._beats is None:
      from videoEdit import songMap
      song = songMap.loadSong(self._folder) if self._folder is not None else None
      if song is None or song.beatMap is None:
        raise ProjectError("an expression asks for the song's beats, and the project's song has no beat map (the tool song tracks it)")
      self._beats = {"beat": [float(time) for time in song.beatMap.beats], "bar": [float(time) for time in song.beatMap.downbeats]}
    times, time = self._beats[kind], float((frame - self.songStart) / self.frameRate)
    place = bisect.bisect_right(times, time) - 1
    if len(times) < 2 or place < 0:
      return 0.0
    before = min(place, len(times) - 2)
    return (place + min(1.0, (time - times[place]) / (times[before + 1] - times[before]))) / every % 1

  def bound(self, folder):
    """This timeline with every expression in it told whose value it gives: itself where it holds none, else a copy whose
    shots and tracks with expressions are its own, made once."""
    if self._bound is None:
      driven = lambda owner: [name for name in owner.valueNames if isDriven(owner.value(name))]
      # The line of a held shot tells sooner than its hundred values that none of them is an expression.
      copied = {entry.shot: entry.model_copy(deep=True) for track in self.allTracks for entry in track.entries
        if '"expression"' in getattr(entry, "line", '"expression"') and driven(entry)}
      for entry in self.allEntries if copied else ():
        for name in ("line", "isBound") if entry.shot in copied else ():
          object.__setattr__(copied[entry.shot], name, getattr(entry, name))
      if not copied and not driven(self) and not any(driven(track) for track in self.allTracks):
        self.__pydantic_private__["_bound"] = self
        return self
      made = self.opened()
      object.__setattr__(made, "own", None)
      made._folder = folder
      for track in made.allTracks:
        track.entries[:] = [copied.get(entry.shot, entry) for entry in track.entries]
      made._driven = []
      owners = [(entry, entry.start, entry.length, f"shot {entry.shot}'s ") for entry in copied.values()]
      owners += [(track, 0, max(1, made.length), f"track {track.name}'s ") for track in made.allTracks]
      for owner, start, length, what in [*owners, (made, 0, max(1, made.length), "the timeline's ")]:
        for name in driven(owner):
          owner.value(name).bind(made, start, length, what + name, withinOf(owner, name))
          made._driven.append((owner, owner.value(name)))
      for entry in copied.values():
        hold(entry)
      self.__pydantic_private__["_bound"] = made
    return self._bound

  def requireExpressions(self, shots):
    """Stops where an expression cannot be worked out on every frame of its owner, or leaves what its value may be: of those of
    the given shots, of the tracks and the camera, and of all that reach for another's value."""
    for owner, value in self._driven:
      if not isinstance(owner, Entry) or owner.shot in shots or "(" in value.expression and any(f"{kind}(" in value.expression for kind in
          ("shot", "track", "camera")):
        levelsOf(value)

  def mixSample(self, frame, sampleRate):
    """The sample of the mix on which a frame of the timeline starts: samples are counted from the song's first, at
    the mix's rate, and a frame starts on a whole sample, rounded down."""
    samples = self.songTimeOf(frame) * sampleRate
    return samples.numerator // samples.denominator

  def blendOf(self, track, entry):
    """The blend mode an entry is laid over what is below it with: its own, or its track's."""
    return track.blend if entry.blend is None else entry.blend

  def opened(self):
    """A copy an edit may change; the shots in it are the held ones until located() or mine() gives one out."""
    cut = self.model_copy(update={"tracks": [track.opened() for track in self.tracks], "soundTracks": [track.opened()
      for track in self.soundTracks], "outputs": copy.deepcopy(self.outputs), "ducking": copy.deepcopy(self.ducking),
      "loudness": copy.deepcopy(self.loudness), "songFilters": copy.deepcopy(self.songFilters), "mixFilters": copy.deepcopy(self.mixFilters), "camera": copy.deepcopy(self.camera)})
    object.__setattr__(cut, "own", {})
    cut._bound, cut._driven = None, []
    return cut

  def located(self, shot):
    """(track, entry) of a shot number; of an opened timeline the shot is the caller's to change."""
    for track in self.allTracks:
      for entry in track.entries:
        if entry.shot == shot:
          return track, self.mine(track, entry)
    raise ProjectError(f"the timeline has no shot {shot}")

  def mine(self, track, entry):
    """A shot of an opened timeline as a copy the caller may change, in the held one's place."""
    own = getattr(self, "own", None)
    if own is None or not getattr(entry, "held", False):
      return entry
    place = next(place for place, other in enumerate(track.entries) if other is entry)
    track.entries[place] = own[entry.shot] = entry.model_copy(deep=True)
    return track.entries[place]

  def settle(self, before):
    """The held timeline an edit made of a held one, its settings and every shot it changed checked as a file's would
    be; whether they fit together is for requireWhole() to say."""
    after = hold(Timeline.model_validate_json(self.model_dump_json(exclude_defaults=True, exclude=onlySettings)))
    former = None
    for track, ready in zip(self.allTracks, after.allTracks):
      ready.entries.extend(track.entries)
      for place in [place for place, entry in enumerate(track.entries) if not getattr(entry, "held", False)]:
        former = {entry.shot: entry for entry in before.allEntries} if former is None else former
        entry = track.entries[place]
        line, was = entry.model_dump_json(exclude_defaults=True), former.get(entry.shot)
        ready.entries[place] = was if was is not None and line == was.line else Entry.ofLine(line)
    return after

  def requireWhole(self, change):
    """Stops unless the shots of the timeline fit it and one another, where a change may have parted them."""
    for track, first, end in change.windows:
      self.requireOrder(track, first, end)
    self.requireShotsFit([change.latter[shot][1] for shot in (*change.added, *change.changed)],
      bool(change.removed) or self.outputs != change.before.outputs)

  def reach(self, entry):
    """(how many frames before its first, how many after its last, whether its first frame is held before, whether
    its last is held after) the transitions at a shot's two ends show of it beyond its own frames."""
    entries, place = next((track.entries, place) for track in self.allTracks for place, other in enumerate(track.entries)
      if other.shot == entry.shot)
    into = entry.transition
    out = entries[place + 1].transition if place + 1 < len(entries) else None
    out = out if out is not None and out.fromShot == entry.shot else None
    return (into.before if into else 0, out.after if out else 0, bool(into) and into.incomingHandle == "hold",
      bool(out) and out.outgoingHandle == "hold")

  def timeOf(self, frame):
    return frame / self.frameRate

  def songTimeOf(self, frame):
    return (frame - self.songStart) / self.frameRate

  def frameAt(self, time):
    """The frame on screen at a time of the timeline."""
    return time.numerator * self.frameRate.numerator // (time.denominator * self.frameRate.denominator)

  def stretch(self, first, end):
    """(first frame, frame after the last) of a stretch of the cut, each the cut's own where it is None."""
    first, end = 0 if first is None else first, self.length if end is None else end
    if not 0 <= first < end <= self.length:
      raise ProjectError(f"frames {first} to {end - 1} are not a stretch of the cut, which has frames 0 to "
        f"{self.length - 1}" if self.length else "the timeline holds no shots, so its cut has no stretch")
    return first, end

  @model_validator(mode="after")
  def tracksAndShotsAreConsistent(self) -> Self:
    if not frameRates[0] <= self.frameRate <= frameRates[1] or self.frameRate.numerator > largestRateNumerator:
      raise ValueError(f"a timeline's frame rate is {frameRates[0]} to {frameRates[1]} frames a second, as a fraction "
        f"with a numerator of at most {largestRateNumerator}, got {formatTime(self.frameRate)}")
    if any(not frameSides[0] <= side <= frameSides[1] or side % 2 for side in (self.width, self.height)):
      raise ValueError(f"a timeline's width and height are even, from {frameSides[0]} to {frameSides[1]} pixels, got "
        f"{self.width} by {self.height}")
    blocks = -(-self.width // 16) * -(-self.height // 16)
    if blocks > largestFrameBlocks:
      raise ValueError(f"a timeline's frame holds at most {largestFrameBlocks} blocks of 16 by 16 pixels, the most "
        f"H.264 has a level for, as 8192 by 4320 does; {self.width} by {self.height} holds {blocks}")
    if not -mostFrames <= self.songStart <= mostFrames:
      raise ValueError(f"songStart lies within {mostFrames} frames of the timeline's first, got {self.songStart}")
    if self.nextShot < 1:
      raise ValueError(f"nextShot is the number the next new shot gets, 1 or more, got {self.nextShot}")
    names = [track.name for track in self.allTracks]
    if len(set(names)) != len(names) or not all(isPlainName(name) for name in names):
      raise ValueError(f"a track's name is {plainNameRule}, and each is used once, got {names}")
    outputs = [output.name for output in self.outputs]
    if len({name.lower() for name in outputs}) != len(outputs):
      raise ValueError(f"each output's name is used once, whatever its letter case, got {outputs}")
    if self.ducking is not None and any(name not in names for name in (*self.ducking.tracks, *(name for name in self.ducking.ducked if name != "song"))):
      raise ValueError(f"{self.ducking.ducked} duck under the tracks {self.ducking.tracks}, and the timeline's tracks are {names}; "
        "setMix names other tracks or takes the ducking off")
    requireFilters("the song", self.songFilters)
    requireFilters("the mix", self.mixFilters)
    requireLevels("the song's gain", self.songGain, *gainRange, f"from {gainRange[0]} to {gainRange[1]} decibels")
    for track in self.soundTracks:
      if track.opacity != 1 or track.blend != "normal" or track.colour != neutralColour() or track.look != neutralLook():
        raise ValueError(f"track {track.name} is a sound track: it shows nothing, so it has the opacity 1, the blend "
          "mode normal, no colour settings and no look; its gain is what it has")
    if any(track.entries for track in self.allTracks):
      raise ValueError("a timeline is read by Timeline.read, which reads its shots line by line")
    return self

  def requireOrder(self, track, first=0, last=None):
    """Stops unless a track's shots follow one another, with room for the transitions between them, from one place of its
    list to another and at both ends of that stretch."""
    end, earlier, freed = 0, None, None
    for entry in track.entries[max(first - 2, 0):None if last is None else last + 2]:
      if entry.start < end:
        raise ValueError(f"on track {track.name} shot {entry.shot} starts at frame {entry.start}, before shot "
          f"{earlier.shot} ends at frame {end}; a track's entries are in order and do not overlap")
      into = entry.transition
      if into is not None and earlier is None and first > 2:
        into = None
      if into is not None and (earlier is None or earlier.shot != into.fromShot or end != entry.start):
        raise ValueError(f"shot {entry.shot} comes in by a transition from shot {into.fromShot}, which does not end "
          f"on its track where shot {entry.shot} starts, at frame {entry.start}; a transition lies between two "
          "shots that touch, and an edit that parts them or puts another shot between them is refused: take the "
          "transition off first (setTransition with the kind cut)")
      if into is not None:
        for owner, taken in ((earlier, [*freed, (f"out of it to shot {entry.shot}", into.before)]), (entry,
            [(f"into it from shot {into.fromShot}", into.after)])):
          if sum(frames for _, frames in taken) > owner.length:
            raise ValueError(f"shot {owner.shot} is {owner.length} frames long, and "
              + " and ".join(f"the transition {where} lies on {frames} of them" for where, frames in taken)
              + "; a transition's frames lie inside its two shots, and two transitions share none")
      freed = [] if into is None else [(f"into it from shot {into.fromShot}", into.after)]
      earlier, end = entry, entry.start + entry.length

  def requireShotsFit(self, touched, isShotOrOutputGone):
    """Stops unless the shots touched fit the timeline they are in and one another."""
    onSound = {entry.shot for track in self.soundTracks for entry in track.entries}
    shots = [entry.shot for track in self.allTracks for entry in track.entries]
    if len(set(shots)) != len(shots) or any(not 1 <= entry.shot < self.nextShot for entry in touched):
      raise ValueError(f"shot numbers are used once each and lie below nextShot ({self.nextShot})")
    bound = [entry for track in self.tracks for entry in track.entries if entry.isBound]
    inTransitions = {shot for entry in bound if entry.transition is not None for shot in (entry.shot, entry.transition.fromShot)}
    mattes = {entry.shot: entry.matteShots for entry in bound if entry.matteShots}
    adjustments = {entry.shot for entry in bound if entry.takes[0].isAdjustment}
    outputs = [output.name for output in self.outputs]
    for entry in self.allEntries if isShotOrOutputGone else touched:
      shot = entry.shot
      strays = [reframe.output for reframe in entry.reframes if reframe.output not in outputs]
      if strays or (entry.reframes and shot in onSound):
        raise ValueError(f"shot {shot} has reframes for {[output[:100] for output in strays] or 'outputs'}: a "
          f"reframe is for one of the timeline's outputs, which are {outputs}, and a shot of a sound track has none")
      strays = [layout.output for take in entry.takes if take.title is not None for layout in take.title.layouts
        if layout.output not in outputs]
      if strays:
        raise ValueError(f"shot {shot}'s title has layouts for {[output[:100] for output in strays]}: a layout "
          f"is for one of the timeline's outputs, which are {outputs}")
    plain = identityTransform()
    for entry in touched if onSound else ():
      if entry.shot in onSound:
        track = next(track for track in self.soundTracks if any(entry is other for other in track.entries))
        if entry.sound is None or entry.opacity != 1 or entry.blend is not None or entry.masks or (
            entry.colour != neutralColour()) or entry.look != neutralLook() or entry.transform != plain or any(
            take.source is None for take in entry.takes):
          raise ValueError(f"shot {entry.shot} lies on the sound track {track.name}: it plays the sound of a logged "
            "source and shows nothing, so it has its sound, takes that each name a source, and no opacity, blend "
            "mode, transform, masks, colour settings or look of its own")
        if entry.stabilize is not None:
          raise ValueError(f"shot {entry.shot} lies on the sound track {track.name}: it shows no picture to stabilize")
        into = entry.transition
        if into is not None and (into.kind != "crossfade" or "hold" in (into.outgoingHandle, into.incomingHandle)):
          raise ValueError(f"shot {entry.shot} lies on the sound track {track.name}: it comes in from the shot before "
            "it by a cut or a crossfade, each sound going on beyond its own frames (the handle source); it has "
            f"{into.kind} with the handles {into.outgoingHandle} and {into.incomingHandle}")
    for entry in bound:
      gone = [shot for shot in entry.effectShots if shot not in shots or shot in onSound or shot in adjustments or shot == entry.shot]
      if gone:
        raise ValueError(f"an effect of shot {entry.shot} works by shot {gone[0]}, which is no other shot with a picture on the timeline; "
          "take the effect off first (setEffect with off) to remove that shot")
    planned = [entry.plan.name for entry in self.allEntries if entry.plan is not None]
    if len(set(planned)) != len(planned):
      raise ValueError(f"the plan names a shot twice: {sorted({name for name in planned if planned.count(name) > 1})}")
    linked = {entry.shot: entry.parent for entry in self.allEntries if entry.parent is not None}
    for shot in linked:
      line, other = [shot], linked[shot]
      while other is not None:
        if other not in shots or other in line or other in onSound or other in adjustments:
          raise ValueError(f"shot {shot} is linked to shot {other}: a shot is linked to another shot of the timeline that has a "
            "picture and is not itself linked to it; take the link off first (parent none) to remove that shot")
        line.append(other)
        other = linked.get(other)
    present = set(shots) if mattes else ()
    for shot, used in mattes.items():
      for matte in used:
        if matte not in present or matte in onSound or matte == shot or matte in mattes or matte in inTransitions or matte in adjustments:
          raise ValueError(f"shot {shot} has shot {matte} as a matte: a matte is another shot of the timeline that "
            "has a picture, no matte of its own and no transition at either end; take the mask off first (setMask "
            "with the shape none) to remove that shot or give it a transition")
    if adjustments & inTransitions:
      raise ValueError(f"shots {sorted(adjustments & inTransitions)} are adjustments, which have no picture to come "
        "in or go out by a transition; an adjustment fades by its opacity")

  @classmethod
  def read(cls, text, before):
    """A held timeline from its file's text. A shot whose line is one of the timeline read before is that shot."""
    value = json.loads(text)
    known = {} if before is None else {entry.line: entry for entry in before.allEntries}
    tracks = [track for name in ("tracks", "soundTracks") for track in (value.get(name) if isinstance(value, dict) and isinstance(
      value.get(name), list) else []) if isinstance(track, dict)]
    shots = [track.pop("entries", []) for track in tracks]
    timeline = cls.model_validate_json(json.dumps(value))
    for track, members in zip(timeline.allTracks, shots):
      for member in members:
        entry = known.get(json.dumps(member, separators=(",", ":"), ensure_ascii=False))
        if entry is None:
          # Read as the model writes it, so that one shot has one line however a hand wrote it.
          entry = Entry.ofLine(Entry.model_validate_json(json.dumps(member)).model_dump_json(exclude_defaults=True))
        track.entries.append(entry)
      timeline.requireOrder(track)
    timeline.requireShotsFit(timeline.allEntries, False)
    return hold(timeline)

  def written(self):
    """The timeline's file: its settings, then a line for every shot."""
    settings = json.loads(self.model_dump_json(exclude_defaults=True, exclude=onlySettings))
    lines = []
    for name, value in settings.items():
      if name in ("tracks", "soundTracks"):
        tracks = []
        for track, stated in zip(getattr(self, name), value):
          entries = ",\n".join([entry.line for entry in track.entries])
          tracks.append(json.dumps(stated, ensure_ascii=False)[:-1] + (f', "entries": [\n{entries}\n]}}' if entries else "}"))
        value = "[\n" + ",\n".join(tracks) + "\n]"
      else:
        value = json.dumps(value, ensure_ascii=False)
      lines.append(f"{json.dumps(name)}: {value}")
    return "{\n" + ",\n".join(lines) + "\n}\n"


def entriesOf(timeline, shots):
  """The shots of these numbers, in the timeline's order."""
  shots = set(shots)
  return [entry for track in timeline.allTracks for entry in track.entries if entry.shot in shots] if shots else []


def timelinePath(projectFolder, name):
  requirePlainName(name, "a timeline's name")
  return os.path.join(projectFolder, timelinesFolderName, f"{name}.json")


def timelineNames(projectFolder):
  return namesIn(projectFolder, timelinesFolderName)


def requireTimeline(projectFolder, name):
  """Stops unless a timeline of exactly this name exists: Windows would open main.json for Main."""
  path = timelinePath(projectFolder, name)
  if name not in timelineNames(projectFolder):
    raise ProjectError(f"the project has no timeline named {name}; it has {timelineNames(projectFolder)}")
  return path


def heldTimeline(projectFolder, name):
  """A timeline as its file has it, held for every edit that starts from it."""
  return readModel(requireTimeline(projectFolder, name), Timeline)


def loadTimeline(projectFolder, name):
  """A timeline to look at and to render: its expressions can be asked for their values."""
  return heldTimeline(projectFolder, name).bound(projectFolder)


def newTimeline(projectFolder, name, content):
  """Writes a timeline under a name no timeline has yet, in any letter case."""
  path = timelinePath(projectFolder, name)

  def created(existing):
    taken = [other for other in timelineNames(projectFolder) if other.lower() == name.lower()]
    if existing is not None or taken:
      raise ProjectError(f"the project already has a timeline named {taken[0] if taken else name}")
    return content
  return changeModel(projectFolder, path, Timeline, created)[1]


def createTimeline(projectFolder, name, frameRate, width, height, songStart):
  return newTimeline(projectFolder, name, Timeline(frameRate=frameRate, width=width, height=height, songStart=songStart))


def copyTimeline(projectFolder, name, copyName):
  """Writes a timeline again under another name, shot numbers and all, for trying another cut beside it."""
  return newTimeline(projectFolder, copyName, heldTimeline(projectFolder, name))


def changeTimeline(projectFolder, name, change, accept=None):
  """Applies change(opened timeline) -> timeline and returns the TimelineChange; accept(it) may refuse it by raising. Of an
  edit of several steps (deferring) only what a step changed is checked with it, and the whole when all are done."""
  path, found, edit = requireTimeline(projectFolder, name), [], running.get()

  def changed(before):
    if edit is not None and edit.deferred is not None:
      found[:] = [TimelineChange.between(before, stated(lambda: change(before.opened()).settle(before)))]
      edit.deferred.setdefault(name, (before, accept))
    else:
      found[:] = [tried(before, change)]
      if accept is not None and not found[0].isNothing:
        accept(found[0])
    return before if found[0].isNothing else found[0].after
  changeModel(projectFolder, path, Timeline, changed)
  return found[0]


def finishDeferred(projectFolder, edit):
  """Checks every timeline the steps of an edit changed as a whole, and returns {name: TimelineChange} of them."""
  changes = {}
  for name, (before, accept) in edit.deferred.items():
    change = TimelineChange.between(before, heldTimeline(projectFolder, name))
    if not change.isNothing:
      stated(lambda: change.after.requireWhole(change))
      if accept is not None:
        accept(change)
      changes[name] = change
  return changes


def tried(before, change):
  """The TimelineChange an operation makes of a held timeline, checked whole and written nowhere."""
  def made():
    found = TimelineChange.between(before, change(before.opened()).settle(before))
    found.after.requireWhole(found)
    return found
  return stated(made)


def stated(check):
  try:
    return check()
  except ValueError as error:
    raise ProjectError(problemsOf(error) if isinstance(error, ValidationError) else str(error)) from error
