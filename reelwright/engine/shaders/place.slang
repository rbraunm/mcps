// A picture as it lies in the frame: every pixel takes the bilinear mean of the picture's four pixels around the place
// a matrix maps its centre to, and what lies beyond the picture's edge, or beyond what crop leaves, is transparent.
struct Params {
  int2 from;          // the size of a, the part of the scaled picture that is at hand
  int2 size;          // the frame
  int4 how;           // 1 to mean light; where a's top left pixel lies in the whole scaled picture, which places are counted in
  float4 kept;        // what crop leaves of the picture: the first and last whole column, the first and last whole row
};
#include "common.slang"

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  float3 centre = float3(float2(at) + 0.5, 1);
  float w = dot(float3(table[8], table[9], table[10]), centre);
  float4 sum = 0;
  if (w > 1e-6) {
    float2 q = float2(dot(float3(table[0], table[1], table[2]), centre), dot(float3(table[4], table[5], table[6]), centre)) / w - 0.5;
    float2 low = floor(q), share = q - low;
    for (int corner = 0; corner < 4; corner++) {
      int2 way = int2(corner & 1, corner >> 1), t = int2(low) + way;
      int2 held = t - p.how.yz;
      if (any(held < 0) || any(held >= p.from)) continue;
      float2 left = clamp(min(float2(t) - p.kept.xz + 1, p.kept.yw - float2(t) + 1), 0, 1);
      float weight = (way.x != 0 ? share.x : 1 - share.x) * (way.y != 0 ? share.y : 1 - share.y) * left.x * left.y;
      if (weight == 0) continue;
      float4 pixel = a[held.y * p.from.x + held.x];
      sum += weight * (p.how.x != 0 ? lit(pixel) : pixel);
    }
  }
  dst[at.y * p.size.x + at.x] = p.how.x != 0 ? shown(sum) : sum;
}
