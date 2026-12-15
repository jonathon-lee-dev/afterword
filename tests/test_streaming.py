import threading
import time
from types import SimpleNamespace

import numpy as np

from app.pipeline import streaming
from app.pipeline.streaming import StreamingTrack

RATE = 16_000


class _Stream:
    def __init__(self):
        self.samples = 0
        self.decoded = 0

    def input_finished(self):
        pass


class _Recognizer:
    """Says one word per second of sound it is given, stamped at the half second; an endpoint every 3 s."""

    def __init__(self):
        self.created = 0

    def create_stream(self):
        self.created += 1
        return _Stream()

    def is_ready(self, stream):
        return stream.decoded < stream.samples // RATE

    def decode_stream(self, stream):
        stream.decoded += 1

    def get_result_all(self, stream):
        return SimpleNamespace(
            tokens=[f" w{i}" for i in range(stream.decoded)], timestamps=[i + 0.5 for i in range(stream.decoded)]
        )

    def is_endpoint(self, stream):
        return stream.decoded >= 3

    def reset(self, stream):
        stream.samples = stream.decoded = 0

    def accept(self, stream, samples):
        stream.samples += len(samples)


def _track(behind=lambda: False):
    recognizer = _Recognizer()
    _Stream.accept_waveform = lambda self, rate, samples: recognizer.accept(self, samples)
    return StreamingTrack(recognizer, threading.Condition(), behind), recognizer


def test_a_stream_begun_again_hears_the_last_seconds_first_and_gives_no_word_twice(monkeypatch):
    monkeypatch.setattr(streaming, "RESTART_SECONDS", 3.0)
    monkeypatch.setattr(streaming, "RESTART_PAUSE_SECONDS", 0.3)
    monkeypatch.setattr(streaming, "WARM_SECONDS", 1.0)
    track, recognizer = _track()
    for _ in range(5):
        track.feed(np.full(RATE, 0.1, dtype=np.float32))
        track.work()
    assert recognizer.created == 3  # begun again at 3 s and 5 s, each given the second before it again
    words = track.words_from(0.0)
    assert [w.text for w in words] == ["w0", "w1", "w2", "w1", "w2"]  # the new stream's w0 (2.5 s) was the old one's
    assert [round(w.start, 1) for w in words] == [0.5, 1.5, 2.5, 3.5, 4.5]


def test_silence_before_anything_plays_is_counted_not_transcribed():
    track, _ = _track()
    track.feed(np.zeros(2 * RATE, dtype=np.float32))
    track.work()
    track.feed(np.full(RATE, 0.1, dtype=np.float32))
    track.work()
    assert [round(w.start, 1) for w in track.words_from(0.0)] == [2.5]


def test_words_before_where_the_transcript_has_reached_are_left_out():
    track, _ = _track()
    track.feed(np.full(2 * RATE, 0.1, dtype=np.float32))
    track.work()
    assert [w.text for w in track.words_from(1.0)] == ["w1"]


def test_the_stream_skips_ahead_while_the_track_s_own_work_is_behind():
    behind = [True]
    track, recognizer = _track(lambda: behind[0])
    track.feed(np.full(2 * RATE, 0.1, dtype=np.float32))
    track.work()
    assert track.words_from(0.0) == []
    behind[0] = False
    track.feed(np.full(RATE, 0.1, dtype=np.float32))
    track.work()
    assert [round(w.start, 1) for w in track.words_from(0.0)] == [2.5]
    assert recognizer.created == 2  # a fresh stream after the skip


def test_sound_far_behind_is_skipped():
    track, _ = _track()
    track.feed(np.full(int((streaming.MAX_BEHIND_SECONDS + 1) * RATE), 0.1, dtype=np.float32))
    track.work()
    assert track.words_from(0.0) == []


