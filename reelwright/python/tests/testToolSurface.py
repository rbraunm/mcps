"""Every tool of the server, called through the protocol with arguments that are wrong in every way a caller can
get them wrong: a call may be refused, and then it says why. A refusal without a reason is what the server gives for
an error nobody expected; none may be reached from any argument."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from fractions import Fraction

import anyio
import numpy
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

import movingMedia
from layerCut import build, keyed
from syntheticMedia import (layerSources, makeClickTrack, makeSoundVideo, noise, roots, soundOf, standardSources, tools,
  writeWave)
from testServer import ServerTestCase
from testSourceMattes import modelInstalled, squareMask
from videoEdit import colourGrades, projectFiles, shotStabilizing, songMap, sourceLibrary, sourceMotion, sourceSync, textStyles
from videoEdit import timelineEdits as edits
from videoEdit.cutLayers import Layers
from videoEdit.projectContext import ProjectContext
from videoEdit.timelineModel import changeTimeline, loadTimeline

sampleRate = 48000
answerSeconds = 300
# What stands in for an argument, by the kind of value its tool takes. Each is wrong for most arguments and right for
# some; a call it makes valid simply does its work.
wrongIntegers = (-1, 0, 2 ** 31, 10 ** 400, -10 ** 400, 1.5)
wrongTexts = ("", "-1", "1/0", "1" + "0" * 400, "0." + "0" * 400 + "1", "-" + "9" * 400, "0:05", "../x", "NUL",
  "a" * 300, "a\x00b", "two\nlines", "caf\u00e9")
# Of another kind than any argument takes.
wrongKinds = ({"a": 1}, "x", 7)


def isExtreme(value):
  """Whether a value is one a caller gets by accident and no cut needs: a number far beyond any frame, or one
  written with hundreds of digits."""
  return isinstance(value, int) and abs(value) >= 2 ** 31 or isinstance(value, str) and len(value) > 100


def shortened(value):
  return ascii(value)[:24]


wrongLists = ([], ["1"], ["0", "0"], ["0", "0", "64", "64"], ["x", "y", "z"], ["1" + "0" * 400] * 3, [{}],
  [{"start": "x"}], [{"start": "0", "end": "1", "note": "n", "name": "n", "text": "t", "beatsPerBar": 0}], ["plain"] * 101)


def edit(project, operation, name="main"):
  changeTimeline(project, name, operation)


def setUpModule():
  """A project that every tool has something to work on: a clip with sound that is a stretch of the song, a clip
  without, two stills, a mapped song, a timeline of two tracks with a transition, keyframes, a transform, a shot
  with two takes and a shot that shows the second timeline; a clip of a marked square on a known path with a motion
  track of the square and a matte of it drawn here, on the timeline twice, the second shot stabilized."""
  global template
  template = tempfile.TemporaryDirectory()
  project = template.name
  projectFiles.createProject(project)
  media = os.path.join(project, "media")
  os.makedirs(media)
  clicks = makeClickTrack(os.path.join(media, "clicks.wav"), sampleRate, 12, [0.5 + 0.5 * beat for beat in range(23)],
    set(range(0, 23, 4)))
  song = numpy.array(soundOf(clicks), dtype=numpy.float64) / 32768 * 0.6 + numpy.array(noise(7, 12 * sampleRate)) * 0.03
  os.remove(clicks)
  songMap.setSong(tools, roots, project, writeWave(os.path.join(project, "song.wav"), sampleRate, song.tolist()), False)
  songMap.mapSong(tools, roots, project, 4, Fraction(120), "", False)
  makeSoundVideo(os.path.join(media, "sung.mkv"), 26, 60, "30", song[3 * sampleRate:5 * sampleRate].tolist())
  for name, folder, fileName in (("plain", standardSources(), "plain.mp4"), ("ramp", layerSources(), "ramp.png"),
      ("across", layerSources(), "across.png"), ("sung", media, "sung.mkv")):
    path = os.path.join(media, fileName)
    if folder != media:
      shutil.copyfile(os.path.join(folder, fileName), path)
    sourceLibrary.logSource(tools, roots, project, path, name, False)
  sourceSync.measureSourceSync(tools, roots, project, "sung", Fraction("0.2"), Fraction("0.05"))
  shutil.copyfile(tools.labelFont, os.path.join(media, "consola.ttf"))
  songMap.changeSong(project, lyrics=[{"start": "1", "end": "2", "text": "a line"}])
  with open(os.path.join(media, "look.cube"), "w", encoding="ascii") as cubeFile:
    cubeFile.write("LUT_1D_SIZE 2\n0 0 0\n1 0.9 0.8\n")
  build(project, [("V1", 0, 20, "plain")], name="scene", size=(192, 108))
  edit(project, lambda cut: edits.addTrack(cut, "spare"), "scene")
  build(project, [("V1", 0, 20, "plain"), ("V1", 20, 20, "plain"), ("V2", 5, 10, "ramp"), ("V1", 100, 10, "sung")],
    size=(192, 108))
  edit(project, lambda cut: edits.placeShot(cut, "V1", 40, 10, edits.newTake("a", None, Fraction(0), False, "scene"),
    Fraction(1), "place", "track"))
  edit(project, lambda cut: edits.slipShot(cut, 2, None, Fraction(1)))
  edit(project, lambda cut: edits.setTransition(cut, 2, "crossfade", 4, "centred", "linear", None, None, None, None))
  edit(project, lambda cut: edits.addTake(cut, 1, edits.newTake("b", "plain", Fraction(1, 2), False)))
  keyed(project, "main", "opacity", [(0, "0", "linear"), (9, "1", "linear")], shot=3)
  keyed(project, "main", "scale", [(0, "1", "linear"), (9, "1.5", "linear")], shot=3)
  edit(project, lambda cut: edits.setMask(cut, 3, None, edits.newMask("ellipse", "add", False, None, Fraction(4),
    [Fraction(96), Fraction(54)], [Fraction(120), Fraction(80)], None, None, None, None, None)))
  edit(project, lambda cut: edits.setLook(cut, 3, None, "vignette", {}, False))
  edit(project, lambda cut: edits.setOutput(cut, "square", None, None, 108, 108, {}, None, None))
  edit(project, lambda cut: edits.setReframe(cut, 3, "square", [Fraction(96), Fraction(54)], None))
  edit(project, lambda cut: edits.addTrack(edits.addTrack(cut, "T1"), "A1", "sound"))
  textStyles.setStyle(project, "spare", {"colour": "#FFFFFF"})
  edit(project, lambda cut: edits.setColour(cut, 2, None, {"exposure": Fraction(1, 2)}, {}, None, False))
  colourGrades.setGrade(project, "spare", loadTimeline(project, "main").located(2)[1].colour)
  edit(project, lambda cut: edits.placeTitle(cut, "T1", 70, 10, edits.titleWith(cut, "A title", None,
    {"size": Fraction(16)}), 2, 2))
  edit(project, lambda cut: edits.placeShot(cut, "A1", 0, 20, edits.newTake("a", "sung", Fraction(0), False), Fraction(1),
    "place", "track"))
  edit(project, lambda cut: edits.placeLyrics(cut, "T1", [(1, 30, 60, "a line")], lambda text, number: edits.titleWith(
    cut, text, None, {"size": Fraction(8)}, lyricLine=number), 0, 0, 0, 0, []))
  moving = movingMedia.movingProject(project, square=movingMedia.squareFrames(20),
    drawn=[numpy.where(squareMask(frame), 255, 0).astype(numpy.uint8) for frame in range(20)])
  for name, path in moving.items():
    sourceLibrary.logSource(tools, roots, project, path, name, False)
  context = ProjectContext(tools, roots, project)
  sourceMotion.trackMotion(context, "square", "mark", "point", 5, [Fraction(str(round(number, 3)))
    for number in movingMedia.squarePath(5)], None, 25, "start", None, None, None, None)
  for start in (120, 140):
    edit(project, lambda cut: edits.placeShot(cut, "V1", start, 20, edits.newTake("a", "square", Fraction(0), False),
      Fraction(1), "place", "track"))
  edit(project, lambda cut: shotStabilizing.stabilized(Layers(context, cut), cut, 10, {}, None, None, False))


def tearDownModule():
  template.cleanup()


def calls(project, spare):
  """{tool: [arguments of a call that works]}: for each tool, calls that between them give every one of its
  arguments."""
  media = lambda name: os.path.join(project, "media", name)
  curve = {"value": "opacity", "shot": 3}
  return {
    "listMediaRoots": [{}],
    "setMediaRoot": [{"name": "extra", "folder": spare}],
    "createProject": [{"projectFolder": os.path.join(spare, "another")}],
    "logSource": [{"file": media("plain.mp4"), "name": "again", "replace": False, "videoStream": 0, "audioStream": 1,
      "fieldOrder": "progressive"},
      {"file": media("ramp.png"), "name": "ramp", "replace": True}],
    "annotateSource": [{"name": "plain", "description": "a walk", "tags": ["exterior"],
      "usableRanges": [{"start": "0", "end": "1", "note": "clean"}]}],
    "listSources": [{"search": "pl"}],
    "analyseSource": [{"source": "plain", "blackLevel": 32, "blackShare": "98", "frozenDifference": "0.1",
      "minimumFrozenFrames": 3, "spikeRatio": "4", "spikeFloor": "2", "shotChangeScore": "10"}],
    "trackMotion": [{"source": "square", "motion": "again", "frame": 5, "point": ["61.25", "89.5"], "size": 25,
      "against": "previous", "errorLimit": "1", "leastConfidence": "0.5", "firstFrame": 2, "lastFrame": 9, "tiles": 3,
      "tileWidth": 96}, {"source": "square", "motion": "card", "frame": 0, "corners": [["34", "54"], ["66", "54"],
      ["66", "86"], ["34", "86"]], "lastFrame": 6}, {"source": "square", "motion": "mark", "remove": True},
      {"source": "square"}],
    "segmentSource": [{"source": "square", "matte": "drawn", "firstFrame": 2, "lastFrame": 9, "tiles": 2, "tileWidth": 96},
      *([{"source": "square", "matte": "cut", "frame": 5, "points": [["61", "89"]], "excluded": [["5", "5"]],
      "box": ["40", "68", "44", "44"], "firstFrame": 4, "lastFrame": 7, "model": "tiny", "replace": False, "tiles": 2,
      "tileWidth": 96}] if modelInstalled else [])],
    "grabSourceFrame": [{"source": "plain", "frame": 3, "width": 96, "grid": 64}, {"source": "plain", "time": "0.5"}],
    "sourceContactSheet": [{"source": "plain", "columns": 2, "rows": 1, "start": "0", "end": "1", "tileWidth": 96}],
    "sourceFrameStrip": [{"source": "plain", "frame": 3, "before": 1, "after": 1, "tileWidth": 96},
      {"source": "plain", "time": "0.5", "before": 0, "after": 0, "tileWidth": 96}],
    "compareSourceFrames": [{"sources": ["plain", "sung"], "frame": 3, "columns": 2, "tileWidth": 96},
      {"sources": ["plain", "sung"], "time": "0.5", "tileWidth": 96}],
    "setSong": [{"file": os.path.join(project, "song.wav"), "replace": False, "audioStream": 0}],
    "mapSong": [{"beatsPerBar": 4, "tempo": "120", "note": "counted by ear", "confirmed": True}],
    "trackSongRange": [{"start": "2", "beatsPerBar": 4, "tempo": "120", "end": "8", "note": "counted again",
      "confirmed": False}],
    "setSongBars": [{"bars": [{"start": "0.5", "beatsPerBar": 4}], "note": "bars by ear", "confirmed": True}],
    "setSongSections": [{"sections": [{"name": "intro", "start": "0", "end": "4"}]}],
    "setSongLyrics": [{"lyrics": [{"start": "1", "end": "2", "text": "a line"}]}],
    "songStrip": [{"start": "0", "end": "6", "width": 400, "rows": 2}],
    "measureSourceSync": [{"source": "sung", "minimumStrength": "0.2", "minimumLead": "0.05"}],
    "setSourceSync": [{"source": "plain", "songOffset": "1.5"}],
    "createTimeline": [{"frameRate": "30", "width": 192, "height": 108, "songStart": 0, "timeline": "third"}],
    "copyTimeline": [{"timeline": "main", "copy": "third"}],
    "listTimelines": [{}],
    "setSongStart": [{"frame": 3, "timeline": "main"}],
    "addTrack": [{"name": "V3", "kind": "sound", "timeline": "main"}],
    "removeTrack": [{"name": "spare", "timeline": "scene"}],
    "moveTrack": [{"name": "V1", "position": 1, "timeline": "main"}],
    "setBlendMode": [{"mode": "screen", "track": "V2", "timeline": "main"}, {"mode": None, "shot": 3}],
    "setLight": [{"light": "display", "track": "V2", "timeline": "main"}, {"light": "linear", "shot": 3}, {"light": "display"}],
    "setKeyframe": [{**curve, "frame": 4, "level": "0.5", "interpolation": "bezier", "bezier": ["0.2", "0", "0.8", "1"],
      "timeline": "main"}, {"value": "opacity", "track": "V2", "frame": 4, "level": "0.5"}, {**curve, "level": "0.5"},
      {"value": "opacity", "track": "V2", "level": "0.5"},
      {"value": "songGain", "frame": 4, "level": "-3"}, {"value": "gain", "shot": 7, "level": "-3"},
      {"value": "output.square.zoom", "frame": 4, "level": "1.2"}, {"value": "reframe.square.centreX", "shot": 3, "level": "60"}],
    "removeKeyframe": [{**curve, "frame": 9, "timeline": "main"}],
    "animateFraming": [{"shot": 3, "fromFraming": ["0", "0", "192"], "toFraming": ["48", "27", "96"], "firstFrame": 0,
      "lastFrame": 9, "interpolation": "bezier", "bezier": ["0.2", "0", "0.8", "1"], "timeline": "main"}],
    "setMask": [{"shot": 3, "shape": "ellipse", "mask": 1, "centre": ["96", "54"], "size": ["60", "40"], "rotation": "10",
      "feather": "6", "inverted": True, "combine": "subtract", "space": "frame", "timeline": "main"},
      {"shot": 3, "shape": "outline", "points": [["10", "10"], ["100", "10"], ["60", "90"]], "curved": True},
      {"shot": 3, "shape": "matte", "matteShot": 4, "matteChannel": "alpha"}, {"shot": 3, "shape": "none", "mask": 1},
      {"shot": 9, "shape": "matte", "matteSource": "drawn", "matteChannel": "brightness", "inverted": False,
      "combine": "add"}],
    "patchShot": [{"shot": 4, "centre": ["96", "54"], "size": ["40", "30"], "takenFrom": ["30", "54"], "replaces": [],
      "heldFrame": 102,
      "firstFrame": 101, "lastFrame": 105, "centreAtEnd": ["80", "50"], "mirrored": True, "shape": "rectangle", "feather": "3", "rotation": "5", "track": "V2", "timeline": "main"},
      {"shot": 4, "centre": ["96", "54"], "size": ["40", "30"], "takenFrom": ["30", "54"]},
      {"shot": 9, "centre": ["60", "50"], "size": ["30", "30"], "heldFrame": 139, "motion": "mark"}],
    "setTextStyle": [{"textStyle": "captions", "font": "Consolas", "bold": True, "italic": True, "colour": "#FFEE00",
      "outline": "0.05", "outlineColour": "#000000", "shadowX": "0.05", "shadowY": "0.05", "shadowBlur": "0.1",
      "shadowOpacity": "0.5", "shadowColour": "#101010", "boxPadding": "0.2", "boxOpacity": "0.5", "boxColour": "#202020"},
      {"fontFile": media("consola.ttf")}, {"textStyle": "spare", "remove": True}],
    "setTitle": [{"track": "T1", "start": 82, "length": 6, "text": "It's a line", "textStyle": "spare", "font": "Consolas", "bold": True,
      "italic": True, "size": "12", "colour": "#FFEE00", "outline": "1", "outlineColour": "#000000", "shadowX": "1",
      "shadowY": "1", "shadowBlur": "1", "shadowOpacity": "0.5", "shadowColour": "#101010", "boxPadding": "2",
      "boxOpacity": "0.5", "boxColour": "#202020", "x": "96", "y": "54", "width": "150", "align": "left",
      "verticalAlign": "top", "fadeIn": 1, "fadeOut": 1, "timeline": "main"},
      {"shot": 6, "text": "other", "fontFile": media("consola.ttf")}, {"track": "T1", "atSongTime": "5", "length": 4, "text": "x"},
      {"shot": 6, "output": "square", "x": "54", "y": "54", "width": "100", "scale": "0.8"},
      {"shot": 6, "follow": ["colour", "outline"]}],
    "placeLyrics": [{"track": "T1", "style": {"font": "Consolas", "size": "10"}, "firstLine": 1, "lastLine": 1, "lead": 1,
      "hold": 1, "fadeIn": 1, "fadeOut": 1, "outputs": {"square": {"y": "90", "scale": "0.9"}}, "textStyle": "spare", "timeline": "main"},
      {"track": "T1", "remove": True}],
    "setSound": [{"shot": 4, "on": True, "gain": "-3", "fadeIn": 2, "fadeOut": 2, "timeline": "main"},
      {"track": "A1", "gain": "-6"}],
    "setMix": [{"songGain": "-3", "duckUnder": ["A1"], "duckBy": "9", "duckFall": 2, "duckRise": 3, "loudness": "-16",
      "truePeak": "-2", "timeline": "main"}],
    "setColour": [{"shot": 3, "exposure": "0.5", "contrast": "1.1", "saturation": "0.9", "warmth": "0.2", "tint": "0.1",
      "hue": "5", "vibrance": "0.2", "highlights": "-0.2", "shadows": "0.2", "lift": ["0.01"], "gamma": ["1.1", "1", "1"],
      "gain": ["1.05"], "smooth": True, "grade": "spare",
      "curves": {"master": [["0", "10"], ["255", "245"]], "red": None}, "lut": media("look.cube"), "reset": True,
      "timeline": "main"}, {"track": "V2", "exposure": "0.3"}, {"shot": 3, "lut": "none"}],
    "setLook": [{"shot": 3, "look": "glow", "amount": "0.8", "threshold": "0.5", "radius": "4", "blend": "add",
      "timeline": "main"}, {"track": "V2", "look": "grain", "amount": "3", "size": "2", "seed": 5},
      {"shot": 3, "look": "vignette", "softness": "0.5"}, {"shot": 3, "look": "chromaKey", "colour": "#00FF00",
      "tolerance": "0.2", "softness": "0.1", "despill": "0.5"}, {"shot": 3, "look": "chromaKey", "colourAt": ["96", "54", "8"]},
      {"shot": 3, "look": "vignette", "off": True}],
    "followMotion": [{"shot": 9, "motion": "mark", "value": "transform", "ofShot": 9, "firstFrame": 121, "lastFrame": 130,
      "timeline": "main"}],
    "mendJoin": [{"shot": 10, "drop": 0, "length": "hold", "ease": 4, "inBetweens": "none", "measure": True, "tileWidth": 160,
      "timeline": "main"}],
    "stabilizeShot": [{"shot": 9, "smoothing": 5, "shakiness": 4, "accuracy": 9, "edges": "keep", "zoom": "1",
      "firstFrame": 0, "lastFrame": 19, "tiles": 2, "tileWidth": 96, "timeline": "main"}, {"shot": 9, "measure": True},
      {"shot": 10, "off": True, "tiles": 2, "tileWidth": 96}],
    "shakeShot": [{"shot": 3, "amount": "4", "rotation": "0.5", "period": 3, "seed": 2, "firstFrame": 1, "lastFrame": 8,
      "cover": False, "timeline": "main"}, {"shot": 3}],
    "setOutput": [{"output": "tall", "shape": "vertical", "size": 108, "framing": "fit", "centre": ["96", "54"],
      "zoom": "1.5", "scaler": "lanczos", "quality": "20", "preset": "fast", "pixelFormat": "yuv422p", "soundBitrate": 128,
      "loudness": "-16", "truePeak": "-2", "timeline": "main"}, {"output": "small", "width": 128, "height": 72, "bitrate": 500},
      {"output": "square", "shot": 3, "centre": ["50", "54"], "zoom": "1.2", "centreAtEnd": ["90", "54"]},
      {"output": "square", "remove": True}],
    "setColourRange": [{"shot": 3, "at": ["40", "40"], "hue": "200", "hueWidth": "50", "saturations": ["0.1", "1"],
      "brightnesses": ["0", "0.9"], "softness": "0.1", "exposure": "0.5", "warmth": "0.1", "tint": "0.1", "turn": "10",
      "saturation": "1.2", "timeline": "main"}, {"track": "V1", "hue": "10", "saturation": "0.5"}],
    "setGrade": [{"grade": "spare", "cube": True, "timeline": "main"}, {"grade": "own", "fromShot": 2}, {}],
    "correctDrift": [{"shot": 9, "still": "ramp", "region": ["0", "0", "192", "108"], "toRegion": ["0", "0", "40", "40"],
      "method": "meanAndSpread", "measure": False, "tileWidth": 96, "timeline": "main"}, {"shot": 9, "measure": True,
      "tileWidth": 96}],
    "matchColour": [{"shot": 2, "toShot": 1, "method": "quantiles", "frames": 2, "region": ["0", "0", "96", "54"],
      "toRegion": ["0", "0", "96", "54"], "timeline": "main"}, {"shot": 2, "toShot": 1, "frame": 25, "toFrame": 5}],
    "readValueCurve": [{**curve, "firstFrame": 0, "lastFrame": 9, "timeline": "main"},
      {"value": "opacity", "track": "V2"}],
    "readShotTime": [{"shot": 1, "firstFrame": 0, "lastFrame": 9, "timeline": "main"}],
    "placeShot": [{"track": "V2", "length": 5, "source": "plain", "start": 30, "sourceIn": "0.5", "speed": "0.5",
      "mode": "overwrite", "ripple": "track", "take": "first", "timeline": "main"},
      {"track": "V2", "length": 5, "source": "sung", "atSongTime": "4", "synced": True},
      {"track": "V2", "length": 5, "nestedTimeline": "scene", "start": 30, "sourceIn": "0", "sourceOut": "0.1"},
      {"track": "V2", "length": 5, "start": 60, "adjustment": True}, {"track": "A1", "source": "sung", "start": 40},
      {"track": "V2", "colour": "#FF8000", "atSongTime": "2", "untilSongTime": "2.2"}],
    "removeShot": [{"shot": 5, "closeGap": True, "ripple": "all", "timeline": "main"}],
    "trimShot": [{"shot": 1, "edge": "end", "frames": -2, "mode": "ripple", "ripple": "all", "timeline": "main"}],
    "slipShot": [{"shot": 1, "by": "0.1", "take": "b", "timeline": "main"}],
    "slideShot": [{"shot": 5, "frames": 2, "timeline": "main"}],
    "moveShot": [{"shot": 3, "start": 75, "track": "V1", "timeline": "main"}, {"shot": 3, "atSongTime": "2"}],
    "splitShot": [{"shot": 3, "frame": 8, "timeline": "main"}],
    "setShotSpeed": [{"shot": 1, "speed": "0.5", "timeline": "main"}, {"shot": 4, "sourceOut": "1"}],
    "reverseShot": [{"shot": 4, "timeline": "main"}],
    "freezeFrame": [{"shot": 4, "frame": 103, "frames": 3, "ripple": "all", "timeline": "main"}],
    "setInBetweens": [{"shot": 4, "kind": "blend", "timeline": "main"}],
    "shiftShotsAfter": [{"frame": 100, "frames": 4, "track": "V1", "timeline": "main"}],
    "setTransition": [{"shot": 2, "kind": "lumaWipe", "frames": 4, "place": "startsAtCut", "easing": "easeIn",
      "softness": "0.5", "pattern": "across", "outgoingHandle": "hold", "timeline": "main"},
      {"shot": 2, "kind": "crossfade", "frames": 2, "place": "endsAtCut", "incomingHandle": "hold"},
      {"shot": 2, "kind": "cut"}],
    "addTake": [{"shot": 1, "take": "c", "source": "plain", "sourceIn": "1", "timeline": "main"},
      {"shot": 4, "take": "c", "source": "sung", "synced": True}, {"shot": 4, "take": "c", "nestedTimeline": "scene",
      "sourceIn": "0"}],
    "setActiveTake": [{"shot": 1, "take": "b", "timeline": "main"}],
    "markTake": [{"shot": 1, "take": "b", "rejected": True, "note": "soft", "timeline": "main"}],
    "removeTake": [{"shot": 1, "take": "b", "timeline": "main"}],
    "listShots": [{"firstFrame": 0, "lastFrame": 30, "timeline": "main"}],
    "checkTimeline": [{"firstFrame": 0, "lastFrame": 30, "only": ["gaps"], "timeline": "main"}],
    "grabCutFrame": [{"frame": 8, "width": 96, "grid": 64, "timeline": "main"}, {"time": "0.2", "width": 96},
      {"frame": 8, "region": [32, 16, 96, 64]}],
    "cutFrameStrip": [{"frame": 8, "before": 1, "after": 1, "tileWidth": 96, "step": 2, "columns": 2, "grid": 64,
      "region": [0, 0, 128, 96], "timeline": "main"},
      {"time": "0.2", "before": 0, "after": 0, "tileWidth": 96}, {"shot": 2, "step": 4, "tileWidth": 64, "output": "square"}],
    "cutPointStrip": [{"shot": 2, "frames": 1, "tileWidth": 96, "timeline": "main"}],
    "cutPointSheet": [{"firstFrame": 0, "lastFrame": 30, "frames": 1, "rows": 2, "tileWidth": 96, "timeline": "main"}],
    "cutContactSheet": [{"columns": 2, "rows": 1, "firstFrame": 0, "lastFrame": 30, "tileWidth": 96, "grid": 64,
      "track": "V1", "timeline": "main"}, {"columns": 2, "rows": 1, "tileWidth": 64, "output": "square"}],
    "cutLayerSheet": [{"frame": 8, "tileWidth": 96, "timeline": "main"}, {"time": "0.2", "tileWidth": 96}],
    "maskPicture": [{"shot": 3, "frame": 8, "tileWidth": 96, "grid": 64, "timeline": "main"},
      {"shot": 3, "time": "0.2", "tileWidth": 96}],
    "colourPicture": [{"shot": 2, "frame": 25, "tileWidth": 96, "scopes": ["waveform", "vectorscope"], "timeline": "main"},
      {"shot": 2, "time": "1", "tileWidth": 96}],
    "lookPicture": [{"shot": 3, "frame": 8, "tileWidth": 96, "region": ["10", "10", "60", "40"], "timeline": "main"},
      {"shot": 3, "time": "0.2", "tileWidth": 96}],
    "outputPicture": [{"frame": 8, "tileHeight": 64, "outputs": ["square"], "grid": 64, "timeline": "main"},
      {"time": "0.2", "tileHeight": 64}],
    "mixPicture": [{"firstFrame": 0, "lastFrame": 30, "width": 400, "timeline": "main"}],
    "titleStrip": [{"shot": 6, "frames": 2, "tileWidth": 96, "timeline": "main"},
      {"shot": 6, "frames": 2, "tileWidth": 64, "output": "square"}],
    "shotMotionStrip": [{"shot": 3, "frames": 2, "tileWidth": 96, "timeline": "main"}],
    "transitionStrip": [{"shot": 2, "columns": 3, "tileWidth": 96, "firstFrame": 18, "timeline": "main"}],
    "matchCutPicture": [{"shot": 2, "fromShot": 3, "tileWidth": 96, "timeline": "main"}],
    "nestedStrip": [{"shot": 5, "frames": 2, "tileWidth": 96, "timeline": "main"}],
    "shotTimeStrip": [{"shot": 1, "frames": 2, "tileWidth": 96, "timeline": "main"}],
    "previewCut": [{"firstFrame": 0, "lastFrame": 9, "width": 192, "timeline": "main"},
      {"firstFrame": 5, "lastFrame": 9, "width": 108, "output": "square"}],
    "renderCut": [{"firstFrame": 0, "lastFrame": 9, "timeline": "main"}, {"firstFrame": 5, "lastFrame": 9, "output": "square"}],
    "exportOTIO": [{"timeline": "main"}],
    "pruneCache": [{}]}


# The tools that write a timeline: what each of them accepted is then checked, rendered and looked at.
editing = ("setSongStart", "addTrack", "removeTrack", "moveTrack", "setBlendMode", "setLight", "setKeyframe", "removeKeyframe",
  "animateFraming", "setMask", "patchShot", "followMotion", "mendJoin", "stabilizeShot", "setTitle", "placeLyrics", "setSound", "setMix", "setColour", "setColourRange", "correctDrift", "setLook", "shakeShot", "setOutput", "matchColour", "placeShot", "removeShot", "trimShot", "slipShot", "slideShot", "moveShot",
  "splitShot", "setShotSpeed", "reverseShot", "freezeFrame", "setInBetweens", "shiftShotsAfter", "setTransition",
  "addTake", "setActiveTake", "markTake", "removeTake")


def kindsOf(schema):
  """The kinds of value an argument's schema takes."""
  return {option.get("type") for option in schema.get("anyOf", [schema])}


