"""Seamless tiling for convolutional models, with circular padding only inside the patched model's and VAE's calls."""
import contextlib
import copy

import torch
import torch.nn.functional as functional

tiledCodingRefusal = "tiled VAE coding breaks seamless tiling; lower the size"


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


def circularConvForward(layer):
  paddingHeight, paddingWidth = layer.padding

  def convForward(input, weight, bias):
    padded = functional.pad(input, (paddingWidth, paddingWidth, paddingHeight, paddingHeight), mode="circular")
    return functional.conv2d(padded, weight, bias, layer.stride, 0, layer.dilation, layer.groups)
  return convForward


@contextlib.contextmanager
def circularPadding(module):
  # ComfyUI's Conv2d forward paths all end in self._conv_forward(input, weight, bias); an instance attribute of that
  # name takes over for the duration of the call only.
  layers = [layer for layer in convolutionLayers(module) if layer.padding != (0, 0)]
  for layer in layers:
    if "_conv_forward" in layer.__dict__:
      raise RuntimeError("seamless tiling is already active on this model")
  for layer in layers:
    layer._conv_forward = circularConvForward(layer)
  try:
    yield
  finally:
    for layer in layers:
      del layer._conv_forward


def refuseTiledCoding(*arguments, **keywordArguments):
  raise RuntimeError(tiledCodingRefusal)


class SeamlessTilingModel:
  @classmethod
  def INPUT_TYPES(cls):
    return {"required": {"model": ("MODEL",)}}

  RETURN_TYPES = ("MODEL",)
  FUNCTION = "apply"
  CATEGORY = "advanced/seamless"
  DESCRIPTION = "A copy of the model whose sampling wraps at the image edges, so the result tiles without a seam."

  def apply(self, model):
    diffusionModel = model.model.diffusion_model
    convolutionLayers(diffusionModel)
    patched = model.clone()
    previousWrapper = patched.model_options.get("model_function_wrapper")

    def wrapper(applyModel, arguments):
      with circularPadding(diffusionModel):
        if previousWrapper is not None:
          return previousWrapper(applyModel, arguments)
        return applyModel(arguments["input"], arguments["timestep"], **arguments["c"])
    patched.set_model_unet_function_wrapper(wrapper)
    return (patched,)


class SeamlessTilingVAE:
  @classmethod
  def INPUT_TYPES(cls):
    return {"required": {"vae": ("VAE",)}}

  RETURN_TYPES = ("VAE",)
  FUNCTION = "apply"
  CATEGORY = "advanced/seamless"
  DESCRIPTION = "A copy of the VAE that wraps at the image edges when it decodes or encodes; it refuses tiled coding."

  def apply(self, vae):
    firstStageModel = vae.first_stage_model
    convolutionLayers(firstStageModel)
    vaeClass = type(vae)
    patched = copy.copy(vae)

    # The class methods run on the copy, so their out-of-memory fallback to tiled coding reaches the refusal below:
    # tiles that each wrap on themselves would leave seams inside the image.
    def decode(*arguments, **keywordArguments):
      with circularPadding(firstStageModel):
        return vaeClass.decode(patched, *arguments, **keywordArguments)

    def encode(*arguments, **keywordArguments):
      with circularPadding(firstStageModel):
        return vaeClass.encode(patched, *arguments, **keywordArguments)
    patched.decode = decode
    patched.encode = encode
    for name in dir(vaeClass):
      if "tiled" in name and callable(getattr(vaeClass, name)):
        setattr(patched, name, refuseTiledCoding)
    return (patched,)


NODE_CLASS_MAPPINGS = {"SeamlessTilingModel": SeamlessTilingModel, "SeamlessTilingVAE": SeamlessTilingVAE}
NODE_DISPLAY_NAME_MAPPINGS = {"SeamlessTilingModel": "Seamless tiling (model)", "SeamlessTilingVAE": "Seamless tiling (VAE)"}
