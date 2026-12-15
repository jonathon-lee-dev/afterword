"""Speaker voiceprints made by the live worker during the meeting, and used by the pipeline only when it would
make exactly the same ones (live.SpeakersTrack._make_a_print, voiceprints.speaker_print)."""

import numpy as np

from app.pipeline import live as live_module
from app.pipeline import run as run_module
from app.pipeline.audio import RecordedTrack
from app.pipeline.types import SpeakerSegment
from app.pipeline.voiceprints import clean_intervals, print_audio, speaker_print

RATE = 16_000


def _sound(seconds, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    return (0.2 * np.sin(2 * np.pi * 180 * t) + 0.05 * rng.standard_normal(len(t))).astype(np.float32)


def _copy(samples, rate=RATE, seed=1):
    rng = np.random.default_rng(seed)
    copy = RecordedTrack(rate)
    position = 0
    while position < len(samples):
        size = int(rng.integers(1, 5000))
        copy.add(samples[position : position + size])
        position += size
    return copy


class _Embedder:
    def __init__(self):
        self.calls = 0

    def embed(self, samples):
        self.calls += 1
        return np.array([float(np.mean(samples)), float(np.std(samples)), len(samples) / 1e6], dtype=np.float32)


def test_the_copy_gives_any_stretch_of_the_samples_it_has():
    samples = np.concatenate([np.zeros(RATE, dtype=np.float32), _sound(3.0), np.zeros(RATE // 2, dtype=np.float32), _sound(2.0, 1)])
    copy = _copy(samples)
    size = copy.size
    track = _copy(samples).track("mic").samples  # a second copy: 	rack() ends one
    rng = np.random.default_rng(2)
    for _ in range(200):
        first = int(rng.integers(0, size))
        last = int(rng.integers(first, size + 1))
        assert np.array_equal(copy.samples_between(first, last), track[first:last])
    assert copy.samples_between(0, size + 1) is None  # not all here yet
    assert copy.samples_between(5, 4) is None


def test_a_print_made_before_is_used_only_for_exactly_the_same_samples():
    samples = _sound(40.0)
    intervals = [(1.0, 9.0), (12.0, 30.0), (31.0, 39.5)]
    embedder = _Embedder()
    fresh = speaker_print(embedder, samples, intervals)
    chosen = print_audio(intervals)
    stored = np.array([9.0, 9.0, 9.0], dtype=np.float32)
    again = speaker_print(embedder, samples, intervals, {chosen: stored})
    assert again.embedding is stored and again.seconds == fresh.seconds and embedder.calls == 1
    moved = speaker_print(embedder, samples, [(1.0, 9.0), (12.01, 30.0), (31.0, 39.5)], {chosen: stored})
    assert moved.embedding is not stored and embedder.calls == 2
    # Past the end of the track: never taken from what was made before.
    short = samples[: 20 * RATE]
    beyond = [(1.0, 9.0), (12.0, 25.0)]
    assert speaker_print(embedder, short, beyond, {print_audio(beyond): stored}).embedding is not stored


def test_the_pipeline_uses_the_worker_s_prints_only_for_its_own_copy(tmp_path, monkeypatch):
    import json

    import soundfile as sf

    from app.pipeline.run import Loaded, run
    from app.pipeline.types import Word
    from app.pipeline.diarize import Diarization

    segments = [(0.0, 4.0, "A"), (4.5, 8.0, "B"), (8.5, 12.0, "A"), (12.5, 16.0, "B")]
    samples = np.concatenate([_sound(8.0, 3), _sound(8.0, 4)])
    samples48 = np.repeat(samples, 3) * 0.9  # any sound will do: the speakers are given below

    class Speakers:
        name = "fake speakers"

        def diarize(self, samples, begun=None, second=None, after_first_pass=None):
            full = [SpeakerSegment(a, b, s) for a, b, s in segments]
            return Diarization(exclusive=full, full=full), {"passes": 2}

    class Detector:
        def speech(self, samples, rate):
            return [(0.0, len(samples) / rate)]

    class Transcriber:
        name = "parakeet-fake"

        def transcribe(self, samples, rate, *, is_speech=False):
            return [Word("w", 0.1, 0.3, 0.9)] if len(samples) > rate // 4 else []

    def meeting(name):
        folder = tmp_path / name
        folder.mkdir()
        with sf.SoundFile(str(folder / "mic.flac"), "w", samplerate=48_000, channels=1, format="FLAC", subtype="PCM_24") as f:
            f.write(samples48)
        (folder / "meeting.json").write_text(json.dumps({"mode": "board-room", "speech_engine": "parakeet"}), encoding="utf-8")
        return folder

    monkeypatch.setattr(run_module, "nemotron_available", lambda models_dir: True)
    monkeypatch.setattr(run_module, "create_transcriber", lambda *a, **k: Transcriber())

    def loaded(embedder, made=None, copy=True):
        return Loaded(
            nemotron=Speakers(), embedder=embedder, detector=Detector(), transcriber=Transcriber(), engine="parakeet",
            recorded={"mic": _copy(samples48, 48_000)} if copy else None, made_prints=made,
        )

    plain_embedder = _Embedder()
    plain = run(meeting("plain"), models_dir=tmp_path, loaded=loaded(plain_embedder))
    track = RecordedTrack(48_000)
    track.add(samples48)
    exact = track.track("mic").samples
    usable = [SpeakerSegment(a, b, s) for a, b, s in segments]
    made = {}
    for label in "AB":
        chosen = print_audio(clean_intervals(usable, label))
        made[chosen] = _Embedder().embed(np.concatenate([exact[a:b] for a, b in chosen]))
    reused_embedder = _Embedder()
    reused = run(meeting("reused"), models_dir=tmp_path, loaded=loaded(reused_embedder, {"mic": made}))
    assert reused["meta"]["tracks"]["mic"]["speaker_prints_made_before"] == 2
    assert reused_embedder.calls == plain_embedder.calls - 2
    assert reused["turns"] == plain["turns"]
    a, b = (np.load(tmp_path / name / "embeddings.npz") for name in ("plain", "reused"))
    assert sorted(a.files) == sorted(b.files) and all(np.array_equal(a[k], b[k]) for k in a.files)

    # Without the worker's copy of the track, its prints are not used even when the samples agree.
    no_copy = run(meeting("no-copy"), models_dir=tmp_path, loaded=loaded(_Embedder(), {"mic": made}, copy=False))
    assert no_copy["meta"]["tracks"]["mic"]["speaker_prints_made_before"] == 0


class _Pass:
    def __init__(self, scored):
        self.scored_seconds = scored

    def logits(self):
        return "first"


class _Speech:
    def __init__(self, scored, speech):
        self.scored_seconds, self._speech = scored, speech

    def speech_so_far(self):
        return self._speech


def _worker_track(samples, segments, scored):
    track = live_module.SpeakersTrack.__new__(live_module.SpeakersTrack)
    track._pass = _Pass(scored)
    track._second = None
    track._segments_from_logits = lambda logits: type("D", (), {"full": [SpeakerSegment(a, b, s) for a, b, s in segments]})()
    track._speech = _Speech(scored, [(0.0, scored)])
    track._embedder = _Embedder()
    track.recorded = _copy(samples)
    track.made_prints = {}
    track._prints_looked_at = 0.0
    track._prints_to_make = []
    return track


def test_the_worker_makes_each_speaker_s_print_from_the_settled_segments_one_at_a_time():
    samples = _sound(70.0, 5)
    segments = [(0.0, 10.0, "A"), (10.5, 25.0, "B"), (25.5, 40.0, "A"), (40.5, 60.0, "B"), (60.5, 69.0, "A")]
    track = _worker_track(samples, segments, scored=69.5)
    assert track._make_a_print() and len(track.made_prints) == 1
    assert track._make_a_print() and len(track.made_prints) == 2
    assert not track._make_a_print()  # nothing more until more has been scored
    settled = [SpeakerSegment(a, b, s) for a, b, s in segments if b <= 69.5 - live_module.pieces.SETTLE_SECONDS]
    exact = _copy(samples).track("mic").samples
    for label in "AB":
        chosen = print_audio(clean_intervals(settled, label))
        expected = _Embedder().embed(np.concatenate([exact[a:b] for a, b in chosen]))
        assert np.array_equal(track.made_prints[chosen], expected)


def test_the_worker_makes_no_print_without_its_copy_or_the_sound_it_needs():
    samples = _sound(30.0, 6)
    track = _worker_track(samples, [(0.0, 10.0, "A"), (10.5, 25.0, "B")], scored=40.0)  # scored past the sound it has
    track.recorded = None
    assert not track._make_a_print()
    track = _worker_track(samples[: 12 * RATE], [(0.0, 10.0, "A"), (10.5, 25.0, "B")], scored=40.0)
    while track._make_a_print():
        pass
    assert len(track.made_prints) == 1  # B's sound is not all there: no print for B


def test_a_real_speakers_track_is_ready_to_take_the_copy_and_keep_prints():
    """follow() hands the copy over to the tracks that have these, so a real track must have them."""

    class Nemotron:
        def new_memory(self):
            return None

    class Transcriber:
        name = "fake"

    track = live_module.SpeakersTrack("mic", Nemotron(), Transcriber(), embedder=_Embedder(), detector=None)
    assert track.made_prints == {} and track.recorded is None