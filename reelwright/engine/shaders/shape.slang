// How much of every pixel a drawn mask covers (shotMasks.py states the rule), joined to what the masks before it left
// (a, by its alpha). The plane put out holds it in every channel.
struct Params {
  int2 size;
  int2 spare;         // so that what follows lies on sixteen bytes in every build
  int4 how;           // 0 rectangle, 1 ellipse, 2 outline, 3 the plane b as it is; 0 add, 1 subtract, 2 intersect; 1 inverted; an outline's sides
  int4 first;         // 1 for the first mask
  float4 across;      // where a pixel's centre lies in the mask's own pixels: x = across.x * column + across.y * row + across.z
  float4 down;
  float4 box;         // the centre, half the width, half the height
  float4 more;        // cosine and sine of the turn, the width of the edge
};
#include "common.slang"

float insideBy(float2 at) {
  if (p.how.x == 2) {
    float nearest = 1e30; bool inside = false;
    for (int side = 0; side < p.how.w; side++) {
      float2 from = float2(table[4 * side], table[4 * side + 1]), to = float2(table[4 * side + 2], table[4 * side + 3]), along = to - from;
      float share = clamp(dot(at - from, along) / max(dot(along, along), 1e-12), 0, 1);
      nearest = min(nearest, length(at - from - share * along));
      if ((from.y > at.y) != (to.y > at.y) && at.x < (to.x - from.x) * (at.y - from.y) / (to.y - from.y) + from.x) inside = !inside;
    }
    return inside ? nearest : -nearest;
  }
  float2 away = at - p.box.xy, turned = float2(p.more.x * away.x + p.more.y * away.y, -p.more.y * away.x + p.more.x * away.y);
  if (p.box.z <= 0 || p.box.w <= 0) return -1e30;
  if (p.how.x == 0) {
    float2 beyond = abs(turned) - p.box.zw;
    return beyond.x <= 0 && beyond.y <= 0 ? -max(beyond.x, beyond.y) : -length(max(beyond, 0));
  }
  float2 share = turned / p.box.zw;
  float reach = length(share), steep = length(share / p.box.zw);
  return steep < 1e-9 ? min(p.box.z, p.box.w) : reach * (1 - reach) / steep;
}

[shader("compute")] [numthreads(8, 8, 1)]
void work(uint3 id : SV_DispatchThreadID) {
  if (id.x >= uint(p.size.x) || id.y >= uint(p.size.y)) return;
  int place = int(id.y) * p.size.x + int(id.x);
  float3 pixel = float3(float2(id.xy), 1);
  float level = p.how.x == 3 ? b[place].a : clamp(0.5 + insideBy(float2(dot(p.across.xyz, pixel), dot(p.down.xyz, pixel))) / p.more.z, 0, 1);
  if (p.how.z != 0) level = 1 - level;
  float before = p.first.x != 0 ? (p.how.y == 0 ? 0 : 1) : a[place].a;
  float left = p.how.y == 0 ? max(before, level) : p.how.y == 1 ? min(before, 1 - level) : min(before, level);
  dst[place] = float4(left);
}
