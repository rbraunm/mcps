"""A shot handed to an editor: every column, and the landscape behind and before them, as a film of its own, clear where it shows
nothing, with layers.json to say how they lie. What gives light (a column that says so or shows a fire, a part of the landscape with a halo) is
named as a light and comes without its halo: the editor spreads its light. A part of the landscape that is haze, light alone, lies
apart too, to be added to what is behind it. The shot's camera is in every film, so that they fit as they are."""
import concurrent.futures
import json
import os

import cv2

from artwork.crew import Job, crew
from artwork.layering import keyOf, layersOf
from artwork.movies import encoded, framesOf
from artwork.painting import Window

listing = "layers.json"
# Films written at the same time: one takes longer to pack than to paint.
filmsAtOnce = 4


def framesFrom(pictures, keys):
  """A picture for every frame, from the pictures of the different ones in the order they first come in."""
  known, left = {}, {key: keys.count(key) for key in keys}
  for key in keys:
    if key not in known:
      known[key] = next(pictures)
    left[key] -= 1
    # A picture that does not come back is not kept.
    yield known[key] if left[key] else known.pop(key)


def handOver(library, name, folder, width, ffmpeg):
  """Writes the films into a folder, a layer that never changes as a picture. What stood in layers.json about a layer of the same
  name besides, and the operations, stay: a shot handed over again falls into what was made of it."""
  shot = library.shot(name)
  states = framesOf(library, shot)
  left, top, across, down = shot.frame
  window, layers = Window(left, top, across, down, width / across), layersOf(library, shot)
  path = os.path.join(folder, listing)
  earlier = {"layers": []}
  if os.path.exists(path):
    with open(path, encoding="utf-8") as file:
      earlier = json.load(file)
  known = {layer.get("name") or os.path.splitext(layer["file"])[0]: layer for layer in earlier["layers"]}
  os.makedirs(folder, exist_ok=True)

  def handed(layer):
    keys = [keyOf(shot, state, layer) for state in states]
    first = {key: frame for frame, key in reversed(list(enumerate(keys)))}
    frames = framesFrom(crew.painted(library, [Job(name, frame, window, layer=layer) for frame in sorted(first.values())]), keys)
    if len(first) == 1:
      file = f"{layer.name}.png"
      with open(os.path.join(folder, file), "wb") as written:
        written.write(cv2.imencode(".png", next(frames)[..., [2, 1, 0, 3]])[1].tobytes())
    else:
      file = f"{layer.name}.mov"
      made = os.path.join(folder, f"{layer.name}.made.mov")
      if os.path.exists(made):
        os.remove(made)
      encoded(made, ffmpeg, shot.rate, frames, True)
      os.replace(made, os.path.join(folder, file))
    own = {"file": file, "name": layer.name, **({"isLight": True} if layer.isLight else {}), **({"blend": "add"} if layer.isHaze else {})}
    return {**{key: value for key, value in known.get(layer.name, {}).items() if key not in ("file", "isLight")}, **own}
  with concurrent.futures.ThreadPoolExecutor(filmsAtOnce) as writers:
    stated = list(writers.map(handed, layers))
  for gone in {layer["file"] for layer in earlier["layers"]} - {layer["file"] for layer in stated}:
    if os.path.exists(os.path.join(folder, gone)):
      os.remove(os.path.join(folder, gone))
  with open(path, "w", encoding="utf-8", newline="\n") as written:
    json.dump({**earlier, "layers": stated}, written, indent=1, ensure_ascii=False)
  return stated
