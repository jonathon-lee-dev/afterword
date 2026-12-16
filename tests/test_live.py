import io
import json
import os
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from app.capture import CaptureError
from app.capture.live_feed import LiveFeed
from app.capture.recorder import Recorder, TrackWriter
from app.pipeline import live as live_module
from app.pipeline import live_wire, nemotron, pieces, transcribe
from app.pipeline.live import SingleTrack, Tail, _Inbox
from app.pipeline.run import Loaded, PipelineError
from app.pipeline.types import Turn, Word

RATE = 16_000


def test_blocks_survive_the_pipe_and_a_block_cut_short_is_dropped():
    first = np.linspace(-1, 1, 480, dtype=np.float32)
    second = np.full(7, 0.25, dtype=np.float64)  # any float type is sent as float32
    stream = io.BytesIO(live_wire.pack(0, first) + live_wire.pack(1, second) + live_wire.pack(0, first)[:100])

    blocks = list(live_wire.read_messages(stream))

    assert [track for track, _ in blocks] == [0, 1]
    assert np.array_equal(blocks[0][1], first)
    assert blocks[1][1].dtype == np.float32 and np.allclose(blocks[1][1], 0.25)


def test_messages_travel_between_the_blocks_of_sound():
    sound = np.ones(4, dtype=np.float32)
    unreadable = live_wire.pack_command({})[:1] + (3).to_bytes(4, "little") + b"{no"
    stream = io.BytesIO(
        live_wire.pack(0, sound)
        + live_wire.pack_command({"do": "stop"})
        + unreadable
        + live_wire.pack(1, sound)
        + live_wire.pack_command({"do": "finish", "db": "C:\\data\\afterword.db"})
    )

    messages = list(live_wire.read_messages(stream))

    assert [track for track, _ in messages] == [0, live_wire.COMMAND, 1, live_wire.COMMAND]
    assert messages[1][1] == {"do": "stop"}
    assert messages[3][1] == {"do": "finish", "db": "C:\\data\\afterword.db"}


def test_inbox_hands_over_what_arrived_and_says_when_the_pipe_closed():
    inbox = _Inbox()
    blocks, commands, closed = inbox.take()
    assert blocks == [] and commands == [] and not closed

    stream = io.BytesIO(live_wire.pack(1, np.ones(3, dtype=np.float32)) + live_wire.pack_command({"do": "stop"}))
    inbox.read_from(stream)  # reads to the end of the stream, as the reading thread does
    blocks, commands, closed = inbox.take()
    assert [(track, list(samples)) for track, samples in blocks] == [(1, [1.0, 1.0, 1.0])] and closed
    assert commands == [{"do": "stop"}]
    assert inbox.take() == ([], [], True)  # handed over once


def test_tail_keeps_only_what_is_still_needed():
    tail = Tail()
    tail.skip(100)  # silence that was counted, not kept
    tail.append(np.arange(50, dtype=np.float32))
    assert (tail.start, tail.end) == (100, 150)
    tail.drop_before(120)
    assert tail.start == 120 and tail.samples[0] == 20
    tail.drop_before(90)  # already gone: nothing happens
    tail.drop_before(500)  # past the end: everything goes
    assert (tail.start, tail.end, len(tail.samples)) == (150, 150, 0)


def test_tail_gives_back_exactly_what_it_was_given_however_the_blocks_come():
    rng = np.random.default_rng(0)
    tail, given = Tail(), []
    tail.skip(7)
    for _ in range(400):
        earlier, kept = tail.samples, tail.samples.copy()
        block = rng.standard_normal(int(rng.integers(0, 6000))).astype(np.float32)
        tail.append(block)
        given.append(block)
        assert np.array_equal(earlier, kept)  # what was handed out before is not changed by what came after
        if rng.random() < 0.3:
            tail.drop_before(tail.start + int(rng.integers(0, len(tail.samples) + 1)))
        everything = np.concatenate(given)
        assert tail.end == 7 + len(everything)
        assert tail.samples.dtype == np.float32 and np.array_equal(tail.samples, everything[tail.start - 7 :])


class _Transcriber:
    name = "fake"

    def transcribe(self, samples, sample_rate, *, is_speech=False):
        return [Word("word", 0.1, 0.2, 0.9)]


class _Detector:
    def speech(self, samples, sample_rate):
        on = np.flatnonzero(np.diff(np.concatenate([[0], (samples != 0).astype(np.int8), [0]])))
        return [(start / sample_rate, end / sample_rate) for start, end in zip(on[::2], on[1::2])]


def test_a_one_speaker_track_is_transcribed_as_it_arrives_and_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(pieces, "CHECK_SECONDS", 30.0)  # the sound below is laid out for a look every 30 s
    track = SingleTrack("mic", _Transcriber(), _Detector())
    sound = np.zeros(65 * RATE, dtype=np.float32)
    sound[2 * RATE : 20 * RATE] = 0.1
    sound[24 * RATE : 64 * RATE] = 0.1

    assert not track.work()  # nothing has arrived
    for start in range(0, len(sound), RATE):
        track.receive(sound[start : start + RATE])
        track.work()
    track.save(tmp_path)

    assert track.report() == {"transcribed": 22.0, "words": 1}  # cut in the pause at 20 to 24 s
    saved = pieces.load_single(tmp_path, "mic", _Transcriber(), _Detector(), "fake", len(sound))
    assert saved.done == 22 * RATE and saved.checked == 60 * RATE


