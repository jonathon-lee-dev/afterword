"""Speech to text started beside the voiceprints, when the speech model is already in memory (run.py)."""

import json
import threading

import numpy as np
import soundfile as sf

from app.pipeline import pieces, run as run_module
from app.pipeline.audio import MODEL_SAMPLE_RATE
from app.pipeline.diarize import Diarization
from app.pipeline.run import Loaded, run
from app.pipeline.types import SpeakerSegment, Word

# Speaker A's voice is a steady 0.1, B's 0.2. The A segment at 12.3-14 s has B's voice,
# so the voiceprint check marks it and it is cut out of A's stretch from 9 to 17 s.
_SEGMENTS = [(0.0, 4.0, "A"), (5.0, 8.0, "B"), (9.0, 12.0, "A"), (12.3, 14.0, "A"), (14.3, 17.0, "A")]
_VOICE = {(0.0, 4.0): 0.1, (5.0, 8.0): 0.2, (9.0, 12.0): 0.1, (12.3, 14.0): 0.2, (14.3, 17.0): 0.1}


def _meeting(folder, mode="board-room"):
    """A meeting whose several speakers are on the microphone, or on the computer sound in an online
    meeting, where the microphone holds its owner talking now and then."""
    folder.mkdir()
    samples = np.zeros(20 * 48_000, dtype=np.float32)
    for (start, end), level in _VOICE.items():
        samples[int(start * 48_000) : int(end * 48_000)] = level
    sf.write(folder / ("mic.flac" if mode == "board-room" else "system.flac"), samples, 48_000, subtype="PCM_16")
    if mode == "own-laptop":
        owner = np.zeros(80 * 48_000, dtype=np.float32)
        for start in range(2, 78, 6):
            owner[start * 48_000 : (start + 3) * 48_000] = 0.3
        sf.write(folder / "mic.flac", owner, 48_000, subtype="PCM_16")
    (folder / "meeting.json").write_text(json.dumps({"mode": mode, "speech_engine": "parakeet"}), encoding="utf-8")
    return folder


