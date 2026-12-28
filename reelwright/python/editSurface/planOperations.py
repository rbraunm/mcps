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


class Picture(Given):
  source: str
  sourceIn: Exact = Fraction(0)
  speed: Exact = Fraction(1)
  fromFraming: list[Exact] | None = None
  toFraming: list[Exact] | None = None


@operation("timing", "storyboard shot list film plan table slots placeholders animatic stand-in concept board card")
def readPlan(edit, track: str, plan: str, standIns: dict[str, list[Picture]] = {}, kind: Literal[shotPlan.standInKinds] = "concept picture"):
  """Reads the film's plan, a Markdown file by its full path, and makes the track hold it: every row of its shot tables is a slot, a shot with
  its name, exact frames and what is said of it. The tables have the columns #, In and Out (times of the song, or of the film without one, as 1:05.82), picture, and may
  have lyric or words, staging, animation, state (firm, waiting, draft) and like. A time in brackets inside a picture's text is a point on which that sentence happens. Called again it changes what
  the slots say to what the plan says now; a shot that starts where a slot does becomes it; what lies elsewhere than the plan has it is told and stays. A slot
  holds its place with a card of its name and text, or with a stand-in: standIns names for a slot one picture, or several shown in turn for
  equal times, each a logged clip or still from sourceIn on at a speed, framed as animateFraming does from fromFraming to toFraming ([left, top, width]);
  an empty list puts the card back. kind: clip, where they are of the shot itself, or concept picture. bringDrawn brings the real picture."""
  cut, told = edit.cut, {"made": {}, "changed": [], "elsewhere": [], "notInThePlan": []}
  rows = shotPlan.rowsOf(plan)
  held = {entry.plan.name: entry for _, entry in shotPlan.slots(cut)}
  for row in rows:
    first, end = frameNear(cut, row.start), frameNear(cut, row.end)
    entry = held.get(row.said["name"]) or next((other for other in cut.track(track).entries if other.plan is None and other.start == first), None)
    if entry is None:
      covering = next((name for name, other in held.items() if other.start < end and first < other.start + other.length), None)
      if covering is not None:
        told["elsewhere"].append(f"{row.said['name']} lies in the slot {covering}")
        continue
      number = cut.nextShot
      planned = shotPlan.plannedOf(row, cut, first, end - first, None)
      edits.placeShot(cut, track, first, end - first, shotPlan.card(cut, planned), Fraction(1), "place", "track")
      entry = cut.located(number)[1]
      entry.plan = planned
      told["made"][planned.name] = number
    else:
      entry = cut.located(entry.shot)[1]
      planned = shotPlan.plannedOf(row, cut, entry.start, entry.length, entry.plan)
      if planned != entry.plan:
        entry.plan = planned
        entry.takes = [shotPlan.card(cut, planned) if take.name == "card" else take for take in entry.takes]
        told["changed"].append(planned.name)
      if (entry.start, entry.start + entry.length) != (first, end):
        told["elsewhere"].append(f"{planned.name} lies on {entry.start} to {entry.start + entry.length}, the plan has {first} to {end}")
    held[planned.name] = entry
  named = {row.said["name"] for row in rows}
  told["notInThePlan"] = [name for name in held if name not in named]
  for name, pictures in standIns.items():
    standsIn(edit, name, pictures, kind)
  return {name: found for name, found in told.items() if found}


def standsIn(edit, name, pictures, kind):
  """The pictures lie in a timeline of their own, standIn-<name>, where anything else can be laid on them without touching the slot; what stood
  there before stays as another take."""
  entry = shotPlan.slot(edit.cut, name)[1]
  if not pictures:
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
      text = entry.plan.name + ("   stand-in" if stands == "concept picture" else "   LAYOUT" if stands == "layout" else "")
      title = edits.titleWith(cut, text, timelineModel.TitleFont(family="Segoe UI"), {"size": Fraction(cut.height, 34), "x": Fraction(cut.width, 60),
        "y": Fraction(cut.height, 50), "align": "left", "verticalAlign": "top", "width": 0, "colour": "#FFFFFF", "outline": Fraction(0), "shadowOpacity": Fraction(0),
        "boxOpacity": Fraction(1, 2), "boxColour": "#000000", "boxPadding": Fraction(cut.height, 135)})
      edits.placeTitle(cut, track, entry.start, entry.length, title, 0, 0)


