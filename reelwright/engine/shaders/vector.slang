// Shapes drawn in the order they are listed, each over the ones before: a filled outline by the exact share of the pixel it
// covers, or a line whose half width goes evenly from point to point, round at its ends and joints. A shape may be shown
// inside another alone, and its colour may go over into a second along a line or about a point.
//
// A shape's segments are in units of its own, and a pixel is brought to them: it is there a square whose side is the pixel's,
// taken as upright, so a turned shape covers it by the share an upright pixel would have.
struct Params {
  int2 size;
  int2 shapes;        // how many
  int4 box;           // left, top, right and bottom of all of them together: beyond it there is nothing
};
#include "common.slang"
// a: factsOf rows a shape: kind, where its bands stand in the lists, how many, its opacity; the box of its geometry; what
// brings a pixel to it (cosine and sine over its scale, and where it lies); where its bands start, how high one is, the shape
// it shows inside or -1, its gradient; its colour; the second; where the gradient runs; a pixel's side there, the factor of
// its widths, what is added to them, its taper; the share of a run where it starts and where it ends,
// how far beyond its segments it reaches.
// The table: eight numbers a segment (x, y, half a width, how far along at either end). The lists: per band where its segments'
// numbers start and how many there are, then those numbers.
static const int factsOf = 9, segmentNumbers = 8;

float grown(float t) { return t <= 0 ? 0 : t < 1 ? t * t / 2 : t - 0.5; }

// How much of a pixel a shape covers.
float covered(int shape, float2 at) {
  int row = shape * factsOf; float4 facts = a[row], box = a[row + 1], way = a[row + 2], bands = a[row + 3], pen = a[row + 7], run = a[row + 8];
  if (facts.z <= 0) return 0;
  float2 away = at - way.zw, v = float2(way.x * away.x + way.y * away.y, way.x * away.y - way.y * away.x);
  float side = pen.x, reach = side + run.z;
  if (v.x + reach < box.x || v.y + reach < box.y || v.x - reach > box.z || v.y - reach > box.w) return 0;
  int first = clamp(int(floor((v.y - (facts.x == 2 ? reach : side / 2) - bands.x) / bands.y)), 0, int(facts.z) - 1);
  int last = clamp(int(floor((v.y + (facts.x == 2 ? reach : side / 2) - bands.x) / bands.y)), 0, int(facts.z) - 1);
  float sum = 0, best = 0; float2 corner = v / side - 0.5;
  for (int band = first; band <= last; band++) {
    uint own = uint(facts.y) + 2 * uint(band), start = lists[own], count = lists[own + 1];
    // What of the pixel lies in this band, so that a segment that reaches into two counts once.
    float upper = band == first ? corner.y : max(corner.y, (bands.x + band * bands.y) / side);
    float lower = band == last ? corner.y + 1 : min(corner.y + 1, (bands.x + (band + 1) * bands.y) / side);
    for (uint place = start; place < start + count; place++) {
      uint line = lists[place];
      float2 one = float2(table[line], table[line + 1]) / side, two = float2(table[line + 4], table[line + 5]) / side;
      if (facts.x == 2) {
        float2 low = float2(table[line + 2], table[line + 3]), high = float2(table[line + 6], table[line + 7]);
        if (high.y < run.x || low.y > run.y) continue;
        float2 middle = corner + 0.5, along = two - one; float t = dot(middle - one, along) / max(dot(along, along), 1e-9);
        float whole = max(high.y - low.y, 1e-9);
        t = clamp(t, max(0, (run.x - low.y) / whole), min(1, (run.y - low.y) / whole));
        float radius = lerp(low.x, high.x, t) * pen.y;
        if (pen.w > 0) {
          float share = clamp((lerp(low.y, high.y, t) - run.x) / max(run.y - run.x, 1e-6), 0, 1);
          radius *= pen.w == 1 ? min(1, 2.5 * share) : pen.w == 2 ? min(1, 2.5 * (1 - share)) : pow(sin(3.14159265 * share), 0.7);
        }
        radius = (radius + pen.z) / side;
        best = max(best, clamp(0.5 + max(radius, 0.5) - length(middle - one - t * along), 0, 1) * min(1, 2 * radius));
        continue;
      }
      float turn = 1;
      if (one.y > two.y) { float2 kept = one; one = two; two = kept; turn = -1; }
      float top = max(one.y, upper), low = min(two.y, lower);
      if (top >= low) continue;
      float slope = (two.x - one.x) / (two.y - one.y);
      float start = corner.x + 1 - (one.x + (top - one.y) * slope), end = corner.x + 1 - (one.x + (low - one.y) * slope);
      sum += turn * (low - top) * (abs(start - end) < 1e-4 ? clamp((start + end) / 2, 0, 1) : (grown(start) - grown(end)) / (start - end));
    }
  }
  if (facts.x == 2) return best;
  sum = abs(sum);
  return facts.x == 0 ? min(sum, 1) : 1 - abs(1 - (sum - 2 * floor(sum / 2)));
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  if (at.x < p.box.x || at.y < p.box.y || at.x >= p.box.z || at.y >= p.box.w) { dst[at.y * p.size.x + at.x] = float4(0); return; }
  float4 made = 0; float2 v = float2(at) + 0.5;
  for (int shape = 0; shape < p.shapes.x; shape++) {
    int row = shape * factsOf; float4 facts = a[row];
    if (facts.w <= 0) continue;
    float alpha = covered(shape, v);
    if (alpha <= 0) continue;
    float4 bands = a[row + 3], colour = a[row + 4];
    if (bands.z >= 0) alpha *= covered(int(bands.z), v);
    if (bands.w > 0) {
      float2 start = a[row + 6].xy, way = a[row + 6].zw - start;
      float t = bands.w == 1 ? dot(v - start, way) / max(dot(way, way), 1e-9) : length(v - start) / max(length(way), 1e-9);
      colour = lerp(colour, a[row + 5], clamp(t, 0, 1));
    }
    alpha *= facts.w * colour.a;
    made = float4(colour.rgb * alpha, alpha) + made * (1 - alpha);
  }
  dst[at.y * p.size.x + at.x] = made;
}
