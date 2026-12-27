"""The project's named grades (grades.json): colour settings said once under a name. A shot or a track takes one by
naming it (its colour's `grade`): the grade's settings then apply before its own, so a change of the grade changes
every shot that names it, in every timeline. A grade holds numbers that stay the same over a shot, curves, wheels,
ranges and a table; it has no keyframes, having no frames of its own, and names no other grade."""
import os
from typing import Self

from pydantic import model_validator

from videoEdit.keyframes import isKeyed
from videoEdit.projectFiles import ProjectError, changeModel, isPlainName, plainNameRule, readModel, requirePlainName
from videoEdit.strictModel import StrictModel
from videoEdit.timelineModel import Colour, loadTimeline, neutralColour, timelineNames

gradesFileName = "grades.json"


class Grades(StrictModel):
  grades: dict[str, Colour]

  @model_validator(mode="after")
  def gradesStandAlone(self) -> Self:
    for name, colour in self.grades.items():
      if not isPlainName(name):
        raise ValueError(f"a grade's name is {plainNameRule}, got {name[:100]!r}")
      keyed = [value for value in colour.valueNames if isKeyed(colour.value(value))]
      if keyed or colour.grade is not None:
        raise ValueError(f"the grade {name} "
          + (f"has keyframes for {keyed}: a grade has no frames of its own, so its numbers stay the same" if keyed else
          f"names the grade {colour.grade}: a grade stands alone"))
      if colour == neutralColour():
        raise ValueError(f"the grade {name} changes nothing")
    return self


def gradesPath(projectFolder):
  return os.path.join(projectFolder, gradesFileName)


def loadGrades(projectFolder):
  """{name: colour settings} of a project's grades."""
  return readModel(gradesPath(projectFolder), Grades).grades if os.path.exists(gradesPath(projectFolder)) else {}


def gradeNamed(projectFolder, name):
  grades = loadGrades(projectFolder)
  if name not in grades:
    raise ProjectError(f"the project has no grade named {name!r:.120}; it has {sorted(grades)}, and setGrade makes one from "
      "a shot's colour settings")
  return grades[name]


def usedBy(projectFolder, name):
  """[(timeline, what)] of the shots and tracks of a project that name a grade."""
  found = []
  for timeline in timelineNames(projectFolder):
    for track in loadTimeline(projectFolder, timeline).tracks:
      found += [(timeline, f"track {track.name}")] if track.colour.grade == name else []
      found += [(timeline, f"shot {entry.shot}") for entry in track.entries if entry.colour.grade == name]
  return found


def setGrade(projectFolder, name, colour):
  """Keeps colour settings under a name, in place of what the name held."""
  requirePlainName(name, "a grade's name")
  return changeModel(projectFolder, gradesPath(projectFolder), Grades, lambda held: Grades(grades={
    **({} if held is None else held.grades), name: colour}))[1].grades[name]


def removeGrade(projectFolder, name):
  """Takes a grade off a project; one that a shot or a track still names stays."""
  gradeNamed(projectFolder, name)
  users = usedBy(projectFolder, name)
  if users:
    raise ProjectError(f"the grade {name} is still named by {users[0][1]} of the timeline {users[0][0]}"
      + (f" and {len(users) - 1} more" if len(users) > 1 else "") + "; setColour with grade none takes it off them")
  changeModel(projectFolder, gradesPath(projectFolder), Grades, lambda held: Grades(grades={other: colour
    for other, colour in held.grades.items() if other != name}))
