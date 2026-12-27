"""The blend modes a layer can be laid over the layers below it with, in the order the engine's kernel `blend` numbers
them; the README lists what each does to the level below and the layer's."""

normal = "normal"
blendModes = (normal, "add", "average", "multiply", "screen", "overlay", "hardLight", "softLight", "darken", "lighten",
  "difference", "exclusion", "subtract", "divide", "burn", "dodge", "vividLight", "linearLight", "pinLight", "hardMix",
  "reflect", "glow", "heat", "freeze", "negation", "phoenix", "extremity", "grainMerge", "grainExtract", "multiply128",
  "softDifference", "geometric", "harmonic", "hardOverlay", "and", "or", "xor")
