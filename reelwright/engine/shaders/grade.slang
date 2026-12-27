// Colour settings on every pixel: colourFormulas.py has the formulas, and the tests hold this to them. The curves come
// as tables of curveSteps + 1 levels each (red, green, blue, each already through the master); a range is twelve numbers.
static const int curveSteps = 4096;
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // 1 for curves, 1 for wheels, ranges, the entries a side of a table (below 0 for one a channel)
  float4 numbers;     // exposure, contrast, saturation, vibrance
  float4 more;        // warmth, tint, hue in degrees, 0
  float4 toned;       // highlights, shadows
  float4 lift, gamma, gain;
  float4 low, high;   // the inputs a table covers
  int4 at;            // where in `table` the curves, the ranges and the table start
};
#include "common.slang"

float3 balanced(float3 colour, float warmth, float tint) {
  return colour * float3(exp2(warmth / 4 + tint / 8), exp2(-tint / 4), exp2(-warmth / 4 + tint / 8));
}
float saturationOf(float3 colour) {
  float highest = max(colour.r, max(colour.g, colour.b));
  return highest > 1e-6 ? (highest - min(colour.r, min(colour.g, colour.b))) / highest : 0;
}
float hueOf(float3 colour) {
  float highest = max(colour.r, max(colour.g, colour.b)), spread = highest - min(colour.r, min(colour.g, colour.b));
  if (spread <= 1e-6) return 0;
  float hue = highest == colour.r ? (colour.g - colour.b) / spread : highest == colour.g ? (colour.b - colour.r) / spread + 2 : (colour.r - colour.g) / spread + 4;
  return (hue < 0 ? hue + 6 : hue) * 60;
}
float3 turned(float3 colour, float degrees) {
  if (degrees == 0) return colour;
  float y = brightnessOf(colour), angle = degrees * 0.017453292519943295, cosine = cos(angle), sine = sin(angle);
  float blue = (colour.b - y) / 1.8556, red = (colour.r - y) / 1.5748;
  float first = y + 1.5748 * (red * cosine - blue * sine), last = y + 1.8556 * (blue * cosine + red * sine);
  return float3(first, (y - brightnessShares.r * first - brightnessShares.b * last) / brightnessShares.g, last);
}
float3 saturated(float3 colour, float saturation, float vibrance) {
  float y = brightnessOf(colour);
  colour = y + (colour - y) * saturation;
  if (vibrance == 0) return colour;
  y = brightnessOf(colour);
  return y + (colour - y) * max(0, 1 + vibrance * (1 - clamp(saturationOf(max(colour, 0)), 0, 1)));
}
float window(float value, float low, float high, float softness) {
  float outside = max(low - value, value - high);
  if (softness <= 0) return outside <= 0 ? 1 : 0;
  float z = clamp(1 - outside / softness, 0, 1);
  return z * z * (3 - 2 * z);
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  if (id.x >= uint(p.size.x) || id.y >= uint(p.size.y)) return;
  int place = int(id.y) * p.size.x + int(id.x);
  float4 pixel = a[place];
  if (pixel.a <= 1e-6) { dst[place] = float4(0); return; }
  float3 x = straight(pixel);
  if (p.how.x != 0) {
    for (int channel = 0; channel < 3; channel++) {
      float at = clamp(x[channel], 0, 1) * curveSteps; int low = min(int(at), curveSteps - 1), first = p.at.x + channel * (curveSteps + 1);
      x[channel] = lerp(table[first + low], table[first + low + 1], at - low);
    }
  }
  x = balanced(x, p.more.x, p.more.y) * exp2(p.numbers.x / 2.2);
  if (p.toned.x != 0 || p.toned.y != 0) {
    float y = brightnessOf(x), t = y + 0.9 * p.toned.y * y * pow(max(1 - y, 0), 2), over = max(2 * t - 1, 0);
    if (over > 0) t = 0.5 + over / 2 * (p.toned.x < 0 ? 1 / (1 - p.toned.x * over) : 1 + p.toned.x * over / 2);
    if (y > 1e-6) x *= t / y;
  }
  x = 0.5 + (x - 0.5) * p.numbers.y;
  if (p.how.y != 0) x = pow(max(p.gain.rgb * (x + p.lift.rgb * (1 - x)), 0), 1 / p.gamma.rgb);
  x = saturated(turned(x, p.more.z), p.numbers.z, p.numbers.w);
  for (int range = 0; range < p.how.z; range++) {
    int first = p.at.y + 12 * range;
    float3 held = clamp(x, 0, 1);
    float softness = table[first + 6];
    float weight = window(saturationOf(held), table[first + 2], table[first + 3], softness) * window(brightnessOf(held), table[first + 4], table[first + 5], softness);
    if (table[first + 1] < 360) {
      float away = hueOf(held) - table[first] + 180;
      weight *= window(abs(away - 360 * floor(away / 360) - 180), 0, table[first + 1] / 2, 180 * softness);
    }
    if (weight > 0) {
      float3 changed = balanced(x, table[first + 8], table[first + 9]) * exp2(table[first + 7] / 2.2);
      x += weight * (saturated(turned(changed, table[first + 10]), table[first + 11], 0) - x);
    }
  }
  x = clamp(x, 0, 1);
  int side = abs(p.how.w);
  if (side > 0) {
    float3 at = clamp((x - p.low.rgb) / (p.high.rgb - p.low.rgb), 0, 1) * (side - 1);
    int3 low = min(int3(at), side - 2);
    float3 share = at - float3(low), found = 0;
    if (p.how.w < 0) {
      for (int channel = 0; channel < 3; channel++) found[channel] = lerp(table[p.at.z + 3 * low[channel] + channel], table[p.at.z + 3 * (low[channel] + 1) + channel], share[channel]);
    } else {
      for (int corner = 0; corner < 8; corner++) {
        int3 way = int3(corner & 1, corner >> 1 & 1, corner >> 2);
        float weight = (way.x != 0 ? share.x : 1 - share.x) * (way.y != 0 ? share.y : 1 - share.y) * (way.z != 0 ? share.z : 1 - share.z);
        int entry = p.at.z + 3 * (((low.z + way.z) * side + low.y + way.y) * side + low.x + way.x);
        found += weight * float3(table[entry], table[entry + 1], table[entry + 2]);
      }
    }
    x = clamp(found, 0, 1);
  }
  dst[place] = float4(x * pixel.a, pixel.a);
}
