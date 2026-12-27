// A Gaussian blur along one way, its weights worked out on the spot so that its width may change with every frame. It
// is taken on every step-th place, whose middle lies over the middle of the pixels it stands for; beyond the edge the
// edge pixel goes on.
struct Params {
  int2 from;          // the size of a
  int2 size;          // the size put out: a step-th of it, rounded up, along the way
  int4 how;           // 1 to go down the columns; the step
  float4 numbers;     // the deviation, in pixels of a
};
#include "common.slang"

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  bool down = p.how.x != 0;
  int last = (down ? p.from.y : p.from.x) - 1;
  float middle = (float(down ? at.y : at.x) + 0.5) * p.how.y - 0.5, deviation = max(p.numbers.x, 1e-3);
  int first = int(ceil(middle - 4 * deviation)), end = int(floor(middle + 4 * deviation));
  if (first > end) { first = int(floor(middle + 0.5)); end = first; }
  float4 sum = 0; float whole = 0;
  for (int t = first; t <= end; t++) {
    float away = (t - middle) / deviation, weight = exp(-0.5 * away * away);
    int held = clamp(t, 0, last);
    sum += weight * a[down ? held * p.from.x + at.x : at.y * p.from.x + held];
    whole += weight;
  }
  dst[at.y * p.size.x + at.x] = sum / whole;
}
