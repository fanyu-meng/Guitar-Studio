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


def _fit(draw, text, font, spacing, max_w):
    """The font, shrunk just enough that text (with its letter spacing) is at most max_w wide."""
    tw = _spaced_width(draw, text, font, spacing)
    if tw <= max_w or not hasattr(font, "font_variant"):
        return font
    size = max(8, int(font.size * max_w / tw))
    f = font.font_variant(size=size)
    while size > 8 and _spaced_width(draw, text, f, spacing) > max_w:
        size -= 1
        f = font.font_variant(size=size)
    return f


def _text_block(size, lines, anchor="lc", margin=(0.07, 0.12), shadow=True):
    """lines: list of (text, font, rgba, letter_spacing, gap_after_px).

    A line wider than the frame minus the side margins is set smaller (long
    titles such as "I'm Still Standing"), the others keep their size."""
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    max_w = w * (1 - 2 * margin[0])
    lines = [(t, _fit(d, t, f, sp, max_w), fill, sp, gap) for t, f, fill, sp, gap in lines]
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


# --------------------------------------------------------------------------
# "brush" lettering for keyframed edits (reframe.py): a large calligraphic
# song name, characters stepping down to the right, the artist underneath and
# an optional ornament. Non-CJK or long names fall back to one line.
# --------------------------------------------------------------------------

FONT_DIRS = [Path("/System/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"),
             Path("/Library/Fonts"), Path("~/Library/Fonts").expanduser(),
             Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path("~/.fonts").expanduser(),
             Path("C:/Windows/Fonts")]


def font_file(name: str, size: int, index: int = 0, fallback=TITLE_FONTS) -> ImageFont.FreeTypeFont:
    """A font by file name (searched in system font folders) or path; falls back to `fallback`."""
    p = Path(name).expanduser()
    cands = [p] if p.is_absolute() else []
    for d in FONT_DIRS:
        cands.append(d / name)
    # macOS downloadable fonts (Xingkai, Kaiti, ...) live in MobileAsset folders
    cands += list(Path("/System/Library").glob("AssetsV2/com_apple_MobileAsset_Font*/*.asset/AssetData/" + name))
    for d in FONT_DIRS[4:7]:
        if d.exists():
            cands += list(d.rglob(name))
    for f in cands:
        if f.is_file():
            try:
                return ImageFont.truetype(str(f), size, index=index)
            except OSError:
                continue
    return find_font(fallback, size)


def _is_cjk(s: str) -> bool:
    return all("\u2e80" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" for ch in s)


def _ornament_sun(d: ImageDraw.ImageDraw, cx: int, cy: int, r: int = 187):
    """A red-orange sun with a few fine breaks near the horizon."""
    for y in range(-r, r):
        if any(lo <= y <= hi for lo, hi in [(95, 99), (125, 132), (151, 163), (176, 191)]):
            continue
        half = (r * r - y * y) ** .5
        a = (y + r) / (2 * r)
        d.line((cx - half, cy + y, cx + half, cy + y), fill=(255 - int(a * 36), 150 - int(a * 94), 68 - int(a * 25), 252))


def lettering(song: str, artist: str, width: int, spec: dict | None = None,
              fonts: dict | None = None) -> Image.Image:
    """Title art (RGBA) scaled to `width` px.

    spec: {font: Xingkai.ttc, font_index: 0, artist_font: PingFang.ttc,
           artist_font_index: 7, color: [255, 247, 224], ornament: sun | none}
    """
    spec = spec or {}
    fonts = fonts or {}
    ink = tuple(spec.get("color", (255, 247, 224)))
    big = font_file(fonts.get("title") or spec.get("font", "Xingkai.ttc"), 635, spec.get("font_index", 0))
    small = font_file(fonts.get("text") or spec.get("artist_font", "PingFang.ttc"), 106,
                      spec.get("artist_font_index", 7), TEXT_FONTS)
    stepped = _is_cjk(song) and 1 <= len(song) <= 4
    if stepped:
        n = len(song)
        im = Image.new("RGBA", (max(1350, 62 + 555 * n + 120), 960))
        d = ImageDraw.Draw(im)
        if spec.get("ornament", "none") == "sun":
            _ornament_sun(d, 62 + 555 * n - 117, 245)
        for i, char in enumerate(song):
            bbox = big.getbbox(char)
            d.text((62 + 555 * i - bbox[0], 107 - 34 * i - bbox[1]), char, font=big, fill=ink)
        mid = 649 + 555 * (n - 2) / 2       # centred under the stepped name
    else:
        tw = big.getbbox(song)
        im = Image.new("RGBA", (tw[2] - tw[0] + 200, 960))
        d = ImageDraw.Draw(im)
        if spec.get("ornament", "none") == "sun":
            _ornament_sun(d, im.width - 260, 245)
        d.text((62 - tw[0], 107 - tw[1]), song, font=big, fill=ink)
        mid = im.width / 2
    if _is_cjk(artist):
        advance = 158
        x = mid - (len(artist) - 1) * advance / 2
        for char in artist:
            d.text((x, 800), char, font=small, fill=ink, anchor="mm")
            x += advance
    else:
        d.text((mid, 800), artist, font=small, fill=ink, anchor="mm")
    im = im.crop(im.getbbox())
    return im.resize((width, round(im.height * width / im.width)), Image.Resampling.LANCZOS)
