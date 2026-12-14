"""The live worker's copy of a track is what reading the recorder's file gives (audio.RecordedTrack)."""

import io
import json

import numpy as np
import pytest
import soundfile as sf

from app.pipeline import audio
from app.pipeline.audio import STORED_SUBTYPE, RecordedTrack, as_stored, load_track


def _write(path, samples, rate, subtype=STORED_SUBTYPE):
    """As the recorder writes a track (capture/recorder.py)."""
    with sf.SoundFile(str(path), "w", samplerate=rate, channels=1, format="FLAC", subtype=subtype) as file:
        file.write(samples)


def _feed(samples, rate, rng, max_seconds=audio.RECORDED_MAX_SECONDS):
    copy = RecordedTrack(rate, max_seconds)
    position = 0
    while position < len(samples):
        size = int(rng.choice([1, 441, 480, 1024, 4800, rate, int(rng.integers(1, 3 * rate))]))
        copy.add(samples[position : position + size])
        position += size
    return copy


def test_as_stored_is_what_a_24_bit_file_reads_back():
    rng = np.random.default_rng(3)
    edges = np.array(
        [0.0, -0.0, 1.0, -1.0, 1.5, -1.5, 0.99999994, -0.99999994, 1e-9, -1e-9]
        + [k / 2 / audio._FULL_SCALE for k in range(-7, 8)],
        dtype=np.float32,
    )
    samples = np.concatenate([edges, rng.uniform(-1.1, 1.1, 300_000).astype(np.float32), (rng.standard_normal(300_000) * 0.02).astype(np.float32)])
    file = io.BytesIO()
    sf.write(file, samples, 48_000, format="FLAC", subtype=STORED_SUBTYPE)
    file.seek(0)
    back, _ = sf.read(file, dtype="float32")
    stored = as_stored(samples)
    assert np.array_equal(stored, back)
    assert not np.signbit(stored[stored == 0]).any()  # no negative zeros: the file has none


def _sound(rng, seconds, rate):
    t = np.arange(int(seconds * rate)) / rate
    return (0.3 * np.sin(2 * np.pi * 220 * t) + 0.05 * rng.standard_normal(len(t))).astype(np.float32)


@pytest.mark.parametrize("rate", [48_000, 44_100, 16_000])
@pytest.mark.parametrize("shape", ["sound", "silence first", "silence between", "silent throughout", "silence last"])
def test_the_copy_is_the_track_read_from_the_file(tmp_path, rate, shape):
    rng = np.random.default_rng(len(shape) + rate)
    silence = np.zeros(int(2.5 * rate), dtype=np.float32)
    sound = _sound(rng, 3.3, rate)
    samples = {
        "sound": sound,
        "silence first": np.concatenate([silence, sound]),
        "silence between": np.concatenate([sound, silence, sound[::-1]]),
        "silent throughout": np.concatenate([silence, silence]),
        "silence last": np.concatenate([sound, silence]),
    }[shape]
    path = tmp_path / "mic.flac"
    _write(path, samples, rate)
    copy = _feed(samples, rate, rng)
    assert copy.matches(path)
    expected, got = load_track(path, "mic"), copy.track("mic")
    assert np.array_equal(got.samples, expected.samples) and len(got.samples) == len(expected.samples)
    assert not np.signbit(got.samples[got.samples == 0]).any() or np.signbit(expected.samples[expected.samples == 0]).any()
    assert (got.duration, got.peak_dbfs, got.name) == (expected.duration, expected.peak_dbfs, expected.name)


def test_a_file_that_differs_is_read_instead(tmp_path):
    rng = np.random.default_rng(5)
    samples = _sound(rng, 2.0, 48_000)
    path = tmp_path / "mic.flac"
    _write(path, samples[:-10], 48_000)  # the worker was handed more than the file holds
    assert not _feed(samples, 48_000, rng).matches(path)
    _write(path, samples, 48_000, subtype="PCM_16")  # another kind of file
    assert not _feed(samples, 48_000, rng).matches(path)
    _write(path, samples, 44_100)
    assert not _feed(samples, 48_000, rng).matches(path)
    assert not _feed(samples, 48_000, rng).matches(tmp_path / "missing.flac")


def test_a_copy_too_long_to_keep_gives_up(tmp_path):
    rng = np.random.default_rng(6)
    samples = _sound(rng, 4.0, 48_000)
    path = tmp_path / "mic.flac"
    _write(path, samples, 48_000)
    copy = _feed(samples, 48_000, rng, max_seconds=1.0)
    assert copy.too_long and not copy.matches(path) and copy.track("mic") is None
    silent = _feed(np.zeros(48_000 * 4, dtype=np.float32), 48_000, rng, max_seconds=1.0)
    assert not silent.too_long  # silence is counted, not kept


def test_the_pipeline_uses_the_copy_and_makes_the_same_transcript(tmp_path, monkeypatch):
    """With the copy the pipeline does not read the file, and the transcript is the one reading it gives."""
    from app.pipeline import run as run_module
    from app.pipeline.run import Loaded, run
    from app.pipeline.types import Word

    class Transcriber:
        name = "parakeet-fake"

        def transcribe(self, samples, rate, *, is_speech=False):
            loud = samples[np.abs(samples) > 0.05]
            return [Word(f"w{float(np.mean(np.abs(loud))):.6f}", 0.1, 0.3, 0.9)] if len(loud) else []

    class Detector:
        def speech(self, samples, rate):
            loud = np.concatenate([[False], np.abs(samples) > 0.05, [False]])
            edges = np.flatnonzero(np.diff(loud.astype(np.int8)))
            return [(a / rate, b / rate) for a, b in zip(edges[::2], edges[1::2])]

    class Embedder:
        def embed(self, samples):
            return np.array([1.0, 0.0], dtype=np.float32)

    rng = np.random.default_rng(7)
    samples = np.concatenate([_sound(rng, 3.0, 48_000), np.zeros(48_000, dtype=np.float32), _sound(rng, 2.0, 48_000)])

    def meeting(name):
        folder = tmp_path / name
        folder.mkdir()
        _write(folder / "mic.flac", samples, 48_000)
        (folder / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "speech_engine": "parakeet"}), encoding="utf-8")
        return folder

    monkeypatch.setattr(run_module, "create_transcriber", lambda *a, **k: Transcriber())
    read = []
    real_load = run_module.load_track
    monkeypatch.setattr(run_module, "load_track", lambda *a, **k: read.append(a[1]) or real_load(*a, **k))
    plain = run(meeting("plain"), models_dir=tmp_path, loaded=Loaded(detector=Detector(), embedder=Embedder()))
    assert read == ["mic"]
    read.clear()
    copy = Loaded(detector=Detector(), embedder=Embedder(), recorded={"mic": _feed(samples, 48_000, rng)})
    with_copy = run(meeting("copy"), models_dir=tmp_path, loaded=copy)
    assert read == []
    assert with_copy["meta"]["tracks"]["mic"].get("read_during_meeting") is True
    assert [(t["start"], t["end"], t["text"]) for t in with_copy["turns"]] == [(t["start"], t["end"], t["text"]) for t in plain["turns"]]
    assert with_copy["turns"]
