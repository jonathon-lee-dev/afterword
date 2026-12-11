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


def test_the_live_worker_is_told_which_engine_to_use(tmp_path):
    command = LiveFeed(tmp_path, "own-laptop", python="python", engine="parakeet-int8")._command({"mic": 48_000})
    assert command[command.index("--engine") + 1] == "parakeet-int8"