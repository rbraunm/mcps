"""The layers a shot is handed over in: every column, and the parts of its landscape that lie together."""
import dataclasses

from artwork.curves import DrawingError
from artwork.painting import painted
from landscapes.backdrops import orderOf
from landscapes.painter import painterOf


@dataclasses.dataclass(frozen=True)
class Layer:
  """A column, or parts of the landscape that lie together. A haze is light alone, which has no body to be clear about."""
  name: str
  column: str | None = None
  parts: tuple = ()
  isLight: bool = False
  isHaze: bool = False
  soft: tuple | None = None


def layersOf(library, shot):
  """A shot's layers from the back to the front."""
  columns = {column.id: Layer(column.id, column.id, isLight=column.isLight or any(drawing.fire for drawing in column.drawings)) for column in
    shot.columns}
  if shot.landscape is None:
    return list(columns.values())
  backdrop, landscape, layers = shot.landscape, library.landscape(shot.landscape.of), []

  def place(parts, name, soft):
    together = []

    def close():
      if together:
        count = sum(layer.name.startswith(name) for layer in layers)
        layers.append(Layer(f"{name}{count + 1 if count else ''}", parts=tuple(together), soft=soft))
        together.clear()
    for part in parts:
      isLight, isHaze = any(getattr(mark, "halo", None) for mark in part.marks), all(mark.light for mark in part.marks)
      if isLight or isHaze:
        close()
        layers.append(Layer(part.id if part.id not in columns else f"{part.id}OfPlace", parts=(part.id,), isLight=isLight, isHaze=isHaze and not isLight, soft=soft))
      else:
        together.append(part.id)
    close()
  for isColumn, names in orderOf(landscape, shot):
    if isColumn:
      layers += [columns[name] for name in names]
    else:
      isFront = names[0] in backdrop.front
      place([part for part in landscape.parts if part.id in names], "placeBefore" if isFront else "placeBehind", None if isFront else backdrop.soft)
  names = [layer.name for layer in layers]
  if len(set(names)) != len(names):
    raise DrawingError(f"two layers of the shot have one name: {', '.join(sorted({name for name in names if names.count(name) > 1}))}")
  return layers


def keyOf(shot, state, layer):
  """What a layer's picture hangs on: frames with one key show it alike."""
  if layer.column is None:
    return state.number
  index = [column.id for column in shot.columns].index(layer.column)
  matrix = state.matrixOf(index)
  return None if matrix is None else (state.columns[index][1].key, tuple(matrix.ravel().round(6)))


def pictureOf(library, shot, state, layer, window):
  """A layer alone on a frame, its colours multiplied by their alpha."""
  if layer.column is not None:
    return painted(state.shapes(0.05 / window.scale, [layer.column]), library, window)
  picture = painterOf(library, shot.landscape.of).painted(window, state.number, state.standing, shot.rate, state.partsThere(layer.parts), layer.soft,
    state.magnification, state.lights, halos=not layer.isLight)
  if layer.isHaze:
    picture[..., 3] = 1
  return picture
