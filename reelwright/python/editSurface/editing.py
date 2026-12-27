"""An edit: operations in order as one step, kept whole or not at all. Every operation works on the project as the ones
before it left it; nothing is on the disk before the last has worked, the timelines are whole again, and what the caller
said must hold holds."""
import pydantic
from fractions import Fraction

from editSurface import links
from editSurface.registry import called, find, plain
from videoEdit import cutOutputs, projectFiles, projectHistories, textStyles, timelineEdits
from videoEdit.cutLayers import runsOf
from videoEdit.exactTime import TimeError, formatTime
from videoEdit.mediaTools import MediaError
from videoEdit.projectContext import ProjectContext
from videoEdit.projectFiles import ProjectError, problemsOf
from videoEdit.timelineModel import finishDeferred, loadTimeline, requireTimeline, stated, timelineNames, timelinePath

longestList = 8
mostShotsTold = 12
requirements = {"lengthUnchanged": "true: every timeline touched keeps its length", "length": "the timeline's length in frames",
  "startUnchanged": "[shots] that stay on their first frame", "onlyShots": "[shots] that alone may be changed, added ones and shots moved along aside",
  "noNewGaps": "true: no frame that showed a shot shows none", "cutsAt": "[frames] on each of which a shot of the timeline still starts"}


class Editing:
  """What an operation works on. cut is the timeline as an operation may change it; what a function of videoEdit changes by
  itself inside an operation (project.editTimeline, sourceLibrary.changeSource ...) is a part of the same edit."""

  def __init__(self, project, timeline):
    self.tools, self.roots, self.folder, self.timeline = project.tools, project.roots, project.folder, timeline
    self.opened, self.warnings, self.context, self.links = None, [], None, []

  @property
  def project(self):
    """The project as it stands now, a ProjectContext."""
    self.settle()
    if self.context is None:
      self.context = ProjectContext(self.tools, self.roots, self.folder)
    return self.context

  @property
  def held(self):
    """The timeline as it stands now, to read."""
    return self.opened or loadTimeline(self.folder, self.timeline)

  @property
  def cut(self):
    if self.opened is None:
      self.opened = loadTimeline(self.folder, self.timeline).opened()
    return self.opened

  def settle(self):
    if self.opened is not None:
      cut, self.opened = self.opened, None
      self.project.editTimeline(self.timeline, lambda held: cut)
      self.context = None

  def link(self, kind, shot, fields, *inputs):
    """Notes what values of a shot were made from, so that they are told when it changes."""
    self.links.append((kind, self.timeline, shot, fields, list(inputs)))

  def warn(self, text):
    if text not in self.warnings:
      self.warnings.append(text)

  def losing(self, replace, what):
    """Stops an operation that would wipe earlier work unless it was told to."""
    if not replace:
      raise ProjectError(f"{what} would be lost; state replace: true to lose it")
    self.warn(f"replaced: {what}")


def withReferences(value, made):
  """Arguments with every {"ref": "operation.output"} put in: what an earlier operation of the same edit returned."""
  if isinstance(value, dict):
    if set(value) == {"ref"}:
      name, _, output = str(value["ref"]).partition(".")
      if name not in made or output not in made[name]:
        raise ProjectError(f"the reference {value['ref']!r} names nothing an earlier operation made; there is "
          f"{[f'{one}.{other}' for one, outputs in made.items() for other in outputs]}")
      return made[name][output]
    return {name: withReferences(member, made) for name, member in value.items()}
  return [withReferences(member, made) for member in value] if isinstance(value, list) else value


def perform(editing, operations, made):
  """Works operations in order on what an Editing stands on, and returns what they told. made holds, by id, what {"ref": ...} may
  name, and gains what these make."""
  outputs = []
  for place, asked in enumerate(operations, 1):
    if not isinstance(asked, dict) or not isinstance(asked.get("op"), str):
      raise ProjectError(f"operation {place} is not {{\"op\": its name, ...its arguments}}")
    given = {name: value for name, value in asked.items() if name not in ("op", "id", "timeline")}
    label = f"operation {place}, {asked['op']}" + (f" ({asked['id']})" if "id" in asked else "")
    if asked.get("timeline", editing.timeline) != editing.timeline:
      editing.settle()
      editing.timeline = asked["timeline"]
    try:
      function = find("operation", asked["op"])
      output = function.function(editing, **function.arguments(withReferences(given, made))) or {}
      stated(editing.settle)
    except pydantic.ValidationError as error:
      raise ProjectError(f"{label}: {problemsOf(error)}") from error
    except (ProjectError, MediaError, TimeError) as error:
      raise ProjectError(f"{label}: {error}") from error
    if output:
      outputs.append({"op": asked["op"], **({"id": asked["id"]} if "id" in asked else {}), **plain(output)})
      if "id" in asked:
        made[asked["id"]] = output
  return outputs


