"""The speech detector reading a track as it arrives (transcribe.SpeechPass)."""

import numpy as np
import pytest
from onnx_asr.models.silero import SileroVad

from app.pipeline import live, nemotron, pieces
from app.pipeline.transcribe import SPEECH_CONTEXT, SPEECH_HOP, SpeechDetector
from app.store.paths import MODELS_DIR, SILERO_VAD_DIR

RATE = 16_000


class _Model:
    """Stands in for the detector's network. A frame scores high when it is loud, and a little
    higher when the frames before it were: like the real one, it remembers what it has heard."""

    def run(self, outputs, feeds):
        frame, memory = feeds["input"], feeds["state"]
        assert frame.shape == (1, SPEECH_CONTEXT + SPEECH_HOP) and feeds["sr"] == [RATE]
        loudness = float(np.abs(frame).mean())
        memory = (memory * 0.5 + loudness).astype(np.float32)
        score = min(1.0, 0.8 * loudness + 0.1 * float(memory[0, 0, 0]))
        return np.array([[score]], dtype=np.float32), memory


def _detector() -> SpeechDetector:
    """The app's detector around the library's own code, with the stand-in network."""
    detector = SpeechDetector.__new__(SpeechDetector)
    detector._vad = SileroVad.__new__(SileroVad)
    detector._vad._model = _Model()
    return detector


def _sound(seconds: float = 12.3) -> np.ndarray:
    """Three loud stretches with quiet between them, and a length that is not a whole number of frames."""
    sound = np.zeros(int(seconds * RATE) + 77, dtype=np.float32)
    for start, end in ((0.0, 1.4), (3.0, 6.5), (9.1, seconds)):
        sound[int(start * RATE) : int(end * RATE)] = 1.0
    return sound


def _fed_in_blocks(reading, sound: np.ndarray, until: int) -> None:
    random, position = np.random.default_rng(3), 0
    while position < until:
        size = int(random.integers(1, 3000))
        reading.feed(sound[position : min(position + size, until)])
        position += size
        reading.step(most_frames=int(random.integers(1, 9)))
    while reading.step():
        pass