@operation("timing", "deliver final artwork inkwright replace placeholders conform assemble film round")
def bringDrawn(edit, held: str | None = None, moving: str | None = None, layout: str | None = None, names: list[str] | None = None):
  """Brings the pictures made for planned shots in, round after round: from the folder held the rough drawings that stand still for their slot,
  from layout the layouts played (inkwright's playStages), from moving the shots drawn. A file or a folder of layers belongs to the slot its name begins with; 5.3a,
  5.3b are drawings of one slot shown in turn, changing at the points the plan names inside it, else on a beat; a folder with
  layers.json (videoEdit/shotPlan.py says how) is layers in depth. Each new or changed one becomes a take of its own, held-1, layout-1, moving-1, whole and at its own speed.
  It stands in the slot when it is a step further than what stands there: a layout before a rough drawing, a drawn shot before a layout. One of the same step
  waits beside what stands (waits) until keepTake says that it was judged the better. All that stood there before stays as takes, and what
  has not changed is left alone. Named and not put in: what is shorter than its slot (tooShort), whose camera looks past the
  painting (unpainted), and what lies there under no slot's name. names: these slots alone."""
  told = {"brought": {}, "waits": {}, "tooShort": [], "unpainted": [], "underNoSlotsName": []}
  slots = {entry.plan.name: (entry.shot, entry.length) for _, entry in shotPlan.slots(edit.held)}
  if held is None and moving is None and layout is None:
    raise ProjectError("name the folder of the held drawings, of the layouts, of the moving shots, or several")
  for stage, folder in (("held", held), ("layout", layout), ("moving", moving)):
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
      stands = entry.activeTake
      if stands.rejected or stands.stage not in shotPlan.drawnStages or shotPlan.drawnStages.index(stands.stage) < shotPlan.drawnStages.index(stage):
        entry.active = f"{stage}-{version}"
        told["brought"][name] = f"{stage}-{version}"
      else:
        told["waits"][name] = f"{stage}-{version} beside {stands.name}, which stands"
  return {name: kept for name, kept in told.items() if kept} or {"nothing": "everything there was brought in before"}


@operation("timing", "keep judged better take stands verdict choose candidate")
def keepTake(edit, words: str, slot: str | None = None, take: str | None = None):
  """Makes a take of a slot the one that stands, after it was judged beside what stood there: words says in a line why it is the better, or whose word it is.
  Without take it is the newest that waits in the slot; without slot it is that of every slot where one waits, a whole round judged as one, on the sheet of
  the film. What stood stays as a take. Returns the takes kept by slot."""
  if not words.strip():
    raise ProjectError("a take is kept with a line that says why it was judged the better")
  if take is not None and slot is None:
    raise ProjectError("a take is named with its slot")
  kept = {}
  for name in [slot] if slot is not None else [entry.plan.name for _, entry in shotPlan.slots(edit.held)]:
    entry = shotPlan.slot(edit.cut, name)[1]
    waits = waiting(entry)
    if take is None and not waits:
      continue
    chosen = entry.take(take if take is not None else waits[-1])
    if chosen.rejected:
      raise ProjectError(f"{chosen.name} of {entry.plan.name} was rejected: {chosen.note}")
    chosen.verdict, entry.active = words, chosen.name
    kept[entry.plan.name] = chosen.name
  if not kept:
    raise ProjectError(f"no take waits in {slot or 'any slot'}: bringDrawn brings them, and film shows which wait")
  return {"kept": kept}


def waiting(entry):
  """The takes of a slot that are of the step that stands there and newer than what stands, oldest first."""
  number = lambda take: int(take.name.rpartition("-")[2]) if take.name.rpartition("-")[2].isdigit() else 0
  return [take.name for take in sorted(entry.takes, key=number) if not take.rejected and take.stage == entry.activeTake.stage and number(take) > number(entry.activeTake)]


@reading("review", "progress how much of the film is drawn done storyboard shot list missing held moving layout board step")
def film(project, timeline: str, only: Literal["all", "moving", "layout", "rough drawing", "clip", "concept picture", "card", "firm", "waiting", "draft"] = "all", whole: bool = False):
  """The film's board: how many shots and frames stand at which step (a card, a concept picture, a rough drawing, a layout, moving, which is drawn), and for every slot of
  its plan a line: the take that stands, its step, what was said when it was kept, and the newer takes of that step that wait beside it to be judged. whole: instead of the line everything of each slot: first frame,
  length, words, staging, animation, whether it is firm."""
  cut = project.timeline(timeline)
  slots = [entry for _, entry in shotPlan.slots(cut)]
  if not slots:
    raise ProjectError(f"timeline {timeline} has no plan; readPlan lays one out from its table")
  if not whole:
    steps = {}
    for entry in slots:
      steps.setdefault(shotPlan.standing(entry), []).append(entry)
    return {"shots": len(slots), "steps": {step: {"shots": len(there), "percent": round(100 * sum(entry.length for entry in there) / sum(entry.length for entry in slots), 1)}
      for step, there in steps.items()}, "slots": {entry.plan.name: "; ".join(filter(None, [f"{entry.active}, {shotPlan.standing(entry)}", entry.activeTake.verdict and f"kept: {entry.activeTake.verdict}",
      waiting(entry) and f"waits: {', '.join(waiting(entry))}"])) for entry in slots if only in ("all", shotPlan.standing(entry), entry.plan.state)}}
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
