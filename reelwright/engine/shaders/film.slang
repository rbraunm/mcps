// Film's grain on a picture: soft clumps of a size, worked out from the frame's number and a seed alone, strongest in the
// middle tones, partly one for all colours and partly each colour's own.
struct Params {
  int2 size;
  int2 frame;         // the frame of the timeline; the seed
  float4 numbers;     // the amount; a clump's size in pixels; the share that is each colour's own; how evenly it lies over dark and light
};
#include "common.slang"

float gaussAt(int2 cell, uint layer) {
  uint h = uint(cell.x) * 0x8da6b343u ^ uint(cell.y) * 0xd8163841u ^ uint(p.frame.x) * 0xcb1ab31fu ^ (uint(p.frame.y) * 4 + layer) * 0x9e3779b9u;
  float sum = 0;
  for (int turn = 0; turn < 3; turn++) { h ^= h >> 16; h *= 0x7feb352du; h ^= h >> 15; h *= 0x846ca68bu; h ^= h >> 16; sum += float(h & 0xffffu) / 65535 + float(h >> 16) / 65535; }
  return (sum - 3) * 1.41421356;
}
float clumps(float2 v, uint layer) {
  float2 q = v / max(p.numbers.y / 2, 0.5) - 0.5; int2 low = int2(floor(q)); float sum = 0, square = 0;
  for (int down = -1; down <= 2; down++) for (int across = -1; across <= 2; across++) {
    int2 cell = low + int2(across, down); float2 away = q - float2(cell);
    float weight = exp(-0.9 * dot(away, away)); sum += weight * gaussAt(cell, layer); square += weight * weight;
  }
  return sum / sqrt(square);
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  float4 pixel = a[at.y * p.size.x + at.x]; float3 colour = straight(pixel); float2 v = float2(at) + 0.5;
  float x = clamp(brightnessOf(colour), 0, 1), tone = lerp(0.35 + 2.6 * x * (1 - x), min(1, 0.12 + 20 * min(x, 1 - x)), p.numbers.w);
  float3 own = float3(clumps(v, 1), clumps(v, 2), clumps(v, 3));
  float3 grain = lerp(float3(clumps(v, 0)), own, p.numbers.z);
  dst[at.y * p.size.x + at.x] = float4(clamp(colour + grain * tone * p.numbers.x * 0.055, 0, 1) * pixel.a, pixel.a);
}