def test_a_one_speaker_track_s_first_words_are_ready_soon_after_its_first_pause(monkeypatch):
    sound = np.zeros(28 * RATE, dtype=np.float32)
    sound[2 * RATE : 20 * RATE] = 0.1  # talk, a pause at 20 to 24 s, then talk again
    sound[24 * RATE :] = 0.1

    def heard_by(check_seconds: float | None) -> float:
        if check_seconds is not None:
            monkeypatch.setattr(pieces, "CHECK_SECONDS", check_seconds)
        track = SingleTrack("mic", _Transcriber(), _Detector())
        for start in range(0, len(sound), RATE):
            track.receive(sound[start : start + RATE])
            while track.work():
                pass
        return track.report()["transcribed"]

    assert heard_by(None) >= 20  # 28 s in, the app's own timing has the talk before the pause
    assert heard_by(30.0) == 0  # a look every 30 s would not have looked yet


def test_writer_passes_on_exactly_what_it_writes_silence_included(tmp_path):
    class Clock:
        now = 100.0

        def __call__(self):
            return self.now

    clock, heard = Clock(), []
    writer = TrackWriter(tmp_path / "system.flac", 48_000, started=clock.now, clock=clock, tap=heard.append)
    clock.now += 2.0  # nothing played for two seconds
    writer.push(np.full((4800, 2), 0.25, dtype=np.float32))
    clock.now += 0.5
    writer.start()
    writer.finish()

    passed_on = np.concatenate(heard)
    samples, _ = sf.read(tmp_path / "system.flac", dtype="float32")
    assert len(passed_on) == len(samples) == round(2.5 * 48_000)
    assert np.allclose(passed_on, samples, atol=1e-6)


def test_a_listener_that_fails_does_not_spoil_the_recording(tmp_path):
    def broken(_):
        raise RuntimeError("the live worker has gone")

    writer = TrackWriter(tmp_path / "mic.flac", 48_000, started=time.monotonic(), tap=broken)
    writer.start()
    writer.push(np.full(4800, 0.5, dtype=np.float32))
    writer.push(np.full(4800, 0.5, dtype=np.float32))
    writer.finish()

    assert writer.error is None
    assert sf.info(tmp_path / "mic.flac").frames >= 9600


class _Source:
    def __init__(self, rate):
        self.device_name, self.sample_rate = "device", rate

    def start(self, on_audio):
        self.on_audio = on_audio

    def stop(self):
        pass


class _Live:
    """Stands in for LiveFeed."""

    def __init__(self, starts=True):
        self.starts, self.rates, self.heard, self.events = starts, None, {}, []

    def start(self, rates):
        self.rates = rates
        return self.starts

    def tap(self, track):
        return self.heard.setdefault(track, []).append

    def recording_stopped(self):
        self.events.append("stopped")

    def close(self):
        self.events.append("close")

    def kill(self):
        self.events.append("kill")

    def wait(self):
        self.events.append("wait")


def test_recorder_feeds_the_live_worker_and_stops_it_with_the_recording(tmp_path):
    live = _Live()
    mic, system = _Source(44_100), _Source(48_000)
    recorder = Recorder(tmp_path / "meeting", mic, system, live=live)
    recorder.start()
    mic.on_audio(np.full(4410, 0.1, dtype=np.float32))
    system.on_audio(np.full((4800, 2), 0.2, dtype=np.float32))
    recorder.stop()
    assert live.events == ["stopped"]  # told, and left with its models in memory
    recorder.finish_live()
    recorder.finish_live()  # asking twice is harmless

    assert live.rates == {"mic": 44_100, "system": 48_000}
    assert sum(len(block) for block in live.heard["mic"]) == sf.info(tmp_path / "meeting" / "mic.flac").frames
    assert sum(len(block) for block in live.heard["system"]) == sf.info(tmp_path / "meeting" / "system.flac").frames
    assert live.events == ["stopped", "close", "wait"]


def test_recorder_hands_the_live_worker_over_to_finish_the_meeting(tmp_path):
    live = _Live()
    recorder = Recorder(tmp_path / "meeting", _Source(48_000), None, live=live)
    recorder.start()
    recorder.stop()

    assert recorder.hand_over_live() is live
    assert recorder.hand_over_live() is None  # it is handed over once
    recorder.finish_live()  # and is no longer the recorder's to close
    assert live.events == ["stopped"]


def test_a_recording_that_cannot_start_lets_the_live_worker_go(tmp_path):
    class Broken(_Source):
        def start(self, on_audio):
            raise CaptureError("The microphone could not be opened.")

    live = _Live()
    recorder = Recorder(tmp_path / "meeting", Broken(48_000), None, live=live)
    with pytest.raises(CaptureError):
        recorder.start()

    assert live.events == ["stopped", "kill", "wait"]  # nothing to finish; waited for, as it has a file in the folder
    assert recorder.hand_over_live() is None
    assert not (tmp_path / "meeting").exists()  # no half-made meeting is left behind


