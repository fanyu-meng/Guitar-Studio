"""Default ffmpeg renders (gcs/video.py): nothing from the phone's metadata leaks out."""
import shutil
import subprocess

import pytest

from gcs import video

needs_ffmpeg = pytest.mark.skipif(not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")),
                                  reason="requires ffmpeg")
GPS = "+48.2709+011.5714/"


def _tags(path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    import json
    return json.loads(out).get("format", {}).get("tags", {})


@needs_ffmpeg
def test_renders_and_cover_frames_drop_the_location(tmp_path):
    src, wav = tmp_path / "phone.mov", tmp_path / "mix.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2",
                    "-f", "lavfi", "-i", "sine=f=440:d=2", "-c:v", "libx264", "-c:a", "aac",
                    "-metadata", f"location={GPS}", str(src)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=2", str(wav)], check=True)
    assert _tags(src).get("location") == GPS            # the fixture really carries a location

    info = video.probe(src)
    vcfg = {"fade_in": 0.2, "fade_out": 0.2, "denoise": None, "sharpen": None}
    for render, size in [(video.render_landscape, (320, 180)), (video.render_vertical, (180, 320))]:
        out = tmp_path / f"{render.__name__}.mp4"
        render(src, info, 0.0, 1.5, wav, None, out, vcfg, size)
        assert not any("location" in k.lower() for k in _tags(out)), _tags(out)

    jpg = tmp_path / "frame.jpg"
    video.grab_frame(src, info, 0.5, jpg, vcfg)
    assert GPS.encode() not in jpg.read_bytes()


@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1440), (1080, 1920)])
def test_long_latin_title_stays_inside_the_cover(size):
    from PIL import Image
    from gcs import titles
    frame = Image.new("RGB", (1920, 1080), (0, 0, 0))
    img = titles.cover(frame, size, "I'm Still Standing", "Elton John · 电吉他 Solo",
                       "I'm still standing better than I ever did")
    w = size[0]
    edge = max(4, w // 100)
    cols = img.convert("L").crop((0, 0, w, size[1]))
    bright = lambda box: cols.crop(box).getextrema()[1]
    # white title pixels never reach the left/right edge of the image
    assert bright((0, 0, edge, size[1])) < 200
    assert bright((w - edge, 0, w, size[1])) < 200


def test_short_title_keeps_its_size():
    from PIL import ImageDraw, Image
    from gcs import titles
    big = titles.find_font(titles.TITLE_FONTS, 216)
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    assert titles._fit(d, "黄昏", big, 0.12, 1690).size == 216
    assert titles._fit(d, "I'm Still Standing", big, 0.12, 1690).size < 216


@pytest.mark.parametrize("style", ["poster", "neon", "editorial", "minimal", "sleeve"])
def test_every_cover_style_renders_three_sizes(style):
    from PIL import Image
    from gcs import covers
    frame = Image.new("RGB", (1920, 1080), (90, 80, 70))
    out = covers.render(style, frame, frame, "I'm Still Standing", "Elton John", 0.2)
    assert {n: im.size for n, im in out.items()} == covers.SIZES


def test_poster_video_titles_are_transparent_overlays():
    from gcs import covers
    land = covers.title_overlay("poster", (1920, 1080), "I'm Still Standing", "Elton John")
    head = covers.vertical_header("poster", (1080, 1920), 656, "I'm Still Standing", "Elton John")
    assert land.mode == head.mode == "RGBA"
    assert land.getpixel((960, 10))[3] == 0              # top of the landscape frame stays clear
    assert head.getpixel((540, 1800))[3] == 0            # nothing over the picture or below it
    assert head.getchannel("A").crop((0, 0, 1080, 656)).getextrema()[1] == 255   # title in the band


def test_unknown_cover_style_is_refused():
    from PIL import Image
    from gcs import covers
    with pytest.raises(SystemExit):
        covers.render("comic", Image.new("RGB", (64, 36)), Image.new("RGB", (64, 36)), "a", "b")
