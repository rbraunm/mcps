// Every pixel put out is a weighed sum of a row or a column of the image: a picture scaled one way, or a blur. The
// table has, per pixel along the way, `taps` weights; lists the first pixel each starts from.
struct Params {
  int2 from;          // the size of a
  int2 size;          // the size put out
  int4 how;           // 1 to go down the columns; the weights a pixel; 1 to sum light
};
#include "common.slang"

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  bool down = p.how.x != 0;
  int along = down ? at.y : at.x, first = int(lists[along]), last = (down ? p.from.y : p.from.x) - 1;
  float4 sum = 0;
  for (int tap = 0; tap < p.how.y; tap++) {
    float weight = table[along * p.how.y + tap];
    if (weight == 0) continue;
    int t = min(first + tap, last);
    float4 pixel = a[down ? t * p.from.x + at.x : at.y * p.from.x + t];
    sum += weight * (p.how.z != 0 ? lit(pixel) : pixel);
  }
  if (p.how.z != 0) { sum.a = clamp(sum.a, 0, 1); sum.rgb = max(sum.rgb, 0); sum = shown(sum); }
  dst[at.y * p.size.x + at.x] = sum;
}
