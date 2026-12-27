// A layer (b) laid on the stack below it (a): where both have something, the blend mode's formula of the two colours,
// then by the layer's alpha. Levels are 0 to 1; what each mode does stands beside its number. A level within a hundred
// thousandth of either end is that end, where a formula divides by what is left to it: a card may divide 255 by 255 and
// give a little less than 1.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // the mode
};
#include "common.slang"

static const float white = 1 - 1e-5, black = 1e-5;
float quotient(float above, float below, float whole) { return below <= black ? whole : above / below; }
float burn(float s, float l) { return l <= black ? 0 : max(0, 1 - (1 - s) / l); }
float dodge(float s, float l) { return l >= white ? 1 : min(1, s / (1 - l)); }

float mode(int which, float s, float l) {
  switch (which) {
    case 1: return min(1, s + l);                                                                         // add
    case 2: return (s + l) / 2;                                                                           // average
    case 3: return s * l;                                                                                 // multiply
    case 4: return 1 - (1 - s) * (1 - l);                                                                 // screen
    case 5: return s < 0.5 ? 2 * s * l : 1 - 2 * (1 - s) * (1 - l);                                       // overlay
    case 6: return l < 0.5 ? 2 * s * l : 1 - 2 * (1 - s) * (1 - l);                                       // hardLight
    case 7: return clamp(s * s + 2 * l * s * (1 - s), 0, 1);                                              // softLight
    case 8: return min(s, l);                                                                             // darken
    case 9: return max(s, l);                                                                             // lighten
    case 10: return abs(s - l);                                                                           // difference
    case 11: return s + l - 2 * s * l;                                                                    // exclusion
    case 12: return max(0, s - l);                                                                        // subtract
    case 13: return min(1, quotient(s, l, 1));                                                            // divide
    case 14: return burn(s, l);                                                                           // burn
    case 15: return dodge(s, l);                                                                          // dodge
    case 16: return l < 0.5 ? burn(s, 2 * l) : dodge(s, 2 * l - 1);                                       // vividLight
    case 17: return clamp(s + 2 * l - 1, 0, 1);                                                           // linearLight
    case 18: return l < 0.5 ? min(s, 2 * l) : max(s, 2 * l - 1);                                          // pinLight
    case 19: return s + l < white ? 0 : 1;                                                                // hardMix
    case 20: return l >= white ? 1 : min(1, s * s / (1 - l));                                                 // reflect
    case 21: return s >= white ? 1 : min(1, l * l / (1 - s));                                                 // glow
    case 22: return s <= black ? 0 : 1 - min(1, (1 - l) * (1 - l) / s);                                       // heat
    case 23: return l <= black ? 0 : 1 - min(1, (1 - s) * (1 - s) / l);                                       // freeze
    case 24: return 1 - abs(1 - s - l);                                                                   // negation
    case 25: return min(s, l) - max(s, l) + 1;                                                            // phoenix
    case 26: return abs(1 - s - l);                                                                       // extremity
    case 27: return clamp(s + l - 0.5, 0, 1);                                                             // grainMerge
    case 28: return clamp(s - l + 0.5, 0, 1);                                                             // grainExtract
    case 29: return clamp((s - 0.5) * l * 255 / 32 + 0.5, 0, 1);                                         // multiply128
    case 30: return s > l ? (l >= white ? 0 : (s - l) / (1 - l)) : (l <= black ? 0 : (l - s) / l);                // softDifference
    case 31: return sqrt(max(0, s * l));                                                                  // geometric
    case 32: return s + l <= black ? 0 : 2 * s * l / (s + l);                                                 // harmonic
    case 33: return s >= white ? 1 : s > 0.5 ? min(1, l / (2 - 2 * s)) : min(1, 2 * s * l);                   // hardOverlay
    default: {
      uint below = uint(floor(clamp(s, 0, 1) * 255 + 0.5)), above = uint(floor(clamp(l, 0, 1) * 255 + 0.5));
      return float(which == 34 ? below & above : which == 35 ? below | above : below ^ above) / 255;       // and, or, xor
    }
  }
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  if (id.x >= uint(p.size.x) || id.y >= uint(p.size.y)) return;
  int place = int(id.y) * p.size.x + int(id.x);
  float4 stack = a[place], layer = b[place];
  if (p.how.x != 0) {
    float3 s = straight(stack), l = straight(layer);
    float3 mixed = float3(mode(p.how.x, s.r, l.r), mode(p.how.x, s.g, l.g), mode(p.how.x, s.b, l.b));
    layer.rgb = layer.rgb * (1 - stack.a) + mixed * (layer.a * stack.a);
  }
  dst[place] = float4(layer.rgb + stack.rgb * (1 - layer.a), layer.a + stack.a * (1 - layer.a));
}
