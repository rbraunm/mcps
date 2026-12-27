"""The plan of a film: its shots as slots on the timeline, what holds their places, the real pictures brought in, and how much of
the film is there."""
import os
from fractions import Fraction
from typing import Literal

from editSurface.editing import Editing, perform
from editSurface.layerOperations import Given
from editSurface.registry import Exact, operation, reading, view
from editSurface.timingOperations import frameNear
from videoEdit import cutReview, shotPlan, timelineEdits as edits, timelineModel
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError

State = Literal[timelineModel.plannedStates]


class PointGiven(Given):
  at: Exact
  says: str


class Slot(Given):
  name: str
  start: Exact
  shows: str
  words: str = ""
  staging: str = ""
  animation: str = ""
  points: list[PointGiven] = []
  like: list[str] = []
  state: State = "draft"
  isStartOpen: bool = False
  colour: str | None = None


@operation("timing", "storyboard shot list film plan slots placeholders animatic")
def planFilm(edit, track: str, shots: list[Slot], until: Exact):
  """Lays a whole shot list out on an empty track, each shot a slot: name (as "5.3"), start (its time in the song, or in the film
  without one), shows (what it is to show), words, staging, animation, points (what happens inside it,
  each at a time of the song), like (the slots, or framings by any name, it is made
  like: the view alike lays them side by side), state (firm, waiting for a decision, or draft), isStartOpen (its first frame is
  still open). A slot runs to the next one's start, the last to
  until. Each holds its place with a card of its name and text, or with colour, #RRGGBB, where a plain colour is what the plan
  has. standIn puts something better there; bringDrawn the real picture."""
  cut, made = edit.cut, {}
  frames = [frameNear(cut, shot.start) for shot in shots] + [frameNear(cut, until)]
  if any(later <= earlier for earlier, later in zip(frames, frames[1:])):
    raise ProjectError("the shots of a plan are given in order, each starting a frame or more after the one before it")
  for shot, first, end in zip(shots, frames, frames[1:]):
    plan = timelineModel.Planned(**{name: held for name, held in shot.model_dump().items() if name not in ("start", "colour", "points")},
      points=[timelineModel.PlannedPoint(frame=frameNear(cut, point.at) - first, says=point.says) for point in shot.points])
    outside = [point.says for point in plan.points if not 0 <= point.frame < end - first]
    if outside:
      raise ProjectError(f"the points {outside} of {shot.name} do not lie inside it")
    take = shotPlan.card(cut, plan) if shot.colour is None else timelineModel.Take(name="plain", fill=shot.colour, sourceIn=Fraction(0))
    made[shot.name] = cut.nextShot
    edits.placeShot(cut, track, first, end - first, take, Fraction(1), "place", "track")
    cut.located(made[shot.name])[1].plan = plan
  return {"shots": made}


@operation("timing", "storyboard slot approve description rename placeholder")
def planShot(edit, shot: int, name: str | None = None, shows: str | None = None, words: str | None = None, staging: str | None = None,
    animation: str | None = None, points: list[PointGiven] | None = None, like: list[str] | None = None, state: State | None = None,
    isStartOpen: bool | None = None, off: bool = False):
  """Makes a shot a slot of the film's plan, or changes what its slot says, its card with it; off takes it out of the plan."""
  entry = edit.cut.located(shot)[1]
  if off:
    entry.plan = None
    return
  held = {} if entry.plan is None else entry.plan.model_dump()
  if points is not None:
    held["points"] = [timelineModel.PlannedPoint(frame=frameNear(edit.cut, point.at) - entry.start, says=point.says) for point in points]
  entry.plan = timelineModel.Planned(**{**held, **{field: value for field, value in (("name", name), ("shows", shows), ("words", words), ("staging", staging),
    ("animation", animation), ("like", like), ("state", state), ("isStartOpen", isStartOpen)) if value is not None}})
  entry.takes = [shotPlan.card(edit.cut, entry.plan) if take.name == "card" else take for take in entry.takes]


