// A picture carried by a mesh of triangles: every pixel is found in the triangles that lie over it, the last of them being
// the one in front, and takes the bilinear mean of the picture around the place that triangle brings it from. Where none
// lies there is nothing.
struct Params {
  int2 size;
  int2 tiles;         // how many squares of the picture there are across; how many pixels one is wide
  int4 how;           // 1 to mean light
};
#include "common.slang"
// The table: twelve numbers a triangle, its corners' places in what is drawn, then where in the picture they come from. The
// lists: per square of what is drawn where its triangles' numbers start and how many there are, then those numbers.

float4 held(int2 t) {
  if (any(t < 0) || any(t >= p.size)) return float4(0);
  float4 pixel = a[t.y * p.size.x + t.x];
  return p.how.x != 0 ? lit(pixel) : pixel;
}
float4 sampled(float2 place) {
  float2 q = place - 0.5, low = floor(q), share = q - low; int2 t = int2(low);
  return lerp(lerp(held(t), held(t + int2(1, 0)), share.x), lerp(held(t + int2(0, 1)), held(t + int2(1, 1)), share.x), share.y);
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  float2 v = float2(at) + 0.5; float4 made = 0;
  int own = 2 * (at.y / p.tiles.y * p.tiles.x + at.x / p.tiles.y); uint start = lists[own], count = lists[own + 1];
  for (uint back = count; back > 0; back--) {
    int line = 12 * int(lists[start + back - 1]);
    float2 one = float2(table[line], table[line + 1]), two = float2(table[line + 2], table[line + 3]) - one, three = float2(table[line + 4], table[line + 5]) - one;
    float whole = two.x * three.y - two.y * three.x;
    if (abs(whole) < 1e-9) continue;
    float2 away = v - one;
    float first = (away.x * three.y - away.y * three.x) / whole, second = (two.x * away.y - two.y * away.x) / whole;
    if (first < -1e-4 || second < -1e-4 || first + second > 1.0001) continue;
    float4 found = sampled((1 - first - second) * float2(table[line + 6], table[line + 7]) + first * float2(table[line + 8], table[line + 9])
      + second * float2(table[line + 10], table[line + 11]));
    made += found * (1 - made.a);
    if (made.a > 0.999) break;
  }
  dst[at.y * p.size.x + at.x] = p.how.x != 0 ? shown(made) : made;
}
