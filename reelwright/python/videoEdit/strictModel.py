from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
  """What a project file holds: of its exact types, and nothing it does not know. One that is held is shared by every
  reader and never changed; whoever changes something takes a copy, which is not held."""
  model_config = ConfigDict(extra="forbid", strict=True)
  __slots__ = ("held", "__weakref__")

  def __setattr__(self, name, value):
    if getattr(self, "held", False):
      raise TypeError(f"{type(self).__name__}.{name} is of a model that others read: change a copy of it")
    super().__setattr__(name, value)


def hold(value):
  """Marks a model and every model in it as held; returns it."""
  if isinstance(value, StrictModel):
    if not getattr(value, "held", False):
      object.__setattr__(value, "held", True)
      for part in value.__dict__.values():
        if isinstance(part, (StrictModel, list, dict)):
          hold(part)
  elif isinstance(value, (list, dict)):
    for part in value if isinstance(value, list) else value.values():
      if isinstance(part, (StrictModel, list, dict)):
        hold(part)
  return value
