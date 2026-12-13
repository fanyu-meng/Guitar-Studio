"""Shot list, colour and typography for the Dec 13 Sunset performance."""
import ctypes as ct
import subprocess as sp
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FPS = 30
SIZE = 1920, 1080
DECODE = "zscale=min=bt2020nc:pin=bt2020:m=gbr:p=bt2020,format=gbrp16le"


def fast_fade(time: np.ndarray) -> np.ndarray:
    """Smooth amplitude curve on an ascending timeline with a flat entrance and a silent, flat exit."""
    # Start just ahead of the backing's 40.25 s decline. Set the additional
    # guitar attenuation to -9, -18 and -30 dB relative to the project fade.
    knots = [39.5, 44.5, 47.0, 49.0, 50.5]
    gains = [1.0, 10**(-9/20), 10**(-18/20), 10**(-30/20), 0.0]
    slopes = [0.0, -0.116, -0.053, -0.026, 0.0]  # linear gain / second
    curve = np.ones_like(time, dtype=float)
    for i, (start, stop) in enumerate(zip(knots, knots[1:])):
        # Cubic Hermite interpolation keeps the slope continuous at each knot.
        part = slice(*np.searchsorted(time, [start, stop]))
        duration = stop - start
        x = (time[part] - start) / duration
        curve[part] = ((1 - x)**2 * ((1 + 2*x)*gains[i] + duration*x*slopes[i])
                       + x**2 * ((3 - 2*x)*gains[i+1] + duration*(x-1)*slopes[i+1]))
    curve[time >= knots[-1]] = 0.0
    return curve


def solo_fade():
    """Sample the printed lead envelope for timeline analysis and REAPER."""
    from .audio import Fade
    times = np.linspace(39.5, 50.5, 1101)
    db = 20 * np.log10(np.maximum(fast_fade(times), 1e-6))
    return Fade(float(times[0]), float(times[-1]), 0., times, db)


class Camera:
    def __init__(self, work):
        lib = work / 'sunset.dylib'
        sp.run(['clang++', '-O3', '-ffast-math', '-std=c++17', '-dynamiclib',
                str(Path(__file__).with_suffix('.cpp')), '-framework', 'Accelerate',
                '-o', str(lib)], check=True)
        self.lib = ct.CDLL(str(lib.resolve()))
        self.lib.grade.argtypes = [ct.c_void_p, ct.c_void_p]
        self.lib.shot.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_int, ct.c_int,
                                  ct.c_float, ct.c_float, ct.c_float]
        self.frame = np.empty((1080, 1920, 4), dtype=np.uint8)

    def develop(self, buf):
        if len(buf) != 1920*1080*6:
            raise ValueError('incomplete HLG frame')
        if self.lib.grade(buf, self.frame.ctypes.data):
            raise RuntimeError('vImage colour pass failed')

    def at(self, movie, t):
        raw = sp.check_output(['ffmpeg', '-v', 'error', '-ss', f'{t:.5f}', '-i', str(movie),
                               '-frames:v', '1', '-vf', DECODE, '-f', 'rawvideo', '-'])
        self.develop(raw)

    def shot(self, size, view):
        w, h = size
        x, y, sw = view
        pixels = np.empty((h, w, 4), dtype=np.uint8)
        if self.lib.shot(self.frame.ctypes.data, pixels.ctypes.data, w, h, x, y, sw):
            raise RuntimeError('vImage reframing failed')
        return Image.fromarray(pixels)


def _face(name, size, index):
    home = Path('/System/Library')
    for f in [home / 'Fonts' / name, home / 'Fonts/Supplemental' / name,
              *home.glob('AssetsV2/com_apple_MobileAsset_Font*/*.asset/AssetData/'+name)]:
        if f.is_file():
            return ImageFont.truetype(str(f), size, index=index)
    raise FileNotFoundError(name)


def lettering(song, artist, width):
    """Only the song and the original artist appear on the covers and opening."""
    im = Image.new('RGBA', (1350, 960))
    ink = (255, 247, 224)
    d = ImageDraw.Draw(im)
    # A red-orange sun with a few fine breaks at the horizon.
    r, cx, cy = 187, 1055, 245
    for y in range(-r, r):
        if any(lo <= y <= hi for lo, hi in [(95, 99), (125, 132), (151, 163), (176, 191)]):
            continue
        half = (r*r-y*y)**.5
        a = (y+r)/(2*r)
        d.line((cx-half, cy+y, cx+half, cy+y), fill=(255-int(a*36), 150-int(a*94), 68-int(a*25), 252))
    font = _face('Xingkai.ttc', 635, 0)
    for i, char in enumerate(song):
        bbox = font.getbbox(char)
        d.text((62+555*i-bbox[0], 107-34*i-bbox[1]), char, font=font, fill=ink)
    zh = _face('PingFang.ttc', 106, 7)
    advance = 158
    x = 649 - (len(artist)-1)*advance/2
    for char in artist:
        d.text((x, 800), char, font=zh, fill=ink, anchor='mm')
        x += advance
    im = im.crop(im.getbbox())
    return im.resize((width, round(im.height*width/im.width)), Image.Resampling.LANCZOS)


