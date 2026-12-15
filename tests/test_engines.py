"""Choosing the speech engine: the 8-bit build, and falling back to the full one."""

from pathlib import Path

import pytest

from app.capture.live_feed import LiveFeed
from app.pipeline import transcribe
from app.pipeline.transcribe import ModelMissingError, ParakeetTranscriber, create_transcriber, usable_engine
from app.store.paths import PARAKEET_DIR, SILERO_VAD_DIR


def _models(tmp_path: Path, int8: bool) -> Path:
    (tmp_path / SILERO_VAD_DIR).mkdir(parents=True)
    (tmp_path / PARAKEET_DIR).mkdir()
    if int8:
        for name in transcribe.PARAKEET_INT8_FILES:
            (tmp_path / PARAKEET_DIR / name).write_bytes(b"")
    return tmp_path


def test_the_8_bit_build_is_used_only_when_installed(tmp_path):
    assert usable_engine("parakeet-int8", _models(tmp_path / "a", int8=True)) == "parakeet-int8"
    assert usable_engine("parakeet-int8", _models(tmp_path / "b", int8=False)) == "parakeet"
    assert usable_engine(None, tmp_path / "b") == "parakeet"
    assert usable_engine("whisper", tmp_path / "b") == "whisper"


def test_asking_for_a_missing_8_bit_build_says_how_to_get_it(tmp_path):
    with pytest.raises(ModelMissingError, match="8-bit"):
        ParakeetTranscriber(_models(tmp_path, int8=False), int8=True)


def test_the_two_builds_load_with_their_own_names(tmp_path, monkeypatch):
    loaded = []

    class Model:
        def with_timestamps(self):
            return self

        def with_vad(self, vad):
            return self

    import onnx_asr

    monkeypatch.setattr(onnx_asr, "load_model", lambda name, path, quantization=None, sess_options=None: loaded.append(quantization) or Model())
    monkeypatch.setattr(onnx_asr, "load_vad", lambda name, path: object())
    models = _models(tmp_path, int8=True)
    assert create_transcriber("parakeet", models).name == "parakeet-tdt-0.6b-v2"
    # Words found by one build are never reused for the other (pieces.py checks the name).
    assert create_transcriber("parakeet-int8", models).name == "parakeet-tdt-0.6b-v2-int8"
    assert loaded == [None, "int8"]


def test_cohere_says_how_to_get_its_model(tmp_path):
    assert usable_engine("cohere", tmp_path) == "cohere"  # the server's choice is never swapped for another
    with pytest.raises(ModelMissingError, match="--cohere"):
        create_transcriber("cohere", tmp_path)


def _chunks(*words):
    return [{"text": text, "timestamp": (start, end)} for text, start, end in words]


def test_cohere_words_carry_their_times_and_least_certain_piece():
    chunks = _chunks(("Hello,", 0.1, 0.5), ("WeSpeaker", 0.6, 1.3), ("works.", 1.3, 1.9))
    tokens = [("▁Hello", 0.99), (",", 0.2), ("▁We", 0.9), ("Spe", 0.6), ("aker", 0.8), ("▁works", 0.97), (".", 0.1)]
    words = transcribe.words_from_cohere(chunks, tokens, duration=2.0)
    assert [(w.text, w.start, w.end) for w in words] == [("Hello,", 0.1, 0.5), ("WeSpeaker", 0.6, 1.3), ("works.", 1.3, 1.9)]
    # Unsure punctuation does not make a word unsure (as words_from_tokens); the weakest piece of a word counts.
    assert [w.conf for w in words] == [0.99, 0.6, 0.97]


def test_cohere_words_carry_no_confidence_when_the_pieces_do_not_add_up():
    chunks = _chunks(("twenty-five", 0.0, 0.8), ("ms", 0.8, 1.2))
    tokens = [("▁twenty", 0.9), ("-", 0.9), ("five", 0.9), ("▁m", 0.5), ("▁s", 0.5)]  # three words against two
    words = transcribe.words_from_cohere(chunks, tokens, duration=1.0)
    assert [(w.text, w.conf) for w in words] == [("twenty-five", None), ("ms", None)]
    assert words[1].end == 1.0  # never past the end of the audio


def test_cohere_reads_only_the_speech_in_audio_not_known_to_be_speech():
    # Given room noise between speaker stretches, the model wrote "thank you" (02-board-room, 15 Dec 2026).
    import numpy as np

    from app.pipeline.types import Word

    engine = transcribe.CohereTranscriber.__new__(transcribe.CohereTranscriber)
    read = []

    class Detector:
        def __init__(self, found):
            self.found = found

        def speech(self, samples, rate):
            return self.found

    def fake_read(samples, rate):
        read.append(len(samples) / rate)
        return [Word("hello", 0.15, 0.6, 0.9)]

    engine._read = fake_read
    audio = np.zeros(16_000 * 5, dtype=np.float32)

    engine._detector = Detector([])
    assert engine.transcribe(audio, 16_000) == [] and read == []  # nothing said: the model is not asked

    engine._detector = Detector([(2.0, 3.0)])
    words = engine.transcribe(audio, 16_000)
    assert read == [1.2]  # the speech found, with 0.1 s each side
    assert [(w.text, w.start, w.end) for w in words] == [("hello", 2.05, 2.5)]  # times from the start of the piece

    read.clear()
    assert engine.transcribe(audio, 16_000, is_speech=True)[0].start == 0.15 and read == [5.0]  # known speech: read whole


def test_the_live_worker_is_told_which_engine_to_use(tmp_path):
    command = LiveFeed(tmp_path, "own-laptop", python="python", engine="parakeet-int8")._command({"mic": 48_000})
    assert command[command.index("--engine") + 1] == "parakeet-int8"