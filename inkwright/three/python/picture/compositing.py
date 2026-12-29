import math
import bpy
from common.paints import linearFromHex
from . import celLook, inkLines
from .nodeGraphs import Graph, drive

treeName = "picture.finish"
flareSlots = 4
partStep = 0.012
partBorder = 0.04
edgePixels = 2.6
# As a share of white in the paints' own scale: between the third skin tone and the near black.
blackPaint = 0.1
# In the same scale: between every lit skin and its first shade.
litSkin = 0.46
thinnestEdge = 1.8
lightAmounts = ("Saturation", "Evenness", "Red", "Green", "Blue")
contourInside = 0.7
# In metres: how far behind the skin beside it hair may lie and still count as growing on it.
hairOnSkin = 0.05


def setUp(scene, control, lightData):
  """The finishing of a frame: figures cut into two tones, bloom from real lights, ink lines, light edge, stars of light, the drained grade, film grain."""
  group = bpy.data.node_groups.get(treeName) or bpy.data.node_groups.new(treeName, "CompositorNodeTree")
  group.nodes.clear()
  group.interface.clear()
  group.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
  scene.compositing_node_group = group
  scene.render.use_compositing = True
  scene.render.compositor_device = "GPU"
  graph = Graph(group)
  layers = graph.node("CompositorNodeRLayers")
  layers.scene = scene
  # A line, a cleaned shadow edge and a light edge are sized for a picture 960 wide; the frame's aim says how much larger this one is.
  size = graph.value("pictureSize", 1.0)
  figure = Figure(graph, layers, size)
  people = inLight(graph, twoTones(graph, layers, figure, lightData["key"], size), figure)
  place = graph.vectorMath("SCALE", graph.vectorMath("SUBTRACT", layers.outputs["Image"], layers.outputs["roughCut"]), scale=graph.value("placeBrightness", 1.0))
  plate = graph.node("CompositorNodeImage", name="plate")
  shown = graph.math("MULTIPLY", graph.math("SUBTRACT", 1.0, figure.covered), graph.value("plateShown", 0.0))
  # Contrast above one sinks the dark stones into black and leaves what is lit.
  grey = graph.math("MAXIMUM", graph.vectorMath("DOT_PRODUCT", plate.outputs["Image"], (0.3, 0.59, 0.11)), 0.00001)
  sunk = graph.math("POWER", graph.math("DIVIDE", grey, graph.value("plateMiddle", 0.05)), graph.math("SUBTRACT", graph.value("plateContrast", 1.0), 1.0))
  sunk = graph.math("MULTIPLY", graph.math("MINIMUM", sunk, 2.0), shown)
  sparks = graph.math("GREATER_THAN", graph.vectorMath("DOT_PRODUCT", place, (0.3, 0.59, 0.11)), lightData["bloom"]["threshold"])
  sparks = graph.math("MAXIMUM", dilated(graph, sparks, graph.math("MULTIPLY", size, 5.0)), figure.besideSpark)
  tint = graph.combine(*(graph.value(f"plate{name}", 1.0) for name in ("Red", "Green", "Blue")))
  place = graph.vectorMath("ADD", place, graph.vectorMath("SCALE", graph.vectorMath("MULTIPLY", plate.outputs["Image"], tint), scale=sunk))
  image = graph.vectorMath("ADD", place, people)
  graph.value("perspective", 1.0)
  graph.value("focal", 1.0)
  image = lightEdge(graph, image, figure, lightData["edge"], lightData["ink"], size)
  image = inked(graph, image, figure, sparks, lightData["ink"], size)
  image = drained(graph, group, control, image, figure.covered, lightData["drained"])
  image = graph.mixColor(graph.math("MULTIPLY", figure.spark, 1.5, clamp=True), image, (3.0, 2.9, 2.8, 1.0))
  image = burning(graph, image, figure, lightData["bloom"], size)
  for slot in range(flareSlots):
    image = flare(graph, image, slot, lightData["flare"], figure)
  # The darkest a print gets is not black: everything lies on that ground.
  ground = graph.value("blackest", 0.0)
  image = graph.mixColor(1.0, image, graph.combine(ground, ground, ground), blend="SCREEN")
  image = papered(graph, image, figure, lightData["paper"], size)
  image = grained(graph, image, lightData["grain"], size)
  output = graph.node("NodeGroupOutput")
  graph.feed(output.inputs[0], image)


