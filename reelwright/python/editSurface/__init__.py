"""What a session can ask of a project: the operations of edit, the views of pictures and the readings of inspect, each a
function in one of these modules that registry.py knows by its name."""
import importlib

modules = (
  "timingOperations",
  "layerOperations",
  "effectOperations",
  "planOperations",
  "colourOperations",
  "textOperations",
  "soundMeasures",
  "soundOperations",
  "musicOperations",
  "projectOperations",
  "views",
  "readings",
  "editorialReadings",
)


def load():
  """Registers everything; called once, when the server starts."""
  for name in modules:
    importlib.import_module(f"editSurface.{name}")