def test_recording_goes_ahead_when_the_live_worker_will_not_start(tmp_path):
    live = _Live(starts=False)
    mic = _Source(48_000)
    recorder = Recorder(tmp_path / "meeting", mic, None, live=live)
    recorder.start()
    mic.on_audio(np.full(4800, 0.1, dtype=np.float32))
    recorder.stop()
    recorder.finish_live()

    assert live.heard == {} and live.events == []
    assert sf.info(tmp_path / "meeting" / "mic.flac").frames >= 4800


_ECHO = """
import sys
from pathlib import Path
from app.pipeline import live_wire
counts = {}
for track, samples in live_wire.read_messages(sys.stdin.buffer):
    if track != live_wire.COMMAND:
        counts[track] = counts.get(track, 0) + len(samples)
Path(sys.argv[1]).write_text(repr(sorted(counts.items())))
"""


class _EchoFeed(LiveFeed):
    """A feed whose worker only counts the samples it is sent."""

    def _command(self, rates):
        return [sys.executable, "-c", _ECHO, str(self._folder / "received.txt")]


def test_feed_sends_each_tracks_sound_to_the_worker_and_closing_ends_it(tmp_path):
    feed = _EchoFeed(tmp_path, "own-laptop")
    assert feed.start({"mic": 48_000, "system": 44_100})
    mic, system = feed.tap("mic"), feed.tap("system")
    for _ in range(20):
        mic(np.zeros(480, dtype=np.float32))
        system(np.zeros((441,), dtype=np.float64))
    feed.close()
    feed.wait()
    mic(np.zeros(480, dtype=np.float32))  # sound after the end is ignored

    assert not feed.running
    assert (tmp_path / "received.txt").read_text() == "[(0, 9600), (1, 8820)]"


def test_feed_gives_up_quietly_when_the_worker_dies(tmp_path):
    class Dying(LiveFeed):
        def _command(self, rates):
            return [sys.executable, "-c", "import sys; sys.exit(3)"]

    feed = Dying(tmp_path, "own-laptop")
    assert feed.start({"mic": 48_000})
    push = feed.tap("mic")
    deadline = time.monotonic() + 20
    while feed.running and time.monotonic() < deadline:
        time.sleep(0.05)
    for _ in range(200):  # more than a pipe holds: writing to the dead worker fails, and nothing is raised
        push(np.zeros(4800, dtype=np.float32))
    feed.close()
    feed.wait()
    assert not feed.running
    assert threading.active_count() < 50


def test_feed_reports_a_worker_that_cannot_be_started(tmp_path):
    class Missing(LiveFeed):
        def _command(self, rates):
            return [str(tmp_path / "no-such-program.exe")]

    feed = Missing(tmp_path, "own-laptop")
    assert not feed.start({"mic": 48_000})
    feed.recording_stopped()
    assert not feed.finish(tmp_path / "app.db")  # nobody to ask
    feed.close()
    feed.wait()  # nothing to wait for


# A worker that writes down what it is told, and "finishes the meeting" when asked, as the real one does.
_OBEY = """
import json, sys
from app.pipeline import live_wire
samples = 0
for track, body in live_wire.read_messages(sys.stdin.buffer):
    if track != live_wire.COMMAND:
        samples += len(body)
        continue
    print(json.dumps({"told": body, "samples": samples}), flush=True)
    if body.get("do") == "finish":
        print(json.dumps({"stage": "done"}), flush=True)
        sys.exit(0)
print(json.dumps({"stage": "stopped"}), flush=True)
"""


class _ObeyFeed(LiveFeed):
    def _command(self, rates):
        return [sys.executable, "-c", _OBEY]


def _log(feed) -> list[dict]:
    return [json.loads(line) for line in feed.log_path.read_text(encoding="utf-8").splitlines()]


def test_feed_keeps_the_worker_after_the_recording_and_asks_it_to_finish_the_meeting(tmp_path):
    feed = _ObeyFeed(tmp_path, "own-laptop")
    assert feed.start({"mic": 48_000})
    mic = feed.tap("mic")
    mic(np.zeros(480, dtype=np.float32))
    feed.recording_stopped()
    mic(np.zeros(480, dtype=np.float32))  # sound after the end is ignored
    time.sleep(0.5)
    assert feed.running  # it waits to be asked

    assert feed.finish(tmp_path / "app.db")
    feed.wait()

    assert not feed.running
    assert _log(feed) == [
        {"told": {"do": "stop"}, "samples": 480},
        {"told": {"do": "finish", "db": str(tmp_path / "app.db")}, "samples": 480},
        {"stage": "done"},
    ]
    assert not feed.finish(tmp_path / "app.db")  # it can be asked once


def test_a_feed_that_is_closed_lets_the_worker_go_without_finishing(tmp_path):
    feed = _ObeyFeed(tmp_path, "own-laptop")
    assert feed.start({"mic": 48_000})
    feed.recording_stopped()
    feed.close()
    feed.wait()

    assert not feed.running
    assert _log(feed) == [{"told": {"do": "stop"}, "samples": 0}, {"stage": "stopped"}]
    assert not feed.finish(None)


