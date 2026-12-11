import io
import sys
import threading
import time

import numpy as np
import soundfile as sf

from app.capture.live_feed import LiveFeed
from app.capture.recorder import Recorder, TrackWriter
from app.pipeline import live_wire, pieces
from app.pipeline.live import SingleTrack, Tail, _Inbox
from app.pipeline.types import Word

RATE = 16_000


def test_blocks_survive_the_pipe_and_a_block_cut_short_is_dropped():
    first = np.linspace(-1, 1, 480, dtype=np.float32)
    second = np.full(7, 0.25, dtype=np.float64)  # any float type is sent as float32
    stream = io.BytesIO(live_wire.pack(0, first) + live_wire.pack(1, second) + live_wire.pack(0, first)[:100])

    blocks = list(live_wire.read_blocks(stream))

    assert [track for track, _ in blocks] == [0, 1]
    assert np.array_equal(blocks[0][1], first)
    assert blocks[1][1].dtype == np.float32 and np.allclose(blocks[1][1], 0.25)


def test_inbox_hands_over_what_arrived_and_says_when_the_pipe_closed():
    inbox = _Inbox()
    blocks, closed = inbox.take()
    assert blocks == [] and not closed

    stream = io.BytesIO(live_wire.pack(1, np.ones(3, dtype=np.float32)))
    inbox.read_from(stream)  # reads to the end of the stream, as the reading thread does
    blocks, closed = inbox.take()
    assert [(track, list(samples)) for track, samples in blocks] == [(1, [1.0, 1.0, 1.0])] and closed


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


class _Transcriber:
    name = "fake"

    def transcribe(self, samples, sample_rate, *, is_speech=False):
        return [Word("word", 0.1, 0.2, 0.9)]


class _Detector:
    def speech(self, samples, sample_rate):
        on = np.flatnonzero(np.diff(np.concatenate([[0], (samples != 0).astype(np.int8), [0]])))
        return [(start / sample_rate, end / sample_rate) for start, end in zip(on[::2], on[1::2])]


def test_a_one_speaker_track_is_transcribed_as_it_arrives_and_saved(tmp_path):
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

    def close(self):
        self.events.append("close")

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
    recorder.finish_live()
    recorder.finish_live()  # asking twice is harmless

    assert live.rates == {"mic": 44_100, "system": 48_000}
    assert sum(len(block) for block in live.heard["mic"]) == sf.info(tmp_path / "meeting" / "mic.flac").frames
    assert sum(len(block) for block in live.heard["system"]) == sf.info(tmp_path / "meeting" / "system.flac").frames
    assert live.events == ["close", "wait"]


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
for track, samples in live_wire.read_blocks(sys.stdin.buffer):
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
    feed.close()
    feed.wait()  # nothing to wait for
