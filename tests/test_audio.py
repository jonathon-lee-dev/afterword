import numpy as np
import pytest
import soundfile as sf
import soxr

from app.pipeline import audio
from app.pipeline.audio import MODEL_SAMPLE_RATE, load_track


def _straight(path):
    """What reading the file from start to end, every block through the resampler, gives."""
    info = sf.info(path)
    resampler = soxr.ResampleStream(info.samplerate, MODEL_SAMPLE_RATE, 1, dtype="float32", quality="VHQ")
    out = []
    for mono, last in audio._read_through(path, info.samplerate * audio._BLOCK_SECONDS):
        out.append(resampler.resample_chunk(mono, last=last))
    return np.concatenate(out)


def _write(path, data, rate):
    sf.write(path, np.asarray(data, dtype=np.float32), rate, subtype="PCM_16")
    return path


@pytest.fixture(autouse=True)
def short_blocks(monkeypatch):
    monkeypatch.setattr(audio, "_BLOCK_SECONDS", 1)  # many blocks from a few seconds of sound


@pytest.mark.parametrize(
    "name, rate, make",
    [
        ("mono", 48000, lambda rng: rng.normal(0, 0.1, 48000 * 7 + 123)),
        ("stereo", 44100, lambda rng: rng.normal(0, 0.1, (44100 * 6, 2))),
        ("exact", 32000, lambda rng: rng.normal(0, 0.1, 32000 * 5)),
        ("silence-then-sound", 48000, lambda rng: np.concatenate([np.zeros(48000 * 4 + 10), rng.normal(0, 0.1, 48000 * 3)])),
        ("quiet", 48000, lambda rng: rng.normal(0, 0.0001, 48000 * 4)),
        ("one-block", 48000, lambda rng: rng.normal(0, 0.1, 1000)),
    ],
)
@pytest.mark.parametrize("threads", [1, 2, 4])
def test_the_samples_are_those_of_reading_straight_through(tmp_path, name, rate, make, threads):
    path = _write(tmp_path / f"{name}.flac", make(np.random.default_rng(1)), rate)
    track = load_track(path, "mic", threads=threads)
    expected = _straight(path)
    assert track.samples.dtype == np.float32
    assert np.array_equal(track.samples, expected)
    assert track.duration == sf.info(path).frames / rate


@pytest.mark.parametrize("frames", [48000 * 5, 48000 * 5 + 1, 48000 * 5 + 2, 1])
def test_a_silent_track_is_not_resampled_but_has_its_length(tmp_path, monkeypatch, frames):
    path = _write(tmp_path / "silent.flac", np.zeros(frames), 48000)
    expected = _straight(path)
    calls = []
    original = soxr.ResampleStream.resample_chunk
    monkeypatch.setattr(soxr.ResampleStream, "resample_chunk", lambda self, *a, **k: calls.append(1) or original(self, *a, **k))
    track = load_track(path, "system")
    assert calls == []
    assert np.array_equal(track.samples, expected) and not track.samples.any()
    assert track.peak_dbfs == float("-inf") and track.is_silent


def test_a_file_shorter_than_its_header_is_read_as_far_as_it_goes(tmp_path, monkeypatch):
    path = _write(tmp_path / "mic.flac", np.random.default_rng(2).normal(0, 0.1, 48000 * 6), 48000)
    real_info = sf.info

    class Longer:
        def __init__(self, info):
            self._info = info
            self.frames = info.frames + 48000 * 3  # the header claims three seconds more

        def __getattr__(self, name):
            return getattr(self._info, name)

    monkeypatch.setattr(audio.sf, "info", lambda p: Longer(real_info(p)))
    track = load_track(path, "mic", threads=4)
    assert np.array_equal(track.samples, _straight(path))