def test_a_worker_that_has_gone_cannot_be_asked_to_finish_and_one_at_work_can_be_stopped(tmp_path):
    class Dying(LiveFeed):
        def _command(self, rates):
            return [sys.executable, "-c", "import sys; sys.exit(3)"]

    gone = Dying(tmp_path / "gone", "own-laptop")
    assert gone.start({"mic": 48_000})
    gone.wait()
    gone.recording_stopped()
    assert not gone.finish(None)

    working = _ObeyFeed(tmp_path / "working", "own-laptop")
    assert working.start({"mic": 48_000})
    working.recording_stopped()
    working.kill()  # the app is quitting
    working.wait()
    assert not working.running and not working.finish(None)


class _FakeTrack:
    """Stands in for a track of the worker: it has `work` pieces of work to do after the sound stops."""

    work_left = 0
    saves = 0
    behind_seconds = 0.0
    notes_heard = 0.0

    def __init__(self, name, *models, quick_thread=False, streaming=None):
        self.name, self.received = name, 0
        self.quick_thread, self.closed = quick_thread, False

    def receive(self, samples):
        self.received += len(samples)

    def work(self):
        if type(self).work_left > 0:
            type(self).work_left -= 1
            return True
        return False

    def save(self, folder):
        type(self).saves += 1

    def close(self):
        self.closed = True

    def report(self):
        return {"received": self.received}

    def draft(self, label):
        return [Turn(1.0, 2.0, label, self.name, [Word("so", 1.0, 1.5), Word("far", 1.5, 2.0)])]


@pytest.fixture
def models(monkeypatch):
    """The worker with stand-ins for its models and its tracks."""
    made = {"transcriber": SimpleNamespace(name="fake"), "detector": object(), "nemotron": object(), "embedder": object()}
    monkeypatch.setattr(transcribe, "create_transcriber", lambda engine, models_dir, threads=None: made["transcriber"])
    monkeypatch.setattr(transcribe, "SpeechDetector", lambda models_dir: made["detector"])
    monkeypatch.setattr(nemotron, "Nemotron", lambda models_dir, threads: made["nemotron"])
    monkeypatch.setattr(nemotron, "available", lambda models_dir: True)
    monkeypatch.setattr(live_module, "_embedder", lambda models_dir, threads: made["embedder"])
    monkeypatch.setattr(live_module, "SpeakersTrack", _FakeTrack)
    monkeypatch.setattr(live_module, "SingleTrack", _FakeTrack)
    monkeypatch.setattr(_FakeTrack, "work_left", 0)
    monkeypatch.setattr(_FakeTrack, "saves", 0)
    return made


class _Pipe:
    """A pipe to the worker that stays open until the test closes it, as the app's does."""

    def __init__(self):
        read, write = os.pipe()
        self.stream, self._write = os.fdopen(read, "rb"), os.fdopen(write, "wb", buffering=0)

    def send(self, data: bytes) -> None:
        self._write.write(data)

    def close(self) -> None:
        self._write.close()


def _follow(tmp_path, stream, **choices):
    reports = []
    result = live_module.follow(
        tmp_path, "board-room", {"mic": 16_000}, stream, tmp_path, 1, lambda **r: reports.append(r), **choices
    )
    return result, [r["stage"] for r in reports], reports


def test_the_worker_saves_and_goes_when_the_pipe_closes(tmp_path, models):
    stream = io.BytesIO(live_wire.pack(0, np.ones(1600, dtype=np.float32)))

    (command, loaded), stages, reports = _follow(tmp_path, stream)

    assert command is None
    assert stages[0] == "ready" and stages[-1] == "stopped"
    assert _FakeTrack.saves >= 1


def test_the_worker_waits_after_the_recording_for_the_word_to_finish_the_meeting(tmp_path, models):
    pipe = _Pipe()
    # A little sound only: nothing reads the pipe yet, and a pipe holds a few thousand bytes.
    pipe.send(live_wire.pack(0, np.ones(160, dtype=np.float32)) + live_wire.pack_command({"do": "stop"}))
    asked = {"do": "finish", "db": str(tmp_path / "app.db")}
    _FakeTrack.work_left = 3  # what is left of the recording is done first
    threading.Timer(1.0, lambda: (pipe.send(live_wire.pack_command(asked)), pipe.close())).start()

    (command, loaded), stages, reports = _follow(tmp_path, pipe.stream)

    assert command == asked
    assert stages == ["ready", "waiting", "stopped"]  # it waited, with its work saved, and was asked in time
    assert "mic" in reports[1] and _FakeTrack.saves >= 1
    assert _FakeTrack.work_left == 0
    assert loaded == Loaded(
        models["nemotron"], models["embedder"], models["detector"], models["transcriber"], transcribe.DEFAULT_ENGINE,
        recorded=loaded.recorded, made_prints=loaded.made_prints,
    )
    assert list(loaded.recorded) == ["mic"] and loaded.recorded["mic"].frames == 160  # the track as the file holds it


