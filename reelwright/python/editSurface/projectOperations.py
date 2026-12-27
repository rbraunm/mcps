"""Operations on what the whole project shares: its timelines, what is known of its sources and its song, and its brief."""
import json

import pydantic
from pydantic import ConfigDict

from editSurface import briefs
from editSurface.registry import Exact, operation
from videoEdit import colourGrades, projectHistories, songMap, sourceLibrary, sourceMotion, sourceSync, textStyles, timelineEdits, timelineModel
from videoEdit.exactTime import formatTime
from videoEdit.mediaRoots import projectRoot
from videoEdit.projectFiles import ProjectError, changeModel, checkedProjectFolder, isFile, isSame, readModel, readText
from videoEdit.timelineModel import Timeline, loadTimeline, timelineNames, timelinePath


class Given(pydantic.BaseModel):
  model_config = ConfigDict(extra="forbid", strict=True)


class Usable(Given):
  start: Exact
  end: Exact
  note: str = ""


class Bars(Given):
  start: Exact
  beatsPerBar: int


class SectionGiven(Given):
  name: str
  start: Exact
  end: Exact


class Line(Given):
  start: Exact
  end: Exact
  text: str


def written(members):
  return [{name: formatTime(value) if hasattr(value, "denominator") and not isinstance(value, int) else value for name, value in
    ((name, getattr(member, name)) for name in type(member).model_fields)} for member in members]


@operation("project", "new timeline sequence start project")
def createTimeline(edit, name: str, frameRate: Exact, width: int, height: int, songStart: int = 0, tracks: list[str] | None = None,
    soundTracks: list[str] | None = None):
  """Creates a timeline; the operations after it in the same edit work on it. frameRate: 24, or "30000/1001". width, height: even
  pixels. songStart: the frame on which the song starts to play, below 0 for a cut that starts inside it. tracks: picture tracks
  to begin with, from the bottom; soundTracks."""
  edit.settle()
  timelineModel.createTimeline(edit.folder, name, frameRate, width, height, songStart)
  edit.timeline = name
  for kind, names in (("picture", tracks or []), ("sound", soundTracks or [])):
    for track in names:
      timelineEdits.addTrack(edit.cut, track, kind)



@operation("project", "duplicate version variant try another cut")
def copyTimeline(edit, name: str, to: str):
  """Writes a timeline again under another name, shots and their numbers alike, to try another cut beside it; the operations after
  it in the same edit work on the copy. Grades, text styles, sources and the song stay shared."""
  edit.settle()
  timelineModel.copyTimeline(edit.folder, name, to)
  edit.timeline = to


@operation("project", "delete timeline variant")
def removeTimeline(edit, name: str):
  """Removes a timeline from the project; one that another timeline shows stays. The history can bring it back."""
  edit.settle()
  users = [other for other in timelineNames(edit.folder) if other != name and any(take.timeline == name for entry in
    loadTimeline(edit.folder, other).entries for take in entry.takes)]
  if users:
    raise ProjectError(f"the timeline {name} is shown in {users}")
  timelineModel.requireTimeline(edit.folder, name)
  changeModel(edit.folder, timelinePath(edit.folder, name), Timeline, lambda held: None)
  edit.context = None


@operation("project", "describe clip tag rate usable ranges log notes")
def annotateSource(edit, source: str, description: str | None = None, tags: list[str] | None = None, usableRanges: list[Usable] | None = None):
  """Records what was judged of a logged clip: description, what is in it in words a later search would use; tags; usableRanges,
  the parts worth cutting from, each {start, end, note} in seconds of the clip. What is left out stays."""
  given = {name: value for name, value in (("description", description), ("tags", tags), ("usableRanges", None if usableRanges is None
    else written(usableRanges))) if value is not None}
  if not given:
    raise ProjectError("give a description, tags or usable ranges")
  sourceLibrary.changeSource(edit.folder, source, **given)
  edit.context = None


@operation("project", "rename source")
def renameSource(edit, source: str, to: str):
  """Gives a logged source another name, in the library and wherever a timeline names it."""
  edit.settle()
  sourceLibrary.renameSource(edit.folder, source, to)
  former, latter = (sourceMotion.motionPath(edit.folder, name) for name in (source, to))
  if isFile(former):
    tracks = readModel(former, sourceMotion.SourceMotion)
    changeModel(edit.folder, latter, sourceMotion.SourceMotion, lambda held: tracks)
    changeModel(edit.folder, former, sourceMotion.SourceMotion, lambda held: None)
  edit.context = None


@operation("project", "delete clip unlog")
def removeSource(edit, source: str):
  """Takes a source out of the library; one that a timeline still names stays. The file itself is never touched."""
  edit.settle()
  sourceLibrary.removeSource(edit.folder, source)
  edit.context = None


@operation("project", "sync offset by hand playback performance")
def setSourceSync(edit, source: str, songOffset: Exact):
  """States where a clip lies against the song: songOffset, the song time at which its first frame plays. For a clip whose place
  measureSourceSync cannot tell from its sound."""
  sourceSync.setSourceSync(edit.folder, source, songOffset)
  edit.context = None


