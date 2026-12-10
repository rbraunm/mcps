import dataclasses
from pathlib import Path

repositoryFolder = Path(__file__).resolve().parents[2]
manifestPath = repositoryFolder / "toolingManifest.json"
portableFolderName = "ComfyUI_windows_portable"


@dataclasses.dataclass(frozen=True)
class ToolingLayout:
  """The adopted ComfyUI portable root and the MCP's own state folder."""
  comfyuiRoot: Path
  stateRoot: Path

  def __post_init__(self):
    for name in ("comfyuiRoot", "stateRoot"):
      if not getattr(self, name).is_absolute():
        raise ValueError(f"{name} must be an absolute path, got {str(getattr(self, name))!r}")

  @property
  def pythonPath(self):
    return self.comfyuiRoot / "python_embeded" / "python.exe"

  @property
  def comfyuiFolder(self):
    return self.comfyuiRoot / "ComfyUI"

  @property
  def mainPath(self):
    return self.comfyuiFolder / "main.py"

  @property
  def modelsFolder(self):
    return self.comfyuiFolder / "models"

  @property
  def extraModelPathsPath(self):
    return self.comfyuiFolder / "extra_model_paths.yaml"

  @property
  def stagingPath(self):
    return self.comfyuiRoot.with_name(f"{self.comfyuiRoot.name}.staging")

  @property
  def stagedInputFolder(self):
    """Where references and sources are written for LoadImage, as mcp/<name>."""
    return self.comfyuiFolder / "input" / "mcp"

  @property
  def outputFolder(self):
    return self.comfyuiFolder / "output"

  @property
  def jobsFolder(self):
    return self.outputFolder / "mcp"

  @property
  def logFolder(self):
    return self.stateRoot / "logs"

  @property
  def machineProfilePath(self):
    return self.stateRoot / "machineProfile.json"

  def modelPath(self, folder, fileName):
    return self.modelsFolder / folder / fileName

  def partialModelPath(self, folder, fileName):
    return self.modelsFolder / folder / f"{fileName}.download"
