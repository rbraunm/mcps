// What a key takes out of a picture (shotLooks.py states the rule).
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // 0 chroma, 1 luma; the channel despill takes out: 1 green, 2 blue, 0 none
  float4 colour;      // the key's brightness, Cb and Cr, 0 to 1
  float4 numbers;     // tolerance, softness, despill
};
#include "common.slang"

float3 parted(float3 colour) {
  float level = brightnessOf(colour);
  return float3(level, (colour.b - level) / 1.8556 + 128.0 / 255, (colour.r - level) / 1.5748 + 128.0 / 255);
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  float4 pixel = a[at.y * p.size.x + at.x];
  float3 colour = straight(pixel);
  float level;
  if (p.how.x == 0) {
    float away = 0;
    for (int down = -1; down <= 1; down++) for (int across = -1; across <= 1; across++) {
      int2 t = clamp(at + int2(across, down), int2(0), p.size - 1);
      away += length(parted(straight(a[t.y * p.size.x + t.x])).yz - p.colour.yz) / sqrt(2.0);
    }
    away /= 9;
    level = p.numbers.y > 0 ? clamp((away - p.numbers.x) / p.numbers.y, 0, 1) : (away > p.numbers.x ? 1 : 0);
  } else {
    float y = brightnessOf(colour), low = max(0, p.colour.x - p.numbers.x), high = min(1, p.colour.x + p.numbers.x);
    float beyond = max(low - y, y - high);
    level = beyond <= 0 ? 0 : p.numbers.y > 0 ? clamp(beyond / p.numbers.y, 0, 1) : 1;
  }
  if (p.how.y == 1) colour.g -= p.numbers.z * max(0, colour.g - (colour.r + colour.b) / 2);
  if (p.how.y == 2) colour.b -= p.numbers.z * max(0, colour.b - (colour.r + colour.g) / 2);
  dst[at.y * p.size.x + at.x] = float4(colour * pixel.a, pixel.a) * level;
}