def run(project, timeline, operations, reason=None, expected=None, require=None, isKept=True, look=None):
  """Runs the operations as one edit and tells what became of the project. look(project), where given, is called with the
  project as the edit leaves it, before anything is kept."""
  if not operations:
    raise ProjectError("an edit is one or more operations, each {\"op\": its name, ...its arguments}")
  unknown = set(require or {}) - set(requirements)
  if unknown:
    raise ProjectError(f"what must hold is said by {requirements}, got {sorted(unknown)}")
  told = {}

  def work(edit):
    edit.deferred = {}
    editing = Editing(project, timeline)
    outputs = perform(editing, operations, {})
    changes = finishDeferred(project.folder, edit)
    for change in changes.values():
      requireHeld(change, require or {})
    shared = [name for name in edit.staged if not name.startswith("timelines/")]
    said = " ".join((reason or ", ".join(dict.fromkeys(asked["op"] for asked in operations))).split())
    told.clear()
    told.update({"made": outputs, **netChange(project.folder, changes, shared), "warnings": editing.warnings})
    links.keep(project.folder, editing.links)
    shots = {shot for change in changes.values() for shot in (*change.added, *change.changed, *change.removed, *change.moved)}
    isMoved = any(change.before.songStart != change.after.songStart for change in changes.values())
    told["stale"] = links.stale(project.folder, None if shared else changes, None if shared or isMoved else shots)
    edit.reason = said
    if look is not None:
      told["look"] = look(ProjectContext(project.tools, project.roots, project.folder))
  _, edit = projectFiles.changeProject(project.folder, work, lambda edit: edit.reason, expected, lambda edit: isKept)
  notes = projectFiles.notesOf(project.folder)
  return {"kept": edit.number is not None, "edit": edit.number if edit.number is not None else projectHistories.editOf(project.folder),
    **({} if edit.number is not None or not isKept else {"note": "nothing differs from before, so there is no new edit"}),
    **{name: value for name, value in told.items() if value not in ([], {}, None)}, **({"found": notes} if notes else {})}


def requireHeld(change, require):
  before, after = change.before, change.after
  starts = lambda timeline: {entry.shot: entry.start for entry in timeline.allEntries}
  if require.get("lengthUnchanged") and before.length != after.length:
    raise ProjectError(f"the length was to stay {before.length} frames and would be {after.length}")
  if "length" in require and after.length != require["length"]:
    raise ProjectError(f"the length was to be {require['length']} frames and would be {after.length}")
  for shot in require.get("startUnchanged", []):
    was, now = starts(before).get(shot), starts(after).get(shot)
    if was != now:
      raise ProjectError(f"shot {shot} was to stay on frame {was} and would start " + ("nowhere: it is gone" if now is None else f"on frame {now}"))
  if "onlyShots" in require:
    others = sorted({*change.changed, *change.removed} - set(require["onlyShots"]))
    if others:
      raise ProjectError(f"only the shots {require['onlyShots']} were to change, and {others} would")
  if require.get("noNewGaps"):
    covered = lambda timeline: {frame for entry in timeline.entries for frame in range(entry.start, entry.end)}
    gone = sorted(frame for frame in covered(before) - covered(after) if frame < after.length)
    if gone:
      raise ProjectError(f"no frame was to lose its picture, and {len(gone)} would, from frame {gone[0]} on")
  if "cutsAt" in require:
    missing = sorted(set(require["cutsAt"]) - {entry.start for entry in after.allEntries})
    if missing:
      raise ProjectError(f"a shot was to start on each of the frames {require['cutsAt']}, and none would on {missing}")


def shortened(value):
  """A value for an answer: a long list of keyframes told as its count, its first and its last."""
  if isinstance(value, dict):
    return {name: shortened(member) for name, member in value.items() if member is not None}
  if isinstance(value, list):
    if len(value) > longestList and all(isinstance(member, dict) and {"frame", "value"} <= set(member) for member in value):
      return {"keyframes": len(value), "first": value[0], "last": value[-1]}
    return [shortened(member) for member in value]
  return value


