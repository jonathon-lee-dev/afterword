from types import SimpleNamespace

import numpy as np
import pytest

from app.pipeline import nemotron as nemotron_module
from app.pipeline import pieces
from app.pipeline.nemotron import (
    MAX_SPEAKERS,
    SpeakerPass,
    available,
    met_everyone_at,
    second_pass,
    segments_from_logits,
)
from app.store.paths import MODELS_DIR

RATE = 16_000
needs_model = pytest.mark.skipif(not available(MODELS_DIR), reason="the Nemotron model is not in models/")


def _logits(frames):
    """Scores for a few frames: each row lists the speakers talking in that hundredth of a second."""
    logits = np.full((len(frames), MAX_SPEAKERS), -5.0, dtype=np.float32)
    for row, speakers in enumerate(frames):
        for speaker, score in speakers.items():
            logits[row, speaker] = score
    return logits


def test_scores_become_segments_and_overlapping_speech_is_kept():
    logits = _logits([{0: 4}] * 100 + [{0: 4, 1: 2}] * 50 + [{1: 3}] * 100 + [{}] * 30 + [{0: 1}] * 20)
    found = segments_from_logits(logits)

    assert [(s.start, s.end, s.speaker) for s in found.full] == [
        (0.0, 1.5, "SPEAKER_00"),
        (1.0, 2.5, "SPEAKER_01"),
        (2.8, 3.0, "SPEAKER_00"),
    ]
    # One speaker at a time: the stronger score has the overlap.
    assert [(s.start, s.end, s.speaker) for s in found.exclusive] == [
        (0.0, 1.5, "SPEAKER_00"),
        (1.5, 2.5, "SPEAKER_01"),
        (2.8, 3.0, "SPEAKER_00"),
    ]


def test_no_scores_means_no_segments():
    empty = segments_from_logits(np.zeros((0, MAX_SPEAKERS), dtype=np.float32))
    assert empty.full == [] and empty.exclusive == []