def test_the_worker_does_not_wait_for_ever(tmp_path, models):
    pipe = _Pipe()
    pipe.send(live_wire.pack_command({"do": "stop"}))

    (command, loaded), stages, reports = _follow(tmp_path, pipe.stream, wait_to_finish=0.2)
    pipe.close()

    assert command is None
    assert stages == ["ready", "waiting", "waited too long", "stopped"]


def test_a_busy_track_does_not_keep_the_other_waiting(tmp_path, models, monkeypatch):
    made = []

    class Track(_FakeTrack):
        def __init__(self, name, *models, **_):
            super().__init__(name)
            self.done = 0
            made.append(self)

        def work(self):
            self.done += 1
            return self.name == "mic" or self.done <= 3  # the microphone always has more to do

    monkeypatch.setattr(live_module, "SpeakersTrack", Track)
    monkeypatch.setattr(live_module, "SingleTrack", Track)
    pipe = _Pipe()
    threading.Timer(0.5, pipe.close).start()

    live_module.follow(tmp_path, "board-room", {"mic": 16_000, "system": 16_000}, pipe.stream, tmp_path, 1)

    system = next(track for track in made if track.name == "system")
    assert system.done > 3  # it had its three pieces of work, and was asked again after


def test_asked_to_finish_while_still_catching_up_the_worker_stops_and_saves_first(tmp_path, models):
    _FakeTrack.work_left = 1_000_000  # far behind the recording
    stream = io.BytesIO(live_wire.pack_command({"do": "stop"}) + live_wire.pack_command({"do": "finish", "db": None}))

    (command, loaded), stages, reports = _follow(tmp_path, stream)

    assert command == {"do": "finish", "db": None}
    assert stages == ["ready", "stopped"] and _FakeTrack.saves == 1
    assert _FakeTrack.work_left > 999_000  # the pipeline does the rest, at full speed


def test_the_worker_finishes_the_meeting_with_the_models_it_has(tmp_path, models, monkeypatch):
    calls, reports = [], []

    class Model:
        def use_all_threads(self):
            calls.append("all threads")

    def run(folder, **given):
        calls.append((folder, given["db_path"], given["loaded"], given["models_dir"]))
        given["progress"](stage="transcribe", track="mic")
        return {}

    monkeypatch.setattr(live_module, "run", run)
    monkeypatch.setattr(live_module, "normal_priority", lambda: calls.append("normal priority"))
    loaded = Loaded(nemotron=Model())
    database = tmp_path / "app.db"

    code = live_module.finish(tmp_path, {"do": "finish", "db": str(database)}, tmp_path / "models", loaded, lambda **r: reports.append(r))

    assert code == 0
    assert calls == ["normal priority", "all threads", (tmp_path, database, loaded, tmp_path / "models")]
    assert [r["stage"] for r in reports] == ["transcribe", "done"]  # the pipeline's own reports, for the app to show
    assert reports[-1]["transcript"] == str(tmp_path / "transcript.json")

    def fails(folder, **given):
        raise PipelineError("No recording found")

    monkeypatch.setattr(live_module, "run", fails)
    reports.clear()
    assert live_module.finish(tmp_path, {"do": "finish"}, tmp_path, Loaded(), lambda **r: reports.append(r)) == 1
    assert reports == [{"stage": "error", "message": "No recording found"}]


def test_the_worker_leaves_a_draft_of_the_transcript_when_the_recording_stops(tmp_path, models):
    stream = io.BytesIO(live_wire.pack_command({"do": "stop"}) + live_wire.pack_command({"do": "finish", "db": None}))
    _follow(tmp_path, stream)
    assert pieces.load_draft(tmp_path) == [{"start": 1.0, "end": 2.0, "track": "mic", "speaker": "SPEAKER_00", "text": "so far"}]


def test_a_several_speaker_track_drafts_its_words_under_the_first_passes_speakers():
    track = live_module.SpeakersTrack.__new__(live_module.SpeakersTrack)
    track.name = "mic"
    track._cache = pieces.ClipCache("fake")
    track._cache.add(0.0, 3.1, True, [Word("Hello", 0.2, 0.6), Word("all.", 0.7, 1.0)])
    track._cache.add(3.0, 6.1, True, [Word("Hi", 3.3, 3.5), Word("there.", 3.6, 4.0)])
    track._cache.add(6.0, 7.0, False, [])
    logits = np.full((700, 8), -5.0, dtype=np.float32)
    logits[0:300, 0] = 5.0
    logits[310:610, 1] = 5.0
    track._pass = SimpleNamespace(logits=lambda: logits, scored_seconds=7.0)
    track._segments_from_logits = nemotron.segments_from_logits
    track._waiting, track._settled_to, track._labelled = [], 7.0, ((), [])
    track._quick = SimpleNamespace(words_from=lambda seconds: [])

    turns = track.draft()
    assert [(t.speaker, t.text, t.start) for t in turns] == [("SPEAKER_00", "Hello all.", 0.2), ("SPEAKER_01", "Hi there.", 3.3)]