def wrongValues(schema):
  kinds = kindsOf(schema)
  ofOtherKinds = [value for value in wrongKinds if {str: "string", int: "integer", float: "number", list: "array",
    dict: "object"}[type(value)] not in kinds]
  return [*(wrongIntegers if "integer" in kinds else ()), *(wrongTexts if "string" in kinds else ()),
    *(wrongLists if "array" in kinds else ()), *ofOtherKinds]


class Bench:
  """A server's own place to work in: a copy of the template project, a spare folder, and this machine's settings
  in a folder of its own, so that several servers are called side by side and none sees what another wrote."""

  def __init__(self, holder, number, environment):
    self.project = os.path.join(holder, f"project{number}")
    self.spare = os.path.join(holder, f"spare{number}")
    machine = os.path.join(holder, f"machine{number}")
    os.makedirs(machine)
    self.rootsFile = os.path.join(machine, "mediaRoots.json")
    self.environment = {**environment, "mediaRootsFile": self.rootsFile, "LOCALAPPDATA": machine}
    shutil.copytree(template.name, self.project)
    self.asMade()

  def asMade(self):
    """Puts the files a tool may have written back as the template has them; the media, which is only read, and
    what was rendered stay."""
    for name in ("timelines", "sources", "motion", "song.json", "reelwright.json", "textStyles.json"):
      made, kept = os.path.join(template.name, name), os.path.join(self.project, name)
      if os.path.isdir(made):
        shutil.rmtree(kept, ignore_errors=True)
        shutil.copytree(made, kept)
      else:
        shutil.copyfile(made, kept)
    shutil.rmtree(self.spare, ignore_errors=True)
    os.makedirs(self.spare)
    with open(self.rootsFile, "w", encoding="utf-8") as rootsFile:
      json.dump({}, rootsFile)


