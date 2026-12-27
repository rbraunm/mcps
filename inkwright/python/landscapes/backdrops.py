"""A shot's landscape: painted behind its columns, and those of its parts that stand nearer painted over them."""
from landscapes.painter import painterOf


def orderOf(landscape, shot):
  """What a shot shows from the back to the front, as runs of columns, (True, their ids), and of parts, (False, their ids)."""
  front, runs = shot.landscape.front, []

  def follow(isColumn, name, begins=False):
    if not runs or runs[-1][0] != isColumn or begins:
      runs.append((isColumn, []))
    runs[-1][1].append(name)
  parts = [part.id for part in landscape.parts]
  for nearer in (False, True):
    for part in parts:
      if (part in front) == nearer:
        for column in shot.columns:
          if column.behind == part:
            follow(True, column.id)
        follow(False, part, part == next((name for name in parts if name in front), None))
    if not nearer:
      for column in shot.columns:
        if column.behind is None:
          follow(True, column.id)
  return runs


def withLandscape(library, shot, state, window, drawn):
  """The columns between the parts of the landscape; drawn makes the picture of some of them."""
  backdrop, whole = shot.landscape, None
  for isColumn, names in orderOf(library.landscape(backdrop.of), shot):
    picture = drawn(names) if isColumn else painterOf(library, backdrop.of).painted(window, state.number, state.standing, shot.rate, state.partsThere(names),
      None if names[0] in backdrop.front else backdrop.soft, state.magnification, state.lights)
    whole = picture if whole is None else whole * (1 - picture[..., 3:]) + picture
  return whole