class Figure:
  """What the figures' materials wrote, evened for pixels a figure covers only partly."""

  def __init__(self, graph, layers, size):
    self.covered, near, inner = graph.separate(layers.outputs["figure"])
    share = graph.math("DIVIDE", 1.0, graph.math("MAXIMUM", self.covered, 0.004))
    self.near = near
    self.inner = graph.math("MULTIPLY", inner, share)
    form = graph.separate(graph.vectorMath("SCALE", layers.outputs["form"], scale=share))
    self.above, self.fold, self.part = form
    self.size = size
    self.isSkin = graph.math("GREATER_THAN", graph.math("MULTIPLY", layers.outputs["isSkin"], share), 0.5)
    self.isLocks = graph.math("COMPARE", self.inner, 0.0, 0.3)
    # Told in tenths of a millimetre, for the half precision of a pass.
    self.contour = graph.math("MULTIPLY", layers.outputs["contour"], 10000.0)
    self.spark = layers.outputs["spark"]
    # Near a spark nothing is drawn round the hole it makes in what lies behind it.
    self.besideSpark = dilated(graph, graph.math("GREATER_THAN", self.spark, 0.01), graph.math("MULTIPLY", size, 3.0))
    self.bare = layers.outputs["bare"]
    self.edgeLight = graph.math("MULTIPLY", layers.outputs["edgeLight"], share)
    self.nearHere = graph.math("MULTIPLY", near, share)
    self.border = graph.math("MAXIMUM", besideStep(graph, self.part, (1.0, 0.0)), besideStep(graph, self.part, (0.0, 1.0)))
    self.meeting = graph.math("GREATER_THAN", filtered(graph, self.part, "Sobel"), partBorder)


def besideStep(graph, value, offset):
  """Where the value changes from a pixel to its neighbour: a line one or two pixels wide, the thinnest there is."""
  neighbour = graph.node("CompositorNodeDisplace")
  graph.feed(neighbour.inputs["Image"], value)
  neighbour.inputs["Displacement"].default_value = offset
  for side in ("Extension X", "Extension Y"):
    neighbour.inputs[side].default_value = "Extend"
  change = graph.math("ABSOLUTE", graph.math("SUBTRACT", graph.math("ADD", neighbour.outputs[0], 0.0), value))
  return graph.math("GREATER_THAN", change, partBorder)


def twoTones(graph, layers, figure, keyData, size):
  """Cuts the light into lit and shade: evened a little inside each paint, minus the drawn folds, cut hard, then specks taken out and the edge drawn clean by asking each pixel's neighbours."""
  evened = sameParts(graph, figure.above, figure, graph.math("MULTIPLY", size, keyData["evening"]))
  lit = graph.math("GREATER_THAN", graph.math("SUBTRACT", evened, figure.fold), 0.0)
  asked = sameParts(graph, lit, figure, graph.math("MULTIPLY", size, keyData["cleaning"]))
  steepness = graph.math("MULTIPLY", size, keyData["cleaning"] * 1.2)
  tone = graph.math("ADD", graph.math("MULTIPLY", graph.math("SUBTRACT", asked, 0.5), steepness), 0.5, clamp=True)
  clean = graph.mixColor(tone, layers.outputs["shadePaint"], layers.outputs["litPaint"])
  asFound = graph.math("MAXIMUM", figure.meeting, graph.math("GREATER_THAN", layers.outputs["asDrawn"], 0.01))
  return graph.mixColor(asFound, clean, layers.outputs["roughCut"])


