"""The plan of a film: its shots as slots on the timeline, what holds their places, the real pictures brought in, and how much of
the film is there."""
import os
from fractions import Fraction
from typing import Literal

from editSurface.layerOperations import Given
from editSurface.registry import Exact, operation, reading, view
from editSurface.timingOperations import frameNear
from videoEdit import cutReview, shotPlan, timelineEdits as edits, timelineModel
from videoEdit.exactTime import formatTime
from videoEdit.projectFiles import ProjectError

State = Literal[timelineModel.plannedStates]


class Slot(Given):
  name: str
  start: Exact
  shows: str
  words: str = ""
  state: State = "draft"
  colour: str | None = None


@operation("timing", "storyboard shot list film plan slots placeholders animatic")
def planFilm(edit, track: str, shots: list[Slot], until: Exact):
  """Lays a whole shot list out on an empty track, each shot a slot: name (as "5.3"), start (its time in the song, or in the film
  without one), shows (what it is to show), words, state (approved or draft). A slot runs to the next one's start, the last to
  until. Each holds its place with a card of its name and text, or with colour, #RRGGBB, where a plain colour is what the plan
  has. standIn puts something better there; bringDrawn the real picture."""
  cut, made = edit.cut, {}
  frames = [frameNear(cut, shot.start) for shot in shots] + [frameNear(cut, until)]
  if any(later <= earlier for earlier, later in zip(frames, frames[1:])):
    raise ProjectError("the shots of a plan are given in order, each starting a frame or more after the one before it")
  for shot, first, end in zip(shots, frames, frames[1:]):
    plan = timelineModel.Planned(name=shot.name, shows=shot.shows, words=shot.words, state=shot.state)
    take = shotPlan.card(cut, plan) if shot.colour is None else timelineModel.Take(name="plain", fill=shot.colour, sourceIn=Fraction(0))
    made[shot.name] = cut.nextShot
    edits.placeShot(cut, track, first, end - first, take, Fraction(1), "place", "track")
    cut.located(made[shot.name])[1].plan = plan
  return {"shots": made}


@operation("timing", "storyboard slot approve description rename placeholder")
def planShot(edit, shot: int, name: str | None = None, shows: str | None = None, words: str | None = None, state: State | None = None, off: bool = False):
  """Makes a shot a slot of the film's plan, or changes what its slot says; off takes it out of the plan."""
  entry = edit.cut.located(shot)[1]
  if off:
    entry.plan = None
    return
  held = {} if entry.plan is None else entry.plan.model_dump()
  entry.plan = timelineModel.Planned(**{**held, **{field: value for field, value in (("name", name), ("shows", shows), ("words", words), ("state", state))
    if value is not None}})


@operation("timing", "placeholder temporary animatic board panel previz")
def standIn(edit, name: str, source: str | None = None, sourceIn: Exact = Fraction(0), speed: Exact = Fraction(1), fromFraming: list[Exact] | None = None,
    toFraming: list[Exact] | None = None, says: str | None = None):
  """Puts a stand-in into the slot name of the plan: source, a logged clip or still from sourceIn on at a speed, framed as
  animateFraming does from fromFraming to toFraming ([left, top, width]). It lies in a timeline of its own, standIn-<name>, where
  anything else can be laid on it without touching the slot. says: what it is, for the plan's list ("clip", "storyboard panel").
  Without source the card stands there again. What stood there before stays as another take."""
  entry = shotPlan.slot(edit.cut, name)[1]
  if source is None:
    if "card" not in [take.name for take in entry.takes]:
      entry.takes.append(shotPlan.card(edit.cut, entry.plan))
    entry.active = "card"
    return
  cut, own = edit.held, f"{shotPlan.standInName}-{name}"
  length, rate, size, slotShot = entry.length, cut.frameRate, (cut.width, cut.height), entry.shot
  edit.settle()
  if own in timelineModel.timelineNames(edit.folder):
    timelineModel.changeTimeline(edit.folder, own, shotPlan.emptied)
  else:
    timelineModel.createTimeline(edit.folder, own, rate, *size, 0)

  def built(made):
    edits.addTrack(made, "picture")
    edits.placeShot(made, "picture", 0, length, edits.newTake("a", source, sourceIn, False), speed, "place", "track")
    if fromFraming is not None:
      edits.animateFraming(made, made.nextShot - 1, tuple(fromFraming), tuple(toFraming or fromFraming), None, None, "easeInOut", None)
    return made
  timelineModel.changeTimeline(edit.folder, own, built)
  edit.context = None
  entry = edit.cut.located(slotShot)[1]
  entry.takes = [take for take in entry.takes if take.timeline != own] + [timelineModel.Take(name=shotPlan.standInName, timeline=own, sourceIn=Fraction(0),
    standIn=True, note=says or "stand-in")]
  entry.active = shotPlan.standInName
  return {"timeline": own}


