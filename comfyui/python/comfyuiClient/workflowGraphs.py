import collections

from comfyuiClient import toolingManifest

saveNodeClasses = ("SaveImage", "SaveImageAdvanced")
# Every other output node writes where this server does not choose: ComfyUI's output root or a folder of its own.
allowedOutputClasses = (*saveNodeClasses, "PreviewImage")


def node(classType, **inputs):
  return {"class_type": classType, "inputs": inputs}


def zImageGraph(modelFiles, prompt, width, height, seed, steps, filenamePrefix):
  return {
    "unet": node("UNETLoader", unet_name=modelFiles["zImageTurbo"], weight_dtype="default"),
    "clip": node("CLIPLoader", clip_name=modelFiles["qwen3TextEncoder"], type="lumina2", device="default"),
    "vae": node("VAELoader", vae_name=modelFiles["flux1VAE"]),
    "sampling": node("ModelSamplingAuraFlow", model=["unet", 0], shift=3.0),
    "positive": node("CLIPTextEncode", clip=["clip", 0], text=prompt),
    "negative": node("ConditioningZeroOut", conditioning=["positive", 0]),
    "latent": node("EmptySD3LatentImage", width=width, height=height, batch_size=1),
    "sampler": node("KSampler", model=["sampling", 0], seed=seed, steps=steps, cfg=1.0, sampler_name="res_multistep",
      scheduler="simple", positive=["positive", 0], negative=["negative", 0], latent_image=["latent", 0], denoise=1.0),
    "decode": node("VAEDecode", samples=["sampler", 0], vae=["vae", 0]),
    "save": node("SaveImage", images=["decode", 0], filename_prefix=filenamePrefix),
  }


def kleinGraph(modelFiles, prompt, referenceImages, width, height, seed, steps, filenamePrefix, startImage=None,
    denoise=1.0):
  """referenceImages are input-folder names (mcp/<hash>.png); each is chained into both conditionings. startImage, an
  input-folder name, makes it image to image: sampling runs only the last denoise share of the steps from it."""
  graph = {
    "unet": node("UNETLoader", unet_name=modelFiles["klein4B"], weight_dtype="default"),
    "clip": node("CLIPLoader", clip_name=modelFiles["qwen3TextEncoder"], type="flux2", device="default"),
    "vae": node("VAELoader", vae_name=modelFiles["flux2VAE"]),
    "positive0": node("CLIPTextEncode", clip=["clip", 0], text=prompt),
    "negative0": node("ConditioningZeroOut", conditioning=["positive0", 0]),
  }
  for index, referenceImage in enumerate(referenceImages):
    graph[f"load{index}"] = node("LoadImage", image=referenceImage)
    graph[f"encode{index}"] = node("VAEEncode", pixels=[f"load{index}", 0], vae=["vae", 0])
    graph[f"positive{index + 1}"] = node("ReferenceLatent", conditioning=[f"positive{index}", 0],
      latent=[f"encode{index}", 0])
    graph[f"negative{index + 1}"] = node("ReferenceLatent", conditioning=[f"negative{index}", 0],
      latent=[f"encode{index}", 0])
  lastIndex = len(referenceImages)
  if startImage is None:
    graph["latent"] = node("EmptyFlux2LatentImage", width=width, height=height, batch_size=1)
    sigmas = ["scheduler", 0]
  else:
    graph["start"] = node("LoadImage", image=startImage)
    graph["latent"] = node("VAEEncode", pixels=["start", 0], vae=["vae", 0])
    graph["denoise"] = node("SplitSigmasDenoise", sigmas=["scheduler", 0], denoise=denoise)
    sigmas = ["denoise", 1]
  return graph | {
    "scheduler": node("Flux2Scheduler", steps=steps, width=width, height=height),
    "samplerSelect": node("KSamplerSelect", sampler_name="euler"),
    "noise": node("RandomNoise", noise_seed=seed),
    "guider": node("CFGGuider", model=["unet", 0], positive=[f"positive{lastIndex}", 0],
      negative=[f"negative{lastIndex}", 0], cfg=1.0),
    "sampler": node("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["samplerSelect", 0],
      sigmas=sigmas, latent_image=["latent", 0]),
    "decode": node("VAEDecode", samples=["sampler", 0], vae=["vae", 0]),
    "save": node("SaveImage", images=["decode", 0], filename_prefix=filenamePrefix),
  }


