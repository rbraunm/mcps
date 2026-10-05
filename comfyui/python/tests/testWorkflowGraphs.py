"""The graph builders against literal graphs, and against ComfyUI 0.38's own /object_info for the classes they use
(tests\\fixtures\\objectInformation038.json, recorded by liveTests\\recordFixtures.py): every class exists, every input is
declared, required inputs are present, values are in range and in their options, and links carry the right types."""
import json
import unittest
from pathlib import Path

from comfyuiClient import toolingLayout, toolingManifest, workflowGraphs

objectInformation = json.loads((Path(__file__).resolve().parent / "fixtures" / "objectInformation038.json").read_text(encoding="ascii"))
manifest = toolingManifest.loadManifest(toolingLayout.manifestPath)
modelFiles = workflowGraphs.modelFiles(manifest["models"])


def inputProblem(graph, name, value, specification):
  inputType, options = specification[0], (specification[1] if len(specification) > 1 else {})
  if isinstance(value, list):
    sourceID, outputIndex = value
    sourceType = objectInformation[graph[sourceID]["class_type"]]["output"][outputIndex]
    return None if sourceType == inputType else f"{name} links {sourceType} into {inputType}"
  if isinstance(inputType, list) or inputType == "COMBO":
    choices = inputType if isinstance(inputType, list) else options["options"]
    return None if options.get("image_upload") or value in choices else f"{name} {value!r} is not an option"
  if inputType in ("INT", "FLOAT"):
    if isinstance(value, bool) or not isinstance(value, int if inputType == "INT" else (int, float)):
      return f"{name} {value!r} is not {inputType}"
    if not options.get("min", value) <= value <= options.get("max", value):
      return f"{name} {value} is outside {options.get('min')}-{options.get('max')}"
    return None
  if inputType == "STRING":
    return None if isinstance(value, str) else f"{name} {value!r} is not a string"
  if inputType == "BOOLEAN":
    return None if isinstance(value, bool) else f"{name} {value!r} is not a boolean"
  return f"{name} of type {inputType} needs a link"


def graphProblems(graph):
  problems = []
  for nodeID, entry in graph.items():
    information = objectInformation.get(entry["class_type"])
    if information is None:
      problems.append(f"{nodeID}: no class {entry['class_type']}")
      continue
    required = information["input"].get("required", {})
    declared = required | information["input"].get("optional", {})
    problems += [f"{nodeID}: required input {name} is missing" for name in required if name not in entry["inputs"]]
    for name, value in entry["inputs"].items():
      problem = inputProblem(graph, name, value, declared[name]) if name in declared else f"{name} is not an input"
      if problem is not None:
        problems.append(f"{nodeID}: {problem}")
  return problems


def kleinReferenceNodes(index):
  return {
    f"load{index}": {"class_type": "LoadImage", "inputs": {"image": f"mcp/reference{index}.png"}},
    f"encode{index}": {"class_type": "VAEEncode", "inputs": {"pixels": [f"load{index}", 0], "vae": ["vae", 0]}},
    f"positive{index + 1}": {"class_type": "ReferenceLatent", "inputs": {"conditioning": [f"positive{index}", 0],
      "latent": [f"encode{index}", 0]}},
    f"negative{index + 1}": {"class_type": "ReferenceLatent", "inputs": {"conditioning": [f"negative{index}", 0],
      "latent": [f"encode{index}", 0]}},
  }


def expectedKleinGraph(referenceCount):
  graph = {
    "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux-2-klein-4b.safetensors", "weight_dtype": "default"}},
    "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "flux2",
      "device": "default"}},
    "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
    "positive0": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": "a gold medallion"}},
    "negative0": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["positive0", 0]}},
  }
  for index in range(referenceCount):
    graph |= kleinReferenceNodes(index)
  return graph | {
    "latent": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 1024, "height": 768, "batch_size": 1}},
    "scheduler": {"class_type": "Flux2Scheduler", "inputs": {"steps": 4, "width": 1024, "height": 768}},
    "samplerSelect": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": 42}},
    "guider": {"class_type": "CFGGuider", "inputs": {"model": ["unet", 0], "positive": [f"positive{referenceCount}", 0],
      "negative": [f"negative{referenceCount}", 0], "cfg": 1.0}},
    "sampler": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["noise", 0], "guider": ["guider", 0],
      "sampler": ["samplerSelect", 0], "sigmas": ["scheduler", 0], "latent_image": ["latent", 0]}},
    "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]}},
    "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": "mcp/job/medallion-42"}},
  }


