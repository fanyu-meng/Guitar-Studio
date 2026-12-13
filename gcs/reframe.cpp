// Optional macOS fast path for gcs/reframe.py (Accelerate / vImage).
// Any frame size. reframe.py has a numpy/Pillow fallback with the same maths.
#include <Accelerate/Accelerate.h>
#include <algorithm>
#include <array>
#include <cstdint>
#include <dispatch/dispatch.h>

namespace {
using Pixel = std::array<uint8_t, 4>;
inline uint8_t byte(float x) { return uint8_t(std::clamp(x + .5f, 0.f, 255.f)); }
} // namespace

// "natural" HLG -> SDR grade. Input: full-range planar G,B,R (16 bit) in the
// camera's HLG signal space. Keeps neutral greys neutral and applies a single
// luminance curve; wide-gamut chroma is compressed towards the camera hues.
extern "C" int grade(const uint16_t *gbr, Pixel *out, int W, int H) {
    const size_t N = size_t(W) * H;
    dispatch_apply(size_t(H), DISPATCH_APPLY_AUTO, ^(size_t y) {
      for (int x = 0; x < W; ++x) {
          size_t i = y * W + x;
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

// Scale/translate a crop of src (W x H RGBA) into dst (w x h RGBA).
// x, y = centre of the crop in top-left source coordinates, sw = crop width.
extern "C" int shot(Pixel *src, int W, int H, Pixel *dst, int w, int h, float x, float y, float sw) {
    float s = w / sw;
    vImage_AffineTransform m{s, 0, 0, s, w * .5f - s * x, h * .5f - s * (H - y)};
    vImage_Buffer in{src, size_t(H), size_t(W), size_t(W) * 4};
    vImage_Buffer out{dst, size_t(h), size_t(w), size_t(w) * 4};
    return vImageAffineWarp_ARGB8888(&in, &out, nullptr, &m, nullptr,
                                     kvImageEdgeExtend | kvImageHighQualityResampling);
}
