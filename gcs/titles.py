"""Title overlays and cover images (Pillow)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# (path, wanted style substring). First hit wins. macOS first, Linux fallbacks.
TITLE_FONTS = [
    ("/System/Library/Fonts/Supplemental/Songti.ttc", "Bold"),
    ("/System/Library/Fonts/Supplemental/Songti.ttc", ""),
    ("/System/Library/Fonts/STHeiti Medium.ttc", ""),
    ("/System/Library/Fonts/PingFang.ttc", "Semibold"),
    ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", ""),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", ""),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", ""),
]
TEXT_FONTS = [
    ("/System/Library/Fonts/PingFang.ttc", "Regular"),
    ("/System/Library/Fonts/STHeiti Light.ttc", ""),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", ""),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", ""),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", ""),
]


def find_font(candidates, size: int, override: str | None = None) -> ImageFont.FreeTypeFont:
    if override:
        return ImageFont.truetype(str(Path(override).expanduser()), size)
    for path, style in candidates:
        if not Path(path).exists():
            continue
        for idx in range(12):
            try:
                f = ImageFont.truetype(path, size, index=idx)
            except OSError:
                break
            fam, st = f.getname()
            # prefer Simplified-Chinese faces in multi-face collections
            if style.lower() in (st or "").lower() and ("SC" in fam or "TC" not in fam):
                return f
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _spaced(draw, xy, text, font, fill, spacing=0.0):
    """Draw text with extra letter spacing (fraction of font size)."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + spacing * font.size
    return x


def _spaced_width(draw, text, font, spacing=0.0):
    return sum(draw.textlength(ch, font=font) for ch in text) + spacing * font.size * max(len(text) - 1, 0)


def _shadow(layer: Image.Image, radius: int, opacity: float) -> Image.Image:
    a = layer.getchannel("A").filter(ImageFilter.GaussianBlur(radius))
    a = a.point(lambda v: int(v * opacity))
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sh.putalpha(a)
    return sh


def _text_block(size, lines, anchor="lc", margin=(0.07, 0.12), shadow=True):
    """lines: list of (text, font, rgba, letter_spacing, gap_after_px)."""
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    heights = [ln[1].getbbox("黄Ag")[3] for ln in lines]
    total = sum(heights) + sum(ln[4] for ln in lines[:-1])
    if anchor.endswith("b"):
        y = h - margin[1] * h - total
    elif anchor.endswith("t"):
        y = margin[1] * h
    else:
        y = (h - total) / 2
    for (text, font, fill, sp, gap), lh in zip(lines, heights):
        tw = _spaced_width(d, text, font, sp)
        x = margin[0] * w if anchor.startswith("l") else (w - tw) / 2
        _spaced(d, (x, y), text, font, fill, sp)
        y += lh + gap
    if not shadow:
        return layer
    out = _shadow(layer, max(4, w // 240), 0.75)
    out.alpha_composite(layer)
    return out


def _gradient(size, top_alpha=0, bottom_alpha=170, start=0.45):
    w, h = size
    g = Image.new("L", (1, h))
    for y in range(h):
        f = max(0.0, (y / h - start) / (1 - start))
        g.putpixel((0, y), int(top_alpha + (bottom_alpha - top_alpha) * f ** 1.4))
    g = g.resize((w, h))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.putalpha(g)
    return img


def title_overlay(size, song, subtitle, fonts: dict | None = None) -> Image.Image:
    """Lower-left title for the landscape video (fades in/out at the start)."""
    fonts = fonts or {}
    w, h = size
    big = find_font(TITLE_FONTS, int(h * 0.12), fonts.get("title"))
    small = find_font(TEXT_FONTS, int(h * 0.036), fonts.get("text"))
    img = _gradient(size, 0, 150, 0.5)
    img.alpha_composite(_text_block(size, [
        (song, big, (255, 255, 255, 255), 0.12, int(h * 0.025)),
        (subtitle, small, (235, 235, 235, 235), 0.08, 0),
    ], anchor="lb", margin=(0.065, 0.10)))
    return img


def vertical_header(size, fg_top: int, song, subtitle, fonts: dict | None = None) -> Image.Image:
    """Permanent title in the band above the landscape picture (vertical video)."""
    fonts = fonts or {}
    w, h = size
    big = find_font(TITLE_FONTS, int(w * 0.13), fonts.get("title"))
    small = find_font(TEXT_FONTS, int(w * 0.042), fonts.get("text"))
    band = _text_block((w, fg_top), [
        (song, big, (255, 255, 255, 255), 0.12, int(w * 0.03)),
        (subtitle, small, (240, 240, 240, 240), 0.08, 0),
    ], anchor="cc")
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.alpha_composite(band, (0, 0))
    return img


def blur_fill(frame: Image.Image, size, darken=0.55) -> Image.Image:
    w, h = size
    fw, fh = frame.size
    s = max(w / fw, h / fh)
    bg = frame.resize((int(fw * s) + 1, int(fh * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - w) // 2, (bg.height - h) // 2, (bg.width - w) // 2 + w, (bg.height - h) // 2 + h))
    bg = bg.filter(ImageFilter.GaussianBlur(w // 25))
    return Image.blend(Image.new("RGB", size, (0, 0, 0)), bg.convert("RGB"), darken)


def cover(frame: Image.Image, size, song, subtitle, tagline: str = "", fonts: dict | None = None) -> Image.Image:
    """Thumbnail. Landscape: big title on the picture. Portrait: blur-fill + title band."""
    fonts = fonts or {}
    w, h = size
    frame = frame.convert("RGB")
    if w / h >= 1.3:
        img = frame.resize(size, Image.LANCZOS).convert("RGBA")
        img.alpha_composite(_gradient(size, 0, 190, 0.35))
        side = _gradient((h, w), 0, 120, 0.45).rotate(-90, expand=True)   # darker on the left
        img.alpha_composite(side)
        big = find_font(TITLE_FONTS, int(h * 0.20), fonts.get("title"))
        mid = find_font(TEXT_FONTS, int(h * 0.055), fonts.get("text"))
        lines = [(song, big, (255, 255, 255, 255), 0.12, int(h * 0.03)),
                 (subtitle, mid, (255, 255, 255, 245), 0.06, int(h * 0.02))]
        if tagline:
            lines.append((tagline, mid, (255, 214, 102, 255), 0.04, 0))
        img.alpha_composite(_text_block(size, lines, anchor="lb", margin=(0.06, 0.09)))
        return img.convert("RGB")
    img = blur_fill(frame, size).convert("RGBA")
    fw = w
    fh = int(frame.height * w / frame.width)
    top = int(h * 0.42) if h / w > 1.5 else int(h * 0.38)
    img.paste(frame.resize((fw, fh), Image.LANCZOS), (0, top))
    big = find_font(TITLE_FONTS, int(w * 0.17), fonts.get("title"))
    mid = find_font(TEXT_FONTS, int(w * 0.050), fonts.get("text"))
    lines = [(song, big, (255, 255, 255, 255), 0.12, int(w * 0.035)),
             (subtitle, mid, (255, 255, 255, 245), 0.06, int(w * 0.025))]
    if tagline:
        lines.append((tagline, mid, (255, 214, 102, 255), 0.04, 0))
    band = _text_block((w, top), lines, anchor="cc")
    img.alpha_composite(band, (0, 0))
    return img.convert("RGB")