def sdxlTextureGraph(modelFiles, prompt, negativePrompt, size, tiling, seed, steps, guidanceScale, filenamePrefix,
    startImage=None, denoise=1.0):
  """size is (width, height); tiling is both or horizontal; startImage, an input-folder name, makes it image to image."""
  width, height = size
  graph = {
    "checkpoint": node("CheckpointLoaderSimple", ckpt_name=modelFiles["sdxlBase"]),
    "tileModel": node("SeamlessTilingModel", model=["checkpoint", 0], tiling=tiling),
    "tileVAE": node("SeamlessTilingVAE", vae=["checkpoint", 2], tiling=tiling),
    "positive": node("CLIPTextEncode", clip=["checkpoint", 1], text=prompt),
    "negative": node("CLIPTextEncode", clip=["checkpoint", 1], text=negativePrompt),
  }
  if startImage is None:
    graph["latent"] = node("EmptyLatentImage", width=width, height=height, batch_size=1)
  else:
    graph["load"] = node("LoadImage", image=startImage)
    graph["latent"] = node("VAEEncode", pixels=["load", 0], vae=["tileVAE", 0])
  return graph | {
    "sampler": node("KSampler", model=["tileModel", 0], seed=seed, steps=steps, cfg=guidanceScale, sampler_name="dpmpp_2m",
      scheduler="karras", positive=["positive", 0], negative=["negative", 0], latent_image=["latent", 0],
      denoise=denoise),
    "decode": node("VAEDecode", samples=["sampler", 0], vae=["tileVAE", 0]),
    "save": node("SaveImage", images=["decode", 0], filename_prefix=filenamePrefix),
  }


def backgroundRemovalGraph(modelFiles, sourceImage, sourceSize, filenamePrefix):
  """The foreground mask as an image (red = 1 keeps), so alpha is built from it outside ComfyUI's inverted masks."""
  width, height = sourceSize
  return {
    "model": node("LoadBackgroundRemovalModel", bg_removal_name=modelFiles["birefnet"]),
    "image": node("LoadImage", image=sourceImage),
    "mask": node("RemoveBackground", bg_removal_model=["model", 0], image=["image", 0]),
    # SaveImage truncates to 8 bits; half a level added first (clamped at 1) makes it round, so 0.999 saves as 255.
    "halfLevel": node("SolidMask", value=0.5 / 255, width=width, height=height),
    "rounded": node("MaskComposite", destination=["mask", 0], source=["halfLevel", 0], x=0, y=0, operation="add"),
    "asImage": node("MaskToImage", mask=["rounded", 0]),
    "save": node("SaveImage", images=["asImage", 0], filename_prefix=filenamePrefix),
  }


def requiredNodeClasses():
  """Every node class the builders use, read off sample builds."""
  sampleFiles = collections.defaultdict(lambda: "sample.safetensors")
  graphs = [
    zImageGraph(sampleFiles, "sample", 512, 512, 0, 8, "sample"),
    kleinGraph(sampleFiles, "sample", ["sample.png"], 512, 512, 0, 4, "sample"),
    kleinGraph(sampleFiles, "sample", [], 512, 512, 0, 4, "sample", "sample.png", 0.5),
    sdxlTextureGraph(sampleFiles, "sample", "sample", (512, 512), "both", 0, 10, 6.5, "sample"),
    sdxlTextureGraph(sampleFiles, "sample", "sample", (512, 512), "both", 0, 10, 6.5, "sample", "sample.png", 0.5),
    backgroundRemovalGraph(sampleFiles, "sample.png", (512, 512), "sample"),
  ]
  return sorted({entry["class_type"] for graph in graphs for entry in graph.values()})


def modelFiles(modelPins):
  return {key: toolingManifest.fileName(pin) for key, pin in modelPins.items()}


def modelKeysOf(graph, modelPins):
  """The pinned models a graph loads: every pin whose file name is one of the graph's input values."""
  values = {value for entry in graph.values() for value in entry["inputs"].values() if isinstance(value, str)}
  return sorted(key for key, pin in modelPins.items() if toolingManifest.fileName(pin) in values)
