"""Mattes from a segmentation model: a thing in a logged clip, named by points or a box on one frame, followed
through the clip's frames by SAM 2 and written out as a matte, a grey clip that is white where the thing is.

An optional part. It needs PyTorch, torchvision and the transformers library, which the server does not require:
they are the extra `segmentation` of this project, and without them the tool stops with the line that installs
them. The model's weights are fetched once from the Hugging Face hub into this machine's models folder
(MediaTools.modelsFolder, %LOCALAPPDATA%\\reelwright\\models), never into a project or the repository.

What is segmented. The clip's frames from firstFrame to lastFrame are decoded as every picture of a source is
(sourceFrames.provenPixels: each proven by its timestamp and its logged checksum), at their display size or, where
that is larger, with the longer side brought to modelSide pixels, which is the size the model looks at them at
anyway. On the prompt frame the thing is named by points on it, points beside it (excluded) and, or, a box round
it, in pixels of the source's picture; the model's memory carries it forwards to lastFrame and backwards to
firstFrame.

The matte. For every pixel of the source's display size the model gives a belief, above 0 where it takes the thing
to be and below 0 where not; its line is where the belief is 0. The matte is white inside that line and black
outside, with an edge one pixel wide: a pixel's level is round(255 * hold(1/2 + belief / slope)), slope being how
fast the belief changes there from pixel to pixel, so that belief / slope is the pixel's distance from the line in
pixels; 128 is on the line. The matte is written without loss (FFV1, grey) with as many frames as the clip has, at the clip's frame
rate, black on the frames outside firstFrame to lastFrame, into the project's mattes folder, which is derived (it
keeps itself out of git), and logged like any clip: known by its content from then on, so every render's key and
proof hold for it. Its description states the clip, the model and the prompts it was made from, which is what
makes it again. A model's result is not the same bit for bit on another machine or card; the logged content is
what a project holds to.

Using it. A matte is another shot's picture used as a mask (shotMasks.py). setMask with matteSource lays the matte
clip as a shot that is not seen, with the masked shot's own frames, speed and transform, and makes it that shot's
matte: since the matte has the clip's frames one for one, it lies on the thing on every frame. Any grey clip with
a clip's frame count and rate is used the same way, whatever made it."""
import os
import tempfile

import cv2
import numpy

from videoEdit import sourceLibrary
from videoEdit.exactTime import formatTime
from videoEdit.mediaTools import ownRender
from videoEdit.projectFiles import ProjectError, derivedFolder, makingDerived, requirePlainName, reviewFolder, unfinished
from videoEdit.sourceFrames import clipOf, displaySize, provenPixels
from videoEdit.sourceMotion import labelled, spread, tiled, writePNG

mattesFolderName = "mattes"
models = {"tiny": "facebook/sam2.1-hiera-tiny", "small": "facebook/sam2.1-hiera-small",
  "basePlus": "facebook/sam2.1-hiera-base-plus", "large": "facebook/sam2.1-hiera-large"}
modelSide = 1024
mostSegmentedFrames = 1200
mostPoints = 32
installLine = (".venv\\Scripts\\python.exe -m pip install --only-binary=:all: --index-url "
  "https://download.pytorch.org/whl/cu135 --extra-index-url https://pypi.org/simple -e \".[segmentation]\"")
loaded = {}
outlineColour = (0, 220, 255)
checkerLevels, checkerSquare = (96, 160), 16


def segmenter(tools):
  """(torch, the model's class, its processor's class), imported when first needed; the weights' folder is made
  the hub's own folder before the hub is imported, so that nothing of it lies anywhere else."""
  if tools.modelsFolder is None:
    raise ProjectError("this machine has no folder for the model's weights: LOCALAPPDATA is not set")
  os.makedirs(tools.modelsFolder, exist_ok=True)
  os.environ["HF_HOME"] = tools.modelsFolder
  os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_PROGRESS_BARS="1", TRANSFORMERS_VERBOSITY="error")
  try:
    import torch
    from transformers import Sam2VideoModel, Sam2VideoProcessor
  except ImportError as error:
    raise ProjectError("masks from a segmentation model need PyTorch, torchvision and transformers, which are an "
      f"optional part of this server and are not installed ({error}); from the reelwright folder: {installLine}") from error
  return torch, Sam2VideoModel, Sam2VideoProcessor


