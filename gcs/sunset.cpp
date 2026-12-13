// HLG to SDR for the iPhone take. Preserve neutral greys and apply a single
// luminance curve. No masks, local contrast, synthetic blur or shadow tint.
#include <Accelerate/Accelerate.h>
#include <algorithm>
#include <array>
#include <cstdint>
#include <dispatch/dispatch.h>

namespace {
constexpr int W = 1920, H = 1080, N = W * H;
using Pixel = std::array<uint8_t, 4>;
inline uint8_t byte(float x) { return uint8_t(std::clamp(x + .5f, 0.f, 255.f)); }
} // namespace

// Input is full range, planar G,B,R in the camera's HLG signal space.
// Use a gentle HLG-compatible display curve. Compress wide-gamut chroma
// towards the camera hues instead of expanding red-blue contrast in skin.
extern "C" int grade(const uint16_t *gbr, Pixel *out) {
    dispatch_apply(H, DISPATCH_APPLY_AUTO, ^(size_t y) {
      for (int x = 0; x < W; ++x) {
          int i = y * W + x;
          float r = gbr[i + 2 * N] / 257.f;
          float g = gbr[i] / 257.f;
          float b = gbr[i + N] / 257.f;
          float luma = .2627f * r + .6780f * g + .0593f * b;
          float v = luma / 255.f;
          float grey = luma - 8.f - 4.f * v + 8.f * v * v;
          out[i] = {byte(grey + 1.14f * (r - luma) + .075f * (g - b)),
                    byte(grey + 1.1f * (g - luma)), byte(grey + 1.11f * (b - luma)), 255};
      }
    });
    return 0;
}

// x,y = center of the source crop (top left coordinates), sw = crop width.
extern "C" int shot(Pixel *src, Pixel *dst, int w, int h, float x, float y, float sw) {
    float s = w / sw;
    vImage_AffineTransform m{s, 0, 0, s, w * .5f - s * x, h * .5f - s * (H - y)};
    vImage_Buffer in{src, H, W, W * 4}, out{dst, size_t(h), size_t(w), size_t(w) * 4};
    return vImageAffineWarp_ARGB8888(&in, &out, nullptr, &m, nullptr,
                                     kvImageEdgeExtend | kvImageHighQualityResampling);
}