def covers(cam, src, out, job):
    for name, size, t, view, x, y, width in (
        ('16x9', SIZE, 42.07, (1004, 571, 1824), 102, 60, 493),
        ('9x16', (1080, 1920), 65.50, (761, 544, 584), 69, 71, 413),
        ('3x4', (1080, 1440), 65.50, (701, 540, 774), 64, 60, 394)):
        cam.at(src, t)
        cover = cam.shot(size, view)
        # Feather the shadows behind the title without touching the hands.
        yy, xx = np.ogrid[:size[1], :size[0]]
        shade = np.maximum(0, 1-((xx-x-width*.45)/(width*1.21))**2-((yy-y-width*.47)/(width*.80))**2)
        wash = Image.new('RGBA', size, (9, 10, 17))
        wash.putalpha(Image.fromarray((shade*63).astype('uint8')))
        cover.alpha_composite(wash)
        cover.alpha_composite(lettering(job['song'], job['artist'], width), (x, y))
        cover.convert('RGB').save(out/f'cover_{name}.jpg', quality=96, subsampling=0)


def ease(t, start, end):
    u = min(1., max(0., (t-start)/(end-start)))
    return u*u*(3-2*u)


def key(t, points):
    """Eased moves between hand-placed frame centres, without following tremolo."""
    for (a, x), (b, y) in zip(points, points[1:]):
        if t < b:
            return x + (y-x)*ease(t, a, b)
    return points[-1][1]


# Cuts land on attacks or position changes. All values refer to project seconds.
WIDE = [
    (0., (936, 589, 1738), (860, 625, 1560)),
    (8.80, (738, 716, 1104), (782, 686, 1214)),
    (14.90, (961, 592, 1730), (985, 597, 1698)),
    (20.73, (819, 685, 1236), (878, 672, 1288)),
    (25.27, (1018, 595, 1714), (977, 617, 1624)),
    (31.43, (1035, 650, 1450), (1097, 639, 1520)),
    (36.23, (940, 596, 1710), (953, 599, 1690)),
    (41.13, (821, 718, 1128), (800, 682, 1240)),
    (47.16, (865, 647, 1440), (966, 594, 1726)),
    (53., None, None),
]


def landscape(t):
    for (a, p, q), (b, _, _) in zip(WIDE, WIDE[1:]):
        if t < b:
            u = ease(t, a, b)
            return tuple(x+(y-x)*u for x, y in zip(p, q))
    return WIDE[-2][2]


CENTRES = [
    (0, 635), (1.6, 611), (2.62, 617), (3.10, 648), (4.23, 893), (5.55, 732), (7.20, 702),
    (8.63, 719), (10.03, 735), (11.3, 702), (12.69, 679), (13.84, 692), (14.98, 773),
    (16.71, 791), (20.67, 790), (22.31, 755), (25.20, 811),
    (36.20, 782), (37.45, 747), (38.99, 868), (40.03, 756), (41.46, 887),
    (42.7, 880), (44.83, 820), (46.55, 809), (48.05, 838), (49.55, 805),
    (50.72, 748), (51.15, 765), (52.30, 829)
]
NECK = [
    (16.65, 1130), (17.65, 1149), (19.28, 1151), (20.2, 1198), (20.73, 1103),
    (25.2, 1145), (26.42, 1174), (29.5, 1210), (30.75, 1198), (31.59, 1278),
    (32.54, 1153), (33.22, 1130), (34.60, 1190), (35.2, 1245), (35.79, 1352), (36.24, 1215)
]


