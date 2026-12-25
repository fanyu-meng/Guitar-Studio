"""Styled cover images: the song name and the artist, nothing else.

    cover:
      style: neon                    # poster | neon | editorial | minimal | sleeve
      frames: {landscape: 41.8, portrait: 22.0}   # project seconds (default: sharpest frame)
      focus: {portrait: 0.21}        # horizontal centre of the portrait crop, 0..1 of the frame

Every style renders 16:9, 3:4 and 9:16 from one landscape frame (portrait sizes
get their own frame and crop). Fonts are macOS system fonts with fallbacks.
"""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .titles import TEXT_FONTS, TITLE_FONTS, _spaced, _spaced_width, find_font, font_file

STYLES = ("poster", "neon", "editorial", "minimal", "sleeve")
LABELS = {"poster": "海报粗体", "neon": "80年代霓虹", "editorial": "杂志衬线",
          "minimal": "极简", "sleeve": "唱片封套"}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _font(name: str, index: int, size: int, fallback=TITLE_FONTS) -> ImageFont.FreeTypeFont:
    return font_file(name, max(int(size), 8), index, fallback)


def _sized(name, index, text, spacing, width, max_size, fallback=TITLE_FONTS):
    """The font at the largest size <= max_size whose text fits `width`."""
    f = _font(name, index, max_size, fallback)
    d = ImageDraw.Draw(Image.new("L", (4, 4)))
    w = _spaced_width(d, text, f, spacing)
    if w > width:
        f = _font(name, index, max_size * width / w * 0.995, fallback)
    return f


def _balanced(text: str, lines: int = 2) -> list[str]:
    """Split text into `lines` lines of similar length (on spaces)."""
    words = text.split()
    if lines <= 1 or len(words) < 2:
        return [text]
    best, best_cost = [text], 1e9
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        cost = abs(len(a) - len(b))
        if cost < best_cost:
            best, best_cost = [a, b], cost
    return best


def _ink(size):
    return Image.new("RGBA", size, (0, 0, 0, 0))


def _text(layer, xy, text, font, fill, spacing=0.0, anchor="l"):
    """Draw at (x, top) with letter spacing; anchor l | c | r on x. Returns the text width."""
    d = ImageDraw.Draw(layer)
    w = _spaced_width(d, text, font, spacing)
    x, y = xy
    x = x - w / 2 if anchor == "c" else x - w if anchor == "r" else x
    top = font.getbbox(text)[1]
    _spaced(d, (x, y - top), text, font, fill, spacing)
    return w


def _height(font, text):
    b = font.getbbox(text)
    return b[3] - b[1]


def _glow(layer: Image.Image, radius: float, color, strength: float = 1.0) -> Image.Image:
    a = layer.getchannel("A").filter(ImageFilter.GaussianBlur(radius))
    if strength != 1.0:
        a = a.point(lambda v: min(255, int(v * strength)))
    g = Image.new("RGBA", layer.size, tuple(color[:3]) + (0,))
    g.putalpha(a)
    return g


def _shadowed(layer, radius, opacity=0.7):
    out = _glow(layer, radius, (0, 0, 0), opacity)
    out.alpha_composite(layer)
    return out


def _vgrad(size, stops):
    """Vertical alpha gradient of black: stops = [(y_frac, alpha), ...]."""
    w, h = size
    col = Image.new("L", (1, h))
    for y in range(h):
        f = y / max(h - 1, 1)
        for (f0, a0), (f1, a1) in zip(stops, stops[1:]):
            if f0 <= f <= f1:
                t = (f - f0) / max(f1 - f0, 1e-6)
                t = t * t * (3 - 2 * t)
                col.putpixel((0, y), int(a0 + (a1 - a0) * t))
                break
        else:
            col.putpixel((0, y), int(stops[-1][1] if f > stops[-1][0] else stops[0][1]))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.putalpha(col.resize(size))
    return img


def _hgrad(size, stops):
    w, h = size
    return _vgrad((h, w), stops).rotate(90, expand=True).transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def _crop(frame: Image.Image, size, focus_x=0.5, focus_y=0.5) -> Image.Image:
    """Fill `size` from the frame (scale to cover, crop around the focus point)."""
    w, h = size
    s = max(w / frame.width, h / frame.height)
    big = frame.resize((round(frame.width * s), round(frame.height * s)), Image.Resampling.LANCZOS)
    x = min(max(focus_x * big.width - w / 2, 0), big.width - w)
    y = min(max(focus_y * big.height - h / 2, 0), big.height - h)
    return big.crop((round(x), round(y), round(x) + w, round(y) + h))