def test_a_several_speaker_track_drafts_the_newest_words_before_the_speaker_pass_reaches_them():
    track = live_module.SpeakersTrack.__new__(live_module.SpeakersTrack)
    track.name = "system"
    track._cache = pieces.ClipCache("fake")
    track._cache.add(0.0, 3.1, True, [Word("Hello", 0.2, 0.6), Word("all.", 0.7, 1.0)])
    logits = np.full((300, 8), -5.0, dtype=np.float32)
    logits[0:300, 0] = 5.0
    track._pass = SimpleNamespace(logits=lambda: logits, scored_seconds=3.0)
    track._segments_from_logits = nemotron.segments_from_logits
    track._settled_to, track._labelled = 3.0, ((), [])
    track._waiting = [(2.0, 2.9, False)]  # settled, not yet transcribed: the quick draft's words stand in from here
    quick = [Word("Hello", 0.2, 0.6), Word("all.", 0.7, 1.0), Word("So", 2.3, 2.7), Word("first", 3.4, 3.8)]
    track._quick = SimpleNamespace(words_from=lambda seconds: [w for w in quick if (w.start + w.end) / 2 >= seconds])

    turns = track.draft()
    assert [(t.speaker, t.text) for t in turns] == [("SPEAKER_00", "Hello all."), (pieces.UNKNOWN_SPEAKER, "So first")]

    track._waiting = []  # transcribed now, and the speaker pass has reached 3 s
    track._cache.add(2.0, 2.9, False, [Word("So", 2.3, 2.7)])
    assert [(t.speaker, t.text) for t in track.draft()] == [("SPEAKER_00", "Hello all. So"), (pieces.UNKNOWN_SPEAKER, "first")]