@operation("timing", "deliver final artwork inkwright replace placeholders conform assemble film")
def bringDrawn(edit, folder: str, names: list[str] | None = None):
  """Brings the real pictures of planned shots in from a folder: every file or folder of layers there whose name is a slot's (all of
  them, or names). Each goes into its slot as the active take, whole and at its own speed, and what stood there stays as another
  take; one that is there already and has not changed is left alone, and one that changed is logged again. A folder <name> with
  layers.json (videoEdit/shotPlan.py says how) becomes a timeline of its layers in depth. One that is shorter than its slot is
  named under tooShort and not put in; so is what lies there under no slot's name."""
  found, slots = shotPlan.drawnFiles(folder), {entry.plan.name: (entry.shot, entry.length) for _, entry in shotPlan.slots(edit.held)}
  strays = sorted({*(names or ())} - {*found})
  if strays:
    raise ProjectError(f"{folder} holds nothing for {strays}; it holds {sorted(found)}")
  told = {"brought": [], "asBefore": [], "tooShort": [], "underNoSlotsName": sorted({*found} - {*slots})}
  for name, path in found.items():
    if name not in slots or (names is not None and name not in names):
      continue
    shot, length = slots[name]
    cut = edit.held
    edit.settle()
    own = f"{shotPlan.drawnName}-{name}"
    isLayered = os.path.isdir(path)
    isNew = shotPlan.layered(edit, name, path, cut, length) if isLayered else shotPlan.logged(edit, own, path)
    edit.context = None
    if not isLayered:
      entry = edit.project.source(own)
      frames = length if entry.kind == "still" else int(entry.duration * cut.frameRate)
      if frames < length:
        told["tooShort"].append({"name": name, "frames": frames, "slot": length})
        continue
    entry = edit.cut.located(shot)[1]
    isThere = any(take.name == shotPlan.drawnName for take in entry.takes)
    if not isThere:
      entry.takes.append(timelineModel.Take(name=shotPlan.drawnName, sourceIn=Fraction(0), **({"timeline": own} if isLayered else {"source": own})))
    told["asBefore" if isThere and not isNew and entry.active == shotPlan.drawnName else "brought"].append(name)
    entry.active = shotPlan.drawnName
  return {name: held for name, held in told.items() if held}


@reading("review", "progress how much of the film is drawn done storyboard shot list approved draft missing")
def film(project, timeline: str, only: Literal["all", "standIns", "drawn", "approved", "draft"] = "all"):
  """How much of the film is there, shot by shot of its plan: name, first frame, length, words, whether it is approved, and what
  stands in it (drawn, or the kind of stand-in); with how many shots and frames of all are drawn."""
  cut = project.timeline(timeline)
  slots = [entry for _, entry in shotPlan.slots(cut)]
  if not slots:
    raise ProjectError(f"timeline {timeline} has no plan; planFilm lays one out, planShot makes a shot a slot of it")
  isThere = lambda entry: not entry.activeTake.standIn
  told = [{"name": entry.plan.name, "shot": entry.shot, "start": entry.start, "time": formatTime(cut.timeOf(entry.start)), "frames": entry.length,
    "state": entry.plan.state, "stands": shotPlan.standing(entry), "words": entry.plan.words, "shows": entry.plan.shows[:140]} for entry in slots
    if only == "all" or (only == "standIns" and not isThere(entry)) or (only == "drawn" and isThere(entry)) or only == entry.plan.state]
  whole, there = sum(entry.length for entry in slots), sum(entry.length for entry in slots if isThere(entry))
  return {"shotsThere": sum(map(isThere, slots)), "shots": len(slots), "framesThere": there, "frames": whole, "percent": round(100 * there / whole, 1),
    "approved": sum(entry.plan.state == "approved" for entry in slots), "slots": told}


@view("review", "storyboard progress film plan sheet drawn missing")
def filmPlan(project, timeline: str, columns: int = 8, tileWidth: int = 240, first: int = 1, most: int = 40):
  """The film as its plan: the middle frame of every slot in order, under it its name, whether it is approved, and whether it is
  drawn or what stands in. first: the slot it starts with, for a long film."""
  cut = timelineModel.loadTimeline(project.folder, timeline)
  slots = [entry for _, entry in shotPlan.slots(cut)][first - 1:first - 1 + most]
  if not slots:
    raise ProjectError(f"timeline {timeline} has no slot {first} of a plan")
  frames = [entry.start + entry.length // 2 for entry in slots]
  notes = [f"{entry.plan.name} {entry.plan.state}: {'DRAWN' if shotPlan.standing(entry) == 'drawn' else shotPlan.standing(entry)}" for entry in slots]
  return cutReview.cutPicture(project, cut, timeline, frames, tileWidth, [(place % columns, place // columns) for place in range(len(frames))],
    f"filmPlan{first}.png", notes)
