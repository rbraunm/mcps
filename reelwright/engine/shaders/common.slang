// What every kernel shares. A kernel's file states its numbers as `struct Params` and then includes this; the slots
// stand in this order in every kernel, so the engine binds them by place whichever a kernel uses.
//
// An image is a buffer of float4, [row * width + column], a pixel's centre half a pixel in: red, green and blue as they
// are shown (display-encoded R'G'B', 0 to 1 and beyond), premultiplied by the alpha beside them. Nothing here samples a
// texture by the card's own filter: every weight is written out, so the same arithmetic runs on any card and, built
// for the processor, in the tests.
[[vk::binding(0)]] ConstantBuffer<Params> p;
[[vk::binding(1)]] StructuredBuffer<float4> a;
[[vk::binding(2)]] StructuredBuffer<float4> b;
[[vk::binding(3)]] StructuredBuffer<float4> c;
[[vk::binding(4)]] StructuredBuffer<float4> d;
[[vk::binding(5)]] RWStructuredBuffer<float4> dst;
[[vk::binding(6)]] StructuredBuffer<uint> bytesIn;
[[vk::binding(7)]] RWStructuredBuffer<uint> bytesOut;
[[vk::binding(8)]] StructuredBuffer<float> table;
[[vk::binding(9)]] StructuredBuffer<uint> lists;

static const float3 brightnessShares = float3(0.2126, 0.7152, 0.0722);
// The power by which a level is light.
static const float lightPower = 2.2;

float3 toLight(float3 level) { return sign(level) * pow(abs(level), lightPower); }
float3 toLevel(float3 light) { return sign(light) * pow(abs(light), 1 / lightPower); }
float brightnessOf(float3 colour) { return dot(colour, brightnessShares); }

float3 straight(float4 pixel) { return pixel.a > 1e-6 ? pixel.rgb / pixel.a : float3(0); }

// A premultiplied pixel's colour as light, still premultiplied, and back.
float4 lit(float4 pixel) { return float4(toLight(straight(pixel)) * pixel.a, pixel.a); }
float4 shown(float4 pixel) { return float4(toLevel(straight(pixel)) * pixel.a, pixel.a); }

uint byteAt(uint place) { return (bytesIn[place >> 2] >> ((place & 3) * 8)) & 255; }
uint shortAt(uint place) { return (bytesIn[place >> 1] >> ((place & 1) * 16)) & 65535; }