def inLight(graph, people, figure):
  """The people's colours as the scene's light leaves them: less colour, more or less even, darker, tinted, by amounts the frame's aim sets; hair and skin have their own, skin's darker tones may have others, and it may pale across the picture. Worked on in the paints' own scale, so that it is as even as mixing paint."""
  bare = graph.vectorMath("SCALE", people, scale=graph.math("DIVIDE", 1.0, graph.math("MAXIMUM", figure.covered, 0.004)))
  paint = graph.vectorMath("POWER", bare, (1.0 / 2.2,) * 3)
  grey = graph.vectorMath("DOT_PRODUCT", paint, (0.3, 0.59, 0.11))
  # Skin's darker tones have amounts of their own: a lamp's colour that suits the lit tone turns them too red or too green.
  isLit = stepped(graph, grey, litSkin - 0.04, litSkin + 0.04)
  amounts = {name: graph.mixValue(figure.isSkin, graph.mixValue(figure.isLocks, graph.value(f"people{name}", 1.0), graph.value(f"hair{name}", 1.0)),
    graph.mixValue(isLit, graph.value(f"darkSkin{name}", 1.0), graph.value(f"skin{name}", 1.0))) for name in lightAmounts}
  weaker = graph.mixColor(amounts["Saturation"], graph.combine(grey, grey, grey), paint)
  # Below one the evenness brings dark paints nearer to light ones, above one it takes them farther away.
  uneven = graph.vectorMath("POWER", weaker, graph.combine(amounts["Evenness"], amounts["Evenness"], amounts["Evenness"]))
  left = graph.vectorMath("MULTIPLY", uneven, graph.combine(amounts["Red"], amounts["Green"], amounts["Blue"]))
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], people)
  x, y, _ = graph.separate(coordinates.outputs["Normalized"])
  rising = graph.math("ADD", graph.math("MULTIPLY", x, graph.value("skinRiseRight", 0.0)), graph.math("MULTIPLY", y, graph.value("skinRiseUp", 0.0)))
  rising = graph.math("MINIMUM", graph.math("MAXIMUM", graph.math("ADD", rising, graph.value("skinRiseFrom", 1.0)), 0.85), 1.25)
  left = graph.vectorMath("SCALE", left, scale=graph.mixValue(figure.isSkin, 1.0, rising))
  # A shot may keep its darker skin tones from sinking below one colour; what is painted as black stays black.
  floor = graph.combine(*(graph.value(f"skinFloor{name}", 0.0) for name in ("Red", "Green", "Blue")))
  kept = graph.math("MULTIPLY", figure.isSkin, graph.math("GREATER_THAN", grey, blackPaint))
  left = graph.mixColor(kept, left, graph.vectorMath("MAXIMUM", left, floor))
  return graph.vectorMath("SCALE", graph.vectorMath("POWER", left, (2.2,) * 3), scale=figure.covered)


def sameParts(graph, value, figure, reach):
  blurred = graph.node("CompositorNodeBilateralblur")
  graph.feed(blurred.inputs["Image"], value)
  graph.feed(blurred.inputs["Determinator"], figure.part)
  graph.feed(blurred.inputs["Size"], reach)
  blurred.inputs["Threshold"].default_value = partStep
  return graph.math("ADD", blurred.outputs[0], 0.0)


def filtered(graph, value, kind):
  node = graph.node("CompositorNodeFilter")
  graph.feed(node.inputs["Image"], value)
  node.inputs["Type"].default_value = kind
  return graph.math("ADD", node.outputs[0], 0.0)


def stepped(graph, value, low, high):
  return graph.math("DIVIDE", graph.math("SUBTRACT", value, low), high - low, clamp=True)


def inked(graph, image, figure, sparks, inkData, size):
  """The outlines: where a figure ends, where one part stands in front of another, where paints meet. The line is as wide as its place's size on the screen asks, and thins out where the step behind it dies."""
  near = figure.nearHere
  pixelsPerMetre = onScreen(graph, near)
  # On a flat surface one over the depth changes evenly over the picture, so its Laplacian is nothing there and the size of the step at an edge.
  bend = graph.math("MULTIPLY", filtered(graph, figure.near, "Laplace"), 8.0 / 3.0)
  step = graph.math("DIVIDE", bend, graph.math("MAXIMUM", graph.math("MULTIPLY", near, near), 0.0001))
  occluding = stepped(graph, step, inkData["step"][0], inkData["step"][1])
  # Where a surface only turns away steeply the depth slopes on both sides of the pixel; at a true edge all of the slope is the jump.
  jump = graph.math("DIVIDE", graph.math("MULTIPLY", bend, 4.0), graph.math("MAXIMUM", filtered(graph, figure.near, "Sobel"), 0.00001))
  occluding = graph.math("MULTIPLY", occluding, stepped(graph, jump, 0.5, 0.75))
  occluding = graph.math("MULTIPLY", occluding, graph.math("MAXIMUM", figure.inner, figure.meeting))
  bare = graph.node("CompositorNodeDilateErode")
  graph.feed(bare.inputs["Mask"], graph.math("GREATER_THAN", figure.bare, 0.01))
  graph.feed(bare.inputs["Size"], graph.math("MULTIPLY", size, 3.0))
  inkable = graph.math("SUBTRACT", 1.0, bare.outputs[0])
  meeting = graph.math("MULTIPLY", graph.math("MULTIPLY", figure.border, inkable), figure.covered)
  # Where borders crowd, on a buckle or among fine locks seen small, a drawing leaves the lines out: they would fill the thing with black.
  crowded = stepped(graph, blurred(graph, meeting, graph.math("MULTIPLY", size, 6.0)), inkData["crowded"][0], inkData["crowded"][1])
  meeting = graph.math("MULTIPLY", meeting, graph.math("SUBTRACT", 1.0, crowded))
  outer = graph.math("MULTIPLY", occluding, inkable)
  wide = graph.math("MULTIPLY", inkLines.lineWidth(graph, inkData, pixelsPerMetre), size)
  line = graph.math("MAXIMUM", drawnLine(graph, outer, wide, size),
    drawnLine(graph, meeting, graph.math("MULTIPLY", wide, inkData["inner"]), size))
  line = graph.math("MAXIMUM", line, outline(graph, figure, inkData, size))
  line = graph.math("MAXIMUM", line, contour(graph, figure, size))
  # Nothing that gives light is drawn round with ink: a spark before a coat would become a black dot.
  line = graph.math("MULTIPLY", line, graph.math("SUBTRACT", 1.0, sparks))
  return graph.mixColor(line, image, (*linearFromHex(inkData["colour"]), 1.0))


