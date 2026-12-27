// The stored pixels of a source as an image, upright, its colours at the picture's own size of chroma put between the
// samples by the weights ffmpeg's scaler has for bicubic (0 and 0.6), so that a shot looks the same in a piece ffmpeg
// makes alone. Planar Y'CbCr or R'G'B' or grey, with or without alpha, or packed bytes.
struct Params {
  int2 stored;        // the size stored
  int2 size;          // the size upright
  int4 planes;        // where the planes start, in samples: the first, the second, the third, alpha (-1 for none)
  int4 chroma;        // the chroma's size, by how many times it is smaller across and down
  int4 kind;          // 0 Y'CbCr, 1 R'G'B' planes, 2 grey, 3 packed; bits a sample is stored in; samples a packed pixel; mirrored
  int4 turn;          // quarter turns counter-clockwise; 1 for alpha stored premultiplied
  float4 levels;      // black and white of the brightness, half the reach of the chroma, the largest sample
  float4 matrix;      // red from Cr, green from Cb, green from Cr, blue from Cb
};
#include "common.slang"

float sampleAt(int place) { return p.kind.y > 8 ? float(shortAt(uint(place))) : float(byteAt(uint(place))); }

// swscale's bicubic with B = 0 and C = 0.6.
float cubic(float x) {
  x = abs(x);
  return x < 1 ? ((1.4 * x - 2.4) * x) * x + 1 : x < 2 ? ((-0.6 * x + 3) * x - 4.8) * x + 2.4 : 0;
}

float chromaAt(int plane, float2 at) {
  float2 low = floor(at), share = at - low;
  float sum = 0;
  for (int down = -1; down <= 2; down++) {
    if (p.chroma.w == 1 && down != 0) continue;
    float weight = p.chroma.w == 1 ? 1 : cubic(share.y - down);
    for (int across = -1; across <= 2; across++) {
      if (p.chroma.z == 1 && across != 0) continue;
      int2 t = clamp(int2(low) + int2(across, down), int2(0), p.chroma.xy - 1);
      sum += weight * (p.chroma.z == 1 ? 1 : cubic(share.x - across)) * sampleAt(plane + t.y * p.chroma.x + t.x);
    }
  }
  return sum;
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  // Back from the upright picture to the stored one: the turn undone, then the mirroring.
  int2 t = p.turn.x == 0 ? at : p.turn.x == 1 ? int2(p.stored.x - 1 - at.y, at.x) : p.turn.x == 2 ? p.stored - 1 - at : int2(at.y, p.stored.y - 1 - at.x);
  if (p.kind.w != 0) t.x = p.stored.x - 1 - t.x;
  int place = t.y * p.stored.x + t.x;
  float3 colour; float alpha = 1;
  if (p.kind.x == 0) {
    float level = (sampleAt(p.planes.x + place) - p.levels.x) / (p.levels.y - p.levels.x);
    float2 c = (float2(t) + 0.5) / float2(p.chroma.zw) - 0.5;
    float middle = (p.levels.w + 1) / 2;
    float blue = (chromaAt(p.planes.y, c) - middle) / p.levels.z, red = (chromaAt(p.planes.z, c) - middle) / p.levels.z;
    colour = float3(level + p.matrix.x * red, level - p.matrix.y * blue - p.matrix.z * red, level + p.matrix.w * blue);
  } else if (p.kind.x == 1) {
    colour = float3(sampleAt(p.planes.x + place), sampleAt(p.planes.y + place), sampleAt(p.planes.z + place)) / p.levels.w;
  } else if (p.kind.x == 2) {
    colour = float3(sampleAt(p.planes.x + place) / p.levels.w);
  } else {
    int first = place * p.kind.z;
    colour = float3(sampleAt(first), sampleAt(first + 1), sampleAt(first + 2)) / p.levels.w;
    if (p.kind.z == 4) alpha = sampleAt(first + 3) / p.levels.w;
  }
  if (p.kind.x != 3 && p.planes.w >= 0) alpha = sampleAt(p.planes.w + place) / p.levels.w;
  dst[at.y * p.size.x + at.x] = float4(clamp(colour, 0, 1) * (p.turn.y != 0 ? 1 : alpha), alpha);
}