def test_the_model_s_thread_works_every_track_and_stops_when_closed(monkeypatch):
    recognizer = _Recognizer()
    _Stream.accept_waveform = lambda self, rate, samples: recognizer.accept(self, samples)
    model = streaming.StreamingModel.__new__(streaming.StreamingModel)
    model._recognizer, model._threads, model._lock, model._closed = recognizer, {}, threading.Condition(), False
    first, second = model.track(), model.track()
    first.feed(np.full(RATE, 0.1, dtype=np.float32))
    second.feed(np.full(2 * RATE, 0.1, dtype=np.float32))
    deadline = time.monotonic() + 5
    while (len(first.words_from(0.0)) < 1 or len(second.words_from(0.0)) < 2) and time.monotonic() < deadline:
        time.sleep(0.01)
    threads = list(model._threads.values())
    assert len(threads) == 2  # a thread for each track
    model.close()
    assert not any(thread.is_alive() for thread in threads)
    assert [w.text for w in second.words_from(0.0)] == ["w0", "w1"]


def test_not_available_without_the_model(tmp_path):
    assert not streaming.available(tmp_path)


def test_a_tap_on_the_inbox_hears_every_block_from_the_first_and_take_still_has_them():
    import io

    from app.pipeline import live, live_wire

    inbox = live._Inbox()
    first = live_wire.pack(0, np.full(160, 0.1, dtype=np.float32))
    inbox.read_from(io.BytesIO(first))  # read before the tap: heard when it is put on
    heard = []
    inbox.tap(lambda track, block: heard.append((track, len(block))))
    inbox.read_from(io.BytesIO(live_wire.pack(1, np.zeros(320, dtype=np.float32))))
    assert heard == [(0, 160), (1, 320)]
    blocks, _, _ = inbox.take()
    assert [(track, len(block)) for track, block in blocks] == [(0, 160), (1, 320)]


def test_early_drafts_show_the_stream_s_words_until_stopped(tmp_path):
    from app.pipeline import live, pieces
    from app.pipeline.types import Word

    stream = SimpleNamespace(words_from=lambda seconds: [Word("Hello", 0.5, 0.9), Word("there.", 1.0, 1.4)])
    early = live._EarlyDrafts(tmp_path, "own-laptop", {"mic": stream, "system": SimpleNamespace(words_from=lambda s: [])})
    deadline = time.monotonic() + 5
    while pieces.load_draft(tmp_path) is None and time.monotonic() < deadline:
        time.sleep(0.05)
    early.stop()
    turns = pieces.load_draft(tmp_path)
    assert [(t["track"], t["speaker"], t["text"]) for t in turns] == [("mic", live._OWNER, "Hello there.")]


def test_a_quiet_track_is_not_read_until_it_is_louder_and_then_begins_again_warm(monkeypatch):
    monkeypatch.setattr(streaming, "GATE", True)
    monkeypatch.setattr(streaming, "GATE_WARM_SECONDS", 1.0)
    track, recognizer = _track()
    track.feed(np.full(RATE, 0.1, dtype=np.float32))  # one second of sound: a word at 0.5 s
    track.work()
    for _ in range(4):  # four seconds of near silence, a tenth of a second at a time
        track.feed(np.full(RATE // 10, 0.0001, dtype=np.float32))
        track.work()
    track.feed(np.full(3 * RATE, 0.0001, dtype=np.float32))
    track.work()
    assert track._paused
    decoded = recognizer.created
    track.feed(np.full(RATE, 0.1, dtype=np.float32))  # louder again at 4.4 s
    track.work()
    assert not track._paused and recognizer.created == decoded + 1  # begun again, warm
    # The fake gives a word a second: the first stream's two (1.4 s of sound and 0.8 s of padding), each once;
    # the warm second's word is from before the restart, so it is left out.
    assert [round(w.start, 1) for w in track.words_from(0.0)] == [0.5, 1.5]


def test_a_space_on_its_own_starts_a_word_whose_letters_follow():
    track, _ = _track()
    result = SimpleNamespace(tokens=[" Hello", "\u2581", "th", "ere", "."], timestamps=[0.1, 0.5, 0.6, 0.7, 0.8])
    words = track._words(result)
    assert [w.text for w in words] == ["Hello", "there."]
    assert round(words[1].start, 1) == 0.5