def onScreen(graph, near):
  """How many pixels of a 960 wide picture a metre covers there; the frame's aim sets the two values for the camera."""
  nodes = graph.tree.nodes
  return graph.math("MULTIPLY", graph.mixValue(nodes["perspective"].outputs[0], 1.0, near), nodes["focal"].outputs[0])


def outline(graph, figure, inkData, size):
  """The line round whole figures, astride their edge: evened coverage runs from one to nothing across it, so its value says how far away the edge is, and the line stays whole at every slant."""
  spread = 0.8
  reach = graph.math("MULTIPLY", size, spread * 3.0)
  evened, near = blurred(graph, figure.covered, reach), blurred(graph, figure.near, reach)
  near = graph.math("DIVIDE", near, graph.math("MAXIMUM", evened, 0.02))
  pixelsPerMetre = onScreen(graph, near)
  wide = inkLines.lineWidth(graph, inkData, pixelsPerMetre)
  return graph.math("ADD", graph.math("MULTIPLY", graph.math("SUBTRACT", graph.math("MULTIPLY", wide, 0.5), fromHalf(graph, evened, spread)), size), 0.5, clamp=True)


def contour(graph, figure, size):
  """The heavier line round a paint that asks for one, against cloth and what lies behind. The paint and all that is drawn on it are one shape; most of the line lies inside it."""
  largest = graph.math("MULTIPLY", size, 34.0)
  metres = graph.math("MULTIPLY", dilated(graph, figure.contour, largest), 0.0001)
  wide = graph.math("MULTIPLY", metres, onScreen(graph, dilated(graph, figure.near, largest)))
  shape = graph.math("MAXIMUM", graph.math("GREATER_THAN", figure.contour, 0.5), graph.math("GREATER_THAN", figure.bare, 0.01))
  shape = graph.math("MULTIPLY", shape, figure.covered)
  # An evened edge tells distances of up to about four times its spread; a fine one keeps thin locks, a broad one reaches across heavy lines.
  fine, broad = (alongEdge(graph, shape, wide, spread, size) for spread in (2.0, 9.0))
  line = graph.mixValue(graph.math("GREATER_THAN", wide, 7.0), fine, broad)
  # Hair on skin is parted from it by the thin line between paints only; before hair that hangs behind, the contour stays.
  skinNear = dilated(graph, graph.math("MULTIPLY", shape, figure.nearHere), graph.math("MULTIPLY", size, 6.0))
  locks = nearLocks(graph, figure, 5.0)
  behind = graph.math("SUBTRACT", graph.math("DIVIDE", 1.0, graph.math("MAXIMUM", locks, 0.001)), graph.math("DIVIDE", 1.0, graph.math("MAXIMUM", skinNear, 0.001)))
  line = graph.math("MULTIPLY", line, stepped(graph, behind, hairOnSkin - 0.01, hairOnSkin + 0.01))
  return graph.math("MULTIPLY", line, graph.math("GREATER_THAN", metres, 0.00005))