class _Speakers:
    """The speakers of _SEGMENTS. The first pass sees the same, and its scores say so."""

    name = "fake speakers"

    def diarize(self, samples, begun=None, second=None, after_first_pass=None):
        if after_first_pass is not None:
            logits = np.full((len(samples) * 100 // MODEL_SAMPLE_RATE, 8), -5.0, dtype=np.float32)
            for start, end, speaker in _SEGMENTS:
                logits[int(round(start * 100)) : int(round(end * 100)), "AB".index(speaker)] = 5.0
            after_first_pass(logits)
        full = [SpeakerSegment(start, end, speaker) for start, end, speaker in _SEGMENTS]
        return Diarization(exclusive=full, full=full), {"passes": 2}


class _Detector:
    """Speech wherever the sound is not silent."""

    def speech(self, samples, rate):
        loud = np.concatenate([[False], np.abs(samples) > 0.05, [False]])
        edges = np.flatnonzero(np.diff(loud.astype(np.int8)))
        return [(start / rate, end / rate) for start, end in zip(edges[::2], edges[1::2])]


class _Embedder:
    def embed(self, samples):
        return np.array([1.0, 0.0] if float(np.mean(samples)) < 0.15 else [0.0, 1.0], dtype=np.float32)


class _Transcriber:
    """One word per piece with a voice in it, named after the voice; one per sentence of the owner. Notes which thread asked."""

    name = "parakeet-fake"

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def transcribe(self, samples, rate, *, is_speech=False):
        with self.lock:
            self.calls.append((threading.current_thread().name, len(samples), is_speech))
        sound = samples[np.abs(samples) > 0.05]
        if not len(sound):
            return []
        word = {0.1: "ay", 0.2: "bee", 0.3: "me"}[round(float(np.median(sound)), 1)]
        if word != "me":
            return [Word(word, 0.1, 0.3, 0.9)]
        loud = np.flatnonzero(np.diff(np.concatenate([[0], np.abs(samples) > 0.05, [0]]).astype(np.int8)) == 1)
        return [Word(word, start / rate, start / rate + 0.2, 0.9) for start in loud]  # one per time the owner speaks


def _run(folder, monkeypatch, transcriber, early: bool):
    monkeypatch.setattr(run_module, "nemotron_available", lambda models_dir: True)
    monkeypatch.setattr(run_module, "create_transcriber", lambda *args, **kwargs: transcriber)
    loaded = Loaded(
        nemotron=_Speakers(), embedder=_Embedder(), detector=_Detector(),
        transcriber=transcriber if early else None, engine="parakeet" if early else None,
    )
    return run(folder, models_dir=folder, loaded=loaded)


def _lines(transcript):
    return [(t["start"], t["end"], t["speaker"], t["text"], t.get("suggested_speaker")) for t in transcript["turns"]]


def test_the_transcript_is_the_same_and_only_the_changed_pieces_wait_for_the_voiceprints(tmp_path, monkeypatch):
    later, early = _Transcriber(), _Transcriber()
    without = _run(_meeting(tmp_path / "later"), monkeypatch, later, early=False)
    beside = _run(_meeting(tmp_path / "early"), monkeypatch, early, early=True)

    assert _lines(beside) == _lines(without)
    assert any(line[4] for line in _lines(beside))  # the marked segment is its own line, with a suggestion
    assert all(thread.startswith("MainThread") for thread, _, _ in later.calls)  # its own, or pieces it gave out

    started = [(size, speech) for thread, size, speech in early.calls if thread.startswith("transcribe-early")]
    after = [(size, speech) for thread, size, speech in early.calls if thread.startswith("MainThread")]
    # The early start took A's stretch from 9 to 17 s whole; the three pieces the check cut it into wait.
    assert (int(8.2 * MODEL_SAMPLE_RATE), True) in started
    assert sorted(size for size, speech in after if speech) == sorted(
        int(round((end - start + 0.2) * MODEL_SAMPLE_RATE)) for start, end in [(9.0, 12.0), (12.3, 14.0), (14.3, 17.0)]
    )
    # Nothing else is given to the engine twice: one call more than without the early start, the 9-17 s stretch.
    assert len(early.calls) == len(later.calls) + 1


def test_a_piece_the_engine_has_heard_is_not_given_again(monkeypatch):
    transcriber = _Transcriber()
    samples = np.full(5 * MODEL_SAMPLE_RATE, 0.1, dtype=np.float32)
    said: dict = {}
    first = pieces.heard(transcriber, None, samples, 16_000, 48_000, True, engine_said=said)
    again = pieces.heard(transcriber, None, samples, 16_000, 48_000, True, engine_said=said)
    other = pieces.heard(transcriber, None, samples, 16_000, 48_001, True, engine_said=said)

    assert len(transcriber.calls) == 2  # the first piece once, and the one a sample longer
    assert [(w.text, w.start, w.end) for w in again] == [(w.text, w.start, w.end) for w in first] == [("ay", 1.1, 1.3)]
    assert again[0] is not first[0] and again[0] is not said[(16_000, 48_000, True)][0]
    assert [(w.text, w.start) for w in other] == [("ay", 1.1)]


def test_the_owner_s_track_is_finished_while_the_speakers_are_separated(tmp_path, monkeypatch):
    monkeypatch.setattr(pieces, "CHECK_SECONDS", 30.0)  # so the owner's pieces are longer than 20 s
    later, early = _Transcriber(), _Transcriber()
    without = _run(_meeting(tmp_path / "later", "own-laptop"), monkeypatch, later, early=False)
    beside = _run(_meeting(tmp_path / "early", "own-laptop"), monkeypatch, early, early=True)

    assert _lines(beside) == _lines(without)
    assert sum(line[3] == "me" for line in _lines(beside)) == 13
    # Every piece of the owner's 80 seconds went to the engine from beside the speaker step.
    owner = [thread for thread, size, speech in early.calls if not speech and size > 20 * MODEL_SAMPLE_RATE]
    assert owner and all(thread.startswith("transcribe-early") for thread in owner)
    assert len(early.calls) == len(later.calls) + 1

def test_the_owner_s_voiceprint_is_made_beside_the_rest_and_is_the_same(tmp_path, monkeypatch):
    """Made from the owner's turns as soon as their words are known, and used when bleed removal leaves the
    same audio to choose (run._one_speaker_print)."""
    monkeypatch.setattr(pieces, "CHECK_SECONDS", 30.0)
    without = _run(_meeting(tmp_path / "later", "own-laptop"), monkeypatch, _Transcriber(), early=False)
    beside = _run(_meeting(tmp_path / "early", "own-laptop"), monkeypatch, _Transcriber(), early=True)

    assert beside["meta"]["tracks"]["mic"].get("speaker_print_made_early") is True
    assert "speaker_print_made_early" not in without["meta"]["tracks"]["mic"]
    a, b = (np.load(tmp_path / name / "embeddings.npz") for name in ("later", "early"))
    assert sorted(a.files) == sorted(b.files) and all(np.array_equal(a[k], b[k]) for k in a.files)


def test_an_owner_s_voiceprint_made_ahead_is_not_used_for_other_audio(monkeypatch):
    """When the turns after bleed removal choose other audio, the print is made again from that."""
    from app.pipeline.audio import Track
    from app.pipeline.types import Turn
    from app.pipeline.voiceprints import print_audio

    samples = np.concatenate([np.full(10 * MODEL_SAMPLE_RATE, 0.1, dtype=np.float32), np.full(10 * MODEL_SAMPLE_RATE, 0.3, dtype=np.float32)])
    track = Track("mic", samples, 20.0, -10.0)
    words = [Word("a", 1.0, 4.0, 0.9), Word("b", 12.0, 18.0, 0.9)]
    chosen, made = run_module._one_speaker_print(_Embedder(), track, words, "OWNER")
    assert chosen == print_audio([(1.0, 4.0), (12.0, 18.0)]) and made is not None
    assert chosen != print_audio([(1.0, 4.0)])  # what is left if bleed removal drops the second turn