from types import SimpleNamespace

import numpy as np
import pytest

from app.pipeline import nemotron as nemotron_module
from app.pipeline import pieces
from app.pipeline.nemotron import (
    MAX_SPEAKERS,
    SecondPass,
    SpeakerPass,
    available,
    met_everyone_at,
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


def _second_pass(second, first_logits):
    """The second pass over a whole track, read as far as it is needed."""
    return SecondPass(second, met_everyone_at(first_logits)).run(first_logits)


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

    logits, read = _second_pass(second, first_logits)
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

    logits, read = _second_pass(second, first_logits)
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


def _during_the_meeting(model, audio, start_at_frames, stop_at=None, block=500):
    """A first pass fed as the sound arrives, and a second pass started from its memory once it has
    scored `start_at_frames`, stepped only over pieces the first has scored. Stops feeding at `stop_at`."""
    first = SpeakerPass(model)
    second = None
    fed = 0
    end = len(audio) if stop_at is None else stop_at
    for start in range(0, end, block):
        first.feed(audio[start : min(start + block, end)])
        while first.step():
            if second is None and first.scored_frames >= start_at_frames and met_everyone_at(first.logits()) > 0:
                second = SecondPass(SpeakerPass(model, memory=first.memory_now_for_second_pass()), met_everyone_at(first.logits()))
        if second is not None:
            second.reading.feed(audio[fed : min(start + block, end)])
            fed = min(start + block, end)
            while second.step(first.logits()):
                assert second.reading.scored_frames <= first.scored_frames  # never ahead of the first pass
    return first, second


def test_a_second_pass_made_during_the_meeting_stops_where_one_made_after_it_would():
    audio = _ramp(40_000)
    model = _FakeNemotron()
    first, second = _during_the_meeting(model, audio, start_at_frames=250)
    assert second.done and second.done_at == 220
    first_logits = first.finish()
    assert np.array_equal(second.logits(first_logits), first_logits)

    reference_first, reference_second, _ = _two_passes(_FakeNemotron())
    expected, read = _second_pass(reference_second, reference_first)
    assert np.array_equal(second.logits(first_logits), expected) and read == pytest.approx(2.2)


def test_the_pipeline_finishes_a_second_pass_saved_part_way_through_the_meeting(tmp_path):
    audio = _ramp(40_000)
    model = _FakeNemotron()
    # The meeting is "stopped" when the second pass has matched the first once: one more piece to go.
    first, second = _during_the_meeting(model, audio, start_at_frames=200, stop_at=22_100)
    assert second is not None and not second.done and second.reading.scored_frames == 210 and second.matching == 1
    pieces.save_speaker_pass(tmp_path, "mic", first)
    pieces.save_second_pass(tmp_path, "mic", second)

    begun = pieces.load_speaker_pass(tmp_path, "mic", model, len(audio))
    carried = pieces.load_second_pass(tmp_path, "mic", model, len(audio))
    scored_before = carried.reading.scored_seconds
    result, facts = nemotron_module.Nemotron.diarize(model, audio, begun, carried)
    assert scored_before == pytest.approx(2.1) and facts["second_pass_done_before"] == pytest.approx(2.1)
    assert facts["second_pass_seconds"] == pytest.approx(2.2)

    reference_first, reference_second, _ = _two_passes(_FakeNemotron())
    expected, _ = _second_pass(reference_second, reference_first)
    assert [(s.start, s.end, s.speaker) for s in result.full] == [
        (s.start, s.end, s.speaker) for s in segments_from_logits(expected).full
    ]

    # Refused for a shorter track, and for a track it was not made for.
    assert pieces.load_second_pass(tmp_path, "mic", model, 100) is None
    assert pieces.load_second_pass(tmp_path, "system", model, len(audio)) is None
    pieces.remove_second_pass(tmp_path, "mic")
    assert pieces.load_second_pass(tmp_path, "mic", model, len(audio)) is None


def test_a_second_pass_begun_before_someone_new_spoke_is_not_used():
    audio = _ramp(40_000)
    model = _FakeNemotron()
    first, second = _during_the_meeting(model, audio, start_at_frames=250, stop_at=30_000)
    second.met_everyone = 100  # as if someone spoke for the first time after it started
    begun = SpeakerPass.restore(model, first.state())
    result, facts = nemotron_module.Nemotron.diarize(model, audio, begun, second)
    assert facts["second_pass_done_before"] == 0.0
    assert facts["second_pass_seconds"] == pytest.approx(2.2)  # made afresh after the meeting

class _Words:
    name = "fake"

    def transcribe(self, samples, rate, *, is_speech=False):
        return []


def _worker_track(monkeypatch, after_seconds=0.5):
    from app.pipeline import live

    monkeypatch.setattr(live, "SECOND_PASS_AFTER_SECONDS", after_seconds)
    # The fake's one speaker never stops, so nothing would be let go but for this: a second of it is kept.
    monkeypatch.setattr(live, "MAX_KEPT_SECONDS", 1.0)
    return live.SpeakersTrack("mic", _FakeNemotron(), _Words())


def _play(track, audio, block=500):
    for start in range(0, len(audio), block):
        track.receive(audio[start : start + block])
        while track.work():
            pass


def test_the_live_worker_makes_the_second_pass_during_the_meeting_and_saves_it(tmp_path, monkeypatch):
    track = _worker_track(monkeypatch)
    audio = _ramp(40_000)
    _play(track, audio[:15_000])
    assert track.report()["second_pass"] is None  # the one speaker is met at 2 s, so not before 2.5 s
    assert track._tail.start == 0  # the sound is kept from the start for it

    _play(track, audio[15_000:])
    report = track.report()
    assert report["second_pass_done"] and report["second_pass"] == pytest.approx(2.2)
    assert track._tail.start == 0  # still kept, in case someone new speaks and it has to start again
    track.save(tmp_path)
    carried = pieces.load_second_pass(tmp_path, "mic", _FakeNemotron(), len(audio))
    assert carried.done and carried.done_at == 220 and carried.met_everyone == 200


def test_someone_new_speaking_starts_the_second_pass_made_during_the_meeting_again(tmp_path, monkeypatch):
    track = _worker_track(monkeypatch)
    audio = _ramp(40_000)
    _play(track, audio[:30_000])
    track.save(tmp_path)
    assert track.report()["second_pass_done"]
    assert pieces.load_second_pass(tmp_path, "mic", _FakeNemotron(), len(audio)) is not None

    # Someone new has talked for two seconds by frame 300: the pass starts again, from the memory then.
    real = nemotron_module.met_everyone_at
    monkeypatch.setattr(nemotron_module, "met_everyone_at", lambda logits: real(logits) + (100 if len(logits) > 300 else 0))
    _play(track, audio[30_000:])
    track.save(tmp_path)
    carried = pieces.load_second_pass(tmp_path, "mic", _FakeNemotron(), len(audio))
    assert carried.met_everyone == 300 and carried.done and carried.done_at == 320


def test_once_the_start_of_a_long_meeting_is_let_go_someone_new_leaves_the_second_pass_for_later(tmp_path, monkeypatch):
    from app.pipeline import live

    track = _worker_track(monkeypatch)
    monkeypatch.setattr(live, "SECOND_PASS_KEEP_SECONDS", 2.0)  # 32,000 samples
    audio = _ramp(40_000)
    _play(track, audio[:34_000])
    assert track.report()["second_pass_done"]  # caught up before the start was let go, and kept
    assert not track._keeps_the_start

    real = nemotron_module.met_everyone_at
    monkeypatch.setattr(nemotron_module, "met_everyone_at", lambda logits: real(logits) + (150 if len(logits) > 350 else 0))
    _play(track, audio[34_000:])
    assert track.report()["second_pass"] is None  # it cannot start again: the pipeline makes it after the meeting
    track.save(tmp_path)
    assert pieces.load_second_pass(tmp_path, "mic", _FakeNemotron(), len(audio)) is None


def test_the_second_pass_is_given_up_rather_than_keep_too_much_sound(tmp_path, monkeypatch):
    from app.pipeline import live

    track = _worker_track(monkeypatch, after_seconds=0.5)
    monkeypatch.setattr(live, "SECOND_PASS_KEEP_SECONDS", 1.0)  # 16,000 samples
    audio = _ramp(40_000)
    for start in range(0, len(audio), 500):  # sound arrives, but only the first pass gets a turn
        track.receive(audio[start : start + 500])
        while track._pass.step():
            track._consider_second_pass()
            track._look_for_settled_pieces()
    assert track.report()["second_pass"] is None and track._tail.start > 0
    assert not track._keeps_the_start  # and it cannot start again: the start of the meeting is gone