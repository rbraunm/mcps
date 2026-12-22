"""The blend modes a layer can be laid over the layers below it with. Each is one of the modes of ffmpeg's blend
filter that give, for every pair of 8-bit levels, exactly the whole number a stated formula gives (the README lists
the formulas, and the tests hold the filter to them over all 65536 pairs). A mode is (the filter's name for it,
whether the layer is the filter's first input): the filter's formulas are not symmetric, and each mode is fed so
that it means what its name means elsewhere. Left out are bleach and stain, whose results wrap around below 0, and
interpolate, which is worked out with a cosine in single precision."""

normal = "normal"
blendModes = {normal: None, "add": ("addition", False), "average": ("average", False), "multiply": ("multiply", False),
  "screen": ("screen", False), "overlay": ("overlay", False), "hardLight": ("hardlight", False),
  "softLight": ("softlight", False), "darken": ("darken", False), "lighten": ("lighten", False),
  "difference": ("difference", False), "exclusion": ("exclusion", False), "subtract": ("subtract", False),
  "divide": ("divide", False), "burn": ("burn", True), "dodge": ("dodge", True), "vividLight": ("vividlight", True),
  "linearLight": ("linearlight", True), "pinLight": ("pinlight", False), "hardMix": ("hardmix", False),
  "reflect": ("reflect", False), "glow": ("glow", False), "heat": ("heat", False), "freeze": ("freeze", False),
  "negation": ("negation", False), "phoenix": ("phoenix", False), "extremity": ("extremity", False),
  "grainMerge": ("grainmerge", False), "grainExtract": ("grainextract", False), "multiply128": ("multiply128", False),
  "softDifference": ("softdifference", False), "geometric": ("geometric", False), "harmonic": ("harmonic", False),
  "hardOverlay": ("hardoverlay", False), "and": ("and", False), "or": ("or", False), "xor": ("xor", False)}
