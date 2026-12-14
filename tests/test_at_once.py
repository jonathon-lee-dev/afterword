"""Speaker prints and speech-to-text pieces done several at once give what one at a time gives (run.py)."""

import threading
import time

import numpy as np

from app.pipeline import pieces, run as run_module
from app.pipeline.audio import MODEL_SAMPLE_RATE, Track
from app.pipeline.types import SpeakerSegment, Word
from app.pipeline.voiceprints import clean_intervals, speaker_print

RATE = MODEL_SAMPLE_RATE


class _Transcriber:
    """One word per piece, named after the piece's loudness; slow enough for the pieces to overlap."""

    name = "fake"

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()
        self.at_once = self.most_at_once = 0

    def transcribe(self, samples, rate, *, is_speech=False):
        with self.lock:
            self.calls.append((len(samples), is_speech))
            self.at_once += 1
            self.most_at_once = max(self.most_at_once, self.at_once)
        time.sleep(0.02)
        with self.lock:
            self.at_once -= 1
        level = float(np.abs(samples).max()) if len(samples) else 0.0
        return [Word(f"w{level:.2f}", 0.05, 0.15, 0.9)] if level > 0.01 else []


def _track(seconds=40):
    samples = np.zeros(seconds * RATE, dtype=np.float32)
    for i in range(seconds // 2):
        samples[(2 * i) * RATE : (2 * i + 1) * RATE] = 0.02 + 0.01 * i
    return Track("mic", samples, seconds, 0.0)


def _stretches():
    return [SpeakerSegment(2.0 * i, 2.0 * i + 1.0, "AB"[i % 2]) for i in range(20)]


def _as_rows(turns):
    return [(t.start, t.end, t.speaker, [(w.text, w.start, w.end, w.conf) for w in t.words]) for t in turns]


def test_pieces_at_once_make_the_same_turns_and_each_piece_is_heard_once(monkeypatch):
    track = _track()
    alone = _Transcriber()
    monkeypatch.setattr(run_module, "PIECES_AT_ONCE", 1)
    expected = run_module._transcribe_by_speaker(alone, track, _stretches())
    monkeypatch.setattr(run_module, "PIECES_AT_ONCE", 3)
    together = _Transcriber()
    counts = []
    turns = run_module._transcribe_by_speaker(together, track, _stretches(), counted=lambda d, t: counts.append(d))
    assert _as_rows(turns) == _as_rows(expected)
    assert sorted(together.calls) == sorted(alone.calls)
    assert together.most_at_once > 1
    assert counts == sorted(counts) and counts[-1] == counts[0] + len(counts) - 1  # progress in order


def test_pieces_the_cache_or_the_engine_memo_hold_are_not_given_again():
    track = _track()
    first = _Transcriber()
    cache = pieces.ClipCache("fake")
    said: dict = {}
    run_module._transcribe_by_speaker(first, track, _stretches(), cache, said)
    again = _Transcriber()
    run_module._transcribe_by_speaker(again, track, _stretches(), pieces.ClipCache("fake"), said)
    assert again.calls == []
    third = _Transcriber()
    run_module._transcribe_by_speaker(third, track, _stretches(), cache)
    assert third.calls == []


def test_an_error_in_a_piece_reaches_the_caller():
    class Broken(_Transcriber):
        def transcribe(self, samples, rate, *, is_speech=False):
            raise RuntimeError("engine failed")

    try:
        run_module._transcribe_by_speaker(Broken(), _track(), _stretches())
    except RuntimeError as error:
        assert "engine failed" in str(error)
    else:
        raise AssertionError("the error was lost")


class _Embedder:
    def embed(self, samples):
        time.sleep(0.01)
        return np.array([float(np.mean(samples)), 1.0], dtype=np.float32)


def test_speaker_prints_at_once_are_the_ones_made_one_by_one():
    track = _track()
    usable = _stretches()
    prints = run_module._speaker_prints(_Embedder(), track.samples, usable)
    for label in "AB":
        one = speaker_print(_Embedder(), track.samples, clean_intervals(usable, label))
        assert np.array_equal(prints[label].embedding, one.embedding) and prints[label].seconds == one.seconds
    assert run_module._speaker_prints(_Embedder(), track.samples, []) == {}