def alongEdge(graph, shape, wide, spread, size):
  evened = blurred(graph, shape, graph.math("MULTIPLY", size, spread * 3.0))
  inside = graph.math("MULTIPLY", fromHalf(graph, evened, spread), graph.math("SIGN", graph.math("SUBTRACT", evened, 0.5)))
  away = graph.math("ABSOLUTE", graph.math("SUBTRACT", inside, graph.math("MULTIPLY", wide, contourInside - 0.5)))
  line = graph.math("ADD", graph.math("MULTIPLY", graph.math("SUBTRACT", graph.math("MULTIPLY", wide, 0.5), away), size), 0.5, clamp=True)
  nearEdge = graph.math("LESS_THAN", graph.math("ABSOLUTE", graph.math("SUBTRACT", evened, 0.5)), 0.497)
  return graph.math("MULTIPLY", line, nearEdge)


def nearLocks(graph, figure, reach):
  """How near to the eye the nearest lock of hair within that reach is, nothing where there is none. Single pixels where two things mix may read as hair; they are worn away first."""
  locks = graph.math("MULTIPLY", graph.math("MULTIPLY", figure.isLocks, graph.math("GREATER_THAN", figure.covered, 0.5)), figure.nearHere)
  worn = dilated(graph, locks, graph.math("MULTIPLY", figure.size, -1.0))
  return dilated(graph, worn, graph.math("MULTIPLY", figure.size, reach + 1.0))


def dilated(graph, value, reach):
  node = graph.node("CompositorNodeDilateErode")
  graph.feed(node.inputs["Mask"], value)
  graph.feed(node.inputs["Size"], reach)
  return node.outputs[0]


def fromHalf(graph, evened, spread):
  """How far a place is from an edge, in pixels of a 960 wide picture, told by what evening the edge has left there: one half on it. The slope of an evened edge is close to a hyperbolic tangent; this is its inverse."""
  away = graph.math("MINIMUM", graph.math("MULTIPLY", graph.math("ABSOLUTE", graph.math("SUBTRACT", evened, 0.5)), 2.0), 0.998)
  return graph.math("MULTIPLY", graph.math("LOGARITHM", graph.math("DIVIDE", graph.math("ADD", 1.0, away), graph.math("SUBTRACT", 1.0, away)), math.e), 0.5 * spread / 0.849)


def drawnLine(graph, edge, wide, size):
  """An edge one or two pixels wide drawn as wide as wanted: up to its own width as it is, only fainter; wider ones spread out and cut at the height that gives the width."""
  smooth = graph.node("CompositorNodeAntiAliasing")
  graph.feed(smooth.inputs["Image"], edge)
  thin = graph.math("MULTIPLY", graph.math("ADD", smooth.outputs[0], 0.0), graph.math("MINIMUM", graph.math("DIVIDE", wide, thinnestEdge), 1.0))
  spread = 0.8
  soft = graph.node("CompositorNodeBlur")
  graph.feed(soft.inputs["Image"], edge)
  graph.feed(soft.inputs["Size"], graph.combine(graph.math("MULTIPLY", size, spread * 3.0), graph.math("MULTIPLY", size, spread * 3.0), 0.0))
  height = graph.math("MULTIPLY", graph.math("ADD", soft.outputs[0], 0.0), graph.math("MULTIPLY", size, spread * 2.5066 / edgePixels))
  ratio = graph.math("DIVIDE", wide, graph.math("MULTIPLY", size, spread))
  cut = graph.math("EXPONENT", graph.math("MULTIPLY", graph.math("MULTIPLY", ratio, ratio), -0.125))
  heavy = graph.math("ADD", graph.math("MULTIPLY", graph.math("SUBTRACT", height, cut), 2.5), 0.5, clamp=True)
  return graph.mixValue(stepped(graph, wide, thinnestEdge * 1.2, thinnestEdge * 2.0), thin, heavy)