def test_a_reading_made_as_the_sound_arrives_finds_the_same_speech_as_one_of_the_whole_track():
    detector, sound = _detector(), _sound()
    whole = detector.speech(sound, RATE)
    assert len(whole) == 3 and whole[0][0] == 0.0 and whole[-1][1] == len(sound) / RATE

    reading = detector.new_pass()
    _fed_in_blocks(reading, sound, len(sound))
    assert reading.scored_seconds == (len(sound) // SPEECH_HOP) * SPEECH_HOP / RATE
    assert reading.behind_seconds < SPEECH_HOP / RATE
    assert reading.finish(sound) == whole

    # With nothing done beforehand, finishing reads the whole track.
    assert detector.new_pass().finish(sound) == whole


def test_a_reading_begun_during_the_meeting_is_finished_afterwards(tmp_path):
    detector, sound = _detector(), _sound()
    reading = detector.new_pass()
    _fed_in_blocks(reading, sound, int(7.7 * RATE))  # the worker is always a little behind at Stop
    pieces.save_speech_pass(tmp_path, "mic", reading)

    begun = pieces.load_speech_pass(tmp_path, "mic", detector, len(sound))
    assert begun.scored_seconds == reading.scored_seconds == 7.68
    assert begun.finish(sound) == detector.speech(sound, RATE)


def test_a_saved_reading_is_refused_when_it_does_not_fit(tmp_path):
    detector, sound = _detector(), _sound()
    assert pieces.load_speech_pass(tmp_path, "mic", detector, len(sound)) is None  # nothing saved

    reading = detector.new_pass()
    _fed_in_blocks(reading, sound, len(sound))
    pieces.save_speech_pass(tmp_path, "mic", reading)
    assert pieces.load_speech_pass(tmp_path, "mic", detector, len(sound)) is not None
    assert pieces.load_speech_pass(tmp_path, "mic", detector, len(sound) // 2) is None  # longer than the track

    np.savez(pieces.live_dir(tmp_path) / "mic.speech.npz", **{**reading.state(), "version": np.array(99)})
    assert pieces.load_speech_pass(tmp_path, "mic", detector, len(sound)) is None  # written by another version
    (pieces.live_dir(tmp_path) / "mic.speech.npz").write_bytes(b"not a saved reading")
    assert pieces.load_speech_pass(tmp_path, "mic", detector, len(sound)) is None

    # A detector library that cannot be driven a frame at a time: the pipeline reads the track itself.
    del detector._vad._model
    assert detector.new_pass() is None
    pieces.save_speech_pass(tmp_path, "mic", reading)
    assert pieces.load_speech_pass(tmp_path, "mic", detector, len(sound)) is None


def test_frames_can_be_left_to_gather_before_they_are_scored():
    reading = _detector().new_pass()
    reading.feed(np.ones(SPEECH_HOP * 5 + 100, dtype=np.float32))
    assert not reading.step(least_frames=6)
    assert reading.behind_seconds == (SPEECH_HOP * 5 + 100) / RATE
    assert reading.step(most_frames=2, least_frames=5) and reading.scored_seconds == SPEECH_HOP * 2 / RATE
    assert reading.step() and not reading.step()
    assert reading.scored_seconds == SPEECH_HOP * 5 / RATE


class _NoSpeakers:
    """Stands in for the first speaker pass, with nothing to score."""

    scored_seconds = 0.0

    def __init__(self, model):
        pass

    def feed(self, samples):
        pass

    def step(self):
        return False


class _NoNotes:
    """The live notes' words, worked elsewhere (streaming.StreamingTrack): nothing for this track's own loop to do."""

    own_thread = True
    behind = None

    def receive(self, samples):
        pass

    def words_from(self, seconds):
        return []

    def close(self):
        pass


def test_the_live_worker_finds_the_speech_of_a_track_as_it_is_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(nemotron, "SpeakerPass", _NoSpeakers)
    detector, sound = _detector(), np.concatenate([np.zeros(2 * RATE, dtype=np.float32), _sound()])
    track = live.SpeakersTrack("mic", None, type("Transcriber", (), {"name": "fake"})(), None, detector, streaming=_NoNotes())

    worked = []
    for start in range(0, len(sound), RATE // 10):  # the sound arrives a tenth of a second at a time
        track.receive(sound[start : start + RATE // 10])
        worked.append(track.work())
    track.save(tmp_path)

    # About five seconds are scored at a time, so the worker is not woken for every block of sound.
    assert sum(worked) == 2 and track.report()["speech_found"] == 10.4
    # The silence before anybody spoke was read too: the reading covers the track from its start.
    begun = pieces.load_speech_pass(tmp_path, "mic", detector, len(sound))
    assert begun.scored_seconds == 10.4
    assert begun.finish(sound) == detector.speech(sound, RATE)

    without = live.SpeakersTrack("mic", None, type("Transcriber", (), {"name": "fake"})(), None, streaming=_NoNotes())
    without.receive(sound)
    assert not without.work() and without.report()["speech_found"] == 0.0


@pytest.mark.skipif(not (MODELS_DIR / SILERO_VAD_DIR).is_dir(), reason="the speech detector's model is not in models/")
def test_the_real_detector_scores_each_frame_the_same_either_way():
    detector = SpeechDetector(MODELS_DIR)
    random = np.random.default_rng(11)
    seconds = np.arange(20 * RATE + 300) / RATE
    # Something voice-like: a hum with overtones that comes and goes, over a little noise.
    hum = sum(np.sin(2 * np.pi * pitch * seconds) / (n + 1) for n, pitch in enumerate((140, 280, 420, 560, 2300)))
    sound = (0.3 * hum * (np.sin(2 * np.pi * 0.2 * seconds) > 0) + 0.01 * random.standard_normal(len(seconds))).astype(np.float32)

    whole = np.array([scores[0] for scores in detector._vad._encode(sound[None, :], RATE, SPEECH_HOP, SPEECH_CONTEXT)])
    reading = detector.new_pass()
    _fed_in_blocks(reading, sound, int(13.3 * RATE))
    restored = type(reading).restore(detector, reading.state())
    assert restored.finish(sound) == detector.speech(sound, RATE)
    assert np.array_equal(np.concatenate(restored._scores), whole[: len(sound) // SPEECH_HOP])