class Picture(Given):
  source: str
  sourceIn: Exact = Fraction(0)
  speed: Exact = Fraction(1)
  fromFraming: list[Exact] | None = None
  toFraming: list[Exact] | None = None


@operation("timing", "placeholder temporary animatic board panel previz concept")
def standIn(edit, name: str, pictures: list[Picture] | None = None, kind: Literal[shotPlan.standInKinds] = "concept picture"):
  """Puts a stand-in into the slot name of the plan: one picture, or several shown in turn for equal times, a before and an after.
  Each is a logged clip or still, from sourceIn on at a speed, framed as animateFraming does from fromFraming to toFraming ([left,
  top, width]). They lie in a timeline of their own, standIn-<name>, where anything else can be laid on them without touching the
  slot. kind: clip, where the clip is of the shot itself, or concept picture, which shows something near it. Without pictures the
  card stands there again. What stood there before stays as another take."""
  entry = shotPlan.slot(edit.cut, name)[1]
  if pictures is None:
    entry.takes = [take for take in entry.takes if take.name != "card"] + [shotPlan.card(edit.cut, entry.plan)]
    entry.active = "card"
    return
  cut, own = edit.held, f"{shotPlan.standInName}-{name}"
  length, slotShot = entry.length, entry.shot
  if not 1 <= len(pictures) <= length:
    raise ProjectError(f"a stand-in is one picture or several, at most one a frame of its {length}")
  edit.settle()
  shotPlan.fresh(edit, own, cut)
  bounds = [length * place // len(pictures) for place in range(len(pictures) + 1)]

  def built(made):
    edits.addTrack(made, "pictures")
    for picture, start, end in zip(pictures, bounds, bounds[1:]):
      edits.placeShot(made, "pictures", start, end - start, edits.newTake("a", picture.source, picture.sourceIn, False), picture.speed, "place", "track")
      if picture.fromFraming is not None:
        edits.animateFraming(made, made.nextShot - 1, tuple(picture.fromFraming), tuple(picture.toFraming or picture.fromFraming), None, None, "easeInOut", None)
    return made
  timelineModel.changeTimeline(edit.folder, own, built)
  edit.context = None
  entry = edit.cut.located(slotShot)[1]
  entry.takes = [take for take in entry.takes if take.timeline != own] + [timelineModel.Take(name=shotPlan.standInName, timeline=own, sourceIn=Fraction(0),
    stage="standIn", note=kind)]
  entry.active = shotPlan.standInName
  return {"timeline": own}


@operation("timing", "shot numbers burn in slate label corner mark stand-in")
def numberSlots(edit, track: str, off: bool = False):
  """Writes every slot's number small into the upper left corner of the picture, on a track of its own, with the word stand-in
  beside it where what stands there does not show the shot itself (a concept picture); a card has its number already. Called
  again it writes them anew, as things stand; off takes them away."""
  cut = edit.cut
  held = cut.track(track)
  others = [entry.shot for entry in held.entries if entry.title is None]
  if others:
    raise ProjectError(f"the track {track} holds the shots {others[:10]}, which are no numbers; numberSlots needs a track of its own")
  held.entries = []
  if off:
    return
  for _, entry in shotPlan.slots(edit.held):
    stands = shotPlan.standing(entry)
    if stands != "card":
      text = entry.plan.name + ("   stand-in" if stands == "concept picture" else "")
      title = edits.titleWith(cut, text, timelineModel.TitleFont(family="Segoe UI"), {"size": Fraction(cut.height, 34), "x": Fraction(cut.width, 60),
        "y": Fraction(cut.height, 50), "align": "left", "verticalAlign": "top", "width": 0, "colour": "#FFFFFF", "outline": Fraction(0), "shadowOpacity": Fraction(0),
        "boxOpacity": Fraction(1, 2), "boxColour": "#000000", "boxPadding": Fraction(cut.height, 135)})
      edits.placeTitle(cut, track, entry.start, entry.length, title, 0, 0)


@operation("timing", "deliver final artwork inkwright replace placeholders conform assemble film round")
def bringDrawn(edit, held: str | None = None, moving: str | None = None, names: list[str] | None = None):
  """Brings the pictures drawn for planned shots in, round after round: from the folder held those that stand still for their slot
  (rough or cleaned), from moving the finished shots. A file or a folder of layers belongs to the slot its name begins with; 5.3a,
  5.3b are drawings of one slot shown in turn, changing at the points the plan names inside it, else on a beat; a folder with
  layers.json (videoEdit/shotPlan.py says how) is layers in depth. Each new or changed one becomes a take of its own, held-1, held-2, moving-1, whole and at its own speed, and the best there is stands
  in the slot: a moving one before a held one, a later one before an earlier. All that stood there before stays as takes, and what
  has not changed is left alone. Named and not put in: what is shorter than its slot (tooShort), whose camera looks past the
  painting (unpainted), and what lies there under no slot's name. names: these slots alone."""
  told = {"brought": {}, "tooShort": [], "unpainted": [], "underNoSlotsName": []}
  slots = {entry.plan.name: (entry.shot, entry.length) for _, entry in shotPlan.slots(edit.held)}
  if held is None and moving is None:
    raise ProjectError("name the folder of the held drawings, of the moving shots, or both")
  for stage, folder in (("held", held), ("moving", moving)):
    if folder is None:
      continue
    found, strays = shotPlan.drawnFiles(folder, slots)
    told["underNoSlotsName"] += strays
    for name, paths in found.items():
      if names is not None and name not in names:
        continue
      shot, length = slots[name]
      cut = edit.held
      bounds = shotPlan.turns(edit.folder, cut, cut.located(shot)[1], len(paths))
      digest = shotPlan.digestOf(edit.tools, paths, bounds)
      takes = [take for take in cut.located(shot)[1].takes if take.stage == stage]
      if any(take.note.endswith(digest) for take in takes):
        continue
      version = 1 + max([int(take.name.rpartition("-")[2]) for take in takes], default=0)
      own = f"{stage}-{name}-{version}"
      edit.settle()
      edit.context = None
      isTimeline = len(paths) > 1 or os.path.isdir(paths[0])
      try:
        if len(paths) > 1:
          shotPlan.inTurn(edit, own, paths, cut, bounds)
        elif isTimeline:
          layers = shotPlan.layered(edit, own, paths[0], cut, length)
          within = Editing(edit.project, own)
          perform(within, shotPlan.layersOf(paths[0])[2], layers)
          shotPlan.requirePainted(within.project, within.held, own)
        else:
          source = shotPlan.logged(edit, own, paths[0])
          frames = length if source.kind == "still" else int(source.duration * cut.frameRate)
          if frames < length:
            told["tooShort"].append({"name": name, "file": os.path.basename(paths[0]), "frames": frames, "slot": length})
            continue
      except shotPlan.Unpainted as error:
        told["unpainted"].append(str(error))
        continue
      edit.context = None
      entry = edit.cut.located(shot)[1]
      entry.takes.append(timelineModel.Take(name=f"{stage}-{version}", stage=stage, sourceIn=Fraction(0), note=f"{os.path.basename(paths[0])} {digest}",
        **({"timeline": own} if isTimeline else {"source": own})))
      best = [take for stage in shotPlan.drawnStages for take in entry.takes if take.stage == stage and not take.rejected]
      entry.active = best[-1].name
      told["brought"][name] = f"{stage}-{version}"
  return {name: kept for name, kept in told.items() if kept} or {"nothing": "everything there was brought in before"}


@reading("review", "progress how much of the film is drawn done storyboard shot list missing held moving")
def film(project, timeline: str, only: Literal["all", "moving", "rough drawing", "clip", "concept picture", "card", "firm", "waiting", "draft"] = "all"):
  """How much of the film is there, shot by shot of its plan: name, first frame, length, words, staging, animation, whether it is
  firm, whether its start is open, and what stands in it: moving or a rough drawing, which are drawn; a clip of the shot itself; a concept
  picture, which shows something near it; a card; or final, a plain colour. With how many shots and frames of all are which."""
  cut = project.timeline(timeline)
  slots = [entry for _, entry in shotPlan.slots(cut)]
  if not slots:
    raise ProjectError(f"timeline {timeline} has no plan; planFilm lays one out, planShot makes a shot a slot of it")
  told = [{"name": entry.plan.name, "shot": entry.shot, "start": entry.start, "time": formatTime(cut.timeOf(entry.start)), "frames": entry.length,
    "state": entry.plan.state, **({"isStartOpen": True} if entry.plan.isStartOpen else {}), "stands": shotPlan.standing(entry),
    **{name: held for name in ("words", "staging", "animation", "like") if (held := getattr(entry.plan, name))},
    **({"points": [[point.frame, point.says] for point in entry.plan.points]} if entry.plan.points else {}), "shows": entry.plan.shows[:140]} for entry in slots
    if only in ("all", shotPlan.standing(entry), entry.plan.state)]
  whole, counted = sum(entry.length for entry in slots), {}
  for entry in slots:
    counted.setdefault(shotPlan.standing(entry), []).append(entry)
  return {"shots": len(slots), "frames": whole, "stands": {kind: {"shots": len(there), "frames": sum(entry.length for entry in there), "percent": round(100 * sum(
    entry.length for entry in there) / whole, 1), "names": [entry.plan.name for entry in there]} for kind, there in counted.items()}, "states": {state: sum(
    entry.plan.state == state for entry in slots) for state in timelineModel.plannedStates}, "slots": told}


def standsAs(entry):
  held = shotPlan.standing(entry)
  return held.upper() if held in shotPlan.drawnAs.values() else held


@view("review", "storyboard progress film plan sheet drawn missing")
def filmPlan(project, timeline: str, columns: int = 8, tileWidth: int = 240, first: int = 1, most: int = 40):
  """The film as its plan: the middle frame of every slot in order, under it its name, whether it is approved, and whether it is
  drawn or what stands in. first: the slot it starts with, for a long film."""
  cut = timelineModel.loadTimeline(project.folder, timeline)
  slots = [entry for _, entry in shotPlan.slots(cut)][first - 1:first - 1 + most]
  if not slots:
    raise ProjectError(f"timeline {timeline} has no slot {first} of a plan")
  frames = [entry.start + entry.length // 2 for entry in slots]
  notes = [f"{entry.plan.name} {entry.plan.state}: {standsAs(entry)}" for entry in slots]
  return cutReview.cutPicture(project, cut, timeline, frames, tileWidth, [(place % columns, place // columns) for place in range(len(frames))],
    f"filmPlan{first}.png", notes)


@view("review", "same framing reuse pairs continuity match storyboard side by side")
def alike(project, timeline: str, like: str | None = None, tileWidth: int = 240, columns: int = 8):
  """The planned shots that are made like one another, side by side: a group for every shot or framing others name in like, that shot
  first and then all that follow it, parted from the next group by an empty place, each at its middle, so that eyes, sizes and horizons can be held against each other. like:
  that one group alone."""
  cut = timelineModel.loadTimeline(project.folder, timeline)
  slots = {entry.plan.name: entry for _, entry in shotPlan.slots(cut)}
  rows = {}
  for name, entry in slots.items():
    for other in entry.plan.like:
      rows.setdefault(other, [other] if other in slots else []).append(name)
  rows = {other: members for other, members in rows.items() if len(members) > 1 and like in (None, other)}
  if not rows:
    raise ProjectError(f"no planned shots are made like {like or 'one another'}; planShot states it with like")
  frames, cells, notes, line, column = [], [], [], 0, 0
  for other, members in rows.items():
    if column and column + len(members) > columns:
      line, column = line + 1, 0
    for place, name in enumerate(members, column):
      entry = slots[name]
      frames.append(entry.start + entry.length // 2)
      cells.append((place % columns, line + place // columns))
      notes.append(f"{name}: {standsAs(entry)}" if name == other else f"{name} like {other}")
    line, column = line + (column + len(members) - 1) // columns, (column + len(members) - 1) % columns + 2
  return cutReview.cutPicture(project, cut, timeline, frames, tileWidth, cells, f"alike{'' if like is None else '-' + shotPlan.plainTrack(like)}.png", notes)