def burning(graph, image, figure, bloomData, size):
  """What gives light glows a little into the picture and eats into whatever stands at its edge, in torn bites; figures take less of the glow, so that they keep their colours."""
  bright = graph.math("GREATER_THAN", graph.vectorMath("DOT_PRODUCT", image, (0.3, 0.59, 0.11)), bloomData["threshold"])
  strength = graph.value("glowHere", 1.0)
  near, wide = (blurred(graph, bright, graph.math("MULTIPLY", size, reach)) for reach in (bloomData["near"], bloomData["wide"]))
  glow = graph.math("ADD", graph.math("MULTIPLY", near, bloomData["nearStrength"]), graph.math("MULTIPLY", wide, bloomData["wideStrength"]))
  glow = graph.math("MULTIPLY", graph.math("MULTIPLY", glow, strength), graph.mixValue(figure.covered, 1.0, bloomData["onFigures"]))
  color = (*linearFromHex(bloomData["colour"]), 1.0)
  lit = graph.mixColor(glow, image, color, blend="ADD")
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], image)
  spot = graph.vectorMath("SCALE", coordinates.outputs["Pixel"], scale=graph.math("DIVIDE", 1.0, size))
  torn = graph.noise(graph.vectorMath("ADD", spot, graph.combine(0.0, 0.0, graph.math("MULTIPLY", beat(graph), 17.0))), 0.11, detail=2.0, roughness=0.6)
  bitten = blurred(graph, bright, graph.math("MULTIPLY", size, bloomData["bite"]))
  eaten = graph.math("GREATER_THAN", graph.math("ADD", bitten, graph.math("MULTIPLY", graph.math("SUBTRACT", torn, 0.5), 0.9)), 0.42)
  # Where a figure stands in the light its own paint burns; the glow does not nibble at it.
  eaten = graph.math("MULTIPLY", graph.math("MULTIPLY", eaten, graph.math("GREATER_THAN", bitten, 0.02)), graph.math("SUBTRACT", 1.0, figure.covered))
  smooth = graph.node("CompositorNodeAntiAliasing")
  graph.feed(smooth.inputs["Image"], eaten)
  return graph.mixColor(smooth.outputs[0], lit, color)


def beat(graph):
  """A number that changes on every second frame, with the people."""
  time = graph.node("CompositorNodeSceneTime")
  return graph.math("FLOOR", graph.math("DIVIDE", graph.math("ADD", time.outputs["Frame"], 1.0), 2.0))


def blurred(graph, value, reach):
  soft = graph.node("CompositorNodeBlur")
  graph.feed(soft.inputs["Image"], value)
  graph.feed(soft.inputs["Size"], graph.combine(reach, reach, 0.0))
  return graph.math("ADD", soft.outputs[0], 0.0)


def displaced(graph, value, offset):
  node = graph.node("CompositorNodeDisplace")
  graph.feed(node.inputs["Image"], value)
  graph.feed(node.inputs["Displacement"], offset)
  for side in ("Extension X", "Extension Y"):
    node.inputs[side].default_value = "Extend"
  return graph.math("ADD", node.outputs[0], 0.0)


def lightEdge(graph, image, figure, edgeData, inkData, size):
  """A band of paler paint inside every figure edge that faces the light's place on the screen, up against the ink line that is drawn over its outer border; the frame's aim says where the light is and how hard."""
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], image)
  source = graph.combine(graph.value("edgeSourceX", 0.0), graph.value("edgeSourceY", 0.0), 0.0)
  toward = graph.vectorMath("NORMALIZE", graph.vectorMath("SUBTRACT", source, coordinates.outputs["Pixel"]))
  hard = graph.value("edgeHard", 0.0)
  # The band is widest where the surface looks at the light, and thins out under the ink as it turns away; a mesh of flat panels must not break it.
  facing = sameParts(graph, figure.edgeLight, figure, graph.math("MULTIPLY", size, 5.0))
  shown = stepped(graph, facing, edgeData["turned"], edgeData["turned"] + edgeData["thinning"])
  underInk = graph.math("MULTIPLY", inkLines.lineWidth(graph, inkData, onScreen(graph, figure.nearHere)), 0.5)
  own = graph.math("MULTIPLY", graph.math("MULTIPLY", figure.contour, 0.0001 * contourInside), onScreen(graph, figure.nearHere))
  underInk = graph.math("MAXIMUM", underInk, own)
  widest = graph.math("MULTIPLY", graph.value("edgeWidth", 1.0), graph.mixValue(graph.math("MAXIMUM", figure.isSkin, figure.isLocks), edgeData["clothWidth"], 1.0))
  reach = graph.math("MULTIPLY", size, graph.math("ADD", underInk, graph.math("MULTIPLY", widest, shown)))
  reach = graph.math("MULTIPLY", reach, graph.value("edgeToward", 1.0))
  # Displace shows at each pixel the picture from the other side of the vector, hence the minus.
  beyond = graph.node("CompositorNodeDisplace")
  graph.feed(beyond.inputs["Image"], figure.near)
  graph.feed(beyond.inputs["Displacement"], graph.vectorMath("SCALE", toward, scale=graph.math("MULTIPLY", reach, -1.0)))
  for side in ("Extension X", "Extension Y"):
    beyond.inputs[side].default_value = "Extend"
  farther = graph.math("DIVIDE", graph.math("ADD", beyond.outputs[0], 0.0), graph.math("MAXIMUM", figure.nearHere, 0.0001))
  mask = graph.math("MULTIPLY", graph.math("LESS_THAN", farther, graph.math("SUBTRACT", 1.0, graph.value("edgeStep", edgeData["step"]))), graph.math("GREATER_THAN", figure.part, 0.5 * celLook.partApart))
  mask = graph.math("MULTIPLY", graph.math("MULTIPLY", mask, figure.covered), graph.math("GREATER_THAN", shown, 0.0))
  mask = graph.math("MULTIPLY", mask, graph.math("SUBTRACT", 1.0, figure.besideSpark))
  # On hair only its outer contour toward the light carries it, not one lock before another; on skin not where hair lies behind.
  away = graph.vectorMath("SCALE", toward, scale=graph.math("MULTIPLY", reach, -1.0))
  outside = graph.math("LESS_THAN", displaced(graph, figure.covered, away), 0.5)
  hairBehind = graph.math("GREATER_THAN", displaced(graph, nearLocks(graph, figure, 2.0), away), 0.0)
  mask = graph.math("MULTIPLY", mask, graph.math("MAXIMUM", graph.math("SUBTRACT", 1.0, figure.isLocks), outside))
  mask = graph.math("MULTIPLY", mask, graph.math("SUBTRACT", 1.0, graph.math("MULTIPLY", figure.isSkin, hairBehind)))
  smooth = graph.node("CompositorNodeAntiAliasing")
  graph.feed(smooth.inputs["Image"], mask)
  color = graph.mixColor(hard, (*linearFromHex(edgeData["colour"]), 1.0), (*linearFromHex(edgeData["hardColour"]), 1.0))
  # Seen small, every tip of hair would shine as a dot; how much hair and cloth take is the shot's choice.
  held = graph.mixValue(figure.isLocks, graph.mixValue(figure.isSkin, graph.value("edgeOnCloth", 1.0), 1.0), graph.value("edgeOnLocks", 0.0))
  return graph.mixColor(graph.math("MULTIPLY", graph.math("MULTIPLY", smooth.outputs[0], held), graph.value("edgeStrength", 1.0)), image, color)


