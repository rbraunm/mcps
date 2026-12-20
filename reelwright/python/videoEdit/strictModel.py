from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
  """What a project file holds: every field present, of its exact type, and nothing else."""
  model_config = ConfigDict(extra="forbid", strict=True)