def kleinGraph(referenceCount):
  return workflowGraphs.kleinGraph(modelFiles, "a gold medallion", [f"mcp/reference{index}.png"
    for index in range(referenceCount)], 1024, 768, 42, 4, "mcp/job/medallion-42")


class WorkflowGraphsTests(unittest.TestCase):
  def testZImageGraphIsExactAndValidAgainstComfyUI(self):
    graph = workflowGraphs.zImageGraph(modelFiles, "a crystal", 832, 960, 7, 8, "mcp/job/crystal-7")
    self.assertEqual(graph, {
      "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": "z_image_turbo_bf16.safetensors",
        "weight_dtype": "default"}},
      "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "lumina2",
        "device": "default"}},
      "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
      "sampling": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["unet", 0], "shift": 3.0}},
      "positive": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": "a crystal"}},
      "negative": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["positive", 0]}},
      "latent": {"class_type": "EmptySD3LatentImage", "inputs": {"width": 832, "height": 960, "batch_size": 1}},
      "sampler": {"class_type": "KSampler", "inputs": {"model": ["sampling", 0], "seed": 7, "steps": 8, "cfg": 1.0,
        "sampler_name": "res_multistep", "scheduler": "simple", "positive": ["positive", 0], "negative": ["negative", 0],
        "latent_image": ["latent", 0], "denoise": 1.0}},
      "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]}},
      "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": "mcp/job/crystal-7"}},
    })
    self.assertEqual(graphProblems(graph), [])

  def testKleinGraphsWithNoneOneAndThreeReferencesAreExactAndValid(self):
    for referenceCount in (0, 1, 3):
      with self.subTest(referenceCount=referenceCount):
        self.assertEqual(kleinGraph(referenceCount), expectedKleinGraph(referenceCount))
        self.assertEqual(graphProblems(kleinGraph(referenceCount)), [])

  def testSDXLTextureGraphTilesTheModelAndVAEAndIsValid(self):
    graph = workflowGraphs.sdxlTextureGraph(modelFiles, "cobblestones", "seams", (1024, 1024), "both", 9, 30, 6.5,
      "mcp/job/cobble-9")
    self.assertEqual(graph, {
      "checkpoint": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
      "tileModel": {"class_type": "SeamlessTilingModel", "inputs": {"model": ["checkpoint", 0], "tiling": "both"}},
      "tileVAE": {"class_type": "SeamlessTilingVAE", "inputs": {"vae": ["checkpoint", 2], "tiling": "both"}},
      "positive": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["checkpoint", 1], "text": "cobblestones"}},
      "negative": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["checkpoint", 1], "text": "seams"}},
      "latent": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
      "sampler": {"class_type": "KSampler", "inputs": {"model": ["tileModel", 0], "seed": 9, "steps": 30, "cfg": 6.5,
        "sampler_name": "dpmpp_2m", "scheduler": "karras", "positive": ["positive", 0], "negative": ["negative", 0],
        "latent_image": ["latent", 0], "denoise": 1.0}},
      "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0], "vae": ["tileVAE", 0]}},
      "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": "mcp/job/cobble-9"}},
    })
    self.assertEqual(graphProblems(graph), [])

  def testSDXLTextureGraphFromAStartImageEncodesItThroughTheTilingVAEAndDenoisesPartWay(self):
    graph = workflowGraphs.sdxlTextureGraph(modelFiles, "a cornice", "seams", (1024, 256), "horizontal", 4, 30, 6.5,
      "mcp/job/cornice-4", "mcp/start.png", 0.6)
    self.assertEqual({nodeID: graph[nodeID] for nodeID in ("tileModel", "tileVAE", "load", "latent")}, {
      "tileModel": {"class_type": "SeamlessTilingModel", "inputs": {"model": ["checkpoint", 0], "tiling": "horizontal"}},
      "tileVAE": {"class_type": "SeamlessTilingVAE", "inputs": {"vae": ["checkpoint", 2], "tiling": "horizontal"}},
      "load": {"class_type": "LoadImage", "inputs": {"image": "mcp/start.png"}},
      "latent": {"class_type": "VAEEncode", "inputs": {"pixels": ["load", 0], "vae": ["tileVAE", 0]}},
    })
    self.assertEqual((graph["sampler"]["inputs"]["latent_image"], graph["sampler"]["inputs"]["denoise"], sorted(graph)),
      (["latent", 0], 0.6, ["checkpoint", "decode", "latent", "load", "negative", "positive", "sampler", "save",
      "tileModel", "tileVAE"]))
    self.assertEqual(graphProblems(graph), [])

  def testBackgroundRemovalGraphSavesTheMaskRaisedHalfALevelAsAnImageAndIsValid(self):
    graph = workflowGraphs.backgroundRemovalGraph(modelFiles, "mcp/source.png", (832, 960), "mcp/job/mask")
    self.assertEqual(graph, {
      "model": {"class_type": "LoadBackgroundRemovalModel", "inputs": {"bg_removal_name": "birefnet.safetensors"}},
      "image": {"class_type": "LoadImage", "inputs": {"image": "mcp/source.png"}},
      "mask": {"class_type": "RemoveBackground", "inputs": {"bg_removal_model": ["model", 0], "image": ["image", 0]}},
      "halfLevel": {"class_type": "SolidMask", "inputs": {"value": 0.5 / 255, "width": 832, "height": 960}},
      "rounded": {"class_type": "MaskComposite", "inputs": {"destination": ["mask", 0], "source": ["halfLevel", 0],
        "x": 0, "y": 0, "operation": "add"}},
      "asImage": {"class_type": "MaskToImage", "inputs": {"mask": ["rounded", 0]}},
      "save": {"class_type": "SaveImage", "inputs": {"images": ["asImage", 0], "filename_prefix": "mcp/job/mask"}},
    })
    self.assertEqual(graphProblems(graph), [])

  def testTheValidatorCatchesBadOptionsRangesLinksAndInputs(self):
    graph = workflowGraphs.zImageGraph(modelFiles, "a crystal", 832, 960, 7, 8, "mcp/job/crystal-7")
    graph["sampler"]["inputs"] |= {"sampler_name": "nope", "steps": 0, "positive": ["latent", 0], "colour": "red"}
    del graph["latent"]["inputs"]["width"]
    self.assertEqual(graphProblems(graph), [
      "latent: required input width is missing",
      "sampler: steps 0 is outside 1-10000",
      "sampler: sampler_name 'nope' is not an option",
      "sampler: positive links LATENT into CONDITIONING",
      "sampler: colour is not an input",
    ])

  def testKleinGraphFromAStartImageEncodesItAndRunsTheLastDenoiseShareOfTheSteps(self):
    graph = workflowGraphs.kleinGraph(modelFiles, "a gold medallion", ["mcp/reference0.png"], 1024, 768, 42, 4,
      "mcp/job/medallion-42", "mcp/start.png", 0.6)
    expected = expectedKleinGraph(1)
    del expected["latent"]
    expected |= {
      "start": {"class_type": "LoadImage", "inputs": {"image": "mcp/start.png"}},
      "latent": {"class_type": "VAEEncode", "inputs": {"pixels": ["start", 0], "vae": ["vae", 0]}},
      "denoise": {"class_type": "SplitSigmasDenoise", "inputs": {"sigmas": ["scheduler", 0], "denoise": 0.6}},
    }
    expected["sampler"]["inputs"]["sigmas"] = ["denoise", 1]
    self.assertEqual(graph, expected)
    self.assertEqual(graphProblems(graph), [])

  def testRequiredNodeClassesAreEveryClassTheBuildersUse(self):
    self.assertEqual(workflowGraphs.requiredNodeClasses(), ["CFGGuider", "CLIPLoader", "CLIPTextEncode",
      "CheckpointLoaderSimple", "ConditioningZeroOut", "EmptyFlux2LatentImage", "EmptyLatentImage", "EmptySD3LatentImage",
      "Flux2Scheduler", "KSampler", "KSamplerSelect", "LoadBackgroundRemovalModel", "LoadImage", "MaskComposite",
      "MaskToImage", "ModelSamplingAuraFlow", "RandomNoise", "ReferenceLatent", "RemoveBackground",
      "SamplerCustomAdvanced", "SaveImage", "SeamlessTilingModel", "SeamlessTilingVAE", "SolidMask", "SplitSigmasDenoise",
      "UNETLoader",
      "VAEDecode", "VAEEncode", "VAELoader"])

  def testModelKeysOfAGraphAreThePinsItLoads(self):
    self.assertEqual([workflowGraphs.modelKeysOf(graph, manifest["models"]) for graph in (
      workflowGraphs.zImageGraph(modelFiles, "a", 512, 512, 1, 8, "p"), kleinGraph(1),
      workflowGraphs.sdxlTextureGraph(modelFiles, "a", "b", (512, 512), "both", 1, 10, 6.5, "p"),
      workflowGraphs.backgroundRemovalGraph(modelFiles, "mcp/source.png", (64, 64), "p"))], [
      ["flux1VAE", "qwen3TextEncoder", "zImageTurbo"], ["flux2VAE", "klein4B", "qwen3TextEncoder"], ["sdxlBase"],
      ["birefnet"]])


if __name__ == "__main__":
  unittest.main()