@operation("project", "downbeat meter time signature confirm beats")
def setSongBars(edit, bars: list[Bars] | None = None, note: str | None = None, confirmed: bool | None = None):
  """Records a listener's judgement of the song's beat map: bars, each {start, beatsPerBar}, on a beat, holding until the next;
  note: whose count it is; confirmed: whether the song's owner has confirmed it. What is left out stays."""
  given = {name: value for name, value in (("bars", None if bars is None else written(bars)), ("note", note), ("confirmed", confirmed)) if value is not None}
  if not given:
    raise ProjectError("give bars, note or confirmed")
  songMap.changeBeatMap(edit.folder, **given)
  edit.context = None


@operation("project", "verse chorus structure")
def setSongSections(edit, sections: list[SectionGiven]):
  """Records the song's sections in place of those it had: each {name, start, end} in song time, in order."""
  songMap.changeSong(edit.folder, sections=written(sections))
  edit.context = None


@operation("project", "words lines text of the song")
def setSongLyrics(edit, lyrics: list[Line]):
  """Records the song's lyric lines in place of those it had: each {start, end, text} in song time, in order. placeLyrics puts them
  on a timeline as titles."""
  songMap.changeSong(edit.folder, lyrics=written(lyrics))
  edit.context = None


@operation("review", "purpose goal intent instructions deliverables must keep open question remember")
def setBrief(edit, purpose: str | None = None, deliverables: list[str] | None = None, keep: list[str] | None = None, questions: list[str] | None = None):
  """Records what the project is for and what a session that takes it up must know: purpose; deliverables; keep, what must not be
  undone, with its reason; questions that are still open. Each given replaces what was there; what is left out stays. inspect:
  resume tells it with the state of the cut."""
  briefs.change(edit.folder, purpose, deliverables, keep, questions)


@operation("project", "import copy reuse share other project template style grade clips")
def bringFrom(edit, projectFolder: str, sources: list[str] | None = None, grades: list[str] | None = None, styles: list[str] | None = None,
    timelines: list[str] | None = None, replace: bool = False):
  """Brings things over from another project of this machine: logged sources, with their notes and without measuring them again; grades;
  text styles; and timelines, with every source, grade, style and timeline they need. A source that lies inside the other project's
  own folder cannot come along (a media root both share can). replace: what this project has under a name may go; without it, a name
  that stands for the same thing is passed over, and one that stands for another is refused."""
  edit.settle()
  other = checkedProjectFolder(projectFolder)
  if other == edit.folder:
    raise ProjectError("that is this project")
  brought = []
  wanted = {"sources": list(sources or []), "timelines": list(timelines or []), "grades": list(grades or []), "textStyles": list(styles or [])}
  for name in wanted["timelines"]:
    needed = projectHistories.needs(json.loads(readText(timelinePath(other, name))))
    for kind, names in (("sources", "source"), ("timelines", "timeline"), ("grades", "grade"), ("textStyles", "text style")):
      wanted[kind] += [one for one in sorted(needed[names]) if one not in wanted[kind]]

  def placed(path, model, content, what):
    def put(own):
      if own is None or isSame(own, content):
        return own or content
      edit.losing(replace, f"the {what} this project has")
      return content
    if not isSame(changeModel(edit.folder, path, model, put)[0], content):
      brought.append(what)
  for name in wanted["sources"]:
    entry = sourceLibrary.loadSource(other, name)
    if entry.file.root == projectRoot:
      raise ProjectError(f"the source {name} lies in the folder of the other project ({entry.file.path}); log it here from there, under a media root")
    placed(sourceLibrary.entryPath(edit.folder, name), sourceLibrary.SourceEntry, entry.model_copy(update={"sync": None}), f"source {name}")
  for kind, module, load, keep in (("grades", "grade", colourGrades.loadGrades, colourGrades.setGrade), ("textStyles", "text style", textStylesOf, setTextStyleTo)):
    theirs, ours = load(other), load(edit.folder)
    for name in wanted[kind]:
      if name not in theirs:
        raise ProjectError(f"the other project has no {module} {name}; it has {sorted(theirs)}")
      if name in ours and ours[name] != theirs[name]:
        edit.losing(replace or (kind == "textStyles" and name == "project" and name not in setStyles(edit.folder)), f"the {module} {name} this project has")
      if ours.get(name) != theirs[name]:
        keep(edit.folder, name, theirs[name])
        brought.append(f"{module} {name}")
  for name in reversed(wanted["timelines"]):
    placed(timelinePath(edit.folder, name), Timeline, timelineModel.heldTimeline(other, name), f"timeline {name}")
  edit.context = None
  return {"brought": brought}


def textStylesOf(folder):
  return textStyles.loadStyles(folder)


def setStyles(folder):
  """The names of the text styles a project has set, that named project only where it was."""
  path = textStyles.stylesPath(folder)
  return set(readModel(path, textStyles.TextStyles).styles) if isFile(path) else set()


def setTextStyleTo(folder, name, style):
  textStyles.setStyle(folder, name, {field: getattr(style, field) for field in type(style).model_fields})
