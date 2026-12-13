from pathlib import Path
import sys

import numpy as np
import pytest

from gcs import sunset


def test_sunset_framing_inside_take():
    for frame in range(53*sunset.FPS):
        t = frame/sunset.FPS
        tall = sunset.portrait(t)
        assert sum(size[1] for size, _ in tall) + (len(tall)-1)*8 == 1920
        for (w, h), (cx, cy, width) in [*tall, (sunset.SIZE, sunset.landscape(t))]:
            dx = width/2
            dy = dx*h/w
            assert 0 < cx-dx < cx+dx < 1920
            assert 0 < cy-dy < cy+dy < 1080


@pytest.mark.parametrize('t,panels', [(8.8, 1), (16.9, 2), (20.33, 2), (22, 1),
                                     (31.63, 2), (35.77, 2), (38.9, 1), (49.55, 1)])
def test_split_only_for_wide_positions(t, panels):
    assert len(sunset.portrait(t)) == panels


@pytest.mark.skipif(sys.platform != 'darwin', reason='requires Accelerate')
def test_camera_transform_and_truncated_frame(tmp_path: Path):
    cam = sunset.Camera(tmp_path)
    with pytest.raises(ValueError):
        cam.develop(b"")
    cam.frame.fill(0)
    cam.frame[:, :, 3] = 255
    cam.frame[578:598, 759:779, 0] = 255
    im = np.asarray(cam.shot((320, 240), (769, 588, 320)))
    assert im[120, 160, 0] > 240 and im[12, 16, 0] < 5
    with pytest.raises(ValueError, match='original'):
        from types import SimpleNamespace
        sunset.render(None, SimpleNamespace(display_size=(1280, 720)), 0, 53, None,
                      tmp_path, {}, print)


def test_sdr_stream_colour(tmp_path: Path):
    import json
    import shutil
    import subprocess
    import wave

    if not all(shutil.which(x) for x in ('ffmpeg', 'ffprobe')):
        pytest.skip("requires ffmpeg and ffprobe")
    clip, wav = tmp_path / 'test.mp4', tmp_path / 'test.wav'
    with wave.open(str(wav), 'wb') as sound:
        sound.setparams((2, 2, 48000, 0, 'NONE', ''))
        sound.writeframes(bytes(48000 * 4 * 4))
    with sunset.encoder(clip, (64, 36), wav, 4.) as encoder:
        encoder.stdin.write(bytes(64 * 36 * 4 * 120))
    assert encoder.returncode == 0
    data = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                    '-show_streams', '-of', 'json', str(clip)])
    stream = json.loads(data)['streams'][0]
    assert all(stream[k] == 'bt709' for k in ('color_space', 'color_transfer', 'color_primaries'))


def test_solo_fade_is_smooth_and_matches_the_printed_mix():
    t = np.linspace(0, 54, 54001)
    gain = sunset.fast_fade(t)
    assert np.all(gain[t <= 39.5] == 1)
    assert np.all(gain[t >= 50.5] == 0)
    assert np.max(np.diff(gain)) <= 0
    assert np.max(np.abs(np.diff(gain, n=2))) < 2e-7
    np.testing.assert_allclose(20*np.log10(gain[[44500, 47000, 49000]]), [-9, -18, -30])
    fade = sunset.solo_fade()
    assert (fade.start, fade.end) == (39.5, 50.5)
    np.testing.assert_allclose(fade.gain_at(t), gain, atol=3e-6)


@pytest.mark.skipif(sys.platform != 'darwin', reason='requires Accelerate')
def test_sunset_preserves_neutrals_and_warm_shadows(tmp_path):
    cam = sunset.Camera(tmp_path)
    source = np.full((3, 1080, 1920), 120*257, dtype=np.uint16)
    # The left patch is a warm shadow. The right half is neutral grey.
    source[:, :, :960] = np.array([64, 56, 76], dtype=np.uint16)[:, None, None]*257
    cam.develop(source.tobytes())
    assert np.ptp(cam.frame[:, 970:, :3]) == 0
    r, g, b = map(int, cam.frame[520, 450, :3])
    assert 0 < r-g < 16 and 0 < g-b < 12
    np.testing.assert_array_equal(cam.frame[60, 30], cam.frame[520, 450])
