"""A shot's landscape: painted behind its columns, and those of its parts that stand nearer painted over them."""
from landscapes.painter import painterOf


def withLandscape(library, shot, state, picture, window):
  """The columns' picture between the parts of the landscape behind them and those before them."""
  if shot.landscape is None:
    return picture
  backdrop = shot.landscape
  landscape = library.landscape(backdrop.of)
  behind = [part.id for part in landscape.parts if part.id not in backdrop.front]

  def laid(parts, soft):
    return painterOf(library, backdrop.of).painted(window, state.number, state.standing, shot.rate, parts, soft, state.magnification, state.lights)
  whole = laid(behind, backdrop.soft)
  whole = whole * (1 - picture[..., 3:]) + picture
  if backdrop.front:
    front = laid(backdrop.front, None)
    whole = whole * (1 - front[..., 3:]) + front
  return whole
