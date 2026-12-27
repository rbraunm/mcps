"""What a project is for, in the words of whoever directs it, for a session that takes it up."""
import os

from videoEdit.projectFiles import ProjectError, changeModel, isFile, readModel
from videoEdit.strictModel import StrictModel

briefFileName = "brief.json"


class Brief(StrictModel):
  purpose: str = ""
  deliverables: list[str] = []
  keep: list[str] = []
  questions: list[str] = []


def loadBrief(folder):
  path = os.path.join(folder, briefFileName)
  return readModel(path, Brief) if isFile(path) else Brief()


def change(folder, purpose, deliverables, keep, questions):
  given = {name: value for name, value in (("purpose", purpose), ("deliverables", deliverables), ("keep", keep), ("questions", questions))
    if value is not None}
  if not given:
    raise ProjectError("give a purpose, deliverables, what to keep or open questions")
  changeModel(folder, os.path.join(folder, briefFileName), Brief, lambda held: Brief(**{**(held or Brief()).model_dump(), **given}))
