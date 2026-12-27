// The light of something else on a picture: a is the picture, b that light where it falls, spread out already. What is lit
// gives back light by its own colour, a little even where it is dark; and the picture's edge, where nothing of it lies
// between it and the light, catches it as a rim.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  float4 numbers;     // the amount; the rim's; the rim's width in pixels
};
#include "common.slang"

float alphaAt(float2 place) {
  int2 t = clamp(int2(floor(place)), int2(0), p.size - 1);
  return a[t.y * p.size.x + t.x].a;
}
float lightAt(int2 t) { t = clamp(t, int2(0), p.size - 1); return brightnessOf(b[t.y * p.size.x + t.x].rgb); }

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  int place = at.y * p.size.x + at.x; float4 pixel = a[place];
  if (pixel.a <= 0) { dst[place] = pixel; return; }
  float3 own = toLight(straight(pixel)), fallen = max(b[place].rgb, 0) * p.numbers.x;
  int step = max(2, int(p.numbers.z));
  float2 way = float2(lightAt(at + int2(step, 0)) - lightAt(at - int2(step, 0)), lightAt(at + int2(0, step)) - lightAt(at - int2(0, step)));
  float rim = 0, steep = length(way);
  if (steep > 1e-6 && p.numbers.y > 0) {
    float open = 0;
    for (int tap = 1; tap <= 6; tap++) open += 1 - alphaAt(float2(at) + 0.5 + way / steep * p.numbers.z * tap / 6);
    rim = open / 6; rim *= rim;
  }
  float3 made = own + fallen * (own + 0.04) + fallen * rim * p.numbers.y * (0.35 + own);
  dst[place] = float4(toLevel(made) * pixel.a, pixel.a);
}