def modelOn(tools, name):
  """(torch, a loaded model, its processor, the device, the number type) for a model's short name; loaded once a
  process. The device is the graphics card where PyTorch can use one, else the processor."""
  torch, modelClass, processorClass = segmenter(tools)
  if name not in loaded:
    device = "cuda" if torch.cuda.is_available() else "cpu"
    kind = torch.float16 if device == "cuda" else torch.float32
    hub = os.path.join(tools.modelsFolder, "hub")
    loaded[name] = (modelClass.from_pretrained(models[name], cache_dir=hub).to(device, dtype=kind).eval(),
      processorClass.from_pretrained(models[name], cache_dir=hub), device, kind)
  return (torch, *loaded[name])


def requirePrompt(clip, frame, points, excluded, box, firstFrame, lastFrame, model):
  """(first frame, last frame) of what is segmented, the prompt checked: points and a box inside the picture."""
  width, height = displaySize(clip.video)
  count = clip.frameTimes.count
  if model not in models:
    raise ProjectError(f"model is one of {list(models)}, the SAM 2.1 models from the smallest and fastest to the "
      f"largest, got {model!r:.60}")
  if not clip.video.constantFrameRate or count < 2:
    raise ProjectError(f"{clip.name} is " + ("one picture" if count < 2 else "a clip whose frames are not evenly spaced")
      + ": a matte is written as a clip of evenly spaced frames, one for each of a clip's")
  first, last = 0 if firstFrame is None else firstFrame, count - 1 if lastFrame is None else lastFrame
  if not 0 <= first <= frame <= last < count or last + 1 - first > mostSegmentedFrames:
    raise ProjectError(f"a thing is followed from firstFrame to lastFrame, frames of the clip (0 to {count - 1}) with "
      f"the prompt's frame {frame} among them, at most {mostSegmentedFrames}; got {first} to {last}")
  named = [*points, *excluded]
  if not points and box is None:
    raise ProjectError("name the thing on the prompt's frame: points on it, each [x, y], or a box round it, [left, "
      "top, width, height], in pixels of the source's picture (pictures: sourceFrame with grid shows them)")
  if len(named) > mostPoints or any(len(point) != 2 for point in named) or (box is not None and len(box) != 4):
    raise ProjectError(f"points and excluded are at most {mostPoints} of [x, y] between them, and a box is [left, top, "
      "width, height]")
  if any(not (0 <= x <= width and 0 <= y <= height) for x, y in named) or (box is not None and not (
      0 <= box[0] and 0 <= box[1] and box[2] >= 2 and box[3] >= 2 and box[0] + box[2] <= width and box[1] + box[3] <= height)):
    raise ProjectError(f"a prompt lies inside the picture of {clip.name}, which is {width} by {height}, and a box is at "
      "least 2 pixels each way")
  return first, last


def beliefs(tools, clip, frame, points, excluded, box, first, last, model):
  """({frame: the model's belief for every pixel of the clip's display size that the thing is there, [height,
  width] of float32}, the device it ran on)."""
  torch, network, processor, device, kind = modelOn(tools, model)
  width, height = displaySize(clip.video)
  shrink = min(1.0, modelSide / max(width, height))
  fed = (max(2, round(width * shrink)), max(2, round(height * shrink)))
  frames = [pixels.copy() for _, pixels in provenPixels(tools, clip, list(range(first, last + 1)), fed)]
  across, down = fed[0] / width, fed[1] / height
  prompt = {}
  if points or excluded:
    prompt["input_points"] = [[[[float(x) * across, float(y) * down] for x, y in (*points, *excluded)]]]
    prompt["input_labels"] = [[[1] * len(points) + [0] * len(excluded)]]
  if box is not None:
    left, top, wide, high = (float(number) for number in box)
    prompt["input_boxes"] = [[[left * across, top * down, (left + wide) * across, (top + high) * down]]]
  session = processor.init_video_session(video=frames, inference_device=device, dtype=kind)
  processor.add_inputs_to_inference_session(inference_session=session, frame_idx=frame - first, obj_ids=1, **prompt)
  found = {}

  def kept(output):
    belief = processor.post_process_masks([output.pred_masks], original_sizes=[[height, width]], binarize=False)[0]
    found[first + output.frame_idx] = belief[0, 0].float().cpu().numpy()
  with torch.inference_mode():
    kept(network(inference_session=session, frame_idx=frame - first))
    for output in network.propagate_in_video_iterator(session, start_frame_idx=frame - first):
      kept(output)
    for output in network.propagate_in_video_iterator(session, start_frame_idx=frame - first, reverse=True):
      kept(output)
  if sorted(found) != list(range(first, last + 1)):
    raise ProjectError(f"the model gave {len(found)} of the frames {first} to {last}, so no matte was written")
  return found, device


