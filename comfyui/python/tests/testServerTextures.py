"""The texture tools through the real server over stdio: finishTexture, deriveNormalMap, and stitchTransition on
synthetic textures in a temp folder, and generateTextures on the stub ComfyUI, whose seamless tiling graphs save
striped textures that wrap."""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy
from PIL import Image

import comfyFixtures
from comfyuiClient import imageOperations, textureOperations, textureSurfaces, workflowGraphs
from testServerTools import StagedServer, callImageTool, callTool, decodedImage, recordedSeconds, repositoryManifest
from testTextureOperations import lumaWave, periodicNoise

quantizationTolerance = 0.002
paletteMethod = "Monge-Kantorovich linear transfer of mean and covariance in CIELAB (Pitie and Kokaram 2007)"


def saveRGB(path, rgb):
  imageOperations.toImage(rgb).save(path)
  return path


def slope(height, width):
  """A grey ramp rising 0-255 across, which does not wrap across x and has no variation down y."""
  return numpy.repeat(numpy.broadcast_to(numpy.linspace(0, 1, width)[None, :], (height, width))[..., None], 3,
    axis=2).copy()


def colouredSlope(height, width, seed):
  """Coloured noise that wraps on both axes, over a ramp across x, so it tiles down y but not across x."""
  return periodicNoise(height, width, seed) * 0.3 + slope(height, width) * 0.3 * numpy.array([1.0, 0.8, 0.6]) + 0.15


def pixelsOf(path):
  with Image.open(path) as image:
    return numpy.asarray(image.convert("RGB"), dtype=numpy.float64) / 255