def pairs(earlier, later):
  """Only what differs of two descriptions, each as [before, after]; a part that is a mapping is gone into."""
  found = {}
  for name in dict.fromkeys([*earlier, *later]):
    was, now = byName(earlier.get(name)), byName(later.get(name))
    if was != now:
      found[name] = pairs(was, now) if isinstance(was, dict) and isinstance(now, dict) else [was, now]
  return found


def shotInShort(track, entry):
  told = timelineEdits.described(track, entry)
  take = entry.activeTake
  return {"shot": entry.shot, "track": track.name, "start": entry.start, "length": entry.length,
    **({"source": take.source, "sourceIn": told["takes"][0]["sourceIn"] if len(told["takes"]) == 1 else None} if take.source else {}),
    **({"title": take.title.text} if take.title else {}), **timelineEdits.nested(take)}


def netChange(folder, changes, shared):
  """What an edit did in short: a timeline's shots by number, what of the whole cut it touches, and who else is touched."""
  told = []
  for name, change in changes.items():
    before, after = change.before, change.after
    added = [shotInShort(*change.latter[shot]) for shot in change.added]
    changed = [{"shot": shot, **shortened(pairs(timelineEdits.described(*change.former[shot]), timelineEdits.described(*change.latter[shot])))}
      for shot in change.changed]
    more = lambda found: found[:mostShotsTold] + ([f"and {len(found) - mostShotsTold} more"] if len(found) > mostShotsTold else [])
    both = timelineEdits.settingsBetween(before, after)
    settings = pairs({name: held["before"] or {} for name, held in both.items()}, {name: held["after"] for name, held in both.items()})
    told.append({name: value for name, value in {"timeline": name, "frames": after.length if before.length == after.length else
      [before.length, after.length], "added": more(added), "removed": change.removed, "moved": timelineEdits.movedOf(change), "changed": more(changed),
      **shortened(settings), "touches": touches(folder, name, change)}.items() if value not in ([], {}, None)})
  return {"timelines": told, "files": shared}


def byName(value):
  """A list of named things as {name: thing}, and any other value as it is."""
  isNamed = isinstance(value, list) and value and all(isinstance(member, dict) and "name" in member for member in value)
  return {member["name"]: {part: held for part, held in member.items() if part != "name"} for member in value} if isNamed else value


def touches(folder, name, change):
  """Which frames may show or sound another way, and what else hangs on the timeline."""
  before, after = change.before, change.after
  spans, sounding = [], []
  for timeline, shots in ((before, change.former), (after, change.latter)):
    goingOn = {entry.transition.fromShot: entry.transition.after for track in timeline.allTracks for entry in track.entries if entry.transition is not None}
    onSound = {id(track) for track in timeline.soundTracks}
    for shot in (*change.added, *change.changed, *change.removed, *change.moved):
      if shot in shots:
        track, entry = shots[shot]
        span = entry.start - (entry.transition.before if entry.transition is not None else 0), entry.end + goingOn.get(shot, 0)
        if id(track) not in onSound:
          spans.append(span)
        if entry.sound is not None:
          sounding.append(span)
  settings = timelineEdits.settingsBetween(before, after)
  isWhole = {"tracks", "songStart"} & settings.keys() and after.length
  users = [other for other in timelineNames(folder) if other != name and any(take.timeline == name for entry in loadTimeline(folder, other).entries
    for take in entry.takes)]
  loud = after.loudness is not None or any(output.loudness is not None for output in after.outputs)
  return {named: value for named, value in {"picture": [[0, after.length - 1]] if isWhole else joined(spans, after.length),
    "sound": [[0, after.length - 1]] if (settings.keys() & {"soundTracks", "mix", "songStart"}) and after.length else joined(sounding, after.length),
    "outputs": [output.name for output in after.outputs] if spans or isWhole else [], "shownIn": users,
    "everySoundsLevel": bool(loud and (sounding or "mix" in settings or before.length != after.length))}.items() if value}


def joined(spans, length):
  """Runs of frames, [first, last], from spans that may overlap, within a cut's length."""
  found = []
  for first, end in sorted((max(first, 0), min(end, length)) for first, end in spans):
    if first >= end:
      continue
    if found and first <= found[-1][1] + 1:
      found[-1][1] = max(found[-1][1], end - 1)
    else:
      found.append([first, end - 1])
  return found
