import numpy as np
import pytest

from gcs import sync


SR = 8000


def _performance():
    # Evenly spaced attacks, but changing pitches. The phone mostly hears
    # harmonics while the amplified guitar is strongest at the fundamental.
    rng = np.random.default_rng(42)
    notes = 220 * 2 ** (rng.integers(0, 20, size=(72, 1)) / 12)
    t = np.arange(SR // 4) / SR
    phase = 2 * np.pi * notes * t
    env = np.sin(np.pi * 4 * t) ** 2
    ref = env * (np.sin(phase) + 0.4 * np.sin(2 * phase))
    mic = env * (0.25 * np.sin(phase) + np.sin(2 * phase))
    mic += rng.normal(0, 0.01, mic.shape)
    return ref.ravel(), mic.ravel()


def test_spectral_offset_and_local_matches():
    ref, mic = _performance()
    # The timeline has a quiet intro and a longer tail than the phone clip.
    ref = np.pad(ref, (SR, 5 * SR))
    offset = 2.317
    video = np.pad(mic, (round((1 + offset) * SR), 0))
    result = sync.find_spectral_offset(video, np.column_stack((ref, ref)), SR)
    assert result.offset == pytest.approx(offset, abs=0.01)
    assert result.confidence > 1.5
    assert len(result.local_offsets) >= 3
    for _, local, _ in result.local_offsets:
        assert local == pytest.approx(offset, abs=0.02)
    assert abs(result.drift_ppm) < 500


def test_negative_offset_and_lag_limit():
    ref, mic = _performance()
    video = mic[SR:]
    result = sync.find_spectral_offset(video, ref, SR, max_lag=2.0)
    assert result.offset == pytest.approx(-1.0, abs=0.01)
    limited = sync.find_spectral_offset(video, ref, SR, max_lag=0.5)
    assert abs(limited.offset) <= 0.5
    assert all(abs(local) <= 0.5 for _, local, _ in limited.local_offsets)


@pytest.mark.parametrize("samples", [0, 20, 2 * SR])
def test_no_spectral_evidence(samples):
    silent = np.zeros(samples, np.float32)
    result = sync.find_spectral_offset(silent, silent, SR)
    assert result.confidence == 0
    assert result.local_offsets == []
    assert result.drift_ppm is None
