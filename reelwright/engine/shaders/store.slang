// A finished frame as the bytes an encoder takes: planar Y'CbCr of 8 bits or more, limited range, dithered. a is the frame, b the
// same at the size of the chroma. A run of the kernel writes one word, whichever plane and rows its four samples, or two of more than 8 bits, lie in.
struct Params {
  int2 size;
  int2 chroma;        // the size of b
  float4 shares;      // red and blue in the brightness; the factors of blue - Y' and red - Y'
  int4 how;           // bits a sample
};
#include "common.slang"

// The ordered dither of 8 by 8 places, 0 to 1.
float ditherAt(int2 at) {
  uint x = uint(at.x) & 7, y = uint(at.y) & 7, z = x ^ y;
  uint order = (z & 1) << 5 | (y & 1) << 4 | (z & 2) << 2 | (y & 2) << 1 | (z & 4) >> 1 | (y & 4) >> 2;
  return (float(order) + 0.5) / 64;
}

float brightness(float3 colour) { return p.shares.x * colour.r + (1 - p.shares.x - p.shares.y) * colour.g + p.shares.y * colour.b; }

uint sampleOf(int place) {
  int whole = p.size.x * p.size.y, part = p.chroma.x * p.chroma.y;
  if (place >= whole + 2 * part) return 0;
  float finer = float(1 << (p.how.x - 8));
  if (place < whole) {
    float3 colour = clamp(a[place].rgb, 0, 1);
    return uint(clamp(floor(finer * (16 + 219 * brightness(colour)) + ditherAt(int2(place % p.size.x, place / p.size.x))), 16 * finer, 235 * finer));
  }
  int plane = (place - whole) / part, own = (place - whole) % part;
  float3 colour = clamp(b[own].rgb, 0, 1);
  float level = brightness(colour), away = plane == 0 ? (colour.b - level) * p.shares.z : (colour.r - level) * p.shares.w;
  return uint(clamp(floor(finer * (128 + 224 * away) + ditherAt(int2(own % p.chroma.x, own / p.chroma.x))), 16 * finer, 240 * finer));
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int samples = p.how.x > 8 ? 2 : 4, word = int(id.y) * 2048 + int(id.x), all = (p.size.x * p.size.y + 2 * p.chroma.x * p.chroma.y + samples - 1) / samples;
  if (id.x >= 2048 || word >= all) return;
  bytesOut[word] = samples == 2 ? sampleOf(2 * word) | sampleOf(2 * word + 1) << 16
    : sampleOf(4 * word) | sampleOf(4 * word + 1) << 8 | sampleOf(4 * word + 2) << 16 | sampleOf(4 * word + 3) << 24;
}
