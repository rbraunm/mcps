// A picture bent: every pixel takes the bilinear mean of the picture around the place the bend brings it from. Beyond the
// picture's edge the picture goes on as in a mirror, or there is nothing.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // the bend; 1 to mean light, 2 for nothing beyond the edge; pins in the table
  float4 centre;      // a point; a radius; an amount
  float4 more;        // displace: across, down; size and evolution. wave: length, phase, direction
};
#include "common.slang"

float randomAt(int x, int y, int z, uint seed) {
  uint h = uint(x) * 0x8da6b343u ^ uint(y) * 0xd8163841u ^ uint(z) * 0xcb1ab31fu ^ seed * 0x9e3779b9u;
  h ^= h >> 16; h *= 0x7feb352du; h ^= h >> 15; h *= 0x846ca68bu; h ^= h >> 16;
  return float(h) / 4294967295.0 * 2 - 1;
}
float wander(float3 at, uint seed) {
  int3 low = int3(floor(at)); float3 share = at - float3(low); share = share * share * (3 - 2 * share);
  float sum = 0;
  for (int corner = 0; corner < 8; corner++) {
    int3 way = int3(corner & 1, corner >> 1 & 1, corner >> 2);
    float3 weight = float3(way.x != 0 ? share.x : 1 - share.x, way.y != 0 ? share.y : 1 - share.y, way.z != 0 ? share.z : 1 - share.z);
    sum += weight.x * weight.y * weight.z * randomAt(low.x + way.x, low.y + way.y, low.z + way.z, seed);
  }
  return sum;
}
float cloud(float3 at, uint seed) { return wander(at, seed) + wander(at * 2.03, seed + 1) / 2 + wander(at * 4.01, seed + 2) / 4; }

float4 pixelAt(int2 t) {
  if ((p.how.y & 2) != 0 && (any(t < 0) || any(t >= p.size))) return float4(0);
  t = ((t % (2 * p.size)) + 2 * p.size) % (2 * p.size);
  t = min(t, 2 * p.size - 1 - t);
  float4 pixel = a[t.y * p.size.x + t.x];
  return (p.how.y & 1) != 0 ? lit(pixel) : pixel;
}
float4 sampled(float2 place) {
  float2 q = place - 0.5, low = floor(q), share = q - low; int2 t = int2(low);
  return lerp(lerp(pixelAt(t), pixelAt(t + int2(1, 0)), share.x), lerp(pixelAt(t + int2(0, 1)), pixelAt(t + int2(1, 1)), share.x), share.y);
}

// Where the pins, taken backwards, bring a point from: the rigid move that fits them best about it, near pins counting most
// (Schaefer, McPhail and Warren's moving least squares).
float2 unpinned(float2 v) {
  float whole = 0; float2 from = 0, to = 0;
  for (int pin = 0; pin < p.how.z; pin++) {
    float2 rest = float2(table[4 * pin], table[4 * pin + 1]), held = float2(table[4 * pin + 2], table[4 * pin + 3]);
    float w = pow(max(dot(v - held, v - held), 1e-3), -p.centre.w);
    whole += w; from += w * held; to += w * rest;
  }
  from /= whole; to /= whole;
  float2 turned = 0;
  for (int pin = 0; pin < p.how.z; pin++) {
    float2 rest = float2(table[4 * pin], table[4 * pin + 1]) - to, held = float2(table[4 * pin + 2], table[4 * pin + 3]) - from;
    float w = pow(max(dot(v - held - from, v - held - from), 1e-3), -p.centre.w);
    float2 away = v - from;
    // held * conj(away) turned onto rest, summed as complex numbers.
    turned += w * float2(rest.x * (held.x * away.x + held.y * away.y) - rest.y * (held.x * away.y - held.y * away.x),
      rest.y * (held.x * away.x + held.y * away.y) + rest.x * (held.x * away.y - held.y * away.x));
  }
  float far = length(turned);
  return far < 1e-9 ? v - from + to : turned / far * length(v - from) + to;
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  int2 at = int2(id.xy);
  if (at.x >= p.size.x || at.y >= p.size.y) return;
  int own = at.y * p.size.x + at.x;
  float2 v = float2(at) + 0.5, from = v, away = v - p.centre.xy;
  float radius = max(p.centre.z, 1e-3), amount = p.centre.w, far = length(away);
  switch (p.how.x) {
    case 0: { float3 map = straight(b[own]); from = v - p.more.xy * (2 * brightnessOf(map) - 1) * b[own].a; break; }      // by a map
    case 1: {                                                                                                          // turbulence
      float3 place = float3(v / max(p.more.z, 1), p.more.w);
      from = v - p.more.xy * float2(cloud(place, uint(p.how.w)), cloud(place + 91.7, uint(p.how.w) + 7)); break; }
    case 2: { float2 along = float2(cos(p.more.z), sin(p.more.z));                                                      // wave
      from = v - float2(-along.y, along.x) * amount * sin(6.28318530718 * (dot(v, along) / max(p.more.x, 1) + p.more.y)); break; }
    case 3: if (far < radius) { float x = 1 - far / radius, turn = -amount * x * x * (3 - 2 * x), c = cos(turn), s = sin(turn);  // twirl
      from = p.centre.xy + float2(c * away.x - s * away.y, s * away.x + c * away.y); } break;
    case 4: if (far < radius) { float x = 1 - far * far / (radius * radius); from = p.centre.xy + away * (1 - amount * x * x); } break;  // bulge
    case 5: { float2 half = float2(p.size) / 2; float r = length((v - half) / length(half));                              // lens
      from = half + (v - half) * (1 + amount * r * r) / (1 + max(amount, 0)); break; }
    case 6: from = unpinned(v); break;                                                                                 // pins
  }
  if (p.how.x == 7) {                                                                                                  // aberration
    float2 half = float2(p.size) / 2, out = (v - half) / length(half);
    float4 red = sampled(v - out * amount), green = sampled(v), blue = sampled(v + out * amount);
    if ((p.how.y & 1) != 0) { red = shown(red); green = shown(green); blue = shown(blue); }
    dst[own] = float4(red.r, green.g, blue.b, max(green.a, max(red.a, blue.a)));
    return;
  }
  float4 made = sampled(from);
  dst[own] = (p.how.y & 1) != 0 ? shown(made) : made;
}