# How many servers are called side by side, each in a project of its own. The calls of one tool's working call are
# made in a row by one of them; which server makes which is of no matter, since every call starts from the template.
benchCount = 8


class ToolSurfaceTests(ServerTestCase):
  def setUp(self):
    super().setUp()
    self.holder = tempfile.TemporaryDirectory()
    self.benches = [Bench(self.holder.name, number, self.environment) for number in range(benchCount)]

  def tearDown(self):
    self.holder.cleanup()
    super().tearDown()

  def testEveryToolSaysWhyItRefusesWhateverItsArgumentsAre(self):
    self.maxDiff = None
    failedAsGiven, unexplained, unanswered, counted, written, served, pending = [], [], [], [], [], [], []

    def explained(tool, result):
      return result is None or not result.is_error or (result.content[0].text.startswith(
        f"Error executing tool {tool}: ") and len(result.content[0].text) >= len(f"Error executing tool {tool}: ") + 10)

    async def serving(bench, work):
      parameters = StdioServerParameters(command=sys.executable, args=["-m", "reelwrightMcp"], env=bench.environment)
      with tempfile.TemporaryFile("w+") as errors:
        async with stdio_client(parameters, errors) as (readStream, writeStream),             ClientSession(readStream, writeStream) as session:
          await session.initialize()
          return await work(session)

    async def calling(bench, session):
      working = calls(bench.project, bench.spare)

      async def call(tool, arguments):
        result = None
        with anyio.move_on_after(answerSeconds):
          result = await session.call_tool(tool, arguments)
        if result is None:
          unanswered.append((tool, ascii(arguments)[:300]))
        return result

      while pending:
        tool, schema, number = pending.pop()
        given = working[tool][number]
        arguments = {**({"projectFolder": bench.project} if "projectFolder" in schema["properties"] else {}), **given}
        result = await call(tool, arguments)
        bench.asMade()
        if result is None or result.is_error:
          failedAsGiven.append((tool, given, result and result.content[0].text))
          continue
        for name, value in [(name, value) for name in schema["properties"]
            for value in wrongValues(schema["properties"][name])] + [(name, None) for name in arguments]:
          changed = {**arguments, name: value}
          if value is None:
            del changed[name]
          result = await call(tool, changed)
          counted.append(tool)
          if not explained(tool, result):
            unexplained.append((tool, name, ascii(value)[:60], result.content[0].text[:200]))
          if result is None or not result.is_error:
            # Whatever a tool accepted of the values no cut needs and wrote into a timeline, the cut can still
            # be checked and rendered, or each of those says why not.
            timeline = changed.get("timeline", "main")
            if tool in editing and timeline in ("main", "scene") and isExtreme(value):
              written.append((tool, name, shortened(value)))
              for after, more in (("checkTimeline", {}), ("previewCut", {"width": 192})):
                following = await call(after, {"projectFolder": bench.project, "timeline": timeline, **more})
                if not explained(after, following):
                  unexplained.append((tool, name, ascii(value)[:60], f"then {following.content[0].text[:200]}"))
            # A refused call leaves every file as it was; any other may have written some.
            bench.asMade()

    async def listed(session):
      return {tool.name: tool.input_schema for tool in (await session.list_tools()).tools}

    async def work():
      schemas = await serving(self.benches[0], listed)
      served.extend(sorted(schemas))
      working = calls(self.benches[0].project, self.benches[0].spare)
      # Every tool the server has is called: a tool added without a call that works fails here.
      self.assertEqual(served, sorted(working))
      pending.extend((tool, schemas[tool], number) for tool in served for number in range(len(working[tool])))
      async with anyio.create_task_group() as group:
        for bench in self.benches:
          group.start_soon(serving, bench, lambda session, bench=bench: calling(bench, session))
    anyio.run(work)
    tried = len(counted)
    self.assertEqual((failedAsGiven, unexplained, unanswered), ([], [], []))
    # How many calls were made with one argument wrong, and which of them wrote a value no cut needs into a
    # timeline, which was then checked and rendered: a time of one part in ten to the 401, which is carried exactly
    # wherever a time of its size belongs (a mask's feather and rotation, a colour's four numbers, a look's numbers
    # that may be 0, a shake's reach, a stabilizing's zoom, an output's quality, a title's numbers that may be 0 and
    # the width its lines break at, a gain and the decibels the song ducks by among them); a note and a title's text
    # of any length up to the title's 2000 characters; and a shift from a frame beyond every shot, which moves
    # nothing.
    smallest = shortened("0." + "0" * 400 + "1")
    self.assertEqual((tried, sorted(written)), (21221, sorted([*[("addTake", "sourceIn", smallest)] * 2,
      *[("markTake", "note", shortened(text)) for text in wrongTexts if isExtreme(text)],
      ("moveShot", "atSongTime", smallest), *[("patchShot", name, smallest) for name in ("feather", "rotation")] * 3,
      *[("placeShot", "sourceIn", smallest)] * 3,
      ("placeShot", "sourceOut", smallest), ("placeShot", "speed", smallest),
      *[("setColour", name, smallest) for name in ("contrast", "exposure", "highlights", "hue", "saturation", "shadows",
        "tint", "vibrance", "warmth")] * 3,
      *[("setColourRange", name, smallest) for name in ("exposure", "hue", "hueWidth", "saturation", "softness", "tint", "turn",
        "warmth")] * 2,
      *[("setKeyframe", "level", smallest)] * 7,
      *[("setLook", name, smallest) for name in ("amount", "amount", "amount", "despill", "radius", "radius", "softness",
        "softness", "threshold")], *[("setMask", "feather", smallest)] * 2, ("setMask", "rotation", smallest),
      ("setMix", "duckBy", smallest), ("setMix", "songGain", smallest), ("setOutput", "quality", smallest),
      *[("setSound", "gain", smallest)] * 2,
      ("setTitle", "atSongTime", smallest), *[("setTitle", name, smallest) for name in ("boxOpacity", "boxPadding",
        "shadowBlur", "shadowOpacity", "shadowX", "shadowY")] * 4, *[("setTitle", "outline", smallest)] * 3,
      *[("setTitle", name, smallest) for name in ("width", "x", "y")] * 5,
      *[("setTitle", "text", shortened(text)) for text in wrongTexts if isExtreme(text)] * 4,
      ("setShotSpeed", "sourceOut", smallest), ("setShotSpeed", "speed", smallest),
      ("setTransition", "softness", smallest),
      *[("shakeShot", name, smallest) for name in ("amount", "rotation")] * 2,
      *[("stabilizeShot", "zoom", smallest)] * 2,
      *[("shiftShotsAfter", "frame", shortened(number)) for number in wrongIntegers if isExtreme(number)],
      ("slipShot", "by", smallest)])))


if __name__ == "__main__":
  unittest.main()
