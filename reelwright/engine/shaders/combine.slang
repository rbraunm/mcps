// Two images made one, pixel by pixel, for the looks and the transitions.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // what is done, 1 for light
  float4 numbers;
};
#include "common.slang"

// Light added to a picture; where the picture is transparent the light shows by itself, as opaque as it is bright.
float4 lightened(float4 pixel, float3 light) {
  float3 level = toLevel(max(light, 0));
  float alpha = pixel.a + (1 - pixel.a) * min(1, max(level.r, max(level.g, level.b)));
  return alpha <= 1e-6 ? float4(0) : float4(toLevel((toLight(straight(pixel)) * pixel.a + light) / alpha) * alpha, alpha);
}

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
    case 6: made = lightened(one, two.rgb); break;                                           // light added to it
    case 7: made = one * two.a; break;                                                       // kept where a plane leaves it
    case 9: made.rgb = one.rgb * two.a; break;                                               // darkened by a plane
    case 10: made.rgb = min(one.rgb * p.numbers.x, one.a); break;                            // brightened by a number
    case 11: made = lit(one); break;                                                         // as light
    case 12: made = shown(float4(max(one.rgb, 0), clamp(one.a, 0, 1))); break;               // light as it is shown
    case 13: made = lightened(one, two.rgb * p.numbers.rgb); break;                          // tinted light added to it
    case 16: {                                                                               // as opaque as what is known of it allows
      made.a = smoothstep(0.0, p.numbers.x, one.a); made.rgb = straight(one) * made.a;
      break;
    }
    case 17: made = 1 - one; break;                                                          // the rest of a plane
    case 14: made = max(one, two * p.numbers.x); break;                                         // the brighter of it and a fainter one
    case 15: {                                                                               // a veil where two is the lighter
      float3 veil = p.how.y != 0 ? toLight(straight(two)) : straight(two), own = p.how.y != 0 ? toLight(straight(one)) : straight(one);
      own += p.numbers.x * max(veil - own, 0);
      made.rgb = (p.how.y != 0 ? toLevel(own) : own) * one.a;
      break;
    }
  }
  dst[place] = made;
}