def flare(graph, image, slot, flareData, figure):
  """A small ragged light where the frame's aim puts it: a white heart with uneven points that change on every second frame, and a soft glow; what stands before it stays seen."""
  center = graph.combine(graph.value(f"flare{slot}X", 0.0), graph.value(f"flare{slot}Y", 0.0), 0.0)
  size = graph.math("MAXIMUM", graph.value(f"flare{slot}Size", 1.0), 0.001)
  strength = graph.value(f"flare{slot}Strength", 0.0)
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], image)
  away = graph.vectorMath("SCALE", graph.vectorMath("SUBTRACT", coordinates.outputs["Pixel"], center), scale=graph.math("DIVIDE", 1.0, size))
  x, y, _ = graph.separate(away)
  distance = graph.vectorMath("LENGTH", away)
  glow = graph.math("MULTIPLY", graph.math("EXPONENT", graph.math("MULTIPLY", distance, graph.math("MULTIPLY", graph.value(f"flare{slot}Tightness", 1.0), -1.0))), flareData["glow"])
  turn = graph.math("MULTIPLY", graph.math("ADD", graph.math("DIVIDE", graph.math("ARCTAN2", y, x), 6.2831853), 0.5), flareData["points"])
  chance = graph.node("ShaderNodeTexWhiteNoise", noise_dimensions="3D")
  graph.feed(chance.inputs["Vector"], graph.combine(graph.math("FLOOR", turn), beat(graph), slot))
  length = graph.math("ADD", graph.math("MULTIPLY", graph.math("MULTIPLY", chance.outputs["Value"], chance.outputs["Value"]), 0.75), flareData["core"])
  aside = graph.math("ABSOLUTE", graph.math("SUBTRACT", graph.math("MULTIPLY", graph.math("FRACT", turn), 2.0), 1.0))
  star = graph.math("MAXIMUM", graph.math("LESS_THAN", aside, graph.math("SUBTRACT", 1.0, graph.math("DIVIDE", distance, length))), graph.math("LESS_THAN", distance, flareData["core"] * 0.8))
  before = graph.math("MULTIPLY", graph.math("GREATER_THAN", figure.nearHere, graph.value(f"flare{slot}Near", 0.0)), figure.covered)
  # A shot may let the star shine over the fingers that hold it.
  star = graph.math("MULTIPLY", star, graph.math("SUBTRACT", 1.0, graph.math("MULTIPLY", before, graph.value(f"flare{slot}Hidden", 1.0))))
  smooth = graph.node("CompositorNodeAntiAliasing")
  graph.feed(smooth.inputs["Image"], star)
  glow = graph.math("MULTIPLY", glow, graph.math("MULTIPLY", graph.value(f"flare{slot}Glow", 0.0), graph.mixValue(before, 1.0, 0.45)))
  glowing = graph.mixColor(glow, image, (*linearFromHex(flareData["glowColour"]), 1.0), blend="ADD")
  return graph.mixColor(graph.math("MULTIPLY", smooth.outputs[0], graph.math("GREATER_THAN", strength, 0.01)), glowing, (*linearFromHex(flareData["colour"]), 1.0))