def portrait(t):
    if 16.73 <= t < 20.73 or 25.25 <= t < 36.20:
        high = key(t, [(16.7, 554), (20.73, 562), (25.2, 528), (26.48, 465), (27.95, 552),
                      (31., 560), (31.7, 524), (33., 553), (35., 552), (35.7, 471), (36.2, 547)])
        sw = key(t, [(16.7, 703), (18.8, 646), (20.6, 742), (25.2, 655),
                    (28.8, 716), (31.6, 752), (33.7, 702), (35.72, 849), (36.2, 861)])
        pick = key(t, [(16.7, 532), (19.8, 516), (25.2, 562), (29.6, 574), (33., 511), (36.2, 551)])
        # Both views sample one exposure. Leave eight dark pixels at the join.
        return [((1080, 1048), (key(t, NECK), high, sw)),
                ((1080, 864), (pick, 712, 658))]
    w = key(t, [(0, 579), (5, 558), (12, 577), (16, 571), (25, 577),
               (36.2, 565), (38.6, 527), (41.1, 530), (46.1, 541), (49.5, 569), (52, 557)])
    return [((1080, 1920), (key(t, CENTRES), 1078-w*8/9, w))]


def vertical_frame(cam, t):
    parts = portrait(t)
    if len(parts) == 1:
        return cam.shot(*parts[0])
    im = Image.new('RGBA', (1080, 1920), (11, 12, 16, 255))
    im.paste(cam.shot(*parts[0]))
    im.paste(cam.shot(*parts[1]), (0, 1056))
    return im


def title_on(im, art, t):
    """Brief title during the vocal lead-in. No overlays over the solo."""
    if t >= 5.02:
        return
    opacity = ease(t, 0.12, 1.10)*(1-ease(t, 3.8, 5.02))
    x, y = (112, 86) if im.width > im.height else (98, 145)
    label = art.copy()
    label.putalpha(art.getchannel("A").point(lambda a: round(a*opacity)))
    im.alpha_composite(label, (x, y+round(22*(1-ease(t, .1, 1.6)))))


def encoder(path, size, wav, dur):
    from .video import ENCODE
    w, h = size
    filters = ("scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,"
               "format=yuv420p,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709,"
               f"fade=in:st=0:d=0.46,fade=out:st={dur-3.4:.5f}:d=3.14")
    return sp.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgba',
                     '-s', f'{w}x{h}', '-r', str(FPS), '-i', '-', '-i', str(wav),
                     '-filter_threads', '2', '-vf', filters, '-map', '0:v', '-map', '1:a', '-map_metadata', '-1',
                     '-t', str(dur), *ENCODE, '-threads:v', '3',
                     '-x264-params', 'rc-lookahead=14:sync-lookahead=4', str(path)], stdin=sp.PIPE)


def render(src, info, offset, dur, mastered, out, job, log):
    if (info.display_size != SIZE or info.rotation or info.transfer != 'arib-std-b67'
            or abs(info.fps-FPS) > .15 or offset < 0 or not 49.5 <= dur <= 53.0):
        raise ValueError('Sunset edit requires the original 1080p30 HLG take and a 49.5–53s mix')
    work = out/'work'
    cam = Camera(work)
    covers(cam, src, out, job)
    log('Covers from original take at 42.07 and 65.50s')
    art = [lettering(job['song'], job['artist'], w) for w in (383, 479)]
    base = job['song']+'-'+job['artist']
    files = {'landscape':out/(base+'_16x9.mp4'), 'vertical':out/(base+'_9x16.mp4')}
    count = round(dur*FPS)
    log(f'Rendering both crops from {count} shared frames at {FPS} fps')
    with sp.Popen(['ffmpeg', '-v', 'error', '-threads', '3', '-filter_threads', '2', '-ss', str(offset), '-i', str(src), '-map', '0:v:0',
                   '-vf', f'fps={FPS},'+DECODE, '-frames:v', str(count), '-f', 'rawvideo', '-'],
                  stdout=sp.PIPE) as dec, \
         encoder(files['landscape'], SIZE, mastered, dur) as wide, \
         encoder(files['vertical'], SIZE[::-1], mastered, dur) as tall:
        for i in range(count):
            t = i/FPS
            cam.develop(dec.stdout.read(1920*1080*6))
            frame = cam.shot(SIZE, landscape(t))
            portrait_frame = vertical_frame(cam, t)
            title_on(frame, art[0], t)
            title_on(portrait_frame, art[1], t)
            wide.stdin.write(frame.tobytes())
            tall.stdin.write(portrait_frame.tobytes())
            if i%150 == 0:
                log(f'  {t:.0f} / {dur:.0f} s')
    if dec.returncode or wide.returncode or tall.returncode:
        raise RuntimeError(f'video process error {dec.returncode, wide.returncode, tall.returncode}')
    return files
