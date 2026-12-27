"""Operations on colour and looks: settings, ranges, grades, matches, drift, blur to grain, keys and cleaning."""
import os
from fractions import Fraction
from typing import Literal

from editSurface.registry import Exact, Point, Rectangle, operation
from videoEdit import clipCondition, colourDrift, colourGrades, colourReview, shotColour, timelineEdits as edits, timelineModel
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError


def shotsOf(shot):
  return shot if isinstance(shot, list) else [shot]


def tableOf(edit, lut):
  """The colour table a .cube file is set as: where it lies, and what it holds now; False for none."""
  if lut is None:
    return None
  if lut == "none":
    return False
  if not os.path.isfile(lut):
    raise ProjectError(f"{lut} is not a file; lut is the full path of a .cube file, or none")
  shotColour.readCube(lut)
  sha256, size = edit.tools.cache.contentOf(lut)
  return timelineModel.ColourTable(file=edit.roots.referenceFor(edit.folder, lut), sha256=sha256, size=size)


def onThree(levels):
  if levels is not None and len(levels) not in (1, 3):
    raise ProjectError(f"lift, gamma and gain are each one number in a list, or three for red, green and blue, got {len(levels)}")
  return levels if len(levels) == 3 else levels * 3


@operation("colour", "grade exposure contrast saturation temperature tint hue lut curves lift gamma gain wheels white balance brighten darken")
def setColour(edit, shot: int | list[int] | None = None, track: str | None = None, exposure: Exact | None = None, contrast: Exact | None = None,
    saturation: Exact | None = None, warmth: Exact | None = None, tint: Exact | None = None, hue: Exact | None = None, vibrance: Exact | None = None,
    highlights: Exact | None = None, shadows: Exact | None = None, lift: list[Exact] | None = None, gamma: list[Exact] | None = None,
    gain: list[Exact] | None = None, curves: dict[str, list[Point] | None] | None = None, smooth: bool | None = None, lut: str | None = None,
    grade: str | None = None, greyAt: list[Exact] | None = None, balance: bool = False, reset: bool = False):
  """Sets colour settings of a shot, of several shots or of a track; what is left out stays, or with reset goes back to nothing.
  An adjustment's work on the frame the layers below it made. In this order on R'G'B' from 0 to 1: curves; warmth and tint
  (-4 to 4; tint above 0 is magenta); exposure (stops, -8 to 8); shadows, highlights (-1 to 1: the dark parts opened, the
  bright ones brought back below 0); contrast (0 to 8, 1 leaves it); lift, gamma, gain (one number or three for red, green,
  blue; 0, 1, 1 leave them); hue (degrees); saturation (0 to 8); vibrance (-1 to 4, for what is pale); the ranges of
  setColourRange; lut (the full path of a .cube file, none takes it off). curves: {"master", "red", "green", "blue": points
  [in, out] in levels 0 to 255, or null for straight}, smooth for a curve through them. grade: a grade of the project whose
  settings apply first, none takes it off. greyAt [x, y] or [x, y, frame]: a place that should be grey; balance: the same from
  the shot's palest parts; both set gain and are returned. Every number can be keyframed. pictures: colour shows it."""
  numbers = {name: number for name, number in (("exposure", exposure), ("contrast", contrast), ("saturation", saturation), ("warmth", warmth),
    ("tint", tint), ("hue", hue), ("vibrance", vibrance), ("highlights", highlights), ("shadows", shadows)) if number is not None}
  wheels = {name: onThree(levels) for name, levels in (("lift", lift), ("gamma", gamma), ("gain", gain)) if levels is not None}
  if not (numbers or wheels or curves or smooth is not None or lut is not None or grade is not None or reset or greyAt or balance):
    raise ProjectError("give a number, a wheel, curves, a lut, a grade, greyAt or balance to set, or reset")
  if grade is not None and grade != "none":
    colourGrades.gradeNamed(edit.folder, grade)
  table, told = tableOf(edit, lut), []
  for one in shotsOf(shot):
    own = dict(wheels)
    if greyAt is not None or balance:
      if one is None or gain is not None or (greyAt is not None and balance):
        raise ProjectError("greyAt and balance measure a shot's own picture and set its gain: one of the two goes with a shot, and without gain")
      own["gain"], report = colourReview.balanceOf(edit.project, edit.timeline, one, greyAt)
      told.append({"shot": one, **report, "gain": own["gain"]})
    owned, _ = edits.owner(edit.cut, one, track)
    if any(edits.keyframes.isKeyed(getattr(owned.colour, name)) for name in numbers):
      edit.warn(f"keyframes of {sorted(numbers)} became one number")
    edits.setColour(edit.cut, one, track, numbers, {} if curves is None else curves, table, reset, own, smooth, False if grade == "none" else grade)
  return {"balancedBy": told} if told else None


