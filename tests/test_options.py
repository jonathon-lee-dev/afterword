"""The processing choices in Settings: which model separates the speakers, and the faster voiceprint check."""

import io

import pytest

from app.capture.live_feed import LiveFeed
from app.pipeline import live, nemotron, transcribe
from app.pipeline.run import DIARIZER_SETTING, chosen_diarizer, fast_voiceprints_chosen
from app.pipeline.voiceprints import FAST_SETTING
from app.store.db import Database


def test_the_choices_are_on_until_switched_off_and_nonsense_is_ignored(tmp_path):
    db = Database(tmp_path / "app.db")
    assert chosen_diarizer(db) == "auto"
    assert fast_voiceprints_chosen(db)

    db.set_setting(DIARIZER_SETTING, "pyannote")
    db.set_setting(FAST_SETTING, "0")
    assert chosen_diarizer(db) == "pyannote"
    assert not fast_voiceprints_chosen(db)

    db.set_setting(DIARIZER_SETTING, "something else")
    assert chosen_diarizer(db) == "auto"
    db.close()


def test_the_live_worker_is_told_the_choices(tmp_path):
    command = LiveFeed(tmp_path, "board-room", python="python")._command({"mic": 48_000})
    assert command[-2:] == ["--diarizer", "auto"]
    assert "--no-voiceprints" not in command

    command = LiveFeed(tmp_path, "board-room", python="python", diarizer="pyannote", voiceprints=False)._command(
        {"mic": 48_000}
    )
    assert command[-3:] == ["--diarizer", "pyannote", "--no-voiceprints"]


class _Transcriber:
    name = "fake"


class _SpeakersTrack:
    behind_seconds = 0.0
    made: list = []

    def __init__(self, name, model, transcriber, embedder=None, detector=None, **_):
        self.made.append((name, embedder))

    def receive(self, samples):
        pass

    def work(self):
        return False

    def save(self, folder):
        pass

    def close(self):
        pass

    def report(self):
        return {}


@pytest.fixture
def worker(monkeypatch):
    """The live worker with stand-ins for its models, and what it made of them."""
    made = {"nemotron": 0, "embedder": 0}
    _SpeakersTrack.made = []

    def model(models_dir, threads):
        made["nemotron"] += 1
        return object()

    def embedder(models_dir, threads):
        made["embedder"] += 1
        return "embedder"

    monkeypatch.setattr(transcribe, "create_transcriber", lambda engine, models_dir, threads=None: _Transcriber())
    monkeypatch.setattr(transcribe, "SpeechDetector", lambda models_dir: object())
    monkeypatch.setattr(nemotron, "Nemotron", model)
    monkeypatch.setattr(nemotron, "available", lambda models_dir: True)
    monkeypatch.setattr(live, "_embedder", embedder)
    monkeypatch.setattr(live, "SpeakersTrack", _SpeakersTrack)
    return made


def _follow(tmp_path, mode, **choices) -> dict:
    reports = []
    live.follow(tmp_path, mode, {"mic": 16_000, "system": 16_000}, io.BytesIO(b""), tmp_path, 1, lambda **r: reports.append(r), **choices)
    return reports[0]


def test_the_worker_separates_speakers_and_makes_voiceprints_unless_told_not_to(tmp_path, worker):
    ready = _follow(tmp_path, "board-room")
    assert ready["tracks"] == {"mic": "_SpeakersTrack", "system": "_SpeakersTrack"}
    assert ready["voiceprints"] is True
    assert _SpeakersTrack.made == [("mic", "embedder"), ("system", "embedder")]


def test_the_worker_leaves_voiceprints_for_later_when_the_faster_check_is_off(tmp_path, worker):
    ready = _follow(tmp_path, "board-room", voiceprints=False)
    assert ready["voiceprints"] is False
    assert worker == {"nemotron": 1, "embedder": 0}
    assert _SpeakersTrack.made == [("mic", None), ("system", None)]


def test_with_pyannote_chosen_the_worker_only_takes_one_speaker_tracks(tmp_path, worker):
    # Pyannote reads a whole recording at once, so nothing of a several-speaker track can be done early.
    ready = _follow(tmp_path, "board-room", diarizer="pyannote")
    assert ready["tracks"] == {}
    assert worker == {"nemotron": 0, "embedder": 0}

    # In an online meeting the microphone holds one person, and is still transcribed as it arrives.
    ready = _follow(tmp_path, "own-laptop", diarizer="pyannote")
    assert ready["tracks"] == {"mic": "SingleTrack"}
    assert worker == {"nemotron": 0, "embedder": 0}
