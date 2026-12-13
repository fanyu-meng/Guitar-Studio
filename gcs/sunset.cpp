// Fast single-pass grade and subpixel reframing for the 1080p iPhone HLG take.
// Pixel buffers are owned by the caller. No I/O and no persistent image cache.
#include <Accelerate/Accelerate.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <dispatch/dispatch.h>
#include <vector>

namespace {
constexpr int W = 1920, H = 1080, N = W * H;
using Pixel = std::array<uint8_t, 4>;
inline float sat(float x) { return std::clamp(x, 0.f, 1.f); }
inline float smooth(float x) {
    x = sat(x);
    return x * x * (3 - 2 * x);
}
inline uint8_t byte(float x) { return uint8_t(255.f * sat(x) + .5f); }

// Invert BT.2100 HLG, then use a print curve that compresses the top stop.
struct Tables {
    float linear[65536], print[65536];
    Tables() {
        constexpr float a = .17883277f, b = .28466892f, c = .55991073f;
        const float tones[] = {.022, .031, .083, .176, .307, .455, .592, .727, .825, .919, .986};
        for (int i = 0; i < 65536; i++) {
            float v = i / 65535.f;
            linear[i] = v <= .5f ? v * v / 3 : (expf((v - c) / a) + b) / 12;
            float u = (v <= 1.f / 12 ? sqrtf(3 * v) : a * logf(12 * v - b) + c) * 10;
            int k = std::min(9, int(u));
            print[i] = tones[k] + (u - k) * (tones[k + 1] - tones[k]);
        }
    }
    float tone(float x) const { return print[int(sat(x) * 65535 + .5f)]; }
};
const Tables lut;
} // namespace

extern "C" int grade(const uint16_t *gbr, Pixel *out) {
    std::vector<Pixel> temp(N), blurred(N), soft(N);
    Pixel *src = temp.data();
    dispatch_apply(H, DISPATCH_APPLY_AUTO, ^(size_t y) {
      for (int x = 0; x < W; x++) {
          int i = y * W + x;
          float r = lut.linear[gbr[2 * N + i]], g = lut.linear[gbr[i]], b = lut.linear[gbr[N + i]];
          // BT.2020 -> BT.709 in linear light with a soft chroma reduction.
          float R = lut.tone(1.56f * r - .49f * g - .07f * b);
          float G = lut.tone(-.11f * r + 1.12f * g - .01f * b);
          float B = lut.tone(-.016f * r - .09f * g + 1.106f * b);
          float grey = .22f * R + .71f * G + .07f * B;
          float cold = smooth((.42f - grey) / .39f);
          float gold = smooth((G - B - .15f) * 4.0f);
          // Separate the warm fretboard and hands from soft neutral surfaces.
          float chroma = (float(gbr[2 * N + i]) - gbr[N + i]) / 65535.f;
          float zone = std::max(smooth((x - 700.f) / 330.f), smooth((395.f - x) / 300.f));
          float room = zone * (1 - smooth((chroma - .067f) / .13f)) * smooth((grey - .12f) / .27f);
          room = std::max(room, smooth((x - 1180.f) / 300.f) * smooth((y - 552.f) / 180.f));
          room = std::max(room, smooth((B - R) * 6) * smooth((360.f - y) / 185.f));
          R = .96f * R + .04f * grey + .004f - .009f * cold;
          G = .96f * G + .04f * grey + .013f * cold - .047f * gold;
          B = .94f * B + .06f * grey + .042f * cold - .015f + .046f * gold;
          src[i] = {byte(R), byte(G), byte(B), byte(room)};
      }
    });
    vImage_Buffer in{src, H, W, W * 4}, low{blurred.data(), H, W, W * 4},
        detail{soft.data(), H, W, W * 4};
    if (vImageBoxConvolve_ARGB8888(&in, &low, nullptr, 0, 0, 17, 17, nullptr, kvImageEdgeExtend) ||
        vImageBoxConvolve_ARGB8888(&in, &detail, nullptr, 0, 0, 5, 5, nullptr, kvImageEdgeExtend))
        return -1;
    const Pixel *blur = blurred.data(), *sm = soft.data();
    dispatch_apply(H, DISPATCH_APPLY_AUTO, ^(size_t y) {
      float dy = (y - 575.f) / 620.f;
      for (int x = 0; x < W; x++) {
          int i = y * W + x;
          float dx = (x - 820.f) / 1020.f;
          float light = 1.019f - .22f * (dx * dx + dy * dy);
          float key = (.14f * blur[i][3] + .43f * sm[i][3] + .43f * src[i][3]) / 255;
          float amount = key * (.51f + .49f * smooth((x - 825.f) / 420.f));
          float luma = (blur[i][0] + 2 * blur[i][1] + blur[i][2]) * .25f;
          for (int c = 0; c < 3; c++) {
              float fg = src[i][c] + .31f * (src[i][c] - sm[i][c]);
              float defocus = smooth(blur[i][3] / 230.f) * .78f;
              float bg = (1 - defocus) * src[i][c] + defocus * (.58f * blur[i][c] + .42f * luma);
              bg = bg * (.55f - .035f * c) + 4.f;
              float col = (fg + amount * (bg - fg)) * light;
              out[i][c] = byte((col + .5f) / 255);
          }
          out[i][3] = 255;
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
