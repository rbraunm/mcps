"""The compositing engine as Python hands it work (the folder `engine` beside this package holds the engine itself: a
host in C++ that computes on the graphics card through Vulkan, and its kernels in Slang).

A Scene is a list of passes over images on the card, the same on every frame, with numbers that may differ from frame
to frame. An image is float4 a pixel: red, green and blue as shown, 0 to 1 and beyond, premultiplied by the alpha beside
them. What enters comes from streams, the raw frames of ffmpeg runs, or from arrays worked out here; what leaves is one
stream of raw frames, for ffmpeg to encode or for a picture. Everything is checked before the engine starts: a kernel's
numbers against what its compiled file says it takes, and by the engine the whole scene against its version.

One process of the engine runs for as long as this one, opened once and given one scene after another, several at a time
(Working); when it dies the call that was at work is told why, and the next one starts another.

The engine works on one card, that of this machine with the most memory of its own. Without one, or without having been
built from the very sources that lie beside it, the server does not start; where the card is lost or full, the call fails
with the reason. There is no second way of making a picture that takes over. The reference on the processor
(Scene.run with onProcessor) is there for the tests."""
import contextlib
import functools
import hashlib
import json
import msvcrt
import os
import re
import subprocess
import tempfile
import threading
import time
import _winapi

import numpy

from videoEdit.sourceProbe import shownFrames
from videoEdit.mediaTools import MediaError, SettingError, StallWatch, judgedErrors

engineFolder = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "engine")
sceneVersion = 1
howToBuild = "build it: powershell -ExecutionPolicy Bypass -File " + os.path.join(engineFolder, "build.ps1")
slots = {"a": 1, "b": 2, "c": 3, "d": 4, "dst": 5, "bytesIn": 6, "bytesOut": 7, "table": 8, "lists": 9}
writtenSlots = ("dst", "bytesOut")
groupSide = 8
pipeBytes = 1 << 23
# At most this many scenes are worked at once, and only as many as hold their images in this share of the card's memory,
# of which other programs take a part; one that needs more than the share works alone, and the engine says so where the
# card cannot hold it.
scenesAtOnce, memoryShare = 3, 0.5
# What the engine tells of every frame it takes from a stream.
arrived = re.compile(r"^frame ([0-9]+) ([0-9]+) ([0-9A-F]{8})$", re.MULTILINE)
runtimeKinds = {"int32": numpy.int32, "float32": numpy.float32}


