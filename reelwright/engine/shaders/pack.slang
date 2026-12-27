// An image as bytes for a program outside: planes of green, blue and red at 16 bits (gbrp16le), for the encoder, or
// packed red, green, blue and alpha at 8 bits, colours not multiplied by the alpha, for a picture.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // 0 planes at 16 bits, 1 packed at 8; the word of the bytes put out it starts on
};
#include "common.slang"

uint level(float value, float top) { return uint(floor(clamp(value, 0, 1) * top + 0.5)); }

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  if (p.how.x == 1) {
    if (id.x >= uint(p.size.x) || id.y >= uint(p.size.y)) return;
    uint place = id.y * p.size.x + id.x;
    float3 colour = straight(a[place]);
    bytesOut[p.how.y + place] = level(colour.r, 255) | level(colour.g, 255) << 8 | level(colour.b, 255) << 16 | level(a[place].a, 255) << 24;
    return;
  }
  // Two pixels to a word; a frame's width is even.
  if (2 * id.x >= uint(p.size.x) || id.y >= uint(p.size.y)) return;
  uint first = id.y * p.size.x + 2 * id.x, plane = p.size.x * p.size.y;
  float3 one = a[first].rgb, two = a[first + 1].rgb;
  bytesOut[first / 2] = level(one.g, 65535) | level(two.g, 65535) << 16;
  bytesOut[(plane + first) / 2] = level(one.b, 65535) | level(two.b, 65535) << 16;
  bytesOut[(2 * plane + first) / 2] = level(one.r, 65535) | level(two.r, 65535) << 16;
}
