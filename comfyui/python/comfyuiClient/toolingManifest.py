import json
import re

topLevelKeys = {"comfyui", "models"}
comfyuiPinKeys = {"version", "url", "sha256", "size"}
modelPinKeys = {"folder", "url", "sha256", "size", "license"}
versionPattern = re.compile(r"\d+\.\d+\.\d+")
sha256Pattern = re.compile(r"[0-9a-f]{64}")
modelKeyPattern = re.compile(r"[a-z][A-Za-z0-9]{0,47}")
comfyuiURLPattern = re.compile(r"https://github\.com/Comfy-Org/ComfyUI/releases/download/v(\d+\.\d+\.\d+)/[\w.-]+\.7z")
modelURLPattern = re.compile(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/[\w./-]+")
fileURLPattern = re.compile(r"file:///\S+")
modelFileNamePattern = re.compile(r"[A-Za-z0-9._-]+\.(safetensors|pth)")
modelFolders = ("background_removal", "checkpoints", "diffusion_models", "text_encoders", "vae")
licenses = ("Apache-2.0", "BSD-3-Clause", "CC0-1.0", "CreativeML-OpenRAIL++-M", "CreativeML-OpenRAIL-M", "MIT")


class ManifestError(ValueError):
  pass


def fileName(pin):
  """The file a pin installs, named by its URL."""
  return pin["url"].rsplit("/", 1)[1]


def requireText(manifestName, location, value, pattern, description):
  if not isinstance(value, str) or not pattern.fullmatch(value):
    raise ManifestError(f"{manifestName}: {location} {value!r} is not {description}")


def validateCommonFields(manifestName, location, pin, keys):
  if not isinstance(pin, dict) or set(pin) != keys:
    found = sorted(pin) if isinstance(pin, dict) else type(pin).__name__
    raise ManifestError(f"{manifestName}: {location} must have exactly the keys {sorted(keys)}, found {found}")
  requireText(manifestName, f"{location}.sha256", pin["sha256"], sha256Pattern, "64 lowercase hex digits")
  size = pin["size"]
  if type(size) is not int or size <= 0:
    raise ManifestError(f"{manifestName}: {location}.size {size!r} is not a positive integer")


def validateComfyUIPin(manifestName, pin):
  validateCommonFields(manifestName, "comfyui", pin, comfyuiPinKeys)
  requireText(manifestName, "comfyui.version", pin["version"], versionPattern, "MAJOR.MINOR.PATCH")
  url = pin["url"]
  if isinstance(url, str) and fileURLPattern.fullmatch(url) and url.endswith(".7z"):
    return
  releaseMatch = comfyuiURLPattern.fullmatch(url) if isinstance(url, str) else None
  if releaseMatch is None:
    raise ManifestError(f"{manifestName}: comfyui.url {url!r} is not a ComfyUI GitHub release download of a .7z, or a "
      "file:/// URL of a .7z")
  if releaseMatch.group(1) != pin["version"]:
    raise ManifestError(f"{manifestName}: comfyui.url downloads release v{releaseMatch.group(1)} but comfyui.version is "
      f"{pin['version']}")


def validateModelPin(manifestName, key, pin):
  location = f"models.{key}"
  validateCommonFields(manifestName, location, pin, modelPinKeys)
  if pin["folder"] not in modelFolders:
    raise ManifestError(f"{manifestName}: {location}.folder {pin['folder']!r} is not one of {list(modelFolders)}")
  if pin["license"] not in licenses:
    raise ManifestError(f"{manifestName}: {location}.license {pin['license']!r} is not one of the allowed licenses "
      f"{list(licenses)}")
  url = pin["url"]
  if not isinstance(url, str) or not (modelURLPattern.fullmatch(url) or fileURLPattern.fullmatch(url)):
    raise ManifestError(f"{manifestName}: {location}.url {url!r} is not a commit-pinned Hugging Face URL "
      "(https://huggingface.co/<owner>/<repo>/resolve/<40-hex commit>/<path>) or a file:/// URL")
  if not modelFileNamePattern.fullmatch(fileName(pin)):
    raise ManifestError(f"{manifestName}: {location}.url names the file {fileName(pin)!r}, which is not a .safetensors "
      "or .pth file name")


def loadManifest(manifestPath):
  try:
    manifest = json.loads(manifestPath.read_text(encoding="ascii"))
  except (OSError, ValueError) as error:
    raise ManifestError(f"{manifestPath}: cannot be read as ASCII JSON: {error}") from error
  manifestName = manifestPath.name
  if not isinstance(manifest, dict) or set(manifest) != topLevelKeys:
    found = sorted(manifest) if isinstance(manifest, dict) else type(manifest).__name__
    raise ManifestError(f"{manifestName}: the top level must have exactly the keys {sorted(topLevelKeys)}, found {found}")
  validateComfyUIPin(manifestName, manifest["comfyui"])
  if not isinstance(manifest["models"], dict):
    raise ManifestError(f"{manifestName}: models must be an object keyed by model key")
  pinnedFiles = {}
  for key, pin in sorted(manifest["models"].items()):
    if not modelKeyPattern.fullmatch(key):
      raise ManifestError(f"{manifestName}: model key {key!r} is not [a-z][A-Za-z0-9]{{0,47}}")
    validateModelPin(manifestName, key, pin)
    pinnedFile = f"{pin['folder']}/{fileName(pin)}"
    # Windows file names ignore case, so two spellings of a name are one file.
    if pinnedFile.casefold() in pinnedFiles:
      otherKey, otherFile = pinnedFiles[pinnedFile.casefold()]
      raise ManifestError(f"{manifestName}: models.{otherKey} ({otherFile}) and models.{key} ({pinnedFile}) pin the same "
        "file")
    pinnedFiles[pinnedFile.casefold()] = (key, pinnedFile)
  return manifest