@operation("colour", "secondary qualifier skin sky selective hsl isolate one colour")
def setColourRange(edit, shot: int | None = None, track: str | None = None, range: int | None = None, at: list[Exact] | None = None, hue: Exact | None = None,
    hueWidth: Exact | None = None, saturations: Point | None = None, brightnesses: Point | None = None, softness: Exact | None = None,
    exposure: Exact | None = None, warmth: Exact | None = None, tint: Exact | None = None, turn: Exact | None = None, saturation: Exact | None = None, off: bool = False):
  """Changes one range of colour alone: skin, a sky, a costume. Without range a new one is made and its number returned. Which
  colours: at [x, y] or [x, y, frame], a place of the frame whose colour the range is laid about; or hue in degrees with
  hueWidth, saturations and brightnesses as [lowest, highest] from 0 to 1, and softness beyond them. What is done to them:
  exposure, warmth, tint, turn (of the hue, in degrees), saturation. Numbers can be keyframed as range1.exposure and so on.
  off takes range off. Look at its matte: pictures view colour with range."""
  change = {name: number for name, number in (("exposure", exposure), ("warmth", warmth), ("tint", tint), ("hue", turn), ("saturation", saturation))
    if number is not None}
  bounds, told = {}, {}
  if at is not None:
    if shot is None or off:
      raise ProjectError("at takes the range's colours from a shot's own picture: it goes with a shot, and not with off")
    told["pickedColour"] = colourReview.pickedColour(edit.project, edit.timeline, shot, at)
    bounds = colourReview.rangeAbout(told["pickedColour"])
  bounds.update({name: number for name, number in (("hue", hue), ("hueWidth", hueWidth), ("softness", softness), ("saturations", saturations),
    ("brightnesses", brightnesses)) if number is not None})
  if not off and not bounds and not change:
    raise ProjectError("say which colours lie in the range (at, hue, saturations, brightnesses) and what is done to them (exposure, warmth, tint, turn, saturation)")
  edits.setColourRange(edit.cut, shot, track, range, bounds, change, off)
  return told if off else {**told, "range": range or len(edits.owner(edit.cut, shot, track)[0].colour.ranges)}


@operation("project", "preset save look regrade all shared colour")
def setGrade(edit, grade: str, fromShot: int | None = None, fromTrack: str | None = None, remove: bool = False):
  """Keeps the colour settings of a shot or a track as a grade of the project under a name; setColour with grade gives it to any
  shot or track of any timeline, and keeping it again under the name regrades them all. The settings may hold no keyframes and
  no grade of their own. remove takes a grade off that nothing names."""
  edit.settle()
  if remove:
    if fromShot is not None or fromTrack is not None:
      raise ProjectError("remove takes a grade off and goes with its name alone")
    colourGrades.removeGrade(edit.folder, grade)
    return
  owned, _ = edits.owner(edit.held, fromShot, fromTrack)
  colourGrades.setGrade(edit.folder, grade, owned.colour)
  edit.context = None
  users = [user for user in colourGrades.usedBy(edit.folder, grade)]
  if users:
    edit.warn(f"the grade {grade} is used by {users[:20]}: all of them change")


@operation("colour", "match shots same look reference histogram")
def matchColour(edit, shot: int | list[int], toShot: int, method: Literal["mean", "meanAndSpread", "quantiles", "tone"] = "meanAndSpread", frames: int = 5,
    frame: int | None = None, toFrame: int | None = None, region: Rectangle | None = None, toRegion: Rectangle | None = None, replace: bool = False):
  """Brings a shot's colours to another shot's by measurement, as curves in place of its settings. method: meanAndSpread (a
  straight line per channel), mean (moved only; right inside a region of few levels), quantiles (follows a bent tone curve,
  for shots of the same things), tone (lightness and contrast alone, for pictures of different places). frames: how many of
  each shot are measured, or frame and toFrame. region, toRegion: the part of the frame measured, such as a sky both hold.
  Returns how far apart the colours were before and after, in levels. replace: colour settings the shot has may go."""
  found = []
  for one in shotsOf(shot):
    held = edit.held.located(one)[1].colour
    if held != timelineModel.neutralColour():
      edit.losing(replace, f"the colour settings of shot {one}")
    _, report = colourReview.matchColour(edit.project, edit.timeline, one, toShot, method, frames, frame, toFrame, region, toRegion)
    found.append({"shot": one, "before": report["before"]["distance"], "after": report["after"]["distance"], "measured": report["measured"]})
    if report["after"]["distance"] >= report["before"]["distance"]:
      edit.warn(f"shot {one} is no nearer to shot {toShot} for this match ({report['before']['distance']} levels before, {report['after']['distance']} after): "
        "they show different things, so match inside a region both hold, or by another method, or leave it")
    edit.link("matchColour", one, ["colour"], {"shot": toShot, "fields": ["takes", "active", "colour"]}, {"shot": one, "fields": ["takes", "active"]})
  return {"distance": found}


