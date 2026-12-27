// What a lens or a moving shutter does to a picture whose colours are light already: an even disc about every pixel, summed
// row by row from sums along the rows; a smear along a line; light streaming from a point. The edge pixel goes on beyond the
// picture's edge.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // 0 the sums along the rows of a, 1 a disc from them in b, 2 a smear, 3 streaming light; samples
  float4 numbers;     // the disc's radius; the smear's length and way; the point, how far the light reaches, its falling off
};
#include "common.slang"

float4 held(int2 t) { t = clamp(t, int2(0), p.size - 1); return a[t.y * p.size.x + t.x]; }
float4 sampled(float2 place) {
  float2 q = place - 0.5, low = floor(q), share = q - low; int2 t = int2(low);
  return lerp(lerp(held(t), held(t + int2(1, 0)), share.x), lerp(held(t + int2(0, 1)), held(t + int2(1, 1)), share.x), share.y);
}
// The sum of a row from its start up to a place between pixels.
float4 upTo(float x, int row) {
  float whole = floor(x), share = x - whole; int last = p.size.x - 1, t = int(whole);
  float4 first = a[row * p.size.x], end = a[row * p.size.x + last];
  float4 sum = t <= 0 ? first * t : b[row * p.size.x + min(t - 1, last)] + end * max(t - 1 - last, 0);
  return sum + share * a[row * p.size.x + clamp(t, 0, last)];
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (p.how.x == 0) {
    // One run a row: the extent is the rows alone.
    int row = at.y * 8 + at.x;
    if (at.x >= 8 || row >= p.size.y) return;
    float4 sum = 0;
    for (int x = 0; x < p.size.x; x++) { sum += a[row * p.size.x + x]; dst[row * p.size.x + x] = sum; }
    return;
  }
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  float2 v = float2(at) + 0.5; float4 sum = 0; float whole = 0;
  if (p.how.x == 1) {
    float radius = p.numbers.x; int reach = int(ceil(radius));
    if (radius < 0.5) { dst[at.y * p.size.x + at.x] = a[at.y * p.size.x + at.x]; return; }
    for (int down = -reach; down <= reach; down++) {
      float wide = radius * radius - float(down * down);
      if (wide <= 0) continue;
      wide = sqrt(wide); int row = clamp(at.y + down, 0, p.size.y - 1);
      sum += upTo(v.x + wide, row) - upTo(v.x - wide, row); whole += 2 * wide;
    }
  } else if (p.how.x == 2) {
    float2 along = float2(cos(p.numbers.y), sin(p.numbers.y)) * p.numbers.x;
    for (int step = 0; step < p.how.y; step++) { sum += sampled(v + along * ((step + 0.5) / p.how.y - 0.5)); whole += 1; }
  } else {
    float2 toPoint = p.numbers.xy - v;
    for (int step = 0; step < p.how.y; step++) {
      float x = (step + 0.5) / p.how.y, weight = pow(1 - x, 2);
      sum += weight * sampled(v + toPoint * x * p.numbers.z); whole += weight;
    }
  }
  dst[at.y * p.size.x + at.x] = sum / max(whole, 1e-6);
}
