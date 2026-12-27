"""makePicture: a picture made from a description, and from pictures of the project, logged as a source. It is made by a paid
service, which is sent both; paidWork buys it once and keeps the ledger."""
import os
import shutil

from paidWork import ElevenLabs
from paidWork.pictures import makePicture as bought
from videoEdit import sourceLibrary
from videoEdit.perceivedMedia import subjectOf
from videoEdit.projectFiles import ProjectError, derivedFolder, makingDerived, requirePlainName, unfinished

picturesFolderName = "pictures"


def pathOfStill(context, name):
  """The file of a logged still, which a picture is to go by."""
  subject = subjectOf(context, source=name)
  if subject.count != 1:
    raise ProjectError(f"{name} is no still: a picture goes by pictures; pictures: sourceFrame writes a frame of a clip, and logSource makes it one")
  return subject.path


def makePicture(context, prompt, name, model, provider, settings, references, take, mostCredits, replace):
  """The answer of the tool makePicture."""
  if provider == "local":
    raise ProjectError("no model that makes pictures is installed on this machine; provider elevenLabs makes them, is sent the prompt and the references, and is paid")
  if provider != "elevenLabs":
    raise ProjectError(f"provider is \"elevenLabs\" or \"local\", got {provider!r:.40}")
  requirePlainName(name, "a source's name")
  if name in sourceLibrary.loggedNames(context.folder) and not replace:
    raise ProjectError(f"a source named {name} is already logged; give another name, or replace to make it again")
  service = ElevenLabs(os.path.basename(context.folder), "makePicture")
  made = bought(service, prompt, model, settings, [pathOfStill(context, reference) for reference in references], None, take, mostCredits)
  record = made["record"]
  path = os.path.join(derivedFolder(context.folder, picturesFolderName), f"{name}{os.path.splitext(record['file'])[1]}")
  with makingDerived(context.folder), unfinished(path) as partial:
    shutil.copyfile(made["file"], partial)
  sourceLibrary.logSource(context.tools, context.roots, context.folder, path, name, replace)
  sourceLibrary.annotateSource(context.folder, name, f"made by {model} (elevenLabs), take {take}: {prompt[:300]}", ["made", "picture"], [])
  return {"source": name, "file": path, "model": model, "settings": record["settings"], "take": take, "references": references, **made["ledger"],
    "leftThisMachine": "nothing this time" if made["ledger"]["chargedCredits"] == 0 else "the prompt" + (f" and the pictures {', '.join(references)}" if references else "") + " went to ElevenLabs",
    "limits": "look at it: whether it shows what was meant, and keeps to what it was to go by, nothing here has judged"}
