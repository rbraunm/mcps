"""A shot handed to an editor: every column, and the landscape behind and before them, as a film of its own, clear where it shows
nothing, with layers.json to say how they lie. What gives light (a column that says so or shows a fire, a part of the landscape with a halo) is
named as a light and comes without its halo: the editor spreads its light. A part of the landscape that is haze, light alone, lies
apart too, to be added to what is behind it. The shot's camera is in every film, so that they fit as they are."""
import dataclasses
import json
import os

import cv2

from artwork.curves import DrawingError
from artwork.movies import encoded
from artwork.painting import Window, asBytes, painted
from landscapes.backdrops import orderOf
from landscapes.painter import painterOf

listing = "layers.json"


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


def handOver(library, shot, states, folder, width, ffmpeg):
  """Writes the films into a folder, a layer that never changes as a picture. What stood in layers.json about a layer of the same
  name besides, and the operations, stay: a shot handed over again falls into what was made of it."""
  left, top, across, down = shot.frame
  window, layers = Window(left, top, across, down, width / across), layersOf(library, shot)
  path = os.path.join(folder, listing)
  earlier = {"layers": []}
  if os.path.exists(path):
    with open(path, encoding="utf-8") as held:
      earlier = json.load(held)
  known = {layer.get("name") or os.path.splitext(layer["file"])[0]: layer for layer in earlier["layers"]}
  os.makedirs(folder, exist_ok=True)
  stated = []
  for layer in layers:
    pictures, frames = {}, []
    for state in states:
      key = keyOf(shot, state, layer)
      if key not in pictures:
        pictures[key] = asBytes(pictureOf(library, shot, state, layer, window))
      frames.append(pictures[key])
    if len(pictures) == 1:
      file = f"{layer.name}.png"
      with open(os.path.join(folder, file), "wb") as written:
        written.write(cv2.imencode(".png", frames[0][..., [2, 1, 0, 3]])[1].tobytes())
    else:
      file = f"{layer.name}.mov"
      made = os.path.join(folder, f"{layer.name}.made.mov")
      if os.path.exists(made):
        os.remove(made)
      encoded(made, ffmpeg, shot.rate, frames, True)
      os.replace(made, os.path.join(folder, file))
    own = {"file": file, "name": layer.name, **({"isLight": True} if layer.isLight else {}), **({"blend": "add"} if layer.isHaze else {})}
    stated.append({**{name: value for name, value in known.get(layer.name, {}).items() if name not in ("file", "isLight")}, **own})
  for name in {layer["file"] for layer in earlier["layers"]} - {layer["file"] for layer in stated}:
    if os.path.exists(os.path.join(folder, name)):
      os.remove(os.path.join(folder, name))
  with open(path, "w", encoding="utf-8", newline="\n") as written:
    json.dump({**earlier, "layers": stated}, written, indent=1, ensure_ascii=False)
  return stated