def test_a_one_speaker_track_drafts_its_words_before_the_transcript_cuts_them(monkeypatch):
    monkeypatch.setattr(pieces, "CHECK_SECONDS", 30.0)  # the transcript proper waits 30 s before its first cut
    track = SingleTrack("mic", _Transcriber(), _Detector())
    sound = np.zeros(10 * RATE, dtype=np.float32)
    sound[1 * RATE : 3 * RATE] = 0.1  # talk, then a pause
    sound[5 * RATE : 6 * RATE] = 0.1

    for start in range(0, len(sound), RATE // 10):
        track.receive(sound[start : start + RATE // 10])
        while track.work():
            pass

    assert track.report() == {"transcribed": 0.0, "words": 0}  # the transcript has not cut yet
    turns = track.draft("OWNER")
    # The quick draft's two pieces, cut in the pauses at 3 to 4 s and 6 to 8 s
    assert [(t.speaker, round(t.start, 1)) for t in turns] == [("OWNER", 0.1), ("OWNER", 3.6)]


def test_the_quick_draft_skips_ahead_when_it_falls_far_behind():
    quick = live_module.QuickNotes(_Transcriber(), _Detector())
    quick.receive(np.full(int((live_module.QUICK_MAX_BEHIND_SECONDS + 5) * RATE), 0.1, dtype=np.float32))
    assert not quick.work()  # skipped to the newest sound: the next look is 2 s on from there
    assert len(quick._tail.samples) == 0
    quick.receive(np.full(2 * RATE, 0.1, dtype=np.float32))
    quick.receive(np.zeros(2 * RATE, dtype=np.float32))
    while quick.work():
        pass
    assert [round(w.start, 1) for w in quick.words_from(0.0)] == [35.1]  # nothing from the sound skipped


def test_the_quick_draft_gives_way_while_the_track_s_own_work_is_behind():
    behind = [True]
    quick = live_module.QuickNotes(_Transcriber(), _Detector(), behind=lambda: behind[0])
    quick.receive(np.full(4 * RATE, 0.1, dtype=np.float32))
    assert not quick.work() and len(quick._tail.samples) == 0  # skipped to the newest sound, nothing transcribed
    behind[0] = False
    quick.receive(np.full(RATE, 0.1, dtype=np.float32))
    quick.receive(np.zeros(3 * RATE, dtype=np.float32))
    while quick.work():
        pass
    assert [round(w.start, 1) for w in quick.words_from(0.0)] == [4.1]


def test_the_quick_draft_can_work_on_a_thread_of_its_own():
    quick = live_module.QuickNotes(_Transcriber(), _Detector(), own_thread=True)
    sound = np.zeros(6 * RATE, dtype=np.float32)
    sound[RATE : 3 * RATE] = 0.1
    for start in range(0, len(sound), RATE // 10):
        quick.receive(sound[start : start + RATE // 10])
    deadline = time.monotonic() + 10
    while quick._tail.start < len(sound) and time.monotonic() < deadline:
        time.sleep(0.01)
    quick.close()

    assert not quick._thread.is_alive()
    assert [round(w.start, 1) for w in quick.words_from(0.0)] == [0.1]  # cut in the pause at 3 to 4 s


def test_the_draft_is_written_only_when_it_changes(tmp_path):
    turns = [Turn(1.0, 2.0, "OWNER", "mic", [Word("Hi.", 1.0, 2.0)])]
    text = pieces.save_draft(tmp_path, turns)
    draft = tmp_path / "live" / pieces.DRAFT_FILE
    draft.unlink()
    assert pieces.save_draft(tmp_path, turns, unless=text) == text and not draft.exists()
    pieces.save_draft(tmp_path, turns + [Turn(3.0, 4.0, "", "system", [Word("Yes.", 3.0, 4.0)])], unless=text)
    assert [turn["speaker"] for turn in pieces.load_draft(tmp_path)] == ["OWNER", ""]


def test_the_draft_says_how_far_the_live_notes_have_got_in_steps_so_it_is_written_again_for_it_rarely(tmp_path):
    turns = [Turn(1.0, 2.0, "OWNER", "mic", [Word("Hi.", 1.0, 2.0)])]
    tracks = {"mic": SimpleNamespace(draft=lambda label: turns, notes_heard=5.3),
              "system": SimpleNamespace(draft=lambda label: [], notes_heard=4.9)}  # fmt: skip
    text = live_module._save_draft(tmp_path, "own-laptop", tracks)
    assert pieces.load_draft_info(tmp_path) == (pieces.load_draft(tmp_path), 4.0)  # the slower track, in 2 s steps
    tracks["system"].notes_heard = 5.9
    assert live_module._save_draft(tmp_path, "own-laptop", tracks, text) == text  # still 4: not written again
    tracks["mic"].notes_heard, tracks["system"].notes_heard = 7.3, 6.1
    assert live_module._save_draft(tmp_path, "own-laptop", tracks, text) != text
    assert pieces.load_draft_info(tmp_path)[1] == 6.0
    pieces.save_draft(tmp_path, [], heard=8.0)  # nobody talking yet: no words, and still how far
    assert pieces.load_draft_info(tmp_path) == ([], 8.0) and pieces.load_draft(tmp_path) is None


def test_a_saved_draft_is_refused_when_it_is_not_one_this_version_wrote(tmp_path):
    assert pieces.load_draft(tmp_path) is None
    (tmp_path / "live").mkdir()
    (tmp_path / "live" / "draft.json").write_text('{"version": 99, "turns": []}', encoding="utf-8")
    assert pieces.load_draft(tmp_path) is None
    (tmp_path / "live" / "draft.json").write_text("not json", encoding="utf-8")
    assert pieces.load_draft(tmp_path) is None

# A worker standing by before the recording (live.standby, live_feed.Standby)


def _begin(tmp_path, **changes):
    command = {
        "do": "begin", "folder": str(tmp_path / "meeting"), "mode": "own-laptop", "tracks": [["mic", 48_000], ["system", 44_100]],
        "log": str(tmp_path / "meeting" / "live" / "worker.log"), "engine": "parakeet", "diarizer": "auto", "voiceprints": True,
    }
    return {**command, **changes}


def test_a_worker_standing_by_loads_the_live_notes_model_then_waits_for_the_meeting(tmp_path, monkeypatch):
    model = object()
    monkeypatch.setenv("AFTERWORD_LIVE_WORDS", "streaming")
    monkeypatch.setattr(live_module, "_streaming_model", lambda models_dir: model)
    pipe, reports = _Pipe(), []
    sound = np.ones(160, dtype=np.float32)
    threading.Timer(0.3, lambda: pipe.send(live_wire.pack_command(_begin(tmp_path)) + live_wire.pack(0, sound))).start()

    begin, loaded = live_module.standby(tmp_path, pipe.stream, wait=20, report=lambda **r: reports.append(r))

    assert begin == _begin(tmp_path) and loaded is model
    assert reports == [{"stage": "standing by", "live_words": "streaming"}]
    pipe.close()
    (track, rest), = live_wire.read_messages(pipe.stream)  # the sound after the message is left for follow
    assert track == 0 and len(rest) == 160


def test_a_worker_standing_by_goes_when_no_meeting_comes(tmp_path, monkeypatch):
    monkeypatch.setenv("AFTERWORD_LIVE_WORDS", "quick")
    pipe = _Pipe()
    begin, model = live_module.standby(tmp_path, pipe.stream, wait=0.2)
    assert begin is None and model is None  # the wait ran out

    pipe.send(live_wire.pack_command({"do": "stop"}))  # anything but "begin" is not a meeting
    pipe.close()
    started = time.monotonic()
    begin, model = live_module.standby(tmp_path, pipe.stream, wait=20)
    assert begin is None and time.monotonic() - started < 10  # the app closed the pipe: it goes at once


def test_the_message_naming_the_meeting_is_checked(tmp_path):
    chosen = live_module.begun(_begin(tmp_path, voiceprints=False, diarizer="pyannote", engine="parakeet-int8"))
    assert chosen == {
        "folder": tmp_path / "meeting", "mode": "own-laptop", "rates": {"mic": 48_000, "system": 44_100},
        "log": tmp_path / "meeting" / "live" / "worker.log", "engine": "parakeet-int8", "diarizer": "pyannote",
        "voiceprints": False,
    }
    assert live_module.begun(_begin(tmp_path, engine="other", diarizer="other"))["engine"] == transcribe.DEFAULT_ENGINE
    assert live_module.begun(_begin(tmp_path, diarizer="other"))["diarizer"] == "auto"
    assert live_module.begun(_begin(tmp_path, mode="moon")) is None
    assert live_module.begun(_begin(tmp_path, tracks=[["mic", 0]])) is None
    assert live_module.begun(_begin(tmp_path, tracks="mic")) is None
    assert live_module.begun({"do": "begin"}) is None


def test_follow_uses_the_live_notes_model_already_loaded(tmp_path, models, monkeypatch):
    class Stream:
        def feed(self, samples):
            pass

        def words_from(self, seconds):
            return []

    class Model:
        closed = False

        def track(self):
            return Stream()

        def drop(self, stream):
            pass

        def close(self):
            Model.closed = True

    def not_again(models_dir):
        raise AssertionError("loaded again")

    monkeypatch.setattr(live_module, "_streaming_model", not_again)
    monkeypatch.setenv("AFTERWORD_LIVE_WORDS", "quick")  # a model already loaded wins
    stream = io.BytesIO(live_wire.pack(0, np.ones(1600, dtype=np.float32)))

    (command, loaded), stages, reports = _follow(tmp_path, stream, streaming_model=Model())

    assert reports[0]["stage"] == "ready" and reports[0]["live_words"] == "streaming"
    assert Model.closed


def test_the_output_goes_to_the_meetings_log_once_it_is_named(tmp_path):
    log = tmp_path / "meeting" / "live" / "worker.log"
    script = (
        "import sys; from pathlib import Path; from app.pipeline import live;"
        "print('before', flush=True); live.log_to(Path(sys.argv[1])); print('after', flush=True);"
        "print('trouble', file=sys.stderr, flush=True)"
    )
    import subprocess

    done = subprocess.run([sys.executable, "-c", script, str(log)], capture_output=True, text=True, timeout=120)

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "before"
    assert log.read_text(encoding="utf-8").split() == ["after", "trouble"]


def test_a_recording_takes_over_the_worker_standing_by_and_its_log_moves_to_the_meeting(tmp_path):
    from app.capture.live_feed import Standby

    models = tmp_path / "models"  # none installed: once told the meeting, the worker says so in the meeting's log
    models.mkdir()
    standby = Standby(tmp_path / "standby.log", models_dir=models)
    assert standby.start()
    deadline = time.monotonic() + 120
    while "standing by" not in _read(standby.log_path) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert '"stage": "standing by"' in _read(standby.log_path), _read(standby.log_path)

    feed = LiveFeed(tmp_path / "meeting", "board-room", models_dir=models)
    feed.use_standby(standby)
    assert feed.start({"mic": 48_000})
    feed.tap("mic")(np.zeros(480, dtype=np.float32))
    feed.close()
    feed.wait(120)

    meeting_log, standby_log = _read(feed.log_path), _read(standby.log_path)
    seen = f"meeting log: {meeting_log!r}; standby log: {standby_log!r}"
    assert not feed.running, seen
    stages = [json.loads(line)["stage"] for line in meeting_log.splitlines() if line.startswith("{")]
    assert stages == ["error"], seen  # the meeting's log, as a worker started for it writes
    assert "standing by" in standby_log and "error" not in standby_log, seen
    assert not standby.running  # it is the feed's now


def _read(path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


class _Waiting:
    """Stands in for a worker's program: it waits until its pipe closes."""

    def __init__(self):
        self.stdin, self.closed = self, False

    def poll(self):
        return 0 if self.closed else None

    def close(self):
        self.closed = True

    def wait(self, timeout=None):
        return 0


def test_a_worker_standing_by_is_taken_once_and_only_while_it_can_be_used(tmp_path, monkeypatch):
    from app.capture import live_feed

    now = {"t": 0.0}
    monkeypatch.setattr(live_feed, "_start_worker", lambda command, log_path: _Waiting())
    standby = live_feed.Standby(tmp_path / "standby.log", python="python", models_dir=tmp_path, clock=lambda: now["t"])
    assert standby._command() == ["python", "-m", "app.pipeline.live", "--standby", "600", "--models", str(tmp_path)]
    assert standby.start() and standby.usable
    process = standby._process
    assert standby.take("python", tmp_path) is process and not process.closed
    assert standby.take("python", tmp_path) is None  # once

    standby.start()
    assert standby.take("other python", tmp_path) is None and not standby.running  # not the same: let go

    standby.start()
    now["t"] += live_feed.STANDBY_SECONDS - live_feed.STANDBY_MARGIN  # about to go by itself
    assert not standby.usable
    assert standby.take("python", tmp_path) is None
    standby.wait()


def test_a_feed_starts_its_own_worker_when_the_one_standing_by_cannot_be_used(tmp_path):
    class Gone:
        def take(self, python, models_dir):
            return None

    feed = _EchoFeed(tmp_path, "own-laptop")
    feed.use_standby(Gone())
    assert feed.start({"mic": 48_000})
    feed.tap("mic")(np.zeros(480, dtype=np.float32))
    feed.close()
    feed.wait()
    assert (tmp_path / "received.txt").read_text() == "[(0, 480)]"