@operation("colour", "generated clip colour shift fades over time consistency style")
def correctDrift(edit, shot: int, still: str | None = None, toShot: int | None = None, region: Rectangle | None = None, toRegion: Rectangle | None = None,
    method: Literal["tone", "meanAndSpread"] = "tone", off: bool = False, replace: bool = False):
  """Corrects a clip whose colour or brightness slides away over its length, as generated clips do: every frame is brought back
  to the clip's own start, as keyframes of lift and gain. still, a logged picture, or toShot: what the start is brought to on
  top. region: the part measured. off takes the correction off. Returns drift before and after in levels, and a picture.
  replace: lift, gamma and gain the shot has may go."""
  if off:
    colourDrift.setWheels(edit.cut, shot, None)
    return
  if edit.held.located(shot)[1].colour.wheels is not None:
    edit.losing(replace, f"the lift, gamma and gain of shot {shot}")
  told = colourDrift.correctDrift(edit.project, edit.timeline, shot, still, toShot, region, toRegion, method, False, 320)
  edit.context = None
  edit.link("correctDrift", shot, ["colour"], {"shot": shot, "fields": ["takes", "active", "speed", "length"]})
  return {name: told[name] for name in ("drift", "knots", "framesThatShowOtherThings", "picture") if name in told}


@operation("colour", "blur sharpen glow bloom film grain vignette green screen chroma key luma key denoise deband deblock deflicker clean")
def setLook(edit, look: Literal["blur", "sharpen", "glow", "grain", "vignette", "chromaKey", "lumaKey", "deblock", "denoise", "deband", "lines", "deflicker", "none"],
    shot: int | list[int] | None = None, track: str | None = None, amount: Exact | None = None, threshold: Exact | None = None, radius: Exact | None = None,
    blend: Literal["screen", "add"] | None = None, size: Exact | None = None, seed: int | None = None, softness: Exact | None = None,
    colour: str | None = None, tolerance: Exact | None = None, despill: Exact | None = None, colourAt: list[Exact] | None = None, off: bool = False):
  """Gives a shot, several shots, a track or an adjustment a look, or changes one; the name alone is enough. In pixels of the
  timeline's frame: blur (amount: the spread), sharpen (amount, 0.5), glow (what lies above threshold, times amount, blurred by
  radius, laid back by screen or add), grain (amount in levels, size, seed), vignette (amount, radius, softness), chromaKey
  (colour #RRGGBB, or colourAt [x, y, frame] picked from the shot; tolerance, softness, despill), lumaKey (colour, tolerance,
  softness). Cleaning a clip's own frames: denoise (amount in levels, measured when left out), deband, deblock, lines (drawn
  lines sharpened), deflicker; analyseSource says which a clip needs. off takes the look off, look none all. Numbers can be
  keyframed: glow.strength, key.tolerance and so on, those of cleaning not. pictures: look shows it close."""
  told = {}
  for one in shotsOf(shot):
    given = {name: value for name, value in (("amount", amount), ("threshold", threshold), ("radius", radius), ("size", size), ("softness", softness),
      ("tolerance", tolerance), ("despill", despill), ("blend", blend), ("seed", seed), ("colour", colour)) if value is not None}
    if colourAt is not None:
      if colour is not None or one is None or look != "chromaKey":
        raise ProjectError("colourAt takes a chroma key's colour from a shot's own picture: it goes with a shot and chromaKey, in place of colour")
      given["colour"] = told["pickedColour"] = colourReview.pickedColour(edit.project, edit.timeline, one, colourAt)
    if look == "denoise" and amount is None and one is not None and not off:
      entry = edit.held.located(one)[1]
      if entry.activeTake.source is not None and (entry.look.clean is None or not entry.look.clean.denoise):
        noise = clipCondition.conditionOf(edit.project, entry.activeTake.source).noise
        if noise < clipCondition.helped["denoise"][1]:
          raise ProjectError(f"{entry.activeTake.source} has a noise of {formatTime(noise)} levels, too little for a denoise to help; amount sets one all the same")
        given["amount"] = told["measuredNoise"] = noise
    edits.setLook(edit.cut, one, track, look, given, off)
  return told
