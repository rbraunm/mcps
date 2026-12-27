"""The editing operations of what the engine adds to a layer: effects, values that follow an expression, links between
shots, depth and the camera, the shutter, pictures held on twos and threes, drawings, text that moves by its parts, and the
looks made of several of these. Each is operation(timeline, ...) -> timeline, as those of timelineEdits.py, takes plain
numbers and texts, and raises with the reason what it will not do."""
from fractions import Fraction

from videoEdit import animeLook, drawings, layerEffects, sceneSpace, textMotion, timelineEdits
from videoEdit.exactTime import parseTime
from videoEdit.keyframes import Driven, isDriven
from videoEdit.projectFiles import ProjectError


def number(given):
  """A number from what a caller gives: text holding it exactly, or a number."""
  if isinstance(given, Fraction):
    return given
  return parseTime(given) if isinstance(given, str) else Fraction(str(given))


def numbers(given):
  return {name: number(level) for name, level in given.items() if level is not None}


def ownerOf(timeline, shot, track):
  if (shot is None) == (track is None):
    raise ProjectError("name a shot or a track, one of the two")
  return timeline.track(track) if shot is None else timeline.located(shot)[1]


def setEffect(timeline, kind, shot=None, track=None, place=None, space=None, off=False, options=None, pins=None, **values):
  """Puts an effect on a shot or a track, last in its list or, with place, in place of the effect there, whose numbers stay
  where none is given if it is of the same kind; off takes the one at place away, or every one of the kind. pins is a list
  of [x, y] or [x, y, toX, toY] for the kind pins."""
  owner, size = ownerOf(timeline, shot, track), (timeline.width, timeline.height)
  if place is not None and not 1 <= place <= len(owner.effects):
    raise ProjectError(f"there are {len(owner.effects)} effects there, numbered from 1, got {place}")
  if off:
    kept = [effect for number, effect in enumerate(owner.effects, 1) if (number != place if place is not None else effect.kind != kind)]
    if len(kept) == len(owner.effects):
      raise ProjectError(f"there is no {kind} there to take off; there are {[effect.kind for effect in owner.effects]}")
    owner.effects = kept
    return timeline
  given = numbers(values)
  for pin, point in enumerate(pins or (), 1):
    given.update({f"pin{pin}.{name}": number(level) for name, level in zip(("x", "y", "toX", "toY"), [*point, *point][:4])})
  if space is None and shot is not None and owner.isAdjustment:
    space = "frame"
  before = None if place is None else owner.effects[place - 1]
  if before is not None and before.kind == kind:
    given, options, space = {**before.values, **given}, {**before.options, **(options or {})}, space or before.space
  isDrawn = shot is not None and owner.activeTake.source is None and owner.activeTake.timeline is None and owner.activeTake.fill is None
  if before is None and isDrawn and not owner.isAdjustment and "edges" in layerEffects.kinds[kind].options:
    # A title or a drawing ends in nothing, which a mirror at the frame's edge would fill with its own shapes.
    options = {"edges": "empty", **(options or {})}
  made = layerEffects.usual(kind, size, given, options, space)
  if place is None:
    owner.effects.append(made)
  else:
    owner.effects[place - 1] = made
  return timeline


def setExpression(timeline, value, expression, shot=None, track=None):
  """Has a value follow an expression (expressions.py), on top of the number or keyframes it has, which `value` stands for
  in the expression; None gives the value back what it lay on."""
  owner = timeline if shot is None and track is None else ownerOf(timeline, shot, track)
  held = owner.value(value)
  if expression is None:
    if not isDriven(held):
      raise ProjectError(f"{value} follows no expression")
    if held.base is None:
      raise ProjectError(f"{value} has nothing under its expression; setKeyframe without a frame gives it a number first")
    owner.setValue(value, held.base)
  else:
    owner.setValue(value, Driven(expression=expression, base=held.base if isDriven(held) else held))
  return timeline


def linkShot(timeline, shot, parent):
  """Links a shot to another, whose position, scale and rotation then carry it along; None takes the link off."""
  if parent is not None:
    timeline.located(parent)
  timeline.located(shot)[1].parent = parent
  return timeline


def setDepth(timeline, shot, away=None, tiltX=None, tiltY=None, off=False):
  """Stands a shot so many pixels behind the frame's plane before the camera, tilted by degrees; what is not given stays."""
  entry = timeline.located(shot)[1]
  if off:
    entry.depth = None
    return timeline
  held = entry.depth or sceneSpace.flatDepth()
  entry.depth = held.model_copy(update=numbers({"away": away, "tiltX": tiltX, "tiltY": tiltY}))
  return timeline