class Engine:
  """The built engine: checked to be built from the sources that lie here, and the card it works on."""

  def __init__(self, folder=engineFolder):
    self.built = os.path.join(folder, "built")
    manifest = os.path.join(self.built, "built.json")
    if not os.path.isfile(manifest) or not os.path.isfile(os.path.join(self.built, "reelwrightEngine.exe")):
      raise SettingError(f"the compositing engine is not built; {howToBuild}")
    with open(manifest, encoding="ascii") as held:
      builtFrom = json.load(held)
    lying = {name: hashOfFile(os.path.join(folder, part, name)) for part in ("host", "shaders")
      for name in os.listdir(os.path.join(folder, part))}
    if lying != builtFrom["sources"]:
      raise SettingError(f"the compositing engine was built from other sources than lie beside it "
        f"({', '.join(sorted(name for name in {*lying, *builtFrom['sources']} if lying.get(name) != builtFrom['sources'].get(name)))}); "
        f"{howToBuild}")
    self.working = Working("reelwrightEngine.exe", self.built)
    self.reference = Working("reelwrightProcessor.exe", self.built)
    try:
      self.card, self.driver, memory = self.working.running().facts
    except MediaError as error:
      raise SettingError(f"the compositing engine cannot work: {error}") from error
    self.memory = int(memory)
    self.room = Room(memoryShare * self.memory)
    # What decides the pixels the engine puts out: a card and its driver may round another way than the next.
    self.identity = hashlib.sha256(json.dumps([sceneVersion, builtFrom["sources"], self.card, self.driver],
      sort_keys=True).encode("utf-8")).hexdigest()[:16]

  @functools.cache
  def numbersOf(self, kernel):
    """{name: (offset, count, type)} of the numbers a kernel takes, and their size, as its compiled file has them."""
    path = os.path.join(self.built, f"{kernel}.json")
    if not os.path.isfile(path):
      raise ValueError(f"the engine has no kernel {kernel}")
    with open(path, encoding="utf-8") as held:
      parameters = json.load(held)["parameters"]
    fields = next(parameter for parameter in parameters if parameter["name"] == "p")["type"]["elementType"]["fields"]
    found = {field["name"]: (field["binding"]["offset"], field["type"].get("elementCount", 1),
      runtimeKinds[field["type"].get("elementType", field["type"])["scalarType"]]) for field in fields}
    return found, -(-max(offset + 4 * count for offset, count, _ in found.values()) // 16) * 16


@functools.cache
def builtEngine():
  """The engine of this server, checked once; the server's start asks for it, so a machine that cannot work with it is
  told so there."""
  return Engine()


def hashOfFile(path):
  with open(path, "rb") as held:
    return hashlib.sha256(held.read()).hexdigest()


class Job:
  """A scene at work: what the engine says of it, line by line, and how it ended (over: None while it runs)."""

  def __init__(self):
    self.lines, self.over, self.heard, self.ended = [], None, time.monotonic(), threading.Event()

  def tell(self, line):
    self.heard = time.monotonic()
    if line == "done" or line.startswith("failed "):
      self.end("" if line == "done" else line[len("failed "):])
    else:
      self.lines.append(line)

  def end(self, why):
    if self.over is None:
      self.over = why
      self.ended.set()


class Process:
  """One running process of the engine and the scenes it is at."""

  def __init__(self, program, built):
    self.jobs, self.guard, self.last, self.why = {}, threading.Lock(), 0, None
    self.said = tempfile.TemporaryFile()
    self.process = subprocess.Popen([os.path.join(built, program), built], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.said,
      creationflags=subprocess.CREATE_NO_WINDOW)
    self.facts = [self.process.stdout.readline().decode("utf-8", "replace").strip() for _ in range(3)]
    if not self.facts[2]:
      self.process.wait()
      raise MediaError(self.reason())
    threading.Thread(target=self.listen, daemon=True).start()

  def reason(self):
    self.said.seek(0)
    return self.why or self.said.read().decode("utf-8", "replace").strip() or f"it ended with the code {self.process.returncode}"

  def listen(self):
    for line in self.process.stdout:
      number, _, told = line.decode("utf-8", "replace").rstrip().partition(" ")
      if number == "lost":
        self.why = told
      elif number in self.jobs:
        self.jobs[number].tell(told)
    self.process.wait()
    with self.guard:
      for job in self.jobs.values():
        job.end(f"it is gone and will be started again for the next picture: {self.reason()}")

  def given(self, handle):
    """A handle of this process made the engine's; this process's own is closed."""
    try:
      return _winapi.DuplicateHandle(_winapi.GetCurrentProcess(), handle, int(self.process._handle), 0, False, _winapi.DUPLICATE_SAME_ACCESS)
    finally:
      _winapi.CloseHandle(handle)

  def work(self, into, scenePath):
    with self.guard:
      if self.process.poll() is not None:
        raise MediaError(f"the compositing engine is gone and will be started again for the next picture: {self.reason()}")
      self.last += 1
      self.jobs = {number: job for number, job in self.jobs.items() if job.over is None}
      job = self.jobs[str(self.last)] = Job()
      try:
        self.process.stdin.write(f"work {self.last} {into} {scenePath}\n".encode("utf-8"))
        self.process.stdin.flush()
      except OSError:
        job.end(f"it is gone and will be started again for the next picture: {self.reason()}")
    return job

  def kill(self, why):
    self.why = why
    self.process.kill()


class Working:
  """A program of the engine, running from its first use on, and started anew when it has died."""

  def __init__(self, program, built):
    self.program, self.built, self.guard, self.process = program, built, threading.Lock(), None

  def running(self):
    with self.guard:
      if self.process is None or self.process.process.poll() is not None:
        self.process = Process(self.program, self.built)
      return self.process


class Room:
  """The share of the card's memory the scenes of this process hold their images in."""

  def __init__(self, memory):
    self.memory, self.held, self.changed = memory, [], threading.Condition()

  @contextlib.contextmanager
  def taken(self, count):
    with self.changed:
      self.changed.wait_for(lambda: not self.held or (len(self.held) < scenesAtOnce and sum(self.held) + count <= self.memory))
      self.held.append(count)
    try:
      yield
    finally:
      with self.changed:
        self.held.remove(count)
        self.changed.notify_all()


class Image:
  """An image of a scene: its size, and which buffer holds it once the scene is written."""
  def __init__(self, size, kept=False):
    self.size, self.kept = tuple(size), kept

  @property
  def bytes(self):
    return self.size[0] * self.size[1] * 16


class Data:
  """A buffer of a scene that holds what is worked out here or comes from a stream: its bytes."""
  def __init__(self, count):
    self.count, self.bytes, self.kept = count, -(-count // 4) * 4, True


class Scene:
  """The passes of one stretch of frames while they are put together, and their run. decoders are the ffmpeg runs whose
  frames it reads, each a stream's description (sourceStreams.py): what decides its frames (key) and what gives its
  arguments, how its report is judged and what proves it (made, given a folder for files and the run's number)."""

  def __init__(self, engine, frames):
    self.engine, self.frames = engine, frames
    self.parts, self.at = [], 0
    self.fills, self.streams, self.changes, self.passes, self.decoders = [], [], [], [], []

  def put(self, array):
    """Where an array's bytes lie in the scene's data."""
    content = numpy.ascontiguousarray(array)
    place = self.at
    self.parts.append(content)
    self.at += -(-content.nbytes // 16) * 16
    return place

  def held(self, array):
    """A buffer that holds an array on every frame."""
    data = Data(array.nbytes)
    self.fills.append((data, self.put(array), array.nbytes))
    return data

  def changing(self, arrays):
    """A buffer that holds arrays[frame] on each frame; one array for all of them is held."""
    if len(arrays) == 1:
      return self.held(arrays[0])
    if len(arrays) != self.frames:
      raise ValueError(f"{len(arrays)} arrays for a scene of {self.frames} frames")
    count = arrays[0].nbytes
    # The frames lie one after another, each padded as every part of the data is.
    places = [self.put(array) for array in arrays]
    data = Data(count)
    self.changes.append((data, places[0], count, places[1] - places[0]))
    return data

  def stream(self, count, described, every=True):
    """A buffer that holds the next count bytes of what an ffmpeg run puts out: on every frame, or once."""
    data = Data(count)
    self.streams.append((data, count, every, len(self.decoders)))
    self.decoders.append(described)
    return data

  def run(self, kernel, size, bound, extent=None, /, **numbers):
    """Adds a pass that writes an image of a size; bound is {slot: what is bound to it}, numbers what the kernel takes,
    each a number, a row of them, or an array with a row for each frame. extent is the pixels worked through where
    they are not the image's. Returns the image."""
    made = Image(size)
    self.passes.append((kernel, extent or size, {**bound, "dst": made}, *self.packed(kernel, numbers)))
    return made

  def packed(self, kernel, numbers):
    """(where a kernel's numbers lie in the data, how many bytes a frame, how far apart the frames' are)."""
    fields, size = self.engine.numbersOf(kernel)
    unknown, missing = set(numbers) - set(fields), set(fields) - set(numbers) - {"spare"}
    if unknown or missing:
      raise ValueError(f"the kernel {kernel} takes {sorted(fields)}; not {sorted(unknown)}, and it lacks {sorted(missing)}")
    rows = {name: numpy.atleast_1d(numpy.asarray(value, dtype=numpy.float64)) for name, value in numbers.items()}
    changing = any(row.ndim == 2 for row in rows.values())
    laid = numpy.zeros((self.frames if changing else 1, size), dtype=numpy.uint8)
    for name, row in rows.items():
      offset, count, kind = fields[name]
      if row.shape[-1] > count or (row.ndim == 2 and len(row) != self.frames) or not numpy.isfinite(row).all():
        raise ValueError(f"the kernel {kernel} takes {count} numbers for {name}, got {row.shape}")
      written = numpy.zeros((len(laid), count), dtype=kind)
      written[:, :row.shape[-1]] = row
      laid[:, offset:offset + 4 * count] = written.view(numpy.uint8).reshape(len(laid), 4 * count)
    return self.put(laid), size, size if changing else 0

  def bytesOf(self, kernel, count, extent, bound, /, **numbers):
    """Adds a pass whose kernel writes count bytes; returns the buffer that holds them, for the scene to put out."""
    out = Data(count)
    self.passes.append((kernel, extent, {**bound, "bytesOut": out}, *self.packed(kernel, numbers)))
    return out

  def pack(self, image, how):
    """Adds the pass that turns an image into the bytes the scene puts out: how 0 is gbrp16le, 1 packed rgba."""
    out = Data(image.size[0] * image.size[1] * (6 if how == 0 else 4))
    extent = (image.size[0] // 2 if how == 0 else image.size[0], image.size[1])
    self.passes.append(("pack", extent, {"a": image, "bytesOut": out}, *self.packed("pack", {"size": image.size, "how": [how]})))
    return out

  def pictures(self, tools, images):
    """The images of a scene of one frame, each as levels [row, column, 4] of red, green, blue and alpha, the colours
    not multiplied by the alpha."""
    words = [image.size[0] * image.size[1] for image in images]
    out = Data(4 * sum(words))
    for place, image in enumerate(images):
      self.passes.append(("pack", image.size, {"a": image, "bytesOut": out}, *self.packed("pack", {"size": image.size,
        "how": [1, sum(words[:place])]})))
    levels = numpy.frombuffer(self.carriedOut(tools, out), dtype=numpy.uint8)
    return [levels[4 * sum(words[:place]):4 * sum(words[:place + 1])].reshape(image.size[1], image.size[0], 4)
      for place, image in enumerate(images)]

  def key(self, output):
    """What decides every byte the scene puts out: its passes and their numbers, what is made here (by its bytes), what each stream reads and does, the engine and the card."""
    said = [hashlib.sha256(part.data).hexdigest() for part in self.parts]
    return {"engine": self.engine.identity, "scene": self.written(output, "", [str(place) for place in range(len(self.streams))]),
      "data": said, "streams": [stream.key for stream in self.decoders]}

  def writtenBy(self, place):
    """What the pass at a place writes."""
    bound = self.passes[place][2]
    return next(bound[slot] for slot in writtenSlots if slot in bound)

  def unchanging(self):
    """The places of the passes that do the same on every frame."""
    still = {id(what) for what, *_ in self.fills} | {id(what) for what, _, every, _ in self.streams if not every}
    places = set()
    for place, (_, _, bound, _, _, stride) in enumerate(self.passes):
      if self.frames > 1 and stride == 0 and all(id(what) in still for slot, what in bound.items() if slot not in writtenSlots):
        places.add(place)
        still.add(id(self.writtenBy(place)))
    return places

  def written(self, output, dataPath, streamPaths):
    """The scene's text. Images share buffers: one is free again after the last pass that reads it, since each pass
    writes the whole of its image on every frame. A pass whose numbers and pictures are the same on every frame runs on the
    first alone, and what it hands to one that does change has a buffer of its own for the length of the scene."""
    lines, buffers, numbers = [], [], {}

    def buffer(count):
      buffers.append(count)
      return len(buffers) - 1
    lastRead = {}
    for place, (_, _, bound, *_) in enumerate(self.passes):
      for name, what in bound.items():
        lastRead[id(what)] = place
    lastRead[id(output)] = len(self.passes)
    for what, *_ in (*self.fills, *self.streams, *self.changes):
      numbers[id(what)] = buffer(what.bytes)
    once = self.unchanging()
    stays = {id(what) for place, (_, _, bound, *_) in enumerate(self.passes) if place not in once for slot, what in bound.items() if slot not in writtenSlots}
    stays = {name for name in stays | {id(output)} if any(id(self.writtenBy(place)) == name for place in once)}
    free, passes = {}, []
    for place, (kernel, extent, bound, offset, size, stride) in enumerate(self.passes):
      for what in bound.values():
        if id(what) not in numbers:
          held = free.get(what.bytes, [])
          numbers[id(what)] = held.pop() if held and not what.kept and id(what) not in stays else buffer(what.bytes)
      groups = [-(-side // groupSide) for side in extent]
      passes.append(f"{'passOnce' if place in once else 'pass'} {kernel} {groups[0]} {groups[1]} 1 {offset} {size} {stride} "
        + " ".join(f"{slots[slot]}={numbers[id(what)]}" for slot, what in bound.items()))
      for what in {id(what): what for what in bound.values()}.values():
        if lastRead[id(what)] == place and not what.kept and id(what) not in stays:
          free.setdefault(what.bytes, []).append(numbers[id(what)])
    lines = [f"reelwrightScene {sceneVersion}", f"bytes {self.at} {dataPath}", f"frames {self.frames}",
      *(f"buffer {count}" for count in buffers), *(f"fill {numbers[id(what)]} {offset} {count}" for what, offset, count in self.fills),
      *(f"stream {numbers[id(what)]} {count} {int(every)} {streamPaths[decoder]}" for what, count, every, decoder in self.streams),
      *(f"change {numbers[id(what)]} {offset} {count} {stride}" for what, offset, count, stride in self.changes), *passes,
      f"output {numbers[id(output)]} {output.count if isinstance(output, Data) else output.bytes}"]
    return "\n".join(lines) + "\n"

  def carriedOut(self, tools, output, encoder=None, onProcessor=False):
    """Runs the scene with the ffmpeg runs that feed it, and into the ffmpeg run that encodes it, (its arguments after
    the input, how its report is judged), where one is given; else returns what the scene put out. Every report is
    judged, and every decoder's frames are proven, before anything is handed back."""
    held = sum(int(count) for count in re.findall(r"^buffer ([0-9]+)$", self.written(output, "", [""] * len(self.streams)), re.MULTILINE))
    with tempfile.TemporaryDirectory() as folder, self.engine.room.taken(held):
      dataPath, scenePath = os.path.join(folder, "scene.bin"), os.path.join(folder, "scene.txt")
      with open(dataPath, "wb") as data:
        for part in self.parts:
          data.write(part.data)
          data.write(bytes(-part.nbytes % 16))
      return Together(tools).work(self, output, folder, dataPath, scenePath, self.engine.reference if onProcessor else
        self.engine.working, encoder)


class Together:
  """Programs that hand their frames to one another, watched and judged as one run."""

  def __init__(self, tools):
    self.tools, self.running, self.watched = tools, [], []

  def started(self, name, arguments, folder, reads, **handles):
    report = open(os.path.join(folder, f"{len(self.running)}.txt"), "w+b")
    process = subprocess.Popen(arguments, stderr=report, creationflags=subprocess.CREATE_NO_WINDOW, **handles)
    self.running.append((name, process, report, reads))
    return process

  def work(self, scene, output, folder, dataPath, scenePath, working, encoder):
    ffmpeg = [self.tools.ffmpeg, "-hide_banner", "-loglevel", "level+info", "-nostdin", "-nostats"]
    engine, taken, watches = working.running(), [], contextlib.ExitStack()
    made = [stream.made(folder, place) for place, stream in enumerate(scene.decoders)]
    with watches:
      try:
        for arguments, reads, _ in made:
          reading, writing = _winapi.CreatePipe(None, pipeBytes)
          taken.append(engine.given(reading))
          into = msvcrt.open_osfhandle(writing, os.O_WRONLY | os.O_BINARY)
          try:
            self.started("ffmpeg", [*ffmpeg, *arguments, "-f", "rawvideo", "-"], folder, reads, stdin=subprocess.DEVNULL, stdout=into)
          finally:
            os.close(into)
        with open(scenePath, "w", encoding="utf-8", newline="\n") as written:
          written.write(scene.written(output, dataPath, [f"handle:{int(handle)}" for handle in taken]))
        reading, writing = _winapi.CreatePipe(None, pipeBytes)
        out = msvcrt.open_osfhandle(reading, os.O_RDONLY | os.O_BINARY)
        if encoder is not None:
          self.started("ffmpeg", [*ffmpeg, *encoder[0]], folder, encoder[1], stdin=out, stdout=subprocess.DEVNULL)
          os.close(out)
        job = engine.work(engine.given(writing), scenePath)
        for _, process, _, _ in self.running:
          self.watched.append(watches.enter_context(StallWatch(process, self.tools.stallLimit)))
        put = None
        if encoder is None:
          put, held = numpy.empty(scene.frames * (output.count if isinstance(output, Data) else output.bytes), dtype=numpy.uint8), 0
          with open(out, "rb", buffering=0) as reader:
            while held < len(put) and (count := reader.readinto(memoryview(put)[held:])):
              held += count
        self.finish(engine, job)
      finally:
        for _, process, _, _ in self.running:
          if process.poll() is None:
            process.kill()
            process.wait()
      reports = [self.reportOf(report) for _, _, report, _ in self.running]
    self.judge(reports, job)
    for (_, _, check), report in zip(made, reports):
      check(report)
    self.proveArrivals(scene, reports, "\n".join(job.lines))
    return put

  @staticmethod
  def proveArrivals(scene, reports, engineReport):
    """Raises unless every frame the engine took from a stream is, by its checksum, the frame its decoder put into the
    pipe in that place: the last showinfo of a decoder's chain reports each frame as it leaves."""
    taken = {}
    for stream, frame, checksum in arrived.findall(engineReport):
      taken.setdefault(int(stream), []).append((int(frame), int(checksum, 16)))
    for place, (_, _, every, decoder) in enumerate(scene.streams):
      shown = shownFrames(reports[decoder])
      last = max((number for number, *_ in shown), default=None)
      sent = [checksum for number, _, _, checksum in shown if number == last][:scene.frames if every else 1]
      if [checksum for _, checksum in taken.get(place, [])] != sent or len(sent) != (scene.frames if every else 1):
        raise MediaError(f"the frames the engine took from stream {place} are not those its decoder put out")

  def finish(self, engine, job):
    """Waits for all to end; once one has failed the others have nothing to wait for."""
    while not job.ended.wait(0.02) or any(process.poll() is None for _, process, _, _ in self.running):
      if any(process.poll() for _, process, _, _ in self.running) or job.over:
        # The one that failed first has said why; the others end by themselves on the pipe that closed.
        for _, process, _, _ in self.running:
          with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(5)
        if not job.ended.wait(5):
          engine.kill("it did not let go of a scene whose frames had ended")
        return
      if all(process.poll() is not None for _, process, _, _ in self.running) and time.monotonic() - job.heard > self.tools.stallLimit:
        engine.kill(f"for {self.tools.stallLimit} seconds it neither took a frame nor put one out")
      elif job.ended.is_set():
        time.sleep(0.02)

  @staticmethod
  def reportOf(report):
    report.seek(0)
    text = report.read().decode("utf-8", errors="replace").replace("\r", "")
    report.close()
    return text

  def judge(self, reports, job):
    """Raises for the run that failed for a reason of its own: a program whose neighbour ended fails on the pipe between
    them, which says nothing."""
    for (name, *_), watch in zip(self.running, self.watched):
      if watch.stalled or watch.failure is not None:
        raise MediaError(f"{name} was stopped: " + (f"for {self.tools.stallLimit} seconds it read nothing, wrote nothing and used no "
          "processor time" if watch.stalled else f"the watch for a stalled run could not read its activity ({watch.failure})"))
    said = [] if job.over == "" else [("the stream handle:" in (job.over or "") or "was not taken" in (job.over or ""),
      f"the compositing engine failed: {job.over or 'it did not answer'}")]
    for (name, process, _, reads), report in zip(self.running, reports):
      failures = judgedErrors(report, reads)[0]
      if process.returncode == 0 and not failures:
        continue
      lines = [line for line in (failures or report.strip().splitlines()) if "[info] " not in line][-12:]
      said.append((any(words in report for words in ("Broken pipe", "Invalid argument")), f"{name} exited with {process.returncode}: "
        + "\n".join(lines)))
    if said:
      raise MediaError(min(said, key=lambda found: found[0])[1])