class ServerTextureFinishingTests(unittest.TestCase):
  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.server = StagedServer(self.folder)
    self.sourcePath = saveRGB(self.folder / "plaster.png", periodicNoise(1024, 1024, 21) * 0.5 + 0.25)

  def call(self, toolName, arguments):
    async def steps(client):
      return await callImageTool(client, toolName, arguments)
    return self.server.session(steps)

  def refusals(self, toolName, cases):
    async def steps(client):
      return [await callTool(client, toolName, arguments) for arguments in cases]
    return [text for _, text, _ in self.server.session(steps)]

  def testFinishTextureWritesAnRGBTextureAtItsTargetsAndSaysWhereEachCameFrom(self):
    destination = self.folder / "plaster_c.png"
    isError, result, (mimeType, preview), _ = self.call("finishTexture", {"source": str(self.sourcePath),
      "destination": str(destination), "surface": "wall", "brightness": 0.3, "contrast": 0.08,
      "worldUnitsPerRepeat": 16})
    if isError:
      self.fail(result)
    written = decodedImage(destination.read_bytes())
    pixels = numpy.asarray(written, dtype=numpy.float64) / 255
    wall = textureSurfaces.surfaces["wall"]["reference"]
    self.assertEqual((written.format, written.mode, written.size, written.info), ("PNG", "RGB", (256, 256), {}))
    self.assertEqual(result["targets"], {"brightness": {"value": 0.3, "source": "argument"},
      "contrast": {"value": 0.08, "source": "argument"}, "saturation": {"value": wall["saturation"],
      "source": "eqgDefault"}, "largeScaleStd": {"value": wall["largeScaleStd"], "source": "eqgDefault"}})
    self.assertEqual({key: result[key] for key in ("path", "width", "height", "bytes", "guide", "palette",
      "texelsPerUnit", "reference")}, {"path": str(destination), "width": 256, "height": 256,
      "bytes": destination.stat().st_size, "guide": [], "palette": None, "texelsPerUnit": 16.0, "reference": wall})
    self.assertEqual({key: result[key] for key in textureOperations.measureTexture(pixels)},
      textureOperations.measureTexture(pixels))
    self.assertEqual(result["featureSizeUnits"], round(16 / result["medianFrequency"], 2))
    # 8-bit rounding moves each channel up to half a level, so the measured targets hold to within a level.
    self.assertLessEqual(abs(result["brightness"] - 0.3), quantizationTolerance)
    self.assertLessEqual(abs(result["contrast"] - 0.08), quantizationTolerance)
    self.assertLessEqual(abs(result["saturation"] - wall["saturation"]), 0.005)
    self.assertLessEqual(result["largeScaleStd"], wall["largeScaleStd"] + 0.0005)
    self.assertEqual((max(result["seamRatios"]) <= 1.5, mimeType, decodedImage(preview).size), (True, "image/jpeg",
      (512, 512)))

  def testATrimFinishesAtItsAspectAndIsCheckedForSeamsOnlyAcross(self):
    # Noise that wraps over a ramp down the rows: it tiles across x but not down y.
    trimPath = saveRGB(self.folder / "beam.png", periodicNoise(256, 1024, 22) * 0.4 + 0.2 + numpy.linspace(0, 0.3,
      256)[:, None, None])
    arguments = {"source": str(trimPath), "surface": "trim", "brightness": 0.4}
    isError, result, (_, preview), _ = self.call("finishTexture", arguments | {"destination": str(self.folder /
      "beam_c.png")})
    [refused] = self.refusals("finishTexture", [arguments | {"destination": str(self.folder / "beamBoth_c.png"),
      "tiling": "both"}])
    if isError:
      self.fail(result)
    trim = textureSurfaces.surfaces["trim"]["reference"]
    self.assertEqual(((result["width"], result["height"]), result["seamRatios"][0] <= 1.5,
      result["seamRatios"][1] > 1.5, decodedImage(preview).size), ((256, 64), True, True, (768, 64)))
    self.assertEqual({name: target["value"] for name, target in result["targets"].items()}, {"brightness": 0.4,
      "contrast": trim["contrast"], "saturation": trim["saturation"], "largeScaleStd": trim["largeScaleStd"]})
    self.assertRegex(refused, r"^Error executing tool finishTexture: source " + re.escape(str(trimPath)) +
      r" does not tile \(y [0-9.]+\); finish a texture that tiles where it should$")

  def testAGuideSetsEveryTargetNotPassedAndMapsThePaletteOntoTheGuides(self):
    tint = numpy.array([0.55, 0.38, 0.22])
    guidePaths = [saveRGB(self.folder / f"qeynosWall{index}.png", periodicNoise(256, 256, 30 + index) * tint * scale
      + 0.08) for index, scale in enumerate((0.7, 0.9))]
    with Image.open(guidePaths[1]) as image:
      image.quantize(64).save(self.folder / "qeynosWallPalette.bmp")
    guidePaths.append(self.folder / "qeynosWallPalette.bmp")
    greenPath = saveRGB(self.folder / "green.png", periodicNoise(1024, 1024, 33) * numpy.array([0.2, 0.6, 0.4]) + 0.1)
    destination = self.folder / "guided_c.png"
    isError, result, _, _ = self.call("finishTexture", {"source": str(greenPath), "destination": str(destination),
      "surface": "wall", "guide": [str(path) for path in guidePaths], "contrast": 0.09})
    if isError:
      self.fail(result)
    guides = [textureOperations.readTexture(path) for path in guidePaths]
    guideTargets, guideMean, _ = textureOperations.guideStatistics(guides)
    writtenLab = textureOperations.labFromSRGB(pixelsOf(destination)).reshape(-1, 3).mean(axis=0)
    sourceLab = textureOperations.labFromSRGB(pixelsOf(greenPath)).reshape(-1, 3).mean(axis=0)
    self.assertEqual(result["targets"], {"brightness": {"value": guideTargets["brightness"], "source": "guide"},
      "contrast": {"value": 0.09, "source": "argument"}, "saturation": {"value": guideTargets["saturation"],
      "source": "guide"}, "largeScaleStd": {"value": guideTargets["largeScaleStd"], "source": "guide"}})
    self.assertEqual((result["palette"], result["guide"]), (paletteMethod, [str(path) for path in guidePaths]))
    self.assertLessEqual(abs(result["brightness"] - guideTargets["brightness"]), quantizationTolerance)
    # The targets move the transferred colours a little after the transfer, but the hue stays the guides': the green
    # source sits more than 20 units of a* away.
    self.assertEqual((abs(sourceLab[1] - guideMean[1]) > 20, abs(writtenLab[1] - guideMean[1]) < 2,
      abs(writtenLab[2] - guideMean[2]) < 2), (True, True, True))

  def testFinishTextureRefusesBadSourcesGuidesSizesAndTargetsItCannotHold(self):
    oddPath = saveRGB(self.folder / "odd.png", periodicNoise(100, 100, 40))
    smallPath = saveRGB(self.folder / "small.png", periodicNoise(256, 256, 41))
    widePath = saveRGB(self.folder / "wide.png", periodicNoise(256, 1024, 42))
    rampPath = saveRGB(self.folder / "ramp.png", colouredSlope(256, 256, 43))
    transparentPath = self.folder / "cutout.png"
    Image.new("RGBA", (64, 64), (10, 20, 30, 128)).save(transparentPath)
    destination = str(self.folder / "out_c.png")
    texts = self.refusals("finishTexture", [
      {"source": str(oddPath), "destination": destination, "surface": "ground", "brightness": 0.25},
      {"source": str(smallPath), "destination": destination, "surface": "ground", "brightness": 0.25, "width": 512},
      {"source": str(widePath), "destination": destination, "surface": "trim", "brightness": 0.25, "width": 32},
      {"source": str(smallPath), "destination": destination, "surface": "ground", "guide": [str(transparentPath)]},
      {"source": str(smallPath), "destination": destination, "surface": "ground", "brightness": 0.85, "contrast": 0.3},
      {"source": str(rampPath), "destination": destination, "surface": "ground", "brightness": 0.25},
    ])
    prefix = "Error executing tool finishTexture: "
    self.assertEqual(texts[:4], [f"{prefix}source {oddPath} is 100x100; its sides must be powers of two",
      f"{prefix}width 512 is wider than the source's 256; finishing never enlarges",
      f"{prefix}width 32 makes the 1024x256 source 32x8; both sides must be at least 16",
      f"{prefix}texture {transparentPath} has transparent pixels; textures here are opaque"])
    self.assertRegex(texts[4], r"^Error executing tool finishTexture: the targets push [0-9.]+% of channel values out "
      r"of range, over 1%; ease brightness, contrast, or saturation$")
    self.assertRegex(texts[5], r"^Error executing tool finishTexture: source " + re.escape(str(rampPath)) +
      r" does not tile \(x [0-9.]+\); finish a texture that tiles where it should$")
    self.assertFalse(Path(destination).exists())

  def testDeriveNormalMapSolvesTheTiltAndStoresDirectXGreenDown(self):
    texturePath = saveRGB(self.folder / "plaster_c.png", periodicNoise(256, 256, 50) * 0.3 + 0.3)
    wavePath = saveRGB(self.folder / "wave_c.png", lumaWave(256, 256, 0.2, True) + periodicNoise(256, 256, 51) * 0.02)
    destinations = [self.folder / "plaster_n.png", self.folder / "wave_n.png"]
    isError, result, (mimeType, preview), _ = self.call("deriveNormalMap", {"texture": str(texturePath),
      "destination": str(destinations[0])})
    # One period over 256 rows is too gentle for EQ's tilt; the direction shows at any strength.
    waveError, _, _, _ = self.call("deriveNormalMap", {"texture": str(wavePath), "destination": str(destinations[1]),
      "rmsTilt": 0.05})
    if isError or waveError:
      self.fail(result)
    written = decodedImage(destinations[0].read_bytes())
    decoded = textureOperations.decodeNormals(numpy.asarray(written))
    wave = numpy.asarray(decodedImage(destinations[1].read_bytes()))
    self.assertEqual((written.format, written.mode, written.size, written.info), ("PNG", "RGB", (256, 256), {}))
    self.assertEqual({key: result[key] for key in ("path", "width", "height", "bytes", "reference")},
      {"path": str(destinations[0]), "width": 256, "height": 256, "bytes": destinations[0].stat().st_size,
      "reference": {"strengthMedian": 7, "strengthP10P90": [2.3, 16.7], "rmsXY": [0.12, 0.14], "meanBlue": 0.989}})
    self.assertEqual((result["rmsXY"], result["meanBlue"]), ([round(float(numpy.sqrt((decoded[..., axis] ** 2).mean())),
      3) for axis in (0, 1)], round(float(decoded[..., 2].mean()), 3)))
    self.assertLessEqual(abs(float(numpy.sqrt((decoded[..., :2] ** 2).mean())) - 0.13), 1 / 255)
    # The wave climbs fastest down row 0 and falls fastest at row 128.
    self.assertEqual((int(wave[0, 5, 1]) < 128, int(wave[128, 5, 1]) > 128, max(result["seamRatios"]) <= 1.5),
      (True, True, True))
    # Two 512 px panels and an 8 px gap, scaled to 1024 px wide.
    self.assertEqual((mimeType, decodedImage(preview).size), ("image/jpeg", (1024, 508)))

  def testDeriveNormalMapRefusesATextureThatDoesNotTile(self):
    rampPath = saveRGB(self.folder / "ramp.png", slope(256, 256))
    self.assertEqual(self.refusals("deriveNormalMap", [{"texture": str(rampPath), "destination": str(self.folder /
      "ramp_n.png")}]), [f"Error executing tool deriveNormalMap: texture {rampPath} does not tile (x 255.0, y None); "
      "wrapped differences need a texture that tiles"])

  def testStitchTransitionPutsTheNeighbourAtTheBottomTheOwnTextureAtTheTopAndTilesAlongTheBorder(self):
    own = periodicNoise(256, 256, 60) * 0.3 + numpy.array([0.35, 0.3, 0.2])
    neighbor = periodicNoise(256, 256, 61) * 0.3 + numpy.array([0.1, 0.3, 0.1])
    ownPath, neighborPath = saveRGB(self.folder / "wall_c.png", own), saveRGB(self.folder / "cobble_c.png", neighbor)
    destination = self.folder / "wallFoot_c.png"
    isError, result, (mimeType, preview), _ = self.call("stitchTransition", {"ownTexture": str(ownPath),
      "neighborTexture": str(neighborPath), "destination": str(destination), "seed": 3, "worldUnitsPerRepeat": 16})
    if isError:
      self.fail(result)
    strip = numpy.asarray(decodedImage(destination.read_bytes()))
    ownPixels, neighborPixels = (numpy.asarray(decodedImage(path.read_bytes())) for path in (ownPath, neighborPath))
    mask, borderRows = textureOperations.transitionMask((256, 256), "soft", 0.5, 0.15, 0.3, 3)
    expected = numpy.asarray(imageOperations.toImage(textureOperations.stitch(ownPixels / 255, neighborPixels / 255,
      mask)))
    self.assertEqual((bool((strip[:16] == ownPixels[:16]).all()), bool((strip[-16:] == neighborPixels[-16:]).all()),
      bool((strip == expected).all())), (True, True, True))
    self.assertEqual({key: value for key, value in result.items() if key != "seamRatios"}, {"path": str(destination),
      "width": 256, "height": 256, "bytes": destination.stat().st_size} | textureOperations.stitchFacts(mask,
      borderRows) | {"reference": {"eqgRampShareMedian": 0.3, "eqgRampShareP10P90": [0.1, 0.62],
      "classicPureShare": [0.85, 0.98], "classicBorderLengthRatio": [3.3, 4.3]},
      "paintTransition": {"worldUnitsPerRepeat": 16, "width": 16.0, "widthPerRepeat": 1.0}})
    # Four 768x256 panels and three 8 px gaps, scaled to 1024 px tall.
    self.assertEqual((result["seamRatios"][0] <= 1.5, mimeType, decodedImage(preview).size), (True, "image/jpeg",
      (750, 1024)))

  def testStitchTransitionRefusesMismatchedSizesABandPastThePureEdgesAndATextureThatDoesNotTile(self):
    ownPath = saveRGB(self.folder / "wall_c.png", periodicNoise(256, 256, 62))
    smallPath = saveRGB(self.folder / "small_c.png", periodicNoise(128, 128, 63))
    rampPath = saveRGB(self.folder / "ramp_c.png", slope(256, 256))
    destination = str(self.folder / "strip_c.png")
    pair = {"ownTexture": str(ownPath), "neighborTexture": str(ownPath), "destination": destination}
    prefix = "Error executing tool stitchTransition: "
    self.assertEqual(self.refusals("stitchTransition", [
      pair | {"neighborTexture": str(smallPath)},
      pair | {"boundary": 0.3, "wander": 0.25},
      pair | {"boundary": 0.3, "wander": 0.25, "style": "hard"},
      pair | {"neighborTexture": str(rampPath)},
    ]), [
      f"{prefix}ownTexture is 256x256 and neighborTexture 128x128; finish both at the same size, since the stitch is "
        "pixel for pixel",
      f"{prefix}boundary 0.3 with wander 0.25 and ramp 0.3 puts the border band at -0.100-0.700 of the height; it must "
        "stay within 0.0625-0.9375",
      f"{prefix}boundary 0.3 with wander 0.25 puts the border band at 0.046-0.554 of the height; it must stay within "
        "0.0625-0.9375",
      f"{prefix}neighborTexture {rampPath} does not tile across x (x 255.0); the strip tiles along the border only if "
        "both do",
    ])
    self.assertFalse(Path(destination).exists())


