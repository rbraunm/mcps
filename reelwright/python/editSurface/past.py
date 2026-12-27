"""The project as it was: a timeline at an edit or a named point, and what became of it since."""
from editSurface import editing
from videoEdit.projectFiles import ProjectError, notesOf
from videoEdit.projectHistories import historyOf
from videoEdit.timelineModel import Timeline, TimelineChange, loadTimeline, timelineNames


def timelineAt(folder, where, name):
  """A timeline as it was at an edit's number or a named point; None where there was none."""
  with historyOf(folder).past(where) as past:
    content = past.read(f"timelines/{name}.json")
  if content is None:
    return None
  try:
    return Timeline.read(content.decode("utf-8"), loadTimeline(folder, name) if name in timelineNames(folder) else None)
  except ValueError as error:
    raise ProjectError(f"the timeline {name} at {where} is of another format than this one: {error}") from error


def changeSince(folder, where, name):
  before = timelineAt(folder, where, name)
  if before is None:
    raise ProjectError(f"there was no timeline {name} at {where}")
  return TimelineChange.between(before, loadTimeline(folder, name))


def netSince(folder, where, to=None):
  """What became of the whole project between two states, the second the present where it is not named: every timeline's net
  change, and which other files differ at which places."""
  history = historyOf(folder)
  entries = history.entries()
  last = entries[0].edit if to is None else to
  differing = history.difference(where, last)
  timelines, others = {}, {}
  for path, places in differing.items():
    kind, _, name = path.partition("/")
    if kind == "timelines":
      name = name.removesuffix(".json")
      before, after = timelineAt(folder, where, name), loadTimeline(folder, name) if to is None and name in timelineNames(folder) else timelineAt(folder, last, name)
      if before is None or after is None:
        others[path] = "made" if before is None else "removed"
      else:
        timelines[name] = TimelineChange.between(before, after)
    else:
      others[path] = [place for place, _, _ in places][:12]
  told = editing.netChange(folder, timelines, [])["timelines"]
  return {"timelines": told, "otherFiles": others}


def told(entry):
  return {"edit": entry.edit, "reason": entry.reason, "time": entry.time, "touched": list(entry.touched), **({"points": entry.points} if entry.points else {})}


def history(folder, limit, timeline, compare, takeBack, to, only, name, reason):
  """The one tool of the history: what it does follows from what it is given."""
  held, path = historyOf(folder), None if timeline is None else f"timelines/{timeline}.json"
  if sum(given is not None for given in (compare, takeBack, to, name)) > 1 and not (name is not None and to is not None):
    raise ProjectError("the history lists, compares two states (compare), takes edits back (takeBack), goes back to a state (to) or names a "
      "point (name): one of them")
  if compare is not None:
    if not 1 <= len(compare) <= 2:
      raise ProjectError("compare is the edit or point to compare from, and the one to compare to, the present when left out")
    return netSince(folder, *compare)
  if name is not None:
    return {"point": name, "edit": held.namePoint(name, to)}
  if takeBack is not None or to is not None:
    edit = held.undo(takeBack, reason) if takeBack is not None else held.takeBack(to, path if only is None else only, reason)
    return {"edit": edit, "back": takeBack if takeBack is not None else to, **netSince(folder, edit - 1)}
  entries = held.entries(limit, path)
  return {"edit": entries[0].edit if entries else None, "entries": [told(entry) for entry in entries], **({"found": notes} if (notes := notesOf(folder)) else {})}
