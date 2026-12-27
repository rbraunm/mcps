// Shapes drawn in the order they are listed, each over the ones before: a filled outline by the exact share of the pixel it
// covers, or a line whose half width goes evenly from point to point, round at its ends and joints. A shape may be shown
// inside another alone, and its colour may go over into a second along a line or about a point.
struct Params {
  int2 size;
  int2 shapes;        // how many; where the first shape's facts start in the table
};
#include "common.slang"
// The table: factsOf numbers a shape, then six a segment (x, y and half width at either end). The lists: per band of eight
// rows of a shape where its segments' numbers start and how many there are, then those numbers.
static const int factsOf = 24, bandRows = 8;

float grown(float t) { return t <= 0 ? 0 : t < 1 ? t * t / 2 : t - 0.5; }

// How much of a pixel a shape covers.
float covered(int shape, int2 at) {
  int facts = p.shapes.y + shape * factsOf, kind = int(table[facts]);
  if (at.x + 1 < table[facts + 4] || at.y + 1 < table[facts + 5] || at.x > table[facts + 6] || at.y > table[facts + 7]) return 0;
  int band = at.y / bandRows - int(table[facts + 2]);
  if (band < 0 || band >= int(table[facts + 3])) return 0;
  uint own = uint(table[facts + 1]) + 2 * uint(band), start = lists[own], count = lists[own + 1];
  float sum = 0, best = 0; float2 v = float2(at) + 0.5;
  for (uint place = start; place < start + count; place++) {
    uint line = lists[place];
    float2 one = float2(table[line], table[line + 1]), two = float2(table[line + 3], table[line + 4]);
    if (kind == 2) {
      float2 along = two - one; float t = clamp(dot(v - one, along) / max(dot(along, along), 1e-9), 0, 1);
      float radius = lerp(table[line + 2], table[line + 5], t);
      best = max(best, clamp(0.5 + max(radius, 0.5) - length(v - one - t * along), 0, 1) * min(1, 2 * radius));
      continue;
    }
    float way = 1;
    if (one.y > two.y) { float2 kept = one; one = two; two = kept; way = -1; }
    float top = max(one.y, at.y), low = min(two.y, at.y + 1.0);
    if (top >= low) continue;
    float slope = (two.x - one.x) / (two.y - one.y);
    float first = at.x + 1 - (one.x + (top - one.y) * slope), last = at.x + 1 - (one.x + (low - one.y) * slope);
    sum += way * (low - top) * (abs(first - last) < 1e-4 ? clamp((first + last) / 2, 0, 1) : (grown(first) - grown(last)) / (first - last));
  }
  if (kind == 2) return best;
  sum = abs(sum);
  return kind == 0 ? min(sum, 1) : 1 - abs(1 - (sum - 2 * floor(sum / 2)));
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  float4 made = 0; float2 v = float2(at) + 0.5;
  for (int shape = 0; shape < p.shapes.x; shape++) {
    int facts = p.shapes.y + shape * factsOf;
    float opacity = table[facts + 9];
    if (opacity <= 0) continue;
    float alpha = covered(shape, at);
    if (alpha <= 0) continue;
    if (table[facts + 8] >= 0) alpha *= covered(int(table[facts + 8]), at);
    float4 colour = float4(table[facts + 12], table[facts + 13], table[facts + 14], table[facts + 15]);
    if (table[facts + 10] > 0) {
      float2 start = float2(table[facts + 20], table[facts + 21]), way = float2(table[facts + 22], table[facts + 23]) - start;
      float t = table[facts + 10] == 1 ? dot(v - start, way) / max(dot(way, way), 1e-9) : length(v - start) / max(length(way), 1e-9);
      colour = lerp(colour, float4(table[facts + 16], table[facts + 17], table[facts + 18], table[facts + 19]), clamp(t, 0, 1));
    }
    alpha *= opacity * colour.a;
    made = float4(colour.rgb * alpha, alpha) + made * (1 - alpha);
  }
  dst[at.y * p.size.x + at.x] = made;
}
