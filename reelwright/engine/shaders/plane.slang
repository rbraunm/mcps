// A plane worked out from an image or from nothing: a matte, a vignette, a wipe, one level.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // 0 the image's alpha, 1 its brightness, 2 vignette, 3 to 6 a wipe to the right, left, down, up, 7 a wipe by b's green, 8 one level, 9 bytes as grey levels, with how many a row, 10 one colour, opaque
  float4 numbers;
};
#include "common.slang"

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  if (id.x >= uint(p.size.x) || id.y >= uint(p.size.y)) return;
  int place = int(id.y) * p.size.x + int(id.x);
  if (p.how.x == 10) { dst[place] = float4(p.numbers.rgb, 1); return; }
  float2 share = (float2(id.xy) + 0.5) / float2(p.size);
  float level = 0;
  if (p.how.x == 0) level = a[place].a;
  else if (p.how.x == 1) level = brightnessOf(a[place].rgb);
  else if (p.how.x == 2) {
    float x = clamp((length(share * 2 - 1) / sqrt(2.0) - p.numbers.y) / p.numbers.z + 0.5, 0, 1);
    level = 1 - p.numbers.x * x * x * (3 - 2 * x);
  } else if (p.how.x == 8) level = p.numbers.x;
  else if (p.how.x == 9) level = float(byteAt(id.y * uint(p.how.y) + id.x)) / 255;
  else {
    float order = p.how.x == 3 ? share.x : p.how.x == 4 ? 1 - share.x : p.how.x == 5 ? share.y : p.how.x == 6 ? 1 - share.y : b[place].g;
    level = p.numbers.y > 0 ? clamp((p.numbers.x * (1 + p.numbers.y) - order) / p.numbers.y, 0, 1) : (order < p.numbers.x - 1e-6 ? 1 : 0);
  }
  dst[place] = float4(level);
}
