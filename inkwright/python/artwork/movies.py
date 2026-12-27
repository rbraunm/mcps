"""A shot as a movie to play and as a chart and a sheet of its drawings to read."""
import itertools
import os
import subprocess
import time

import cv2
import numpy

from artwork.crew import Job, crew
from artwork.curves import DrawingError
from artwork.exposure import FrameState
from artwork.painting import Window
from artwork.pictures import labelInk, labelRows, reviewFolder, writePNG

mostOnSheet = 40


def framesOf(library, shot, step=1):
  """Every frame's state, or that of every step-th held until the next; frames that look alike share one."""
  known, states = {}, []
  for frame in range(shot.length):
    state = FrameState(library, shot, frame // step * step)
    states.append(known.setdefault(state.key, state))
  return states


def paintedFrames(library, name, states, width, clear):
  """Each different frame once, by its state, in eight bits a channel: with its alpha if clear, else on paper."""
  left, top, across, down = library.shot(name).frame
  window = Window(left, top, across, down, width / across)
  different = {id(state): state for state in states}
  return dict(zip(different, crew.painted(library, [Job(name, state.number, window, clear) for state in different.values()])))


def writeMovie(folder, name, ffmpeg, shot, states, pictures, clear):
  os.makedirs(os.path.join(folder, reviewFolder), exist_ok=True)
  path = os.path.join(folder, reviewFolder, f"{name}-{time.time_ns() // 1_000_000}.{'mov' if clear else 'mp4'}")
  encoded(path, ffmpeg, shot.rate, [pictures[id(state)] for state in states], clear)
  return path


def encoded(path, ffmpeg, rate, frames, clear):
  """Writes pictures as a film, with their alpha if clear."""
  frames = iter(frames)
  first = next(frames)
  height, width = first.shape[:2]
  if width % 2 or height % 2:
    raise DrawingError(f"a movie has an even width and height, and this one would be {width} by {height}")
  coding = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"] if clear else ["-c:v", "libx264", "-crf",
    "14", "-preset", "medium", "-pix_fmt", "yuv420p"]
  command = [ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba" if clear else "rgb24", "-s", f"{width}x{height}",
    "-r", str(rate), "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv", *coding, "-colorspace", "bt709",
    "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", path]
  process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
  try:
    for frame in itertools.chain([first], frames):
      process.stdin.write(frame.tobytes())
  except OSError:
    pass
  _, errors = process.communicate()
  if process.returncode:
    raise DrawingError(f"ffmpeg could not write the movie: {errors.decode(errors='replace').strip()}")


def changesOf(states):
  """The frames on which something changes, with how long each picture stays."""
  begins = [frame for frame in range(len(states)) if frame == 0 or states[frame] is not states[frame - 1]]
  return list(zip(begins, [end - begin for begin, end in zip(begins, [*begins[1:], len(states)])]))


def drawingSheet(folder, name, states, pictures, columns, width):
  """Every picture of the shot in order, each with its frame and how many frames it stays."""
  changes = changesOf(states)
  step = max(1, -(-len(changes) // mostOnSheet))
  cells = []
  for frame, stays in changes[::step]:
    picture = pictures[id(states[frame])]
    if picture.shape[2] == 4:
      picture = (picture[..., :3] * (picture[..., 3:] / 255) + 255 - picture[..., 3:]).astype(numpy.uint8)
    picture = cv2.resize(picture, (width, round(picture.shape[0] * width / picture.shape[1])), interpolation=cv2.INTER_AREA)
    cell = numpy.full((picture.shape[0] + labelRows, width, 3), 255, numpy.uint8)
    cell[labelRows:] = picture
    cv2.putText(cell, f"{frame} for {stays}", (2, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.42, labelInk, 1, cv2.LINE_AA)
    cells.append(cell)
  blank = numpy.full_like(cells[0], 200)
  cells += [blank] * (-len(cells) % columns)
  rows = [numpy.hstack(cells[start:start + columns]) for start in range(0, len(cells), columns)]
  return writePNG(folder, numpy.vstack(rows), f"{name}-sheet"), len(changes)


def slidings(shot, states):
  """The stretches in which a column's drawing only slides, turns or scales as a whole: what cels do by exception."""
  told = []
  for index, column in enumerate(shot.columns):
    begins = None
    for frame in range(1, len(states) + 1):
      before, now = (states[at].columns[index][1].key if at < len(states) else None for at in (frame - 1, frame))
      slides = before is not None and now is not None and before[:-1] == now[:-1] and before[-1] != now[-1]
      if slides:
        begins, last = frame if begins is None else begins, frame
      elif begins is not None and (now is None or before[:-1] != now[:-1] or frame - last > column.on):
        if last > begins:
          told.append(f"{column.id}: frames {begins} to {last} move one and the same drawing")
        begins = None
  return told


def chart(shot):
  """The exposure sheet as lines of text: each column's drawings with their frames, and its moves key by key."""
  lines = {}
  for column in shot.columns:
    ends = [drawing.frame for drawing in column.drawings[1:]] + [shot.length]
    drawings = [f"{drawing.frame}-{end - 1} {drawing.part or drawing.fire or 'nothing'}" + (f" {' '.join(drawing.poses)}" if drawing.poses
      else "") + "".join(f" {name}={value:g}" for name, value in drawing.set.items()) for drawing, end in
      zip(column.drawings, ends)]
    lines[column.id] = {"on": column.on, "drawings": drawings, **{move: " ".join(f"{key.frame}:{key.value:g}" for key in keys)
      for move, keys in column.moves.items()}}
  if shot.camera:
    lines["camera"] = {move: " ".join(f"{key.frame}:{key.value:g}" for key in keys) for move, keys in shot.camera.items()}
  return lines