class _FakeNemotron:
    """Stands in for the model: pieces of 10 frames with 2 frames of look-ahead, 100 samples a frame.

    The "score" of a frame is the track sample it starts at, so the test can see
    exactly which audio each piece was cut from.
    """

    hop, window, step_frames, ahead_frames = 100, 40, 10, 2

    def __init__(self):
        chunk_frames = self.step_frames + self.ahead_frames
        self.processor = SimpleNamespace(
            num_samples_first_audio_chunk=(chunk_frames - 1) * self.hop + self.window // 2,
            num_samples_per_audio_chunk=chunk_frames * self.hop + self.window,
            num_mel_frames_per_step=self.step_frames,
            audio_chunk_start=lambda mel: mel * self.hop - self.window // 2,
            feature_extractor=SimpleNamespace(win_length=self.window),
        )
        self.pieces = []

    def new_memory(self):
        return SimpleNamespace(
            fifo_length=4, speaker_cache_update_period=3, num_cache_frames=0, num_fifo_frames=0,
            is_compressed=False, is_initialized=False, seen=0,
        )  # fmt: skip

    def score(self, piece, memory, first, last):
        self.pieces.append((int(piece[0]), len(piece), first, last))
        memory.seen += 1
        memory.num_fifo_frames = memory.seen
        frames = self.step_frames if not last else max(len(piece) // self.hop, 1)
        start = 0 if first else int(piece[0]) + self.window // 2
        logits = np.zeros((frames, MAX_SPEAKERS), dtype=np.float32)
        logits[:, 0] = start + np.arange(frames) * self.hop
        return logits


def _ramp(samples):
    return np.arange(samples, dtype=np.float32)  # each sample holds its own position


def test_a_pass_cuts_the_same_pieces_however_the_audio_arrives():
    audio = _ramp(4321)
    whole, fed = _FakeNemotron(), _FakeNemotron()
    at_once = SpeakerPass(whole)
    at_once.feed(audio)
    expected = at_once.finish()

    in_blocks = SpeakerPass(fed)
    for start in range(0, len(audio), 173):
        in_blocks.feed(audio[start : start + 173])
        while in_blocks.step():
            pass
    assert np.array_equal(in_blocks.finish(), expected)
    assert fed.pieces == whole.pieces
    # The first piece starts at the start; each later one starts half a window before its first frame,
    # a step further on; the last takes what is left.
    assert whole.pieces == [
        (0, 1120, True, False),
        (980, 1240, False, False),
        (1980, 1240, False, False),
        (2980, 1240, False, False),
        (3980, 341, False, True),
    ]
    # Every frame of the track is scored once, in order.
    assert list(expected[:, 0]) == [frame * 100 for frame in range(43)]


def test_a_short_track_is_one_piece_that_is_both_first_and_last():
    model = _FakeNemotron()
    only = SpeakerPass(model)
    only.feed(_ramp(500))
    only.finish()
    assert model.pieces == [(0, 500, True, True)]
    assert only.finished


def test_a_track_too_short_to_score_gives_nothing():
    model = _FakeNemotron()
    nothing = SpeakerPass(model)
    nothing.feed(_ramp(10))
    assert len(nothing.finish()) == 0 and model.pieces == []


def test_the_second_pass_starts_with_the_first_passes_memory_and_an_empty_queue():
    model = _FakeNemotron()
    first = SpeakerPass(model)
    first.feed(_ramp(3000))
    first.finish()
    memory = first.memory_for_second_pass()
    assert memory.seen == 3 and memory.num_fifo_frames == 0


def test_a_pass_has_met_everyone_once_the_last_speaker_has_talked_for_two_seconds():
    # Speaker 0 from the start; speaker 1 says a word at 3 s and talks from 10 s; speaker 2 is only ever a blip.
    frames = [{0: 3}] * 300 + [{1: 3}] * 50 + [{0: 3}] * 650 + [{1: 3}] * 400 + [{2: 3}] * 20 + [{0: 3}] * 100
    assert met_everyone_at(_logits(frames)) == 1149  # 0.5 s at 3 s and 1.5 s from 10 s make two seconds
    assert met_everyone_at(_logits([{}] * 500)) == 0
    assert met_everyone_at(np.zeros((0, MAX_SPEAKERS), dtype=np.float32)) == 0


def _two_passes(model, samples=40_000):
    audio = _ramp(samples)
    first = SpeakerPass(model)
    first.feed(audio)
    first_logits = first.finish()
    scored = len(model.pieces)
    second = SpeakerPass(model, memory=first.memory_for_second_pass())
    second.feed(audio)
    return first_logits, second, scored


def test_the_second_pass_stops_once_it_matches_the_first_after_everyone_has_been_met():
    model = _FakeNemotron()
    first_logits, second, scored = _two_passes(model)
    assert len(first_logits) == 400 and scored == 40
    assert met_everyone_at(first_logits) == 200  # the fake's one speaker talks from the second frame on

    logits, read = second_pass(second, first_logits)
    # Pieces of 10 frames: the two that start at frames 200 and 210 match, and the pass stops there.
    assert read == pytest.approx(2.2)
    assert len(model.pieces) - scored == 22
    assert np.array_equal(logits, first_logits)


class _ChangedSecondPass(_FakeNemotron):
    """A model whose second pass puts the talk under another speaker, so the passes never match."""

    def score(self, piece, memory, first, last):
        logits = super().score(piece, memory, first, last)
        return logits[:, [1, 0, *range(2, MAX_SPEAKERS)]] if getattr(memory, "second", False) else logits


def test_the_second_pass_reads_to_the_end_when_it_never_matches_the_first(monkeypatch):
    monkeypatch.setattr(nemotron_module, "MATCH_WITHIN_SECONDS", 0.05)  # the fake's pieces are a tenth of a second
    model = _ChangedSecondPass()
    first_logits, second, scored = _two_passes(model)
    second._memory.second = True

    logits, read = second_pass(second, first_logits)
    assert read == pytest.approx(4.0) and len(model.pieces) - scored == 40
    assert logits.shape == first_logits.shape
    assert np.array_equal(logits[:, 1], first_logits[:, 0]) and not logits[:, 0].any()


@needs_model
def test_a_first_pass_saved_part_way_carries_on_to_the_same_scores(tmp_path):
    from app.pipeline.nemotron import Nemotron

    nemotron = Nemotron(MODELS_DIR)
    rng = np.random.default_rng(3)
    seconds = 70
    audio = (0.05 * rng.standard_normal(seconds * RATE)).astype(np.float32)
    audio[5 * RATE : 25 * RATE] += 0.2 * np.sin(np.arange(20 * RATE) * 2 * np.pi * 180 / RATE).astype(np.float32)

    whole = SpeakerPass(nemotron)
    whole.feed(audio)
    expected = whole.finish().copy()
    assert expected.shape == (seconds * 100, MAX_SPEAKERS)

    during = SpeakerPass(nemotron)
    for start in range(0, 40 * RATE, RATE // 10):  # the recording stops being sent at 40 s
        during.feed(audio[start : start + RATE // 10])
        while during.step():
            pass
    assert 0 < during.scored_seconds < 40
    pieces.save_speaker_pass(tmp_path, "mic", during)

    after = pieces.load_speaker_pass(tmp_path, "mic", nemotron, len(audio))
    assert after.scored_seconds == during.scored_seconds
    after.feed(audio[after.needs_from :])
    assert np.array_equal(after.finish(), expected)

    # A saved pass is refused for a track too short to be the one it came from.
    assert pieces.load_speaker_pass(tmp_path, "mic", nemotron, 5 * RATE) is None
    assert pieces.load_speaker_pass(tmp_path, "system", nemotron, len(audio)) is None
