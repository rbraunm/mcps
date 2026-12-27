// Two images made one, pixel by pixel, for the looks and the transitions.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // what is done, 1 for light
  float4 numbers;
};
#include "common.slang"

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  if (id.x >= uint(p.size.x) || id.y >= uint(p.size.y)) return;
  int place = int(id.y) * p.size.x + int(id.x);
  float4 one = a[place], two = b[place], made = one;
  switch (p.how.x) {
    case 0: made = lerp(one, two, p.numbers.x); break;                                       // two for one by a share
    case 1: made = lerp(one, two, c[place].a); break;                                        // two for one by a plane
    case 2: made.rgb = clamp(one.rgb + p.numbers.x * (one.rgb - two.rgb), 0, one.a); break;  // sharpened against a blur
    case 3: {                                                                                // the bright part of one
      float3 level = straight(one);
      float3 bright = p.how.y != 0 ? toLight(clamp(level, 0, 4)) * smoothstep(p.numbers.y, 1, max(level.r, max(level.g, level.b))) * p.numbers.x
        : clamp(p.numbers.x * (level - p.numbers.y) / (1 - p.numbers.y), 0, 1);
      made = float4(bright * one.a, one.a);
      break;
    }
    case 4: made.rgb = one.rgb + (one.a - one.rgb) * clamp(two.rgb, 0, 1); break;            // screened with a glow
    case 5: made.rgb = min(one.rgb + two.rgb * one.a, one.a); break;                         // a glow added
    case 6: made.rgb = toLevel(toLight(straight(one)) + two.rgb) * one.a; break;             // light added to it
    case 7: made = one * two.a; break;                                                       // kept where a plane leaves it
    case 9: made.rgb = one.rgb * two.a; break;                                               // darkened by a plane
    case 10: made.rgb = min(one.rgb * p.numbers.x, one.a); break;                            // brightened by a number
    case 11: made = lit(one); break;                                                         // as light
    case 12: made = shown(float4(max(one.rgb, 0), clamp(one.a, 0, 1))); break;               // light as it is shown
    case 13: made.rgb = toLevel(toLight(straight(one)) + two.rgb * p.numbers.rgb) * one.a; break;  // tinted light added to it
    case 14: made = max(one, two * p.numbers.x); break;                                         // the brighter of it and a fainter one
    case 15: {                                                                               // a veil where two is the lighter
      float3 veil = p.how.y != 0 ? toLight(straight(two)) : straight(two), own = p.how.y != 0 ? toLight(straight(one)) : straight(one);
      own += p.numbers.x * max(veil - own, 0);
      made.rgb = (p.how.y != 0 ? toLevel(own) : own) * one.a;
      break;
    }
    case 8: made.rgb = clamp(one.rgb + (two.rgb - 128.0 / 255) * one.a, 0, one.a); break;      // a grain about 128
  }
  dst[place] = made;
}
