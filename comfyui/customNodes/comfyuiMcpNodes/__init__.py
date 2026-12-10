"""Seamless tiling for convolutional models, with circular padding only inside the patched model's and VAE's calls: on
both axes, or (tiling horizontal) across x only, with zero padding down y."""
import contextlib
import copy

import torch
import torch.nn.functional as functional
from comfy.ldm.modules.diffusionmodules.model import Downsample

tiledCodingRefusal = "tiled VAE coding breaks seamless tiling; lower the size"
activeRefusal = "seamless tiling is already active on this model"
tilingModes = ["both", "horizontal"]


def convolutionLayers(module):
  layers = [layer for layer in module.modules() if isinstance(layer, torch.nn.Conv2d)]
  if not layers:
    raise ValueError("no Conv2d layers found; seamless tiling only works on convolutional models")
  for layer in layers:
    padding = layer.padding
    if layer.padding_mode != "zeros" or not (isinstance(padding, tuple) and len(padding) == 2
        and all(isinstance(side, int) for side in padding)):
      raise ValueError(f"a Conv2d with padding {padding!r} and padding_mode {layer.padding_mode!r} cannot be made circular")
  return layers


def downsampleLayers(module):
  """The VAE encoder's downsamplers, which pad right and bottom with zeros themselves before an unpadded Conv2d."""
  layers = [layer for layer in module.modules() if isinstance(layer, Downsample) and layer.with_conv]
  for layer in layers:
    if not isinstance(layer.conv, torch.nn.Conv2d) or layer.conv.padding != (0, 0):
      raise ValueError(f"a Downsample around {type(layer.conv).__name__} with padding {layer.conv.padding!r} cannot be made "
        "circular")
  return layers


def wrappedPadding(input, left, right, top, bottom, tiling):
  """Pad circularly on both axes, or circularly across x and with zeros down y for tiling horizontal."""
  if tiling == "both":
    return functional.pad(input, (left, right, top, bottom), mode="circular")
  return functional.pad(functional.pad(input, (left, right, 0, 0), mode="circular"), (0, 0, top, bottom))


def circularConvolutionForward(layer, tiling):
  paddingHeight, paddingWidth = layer.padding

  def convolutionForward(input, weight, bias):
    padded = wrappedPadding(input, paddingWidth, paddingWidth, paddingHeight, paddingHeight, tiling)
    return functional.conv2d(padded, weight, bias, layer.stride, 0, layer.dilation, layer.groups)
  return convolutionForward


def circularDownsampleForward(layer, tiling):
  def downsampleForward(input, conv_carry_in=None, conv_carry_out=None):
    if input.ndim != 4:
      raise RuntimeError(f"seamless tiling encodes images only, not {input.ndim}-dimensional input")
    return layer.conv(wrappedPadding(input, 0, 1, 0, 1, tiling))
  return downsampleForward


@contextlib.contextmanager
def instanceOverrides(overrides):
  """Set (module, attribute name, function) instance attributes for the duration of a call only."""
  for module, name, _ in overrides:
    if name in module.__dict__:
      raise RuntimeError(activeRefusal)
  for module, name, function in overrides:
    setattr(module, name, function)
  try:
    yield
  finally:
    for module, name, _ in overrides:
      delattr(module, name)


def requireTiling(tiling):
  if tiling not in tilingModes:
    raise ValueError(f"tiling {tiling!r} must be one of {tilingModes}")


def circularPadding(module, tiling):
  # ComfyUI's Conv2d forward paths all end in self._conv_forward(input, weight, bias), and Downsample.forward is what
  # pads before its unpadded Conv2d; an instance attribute of either name takes over from the class's method.
  overrides = [(layer, "_conv_forward", circularConvolutionForward(layer, tiling)) for layer in convolutionLayers(module)
    if layer.padding != (0, 0)]
  overrides += [(layer, "forward", circularDownsampleForward(layer, tiling)) for layer in downsampleLayers(module)]
  return instanceOverrides(overrides)


def refuseTiledCoding(*arguments, **keywordArguments):
  raise RuntimeError(tiledCodingRefusal)


class SeamlessTilingModel:
  @classmethod
  def INPUT_TYPES(cls):
    return {"required": {"model": ("MODEL",), "tiling": (tilingModes, {"default": "both"})}}

  RETURN_TYPES = ("MODEL",)
  FUNCTION = "apply"
  CATEGORY = "advanced/seamless"
  DESCRIPTION = ("A copy of the model whose sampling wraps at the image edges (both axes, or across x only), so the "
    "result tiles without a seam.")

  def apply(self, model, tiling):
    requireTiling(tiling)
    diffusionModel = model.model.diffusion_model
    convolutionLayers(diffusionModel)
    downsampleLayers(diffusionModel)
    patched = model.clone()
    previousWrapper = patched.model_options.get("model_function_wrapper")

    def wrapper(applyModel, arguments):
      with circularPadding(diffusionModel, tiling):
        if previousWrapper is not None:
          return previousWrapper(applyModel, arguments)
        return applyModel(arguments["input"], arguments["timestep"], **arguments["c"])
    patched.set_model_unet_function_wrapper(wrapper)
    return (patched,)


class SeamlessTilingVAE:
  @classmethod
  def INPUT_TYPES(cls):
    return {"required": {"vae": ("VAE",), "tiling": (tilingModes, {"default": "both"})}}

  RETURN_TYPES = ("VAE",)
  FUNCTION = "apply"
  CATEGORY = "advanced/seamless"
  DESCRIPTION = ("A copy of the VAE that wraps at the image edges (both axes, or across x only) when it decodes or "
    "encodes; it refuses tiled coding.")

  def apply(self, vae, tiling):
    requireTiling(tiling)
    firstStageModel = vae.first_stage_model
    convolutionLayers(firstStageModel)
    downsampleLayers(firstStageModel)
    vaeClass = type(vae)
    patched = copy.copy(vae)

    # The class methods run on the copy, so their out-of-memory fallback to tiled coding reaches the refusal below:
    # tiles that each wrap on themselves would leave seams inside the image.
    def decode(*arguments, **keywordArguments):
      with circularPadding(firstStageModel, tiling):
        return vaeClass.decode(patched, *arguments, **keywordArguments)

    def encode(*arguments, **keywordArguments):
      with circularPadding(firstStageModel, tiling):
        return vaeClass.encode(patched, *arguments, **keywordArguments)
    patched.decode = decode
    patched.encode = encode
    for name in dir(vaeClass):
      if "tiled" in name and callable(getattr(vaeClass, name)):
        setattr(patched, name, refuseTiledCoding)
    return (patched,)


NODE_CLASS_MAPPINGS = {"SeamlessTilingModel": SeamlessTilingModel, "SeamlessTilingVAE": SeamlessTilingVAE}
NODE_DISPLAY_NAME_MAPPINGS = {"SeamlessTilingModel": "Seamless tiling (model)", "SeamlessTilingVAE": "Seamless tiling (VAE)"}