def setCamera(timeline, off=False, **values):
  """Gives the timeline a camera, or changes its numbers (sceneSpace.Camera); it sees the shots that have a depth."""
  strays = [name for name in values if name not in sceneSpace.Camera.model_fields]
  if strays:
    raise ProjectError(f"a camera has {list(sceneSpace.Camera.model_fields)}, got {strays}")
  timeline.camera = None if off else (timeline.camera or sceneSpace.cameraAtRest()).model_copy(update=numbers(values))
  return timeline


def setShutter(timeline, shot, open):
  """How much of a frame a shot's shutter stays open: 0 for none, 0.5 as a film camera, 1 all of it. What its transform, what
  it is linked to and the camera do in that time is smeared."""
  timeline.located(shot)[1].shutter = number(open)
  return timeline


def holdPictures(timeline, shot, step):
  """Has a shot hold each of its pictures for so many frames, as animation on twos (2) and threes (3) does, while its
  transform, its links and the camera go on frame by frame."""
  timeline.located(shot)[1].step = step
  return timeline


def partPicture(timeline, shot, points, trackName, away, curved=False, feather=None):
  """Cuts a part out of a shot's picture onto a track above, away pixels behind the frame's plane, and paints the picture over
  behind it; the shot gets a depth too where it has none. Returns the part's shot."""
  under, entry = timeline.located(shot)
  names = [track.name for track in timeline.tracks]
  if trackName not in names[names.index(under.name) + 1:]:
    raise ProjectError(f"the part lies on a picture track above {under.name}, of {names[names.index(under.name) + 1:]}, got {trackName}")
  if len(entry.effects) >= 23:
    raise ProjectError(f"shot {shot} has no room for the effect that paints it over behind the part")
  made = timeline.nextShot
  part = entry.model_copy(deep=True, update={"shot": made, "transition": None, "masks": [timelineEdits.newMask("outline", "add", False, "picture",
    Fraction(timeline.height, 240) if feather is None else feather, None, None, None, [[number(x), number(y)] for x, y in points], curved, None, None)]})
  part.effects = [effect for effect in part.effects if effect.kind != "behind"]
  timeline.nextShot += 1
  timelineEdits.putOn(timeline.track(trackName), part)
  part.depth = sceneSpace.flatDepth(away=number(away))
  entry.depth = entry.depth or sceneSpace.flatDepth()
  entry.effects.insert(0, layerEffects.usual("behind", (timeline.width, timeline.height), {}, {"shot": made}))
  return made


def drawing(timeline, trackName, start, length, shapes):
  """Places a shot whose picture is a drawing: shapes, each a dict as drawings.shaped takes it."""
  made = drawings.Drawing(shapes=[drawings.shaped(**shape) for shape in shapes])
  return timelineEdits.placeShot(timeline, trackName, start, length, timelineEdits.newTake("a", None, Fraction(0), False, drawing=made),
    Fraction(1), "place", "track")


def drawingOf(timeline, shot):
  found = timeline.located(shot)[1].activeTake.drawing
  if found is None:
    raise ProjectError(f"shot {shot} shows no drawing")
  return found


def setShape(timeline, shot, name, before=None, off=False, **given):
  """Adds a shape to a shot's drawing, over the others or just before the one named, or changes what is given of the shape
  that has the name; off takes it away."""
  held = drawingOf(timeline, shot)
  names = [shape.name for shape in held.shapes]
  if off:
    held.shapes.remove(held.shape(name))
    return timeline
  if name not in names:
    held.shapes.insert(len(names) if before is None else names.index(held.shape(before).name), drawings.shaped(name, **given))
    return timeline
  shape = held.shape(name)
  for key, level in given.items():
    if key in shape.values:
      shape.values[key] = number(level)
    elif key == "points":
      shape.points = drawings.shaped(name, "path", points=level).points
    elif key in drawings.Shape.model_fields:
      setattr(shape, key, level)
    else:
      raise ProjectError(f"a shape has {[*drawings.Shape.model_fields, *drawings.shapeValues]}, got {key}")
  return timeline


def animateText(timeline, shot, motion=None, off=False, **given):
  """Has a title's letters, words or lines arrive, leave, wander or be sung one after another (textMotion.motion)."""
  entry = timeline.located(shot)[1]
  if entry.title is None:
    raise ProjectError(f"shot {shot} shows no title")
  entry.title.motion = None if off else textMotion.motion(motion, **given)
  return timeline


def stylize(timeline, look, shot=None, track=None, strength=1):
  """Gives a shot or a track a look made of several things at once, written as the ordinary settings and effects it is made
  of, each of which can then be changed or taken off by itself."""
  owner = ownerOf(timeline, shot, track)
  if look not in animeLook.looks:
    raise ProjectError(f"a look of several parts is one of {list(animeLook.looks)}, got {look!r:.40}")
  animeLook.looks[look](timeline, owner, number(strength))
  return timeline
