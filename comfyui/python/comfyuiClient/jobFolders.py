import datetime
import hashlib
import io
import json
import os

from PIL import Image

stagedLongSide = 1024
stagedMultiple = 16


def newJobName(toolName):
  return f"{datetime.datetime.now(datetime.UTC).strftime('%Y%m%d-%H%M%S-%f')}-{toolName}"


def filenamePrefix(jobFolder, name):
  """A SaveImage filename_prefix that saves into jobFolder, relative to ComfyUI's output folder."""
  return f"{jobFolder.parent.name}/{jobFolder.name}/{name}"


def writeAtomically(path, data):
  temporaryPath = path.with_name(f"{path.name}.tmp-{os.getpid()}")
  temporaryPath.write_bytes(data)
  os.replace(temporaryPath, path)


class JobRecord:
  """A job folder's job.json: the call, its ComfyUI and models, and each prompt's files; graphs live in the PNGs."""

  def __init__(self, folder, tool, arguments, comfyuiVersion, launchFlags, models):
    self.folder = folder
    self.fields = {"tool": tool, "arguments": arguments, "comfyuiVersion": comfyuiVersion,
      "launchFlags": list(launchFlags), "models": models}
    self.state = "running"
    self.prompts = []
    folder.parent.mkdir(exist_ok=True)
    folder.mkdir()
    self.write()

  @property
  def path(self):
    return self.folder / "job.json"

  def write(self):
    record = self.fields | {"state": self.state, "prompts": self.prompts}
    writeAtomically(self.path, (json.dumps(record, indent=2) + "\n").encode("utf-8"))

  def addPrompt(self, entry):
    self.prompts.append(entry)
    self.write()

  def finish(self, state):
    self.state = state
    self.write()


def stageImage(stagingFolder, sourcePath):
  """Prepare a source image for LoadImage: Lanczos to a 1024 px long side, centre-cropped to multiples of 16."""
  if not sourcePath.is_absolute():
    raise ValueError(f"image path {str(sourcePath)!r} must be absolute")
  if not sourcePath.is_file():
    raise ValueError(f"image {sourcePath} does not exist")
  with Image.open(sourcePath) as image:
    image.load()
    if image.mode == "RGBA":
      if image.getchannel("A").getextrema() != (255, 255):
        raise ValueError(f"image {sourcePath} has transparent pixels; flatten it first")
    elif image.mode not in ("RGB", "L"):
      raise ValueError(f"image {sourcePath} is mode {image.mode}; RGB, L, and fully opaque RGBA are accepted")
    rgbImage = image.convert("RGB")
  originalWidth, originalHeight = rgbImage.size
  scale = stagedLongSide / max(originalWidth, originalHeight)
  resizedWidth, resizedHeight = round(originalWidth * scale), round(originalHeight * scale)
  preparedWidth, preparedHeight = resizedWidth - resizedWidth % stagedMultiple, resizedHeight - resizedHeight % stagedMultiple
  if min(preparedWidth, preparedHeight) < stagedMultiple:
    raise ValueError(f"image {sourcePath} is {originalWidth}x{originalHeight}; scaled to a {stagedLongSide} px long side its "
      f"short side would be under {stagedMultiple} px")
  resized = rgbImage.resize((resizedWidth, resizedHeight), Image.Resampling.LANCZOS)
  left, top = (resizedWidth - preparedWidth) // 2, (resizedHeight - preparedHeight) // 2
  prepared = resized.crop((left, top, left + preparedWidth, top + preparedHeight))
  return {"path": str(sourcePath), "originalSize": [originalWidth, originalHeight],
    "preparedSize": [preparedWidth, preparedHeight], "scale": round(scale, 3),
    "staged": writeStagedImage(stagingFolder, prepared)}


def writeStagedImage(stagingFolder, prepared):
  """The input-folder name (mcp/<sha256[:16]>.png) of a prepared image, written there unless already present."""
  buffer = io.BytesIO()
  prepared.save(buffer, "PNG")
  data = buffer.getvalue()
  # Named by content, so a repeated reference hits ComfyUI's LoadImage cache.
  stagedName = f"{hashlib.sha256(data).hexdigest()[:16]}.png"
  stagingFolder.mkdir(exist_ok=True)
  if not (stagingFolder / stagedName).is_file():
    writeAtomically(stagingFolder / stagedName, data)
  return f"{stagingFolder.name}/{stagedName}"


def jobsUsage(jobsFolder):
  """How many job folders there are and how many bytes they hold; nothing prunes them."""
  if not jobsFolder.is_dir():
    return {"count": 0, "bytes": 0}
  folders = [path for path in jobsFolder.iterdir() if path.is_dir()]
  return {"count": len(folders),
    "bytes": sum(path.stat().st_size for folder in folders for path in folder.rglob("*") if path.is_file())}