def _canvas(frame, size, focus_x):
    """Picture for the cover. Up to 3:4 it fills the frame; taller ones (9:16) get the
    3:4 picture at the bottom and a dark, blurred extension of it on top for the title.
    Returns (image, y where the picture starts)."""
    w, h = size
    if h / w <= 4 / 3 + 1e-3:
        return _crop(frame, size, focus_x).convert("RGBA"), 0
    ph = round(w * 4 / 3)
    pic = _crop(frame, (w, ph), focus_x)
    bg = _crop(frame, size, focus_x).filter(ImageFilter.GaussianBlur(w // 18))
    bg = ImageEnhance.Brightness(bg).enhance(0.35).convert("RGBA")
    top = h - ph
    blend = 0.16 * ph
    mask = Image.new("L", (w, ph), 255)
    for y in range(int(blend)):
        ImageDraw.Draw(mask).line((0, y, w, y), fill=int(255 * (y / blend) ** 1.5))
    bg.paste(pic, (0, top), mask)
    return bg, top


# --------------------------------------------------------------------------
# styles: each returns an RGB image of `size`
# --------------------------------------------------------------------------

S = "Futura.ttc"


BUTTERSCOTCH = (255, 194, 58, 255)      # the Telecaster's colour


def _poster_type(song, artist, width, max_size):
    """Fonts and metrics of the poster title: (lines, big, small, line height, gap, block height)."""
    lines = _balanced(song.upper(), 2 if len(song) > 9 else 1)
    big = min((_sized(S, 4, ln, 0.01, width, max_size) for ln in lines), key=lambda f: f.size)
    small = _font(S, 0, big.size * 0.24)
    lh = _height(big, "I'M")
    gap = 0.10 * lh
    block_h = len(lines) * lh + (len(lines) - 1) * gap + 0.45 * lh + _height(small, "E")
    return lines, big, small, lh, gap, block_h


def _poster_ink(size, x, y, song, artist, width, max_size, shadow):
    """White stacked capitals with the artist underneath, drawn at (x, top y)."""
    lines, big, small, lh, gap, _ = _poster_type(song, artist, width, max_size)
    layer = _ink(size)
    for ln in lines:
        _text(layer, (x, y), ln, big, (255, 255, 255, 255), 0.01)
        y += lh + gap
    y += 0.45 * lh - gap
    _text(layer, (x + 0.04 * lh, y), artist.upper(), small, BUTTERSCOTCH, 0.42)
    return _shadowed(layer, shadow, 0.55)


def poster(frame, size, song, artist, focus_x=0.5):
    """Big condensed capitals, stacked; artist in butterscotch (the Telecaster's colour)."""
    w, h = size
    img, top = _canvas(frame, size, focus_x)
    land = w > h
    width, max_size = (0.56 * w, 0.30 * h) if land else (0.86 * w, 0.17 * w)
    block_h = _poster_type(song, artist, width, max_size)[5]
    if land:
        img.alpha_composite(_vgrad(size, [(0, 0), (0.42, 0), (1, 225)]))
        x, y = 0.055 * w, h - 0.08 * h - block_h
    else:
        free = top if top else 0.42 * h
        img.alpha_composite(_vgrad(size, [(0, 215), (free / h * 0.9, 150), (free / h * 1.25, 0), (1, 0)]))
        x, y = 0.07 * w, max(0.06 * h, (free - block_h) / 2)
    img.alpha_composite(_poster_ink(size, x, y, song, artist, width, max_size, max(3, w // 300)))
    return img.convert("RGB")


# --------------------------------------------------------------------------
# titles inside the videos, in the cover's typography (poster only for now;
# the other styles keep the plain titles of titles.py)
# --------------------------------------------------------------------------

VIDEO_TITLE_STYLES = ("poster",)


def title_overlay(style, size, song, artist) -> Image.Image:
    """Landscape video: lower-left title on a soft bottom gradient (RGBA)."""
    w, h = size
    width, max_size = 0.40 * w, 0.17 * h
    block_h = _poster_type(song, artist, width, max_size)[5]
    img = _vgrad(size, [(0, 0), (0.5, 0), (1, 170)])
    img.alpha_composite(_poster_ink(size, 0.055 * w, h - 0.09 * h - block_h, song, artist,
                                    width, max_size, max(3, w // 320)))
    return img


def vertical_header(style, size, band_h, song, artist) -> Image.Image:
    """Vertical video: the title in the band above the picture (RGBA, full frame)."""
    w, h = size
    width, max_size = 0.86 * w, 0.17 * w
    block_h = _poster_type(song, artist, width, max_size)[5]
    b = band_h / h
    img = _vgrad(size, [(0, 150), (0.9 * b, 110), (b, 0), (1, 0)])     # the blurred fill can be light
    img.alpha_composite(_poster_ink(size, 0.07 * w, max(0.04 * h, (band_h - block_h) / 2), song, artist,
                                    width, max_size, max(3, w // 300)))
    return img


def neon(frame, size, song, artist, focus_x=0.5):
    """1983 neon sign: pink script, cyan capitals, darkened magenta-tinted picture."""
    w, h = size
    img, top = _canvas(frame, size, focus_x)
    land = w > h
    tint = Image.new("RGBA", size, (40, 0, 60, 255))
    img = Image.blend(img, tint, 0.38)
    img = ImageEnhance.Brightness(img).enhance(0.62)
    script = "SignPainter.ttc"
    width = (0.70 if land else 0.88) * w
    big = _sized(script, 1, song, 0.0, width, 0.26 * h if land else 0.22 * w)
    small = _font(S, 0, big.size * 0.20)
    lh = _height(big, song)
    cx = w / 2
    if land:
        y0 = 0.50 * h - (lh + 0.35 * lh + _height(small, "E")) / 2 - 0.05 * h
    else:
        free = top if top else 0.40 * h
        y0 = max(0.07 * h, (free - lh * 1.5) / 2)
    pink, cyan = (255, 64, 170), (80, 230, 255)
    sign = _ink(size)
    _text(sign, (cx, y0), song, big, (255, 228, 244, 255), 0.0, "c")
    art = _ink(size)
    _text(art, (cx, y0 + lh * 1.32), artist.upper(), small, (225, 252, 255, 255), 0.5, "c")
    r = max(4, w // 130)
    for layer, col in [(sign, pink), (art, cyan)]:
        img.alpha_composite(_glow(layer, r * 3.2, col, 2.2))
        img.alpha_composite(_glow(layer, r * 1.1, col, 2.6))
        img.alpha_composite(layer)
    return img.convert("RGB")


def editorial(frame, size, song, artist, focus_x=0.5):
    """Magazine cover: Didot, warm white, a hairline rule, spaced small capitals."""
    w, h = size
    img, top = _canvas(frame, size, focus_x)
    land = w > h
    lines = _balanced(song, 2 if len(song) > 9 else 1)
    width = (0.42 if land else 0.80) * w
    big = min((_sized("Didot.ttc", 0, ln, 0.0, width, 0.20 * h if land else 0.16 * w) for ln in lines),
              key=lambda f: f.size)
    small = _font("Avenir Next.ttc", 2, big.size * 0.17, TEXT_FONTS)
    ink = (247, 241, 230, 255)
    lh = _height(big, "Standing")
    block_h = len(lines) * lh * 1.12 + 0.55 * lh + _height(small, "E")
    if land:
        img.alpha_composite(_hgrad(size, [(0, 225), (0.40, 185), (0.68, 0), (1, 0)]))
        x, y = 0.06 * w, (h - block_h) / 2
    else:
        free = top if top else 0.40 * h
        img.alpha_composite(_vgrad(size, [(0, 200), (free / h * 0.9, 120), (free / h * 1.3, 0), (1, 0)]))
        x, y = 0.08 * w, max(0.07 * h, (free - block_h) / 2)
    layer = _ink(size)
    for ln in lines:
        _text(layer, (x, y), ln, big, ink)
        y += lh * 1.12
    y += 0.18 * lh
    d = ImageDraw.Draw(layer)
    d.line((x + 0.02 * lh, y, x + 0.02 * lh + big.size * 0.9, y), fill=ink, width=max(2, w // 900))
    _text(layer, (x + 0.02 * lh, y + 0.28 * lh), artist.upper(), small, ink, 0.55)
    img.alpha_composite(_shadowed(layer, max(3, w // 320), 0.45))
    return img.convert("RGB")


def minimal(frame, size, song, artist, focus_x=0.5):
    """Small, light type in the dark corner of the picture; no overlays."""
    w, h = size
    img, top = _canvas(frame, size, focus_x)
    land = w > h
    hn = "HelveticaNeue.ttc"
    lines = _balanced(song, 2) if land and len(song) > 9 else [song]
    big = min((_sized(hn, 7, ln, 0.02, (0.24 if land else 0.80) * w, 0.075 * h if land else 0.085 * w)
               for ln in lines), key=lambda f: f.size)
    small = _font(hn, 10, big.size * (0.30 if land else 0.36), TEXT_FONTS)
    if not land:
        img.alpha_composite(_vgrad(size, [(0, 110), (0.22, 0), (1, 0)]))
    x, y = (0.055 * w, 0.075 * h) if land else (0.08 * w, 0.06 * h if not top else top * 0.42)
    layer = _ink(size)
    for ln in lines:
        _text(layer, (x, y), ln, big, (255, 255, 255, 255), 0.02)
        y += _height(big, "Ig") + 0.22 * big.size
    y += 0.33 * big.size
    _text(layer, (x + 0.03 * big.size, y), artist.upper(), small, (255, 255, 255, 230), 0.45)
    img.alpha_composite(_shadowed(layer, max(2, w // 500), 0.5))
    return img.convert("RGB")


def sleeve(frame, size, song, artist, focus_x=0.5):
    """Record sleeve: cream card, inset photo, black Futura and a red dot."""
    w, h = size
    cream, black, red = (243, 236, 222, 255), (24, 22, 20, 255), (214, 58, 40, 255)
    img = Image.new("RGBA", size, cream)
    m = round(0.045 * min(w, h))
    land = w > h
    layer = _ink(size)
    if land:
        pw = round(w * 0.60)
        pic = _crop(frame, (pw - m, h - 2 * m), 0.42)
        img.paste(pic, (m, m))
        area_x, area_w = pw + m, w - pw - 2 * m
        lines = _balanced(song.upper(), 2 if len(song) > 9 else 1)
        big = min((_sized(S, 2, ln, 0.02, area_w * 0.92, 0.12 * h) for ln in lines), key=lambda f: f.size)
        small = _font(S, 0, big.size * 0.36, TEXT_FONTS)
        lh = _height(big, "I'M")
        block = len(lines) * lh * 1.18 + lh * 0.9 + _height(small, "E")
        x, y = area_x + area_w * 0.04, (h - block) / 2
    else:
        ph = round(h * (0.74 if h / w > 1.5 else 0.70))
        img.paste(_crop(frame, (w - 2 * m, ph - m), focus_x), (m, m))
        lines = _balanced(song.upper(), 2 if len(song) > 12 else 1)
        big = min((_sized(S, 2, ln, 0.02, (w - 2 * m) * 0.90, 0.11 * w) for ln in lines), key=lambda f: f.size)
        small = _font(S, 0, big.size * 0.42, TEXT_FONTS)
        lh = _height(big, "I'M")
        block = len(lines) * lh * 1.18 + lh * 0.9 + _height(small, "E")
        x, y = m * 1.6, ph + (h - ph - block) / 2
    for ln in lines:
        _text(layer, (x, y), ln, big, black, 0.02)
        y += lh * 1.18
    y += lh * 0.9 - lh * 0.18
    r = _height(small, "E") * 0.42
    ImageDraw.Draw(layer).ellipse((x, y + _height(small, "E") / 2 - r, x + 2 * r, y + _height(small, "E") / 2 + r),
                                  fill=red)
    _text(layer, (x + 4.4 * r, y), artist.upper(), small, black, 0.32)
    img.alpha_composite(layer)
    return img.convert("RGB")


RENDER = {"poster": poster, "neon": neon, "editorial": editorial, "minimal": minimal, "sleeve": sleeve}
SIZES = {"cover_16x9.jpg": (1920, 1080), "cover_3x4.jpg": (1080, 1440), "cover_9x16.jpg": (1080, 1920)}


def render(style: str, landscape_frame: Image.Image, portrait_frame: Image.Image, song: str, artist: str,
           focus_portrait: float = 0.5) -> dict[str, Image.Image]:
    """{file name: image} for the three cover sizes."""
    if style not in RENDER:
        raise SystemExit(f"cover.style must be one of {', '.join(STYLES)}, not {style!r}")
    fn = RENDER[style]
    out = {}
    for name, size in SIZES.items():
        land = size[0] > size[1]
        out[name] = fn((landscape_frame if land else portrait_frame).convert("RGB"), size, song, artist,
                       0.5 if land else focus_portrait)
    return out