def drained(graph, group, control, image, figure, drainedData):
  """The drained grade: the place loses most of its colour and turns cold; the people have their own amounts."""
  amount = graph.value("drain", 0.0)
  drive(group, 'nodes["drain"].outputs[0].default_value', "amount", {"amount": (control, '["drain"]')})
  amount = graph.math("MULTIPLY", graph.math("MULTIPLY", amount, graph.value("placeDrains", 1.0)), graph.math("SUBTRACT", 1.0, figure))
  saturation = graph.node("CompositorNodeHueSat")
  graph.feed(saturation.inputs["Image"], image)
  graph.feed(saturation.inputs["Saturation"], graph.mixValue(amount, 1.0, drainedData["saturation"]))
  tint = graph.mixColor(amount, (1.0, 1.0, 1.0, 1.0), (*linearFromHex(drainedData["tint"]), 1.0))
  return graph.mixColor(1.0, saturation.outputs[0], tint, blend="MULTIPLY")


def papered(graph, image, figure, amount, size):
  """The tooth of the paper under the figures' flat paint: a few percent lighter and darker, in small specks and slower patches, fixed to the picture. The painted places have their own brush."""
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], image)
  spot = graph.vectorMath("SCALE", coordinates.outputs["Pixel"], scale=graph.math("DIVIDE", 1.0, size))
  fine = graph.noise(spot, 0.55, detail=1.0, roughness=0.6, dimensions="2D")
  slow = graph.noise(spot, 0.06, detail=2.0, roughness=0.6, dimensions="2D")
  tooth = graph.math("ADD", graph.math("MULTIPLY", graph.math("SUBTRACT", fine, 0.5), 1.4), graph.math("MULTIPLY", graph.math("SUBTRACT", slow, 0.5), 0.9))
  # Light itself has no paper under it.
  painted = graph.math("MULTIPLY", figure.covered, graph.math("LESS_THAN", graph.vectorMath("DOT_PRODUCT", image, (0.3, 0.59, 0.11)), 0.78))
  change = graph.math("ADD", 1.0, graph.math("MULTIPLY", graph.math("MULTIPLY", tooth, amount), painted))
  return graph.vectorMath("SCALE", image, scale=change)


def grained(graph, image, amount, size):
  coordinates = graph.node("CompositorNodeImageCoordinates")
  graph.feed(coordinates.inputs[0], image)
  time = graph.node("CompositorNodeSceneTime")
  speckle = graph.node("ShaderNodeTexWhiteNoise", noise_dimensions="4D")
  graph.feed(speckle.inputs["Vector"], graph.vectorMath("FLOOR", graph.vectorMath("SCALE", coordinates.outputs["Pixel"], scale=graph.math("DIVIDE", 1.0, size))))
  graph.feed(speckle.inputs["W"], time.outputs["Frame"])
  soft = graph.node("CompositorNodeBlur")
  graph.feed(soft.inputs["Image"], speckle.outputs["Value"])
  graph.feed(soft.inputs["Size"], graph.combine(graph.math("MULTIPLY", size, 0.6), graph.math("MULTIPLY", size, 0.6), 0.0))
  # Film shows its grain in the tones, hardly in the blacks.
  grey = graph.vectorMath("DOT_PRODUCT", image, (0.3, 0.59, 0.11))
  shown = graph.math("ADD", graph.math("MULTIPLY", graph.math("MULTIPLY", grey, 14.0), 0.75, clamp=True), 0.25)
  centered = graph.math("MULTIPLY", graph.math("MULTIPLY", graph.math("SUBTRACT", soft.outputs[0], 0.5), amount), shown)
  return graph.mixColor(1.0, image, centered, blend="ADD")