def levelsOf(belief):
  """A matte's levels for the model's beliefs, by the rule in this module's docstring."""
  belief = belief.astype(numpy.float64)
  slope = numpy.hypot(*numpy.gradient(belief))
  return numpy.round(255 * numpy.clip(0.5 + belief / numpy.maximum(slope, 1e-9), 0, 1)).astype(numpy.uint8)


def mattePath(projectFolder, name):
  return os.path.join(derivedFolder(projectFolder, mattesFolderName), f"{name}.mkv")


def writeMatte(tools, path, levels, frameRate):
  """Writes grey levels [frame, row, column] as a clip without loss, at a frame rate."""
  with tempfile.TemporaryDirectory() as folder, unfinished(path) as partial:
    raw = os.path.join(folder, "levels.gray")
    levels.tofile(raw)
    tools.runFFmpeg(["-f", "rawvideo", "-pixel_format", "gray", "-video_size", f"{levels.shape[2]}x{levels.shape[1]}",
      "-framerate", str(frameRate), "-i", raw, "-c:v", "ffv1", "-pix_fmt", "gray", "-f", "matroska", "-y", partial],
      reads=ownRender)


def segmentSource(context, source, name, frame, points, excluded, box, firstFrame, lastFrame, model, replace):
  """Follows a thing through a clip with the model, writes its matte into the project's mattes folder, logs it
  under a name and returns (the matte's library entry, what was measured of it)."""
  requirePlainName(name, "a matte's name")
  tools = context.tools
  clip = clipOf(tools, context.roots, context.folder, source)
  first, last = requirePrompt(clip, frame, points, excluded, box, firstFrame, lastFrame, model)
  if name == source or (name in sourceLibrary.loggedNames(context.folder) and not replace):
    raise ProjectError(f"a source named {name} is already logged; a matte takes a name of its own, or replace to be "
      "made again under the name it has")
  found, device = beliefs(tools, clip, frame, points, excluded, box, first, last, model)
  width, height = displaySize(clip.video)
  levels = numpy.zeros((clip.frameTimes.count, height, width), dtype=numpy.uint8)
  for index, belief in found.items():
    levels[index] = levelsOf(belief)
  path = mattePath(context.folder, name)
  with makingDerived(context.folder):
    writeMatte(tools, path, levels, clip.video.frameRate)
  place = lambda pairs: [[formatTime(x), formatTime(y)] for x, y in pairs]
  said = (f"matte of {source} by {models[model]}: frame {frame}, points {place(points)}, excluded {place(excluded)}, box "
    f"{None if box is None else [formatTime(number) for number in box]}, frames {first} to {last}")
  sourceLibrary.logSource(tools, context.roots, context.folder, path, name, replace)
  entry = sourceLibrary.annotateSource(context.folder, name, said, ["matte"], [])
  shares = {index: float((levels[index] >= 128).mean()) for index in range(first, last + 1)}
  empty = [index for index, share in shares.items() if share == 0]
  return entry, {"matte": name, "source": source, "file": path, "model": models[model], "device": device, "firstFrame": first,
    "lastFrame": last, "promptFrame": frame, "shareOfThePicture": {"onThePromptFrame": round(shares[frame], 5),
    "least": round(min(shares.values()), 5), "most": round(max(shares.values()), 5)}, "framesWithoutTheThing": empty}