class ServerGenerateTexturesTests(unittest.TestCase):
  """generateTextures on the stub ComfyUI in a fake portable with a current machine profile and sdxlBase installed."""

  @classmethod
  def setUpClass(cls):
    comfyFixtures.requireNoComfyUIRunning()

  def setUp(self):
    self.folder = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.folder)
    self.server = StagedServer(self.folder)
    comfyFixtures.buildPortableTree(self.server.comfyuiRoot, "0.38.0")
    for name in ("custom_nodes", "input", "output"):
      (self.server.layout.comfyuiFolder / name).mkdir()

  def installSDXL(self, mode="ready"):
    sources = self.folder / "sources"
    sources.mkdir()
    modelPins = {key: comfyFixtures.buildModelPin(sources, pin["url"].rsplit("/", 1)[1], key.encode("ascii") * 10,
      pin["folder"]) for key, pin in repositoryManifest["models"].items()}
    self.server.writeManifest(repositoryManifest["comfyui"], modelPins)
    self.server.writeMachineProfile(modelPins)
    fileName = modelPins["sdxlBase"]["url"].rsplit("/", 1)[1]
    shutil.copyfile(sources / fileName, self.server.layout.modelsFolder / "checkpoints" / fileName)
    comfyFixtures.installStubComfyUI(self.server.layout, mode, {"checkpoints": [fileName]})
    return workflowGraphs.modelFiles(modelPins), modelPins

  def generate(self, arguments):
    async def steps(client):
      return await callImageTool(client, "generateTextures", arguments)
    return self.server.session(steps)

  def testEachPromptAndVariantQueuesTheTiledGraphAndIsMeasuredAtTheFinishedSize(self):
    files, modelPins = self.installSDXL()
    isError, result, (mimeType, sheet), progress = self.generate({"surface": "ground", "prompts": [{"label": "cobble",
      "prompt": "  mossy cobblestones  "}], "variants": 2, "seed": 5, "worldUnitsPerRepeat": 16})
    if isError:
      self.fail(result)
    ground = textureSurfaces.surfaces["ground"]
    jobFolder = self.server.layout.jobsFolder / result["job"]
    queued = comfyFixtures.stubPrompts(self.server.layout)
    self.assertEqual([body["prompt"] for body in queued], [workflowGraphs.sdxlTextureGraph(files, ground["prefix"] +
      "mossy cobblestones", ground["negativePrompt"], (1024, 1024), "both", seed, 30, 6.5,
      f"mcp/{result['job']}/cobble-{seed}") for seed in (5, 6)])
    self.assertEqual(progress, [(0, None, "starting ComfyUI 0.38.0")] + [(0, 2, f"cobble seed {seed} queued "
      f"({index} of 2)") for index, seed in enumerate((5, 6), 1)] + [(index, 2, f"cobble seed {seed} done in "
      f"{recordedSeconds} s ({index} of 2)") for index, seed in enumerate((5, 6), 1)])
    self.assertEqual({key: value for key, value in result.items() if key not in ("seconds", "images")}, {
      "job": result["job"], "folder": str(jobFolder), "surface": "ground", "tiling": "both", "size": [1024, 1024],
      "finishedSize": [256, 256], "reference": ground["reference"]})
    self.assertEqual([{key: value for key, value in image.items() if key not in ("seamRatios", "finished")}
      for image in result["images"]], [{"label": "cobble", "seed": seed, "path": str(jobFolder /
      f"cobble-{seed}_00001_.png"), "width": 1024, "height": 1024, "seconds": recordedSeconds, "startImage": None,
      "likeness": None} for seed in (5, 6)])
    for image in result["images"]:
      finished = image["finished"]
      # Stripes of luma 128 tinted (1, 0.8, 0.6) average 0.299 + 0.587 * 0.8 + 0.114 * 0.6 of 128/255.
      self.assertEqual((max(image["seamRatios"]) <= 1.5, finished["brightness"], finished["texelsPerUnit"],
        finished["featureSizeUnits"], sorted(finished)), (True, 0.42, 16.0, round(16 / finished["medianFrequency"], 2),
        ["brightness", "contrast", "featureSizeUnits", "largeScaleStd", "medianFrequency", "octaveShares",
        "saturation", "texelsPerUnit"]))
    self.assertEqual(json.loads((jobFolder / "job.json").read_text(encoding="utf-8"))["arguments"], {
      "surface": "ground", "prompts": [{"label": "cobble", "prompt": "mossy cobblestones", "startImage": None,
      "likeness": None}], "variants": 2, "seed": 5, "tiling": "both", "size": [1024, 1024], "steps": 30, "cfg": 6.5,
      "negativePrompt": ground["negativePrompt"], "worldUnitsPerRepeat": 16})
    self.assertEqual((mimeType, decodedImage(sheet).size, (jobFolder / "sheet.jpg").read_bytes() == sheet),
      ("image/jpeg", (1024, 532), True))

  def testAStartImageIsWrapResizedStagedAndEncodedForATrimThatTilesAcrossOnly(self):
    files, _ = self.installSDXL()
    startPath = saveRGB(self.folder / "cornice.png", lumaWave(64, 256, 0.2, False) * numpy.linspace(0.7, 1, 64)[:, None,
      None])
    isError, result, _, _ = self.generate({"surface": "trim", "prompts": [{"label": "cornice", "prompt": "a carved "
      "cornice", "startImage": str(startPath), "likeness": 0.3}], "variants": 1, "seed": 9})
    if isError:
      self.fail(result)
    trim = textureSurfaces.surfaces["trim"]
    [stagedPath] = list(self.server.layout.stagedInputFolder.iterdir())
    [queued] = comfyFixtures.stubPrompts(self.server.layout)
    expectedStart = numpy.asarray(imageOperations.toImage(textureOperations.wrapResize(textureOperations.readTexture(
      startPath), (1024, 256), "horizontal")))
    with Image.open(stagedPath) as staged:
      stagedPixels = numpy.asarray(staged)
    [image] = result["images"]
    self.assertEqual((stagedPixels.shape, bool((stagedPixels == expectedStart).all())), ((256, 1024, 3), True))
    self.assertEqual(queued["prompt"], workflowGraphs.sdxlTextureGraph(files, trim["prefix"] + "a carved cornice",
      trim["negativePrompt"], (1024, 256), "horizontal", 9, 30, 6.5, f"mcp/{result['job']}/cornice-9",
      f"mcp/{stagedPath.name}", 0.7))
    self.assertEqual((result["tiling"], result["size"], result["finishedSize"], image["startImage"], image["likeness"],
      image["seamRatios"][0] <= 1.5, image["seamRatios"][1] > 1.5), ("horizontal", [1024, 256], [256, 64],
      str(startPath), 0.3, True, True))

  def testATextureThatDoesNotTileFailsTheCallNamingItAndKeepsItsFiles(self):
    self.installSDXL("seamedTextures")
    isError, text, _, _ = self.generate({"surface": "ground", "prompts": [{"label": "cobble", "prompt": "cobblestones"}],
      "variants": 1, "seed": 5})
    [jobFolder] = list(self.server.layout.jobsFolder.iterdir())
    self.assertEqual(isError, True)
    self.assertRegex(text, r"^Error executing tool generateTextures: seamless tiling failed, seam ratios over 1\.5: "
      r"cobble seed 5 \(x [0-9.]+\); the job's files are in " + re.escape(str(jobFolder)) + "$")
    self.assertEqual(sorted(path.name for path in jobFolder.iterdir()), ["cobble-5_00001_.png", "job.json"])

  def testStartImagesOfTheWrongAspectOrThatDoNotTileAreRefusedBeforeComfyUIStarts(self):
    self.installSDXL()
    squarePath = saveRGB(self.folder / "square.png", periodicNoise(256, 256, 70))
    rampPath = saveRGB(self.folder / "ramp.png", slope(256, 256))

    async def steps(client):
      return [await callTool(client, "generateTextures", {"surface": surface, "prompts": [{"label": "wall",
        "prompt": "plaster", "startImage": str(path)}]}) for surface, path in (("trim", squarePath),
        ("wall", rampPath))]

    prefix = "Error executing tool generateTextures: "
    self.assertEqual(self.server.session(steps), [
      (True, f"{prefix}startImage {squarePath} is 256x256; it must have the generation's 1024x256 aspect", []),
      (True, f"{prefix}startImage {rampPath} does not tile (x 255.0, y None); a start image must tile where the texture "
        "tiles", [])])
    self.assertEqual(self.server.layout.jobsFolder.exists(), False)


if __name__ == "__main__":
  unittest.main()