def requireMatteOf(clip, matte):
  """Stops unless a clip is a matte for another: grey or not, it has that clip's frames one for one."""
  if (matte.frameTimes.count, matte.video.frameRate, displaySize(matte.video)) != (clip.frameTimes.count,
      clip.video.frameRate, displaySize(clip.video)):
    raise ProjectError(f"{matte.name} has {matte.frameTimes.count} frames of {'x'.join(map(str, displaySize(matte.video)))} "
      f"at {formatTime(matte.video.frameRate)} a second, and {clip.name} has {clip.frameTimes.count} of "
      f"{'x'.join(map(str, displaySize(clip.video)))} at {formatTime(clip.video.frameRate)}: a matte of a clip has its "
      "frames one for one, at its size")


def checker(height, width):
  rows, columns = numpy.indices((height, width)) // checkerSquare
  return numpy.where((rows + columns) % 2 == 0, checkerLevels[0], checkerLevels[1]).astype(numpy.float64)[:, :, None]


def mattePicture(context, source, matte, firstFrame, lastFrame, tiles, tileWidth):
  """A matte over a strip of its clip's frames, in two rows: frames spread over a stretch of the clip, each with
  the matte's line (where its level is 128) drawn on it, and under each what the matte keeps of the frame, over a
  checkerboard. Each is labelled with its frame and the share of the picture the matte keeps."""
  requirePicture(tiles, tileWidth)
  tools = context.tools
  clip = clipOf(tools, context.roots, context.folder, source)
  held = clipOf(tools, context.roots, context.folder, matte)
  requireMatteOf(clip, held)
  count = clip.frameTimes.count
  first, last = 0 if firstFrame is None else firstFrame, count - 1 if lastFrame is None else lastFrame
  if not 0 <= first <= last < count:
    raise ProjectError(f"a matte is shown over frames of its clip, 0 to {count - 1}, got {first} to {last}")
  frames = spread(first, last, tiles)
  width, height = displaySize(clip.video)
  size = (tileWidth, max(2, round(height * tileWidth / width)))
  pictures = dict(provenPixels(tools, clip, frames, size))
  mattes = {index: cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY) for index, pixels in provenPixels(tools, held, frames, size)}
  top, bottom, shares = [], [], []
  for index in frames:
    picture, levels = cv2.cvtColor(pictures[index], cv2.COLOR_RGB2BGR), mattes[index]
    lines, _ = cv2.findContours((levels >= 128).astype(numpy.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    outlined = picture.copy()
    cv2.drawContours(outlined, lines, -1, outlineColour, 1, cv2.LINE_AA)
    shares.append(float((levels >= 128).mean()))
    top.append(labelled(outlined, [f"f{index}  keeps {100 * shares[-1]:.1f} percent"]))
    share = levels.astype(numpy.float64)[:, :, None] / 255
    bottom.append(numpy.round(picture * share + checker(size[1], size[0]) * (1 - share)).astype(numpy.uint8))
  sheet = numpy.vstack([tiled(top, len(frames)), tiled(bottom, len(frames))])
  picture = os.path.join(reviewFolder(context.folder, "sources", source), f"matte-{matte}-{frames[0]:06d}-{frames[-1]:06d}-"
    f"{len(frames)}w{tileWidth}.png")
  with makingDerived(context.folder):
    writePNG(sheet, picture)
  return {"file": picture, "width": int(sheet.shape[1]), "height": int(sheet.shape[0]), "tileWidth": tileWidth,
    "tiles": [{"column": place, "frame": index, "shareOfThePicture": round(share, 5)}
      for place, (index, share) in enumerate(zip(frames, shares))]}


def requirePicture(tiles, tileWidth):
  if not 2 <= tiles <= 16 or not 64 <= tileWidth <= 1920:
    raise ProjectError(f"a picture of a matte has 2 to 16 tiles, 64 to 1920 pixels wide, got {tiles} of {tileWidth}")
