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
    recognizer = _HearingRecognizer()
    _Stream.accept_waveform = lambda self, rate, samples: recognizer.accept(self, samples)
    track = StreamingTrack(recognizer, threading.Condition())
    for second in range(5):
        track.feed(_said(second))
        track.work()
    assert recognizer.created == 3  # begun again at 3 s and 5 s, each given the second before it again
    words = track.words_from(0.0)
    assert [w.text for w in words] == ["s0", "s1", "s2", "s3", "s4"]  # each once: a new stream's first was the old one's
    assert [round(w.start, 1) for w in words] == [0.5, 1.5, 2.5, 3.5, 4.5]


def _said(second: int) -> np.ndarray:
    """A second of sound that a _HearingRecognizer hears as the word "s<second>"."""
    return np.full(RATE, 0.1 + second / 1000, dtype=np.float32)


class _HearingRecognizer(_Recognizer):
    """Names each word after the sound it is in (_said), so two streams give the same sound the same word."""

    def accept(self, stream, samples):
        super().accept(stream, samples)
        stream.audio = np.concatenate([getattr(stream, "audio", np.zeros(0, dtype=np.float32)), samples])

    def get_result_all(self, stream):
        names = [round((float(stream.audio[i * RATE : (i + 1) * RATE].mean()) - 0.1) * 1000) for i in range(stream.decoded)]
        return SimpleNamespace(tokens=[f" s{name}" for name in names], timestamps=[i + 0.5 for i in range(stream.decoded)])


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
    model._punctuator = None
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

    stream = SimpleNamespace(words_from=lambda seconds: [Word("Hello", 0.5, 0.9), Word("there.", 1.0, 1.4)], heard_seconds=2.0)
    quiet = SimpleNamespace(words_from=lambda s: [], heard_seconds=2.0)
    early = live._EarlyDrafts(tmp_path, "own-laptop", {"mic": stream, "system": quiet})
    deadline = time.monotonic() + 5
    while pieces.load_draft(tmp_path) is None and time.monotonic() < deadline:
        time.sleep(0.05)
    early.stop()
    turns = pieces.load_draft(tmp_path)
    assert [(t["track"], t["speaker"], t["text"]) for t in turns] == [("mic", live._OWNER, "Hello there.")]
    assert pieces.load_draft_info(tmp_path)[1] == 2.0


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
    # The fake gives a word a second: the first stream's two (1.4 s of sound and 0.8 s of padding), each once,
    # then the word in the sound that woke the track, which no stream had read before.
    assert [round(w.start, 1) for w in track.words_from(0.0)] == [0.5, 1.5, 4.9]


class _LateRecognizer(_HearingRecognizer):
    """Gives each word two seconds late, as a model does that waits to see how the sentence goes on."""

    def is_ready(self, stream):
        return stream.decoded < (stream.samples - 2 * RATE) // RATE


def test_words_a_stream_was_still_holding_when_it_was_begun_again_are_not_lost(monkeypatch):
    monkeypatch.setattr(streaming, "RESTART_SECONDS", 5.0)
    monkeypatch.setattr(streaming, "RESTART_PAUSE_SECONDS", 0.3)
    recognizer = _LateRecognizer()  # two seconds late: less than the three seconds a new stream hears again
    _Stream.accept_waveform = lambda self, rate, samples: recognizer.accept(self, samples)
    track = StreamingTrack(recognizer, threading.Condition())
    for second in range(7):
        track.feed(_said(second))
        track.work()
    assert recognizer.created >= 2
    # The first stream ended at 5 s having given the words up to 2.5 s. The one at 3.5 s comes from the new stream,
    # which hears the last three seconds again; before, its words counted only from where it began, at 5 s.
    assert [w.text for w in track.words_from(0.0)] == ["s0", "s1", "s2", "s3", "s4"]
    assert [round(w.start, 1) for w in track.words_from(0.0)] == [0.5, 1.5, 2.5, 3.5, 4.5]


def test_a_word_both_streams_give_is_shown_once():
    from app.pipeline.types import Word

    track, _ = _track()
    say = lambda text, start: [Word(w, start + i * 0.3, start + i * 0.3 + 0.2) for i, w in enumerate(text.split())]  # noqa: E731
    track._before, track._keep_from = say("on the 14th of March.", 89.8), 91.0
    # The new stream heard the last seconds again, and gives their words a second later than the old one did.
    kept = track._kept(say("ch on the 14th of march and we'd like", 90.5))
    assert [w.text for w in kept] == ["and", "we'd", "like"]
    # One word alone counts as the same only close by: "the" comes up all the time.
    track._before, track._keep_from = say("the", 80.0), 80.2
    assert [w.text for w in track._kept(say("the roster", 90.5))] == ["the", "roster"]
    assert [w.text for w in track._kept(say("the roster", 80.4))] == ["roster"]
    # The old stream's last word, wrong as its sound ran out, does not hide the rest.
    track._before, track._keep_from = say("for the support rust", 90.0), 91.0
    assert [w.text for w in track._kept(say("for the support roster that week", 90.6))] == ["roster", "that", "week"]
    # Nothing in common: by the time.
    track._before, track._keep_from = say("thanks everyone", 90.0), 90.5
    assert [w.text for w in track._kept([Word("right", 90.3, 90.4), Word("so", 90.9, 91.0)])] == ["so"]


def test_a_space_on_its_own_starts_a_word_whose_letters_follow():
    track, _ = _track()
    result = SimpleNamespace(tokens=[" Hello", "\u2581", "th", "ere", "."], timestamps=[0.1, 0.5, 0.6, 0.7, 0.8])
    words = track._words(result)
    assert [w.text for w in words] == ["Hello", "there."]
    assert round(words[1].start, 1) == 0.5


class _EndsAfter:
    """A punctuation model that ends a sentence after the words it is told to, and after the last it is given,
    as the real one does."""

    def __init__(self, *after):
        self._after, self.asked = after, []

    def add_punctuation_with_case(self, text):
        self.asked.append(text)
        words = text.split()
        return " ".join(w + "." if w in self._after or i == len(words) - 1 else w for i, w in enumerate(words))


def _punctuator(*after):
    punctuator = streaming.Punctuator.__new__(streaming.Punctuator)
    punctuator._model, punctuator._known = _EndsAfter(*after), {}
    return punctuator


def _saying(text, punctuator):
    from app.pipeline.types import Word

    track, _ = _track()
    track._punctuator = punctuator
    track._done = [Word(word, i * 0.5, i * 0.5 + 0.4) for i, word in enumerate(text.split())]
    return track


def test_sentence_ends_the_stream_left_out_are_added_and_the_next_word_gets_its_capital():
    track = _saying("Right, let's start. is the light on yes it's recording first item", _punctuator("on", "recording"))
    assert " ".join(w.text for w in track.words_from(0.0)) == (
        "Right, let's start. Is the light on. Yes it's recording. First item"  # the stream's own marks are kept
    )
    assert [w.text for w in track._done][3] == "is"  # the stream's own words are left as they were


def test_the_newest_word_ends_a_sentence_only_once_the_track_has_gone_quiet():
    track = _saying("thanks everyone", _punctuator())
    assert [w.text for w in track.words_from(0.0)] == ["thanks", "everyone"]  # more may follow
    track._quiet_for = streaming.PUNCT_QUIET_SECONDS
    assert [w.text for w in track.words_from(0.0)] == ["thanks", "everyone."]


def test_a_word_keeps_its_full_stop_as_the_words_before_it_leave_the_notes(monkeypatch):
    monkeypatch.setattr(streaming, "PUNCT_WINDOW", 4)
    monkeypatch.setattr(streaming, "PUNCT_BEFORE", 2)
    monkeypatch.setattr(streaming, "PUNCT_AFTER", 1)
    punctuator = _punctuator("b", "f")
    track = _saying("a b c d e f g h i j", punctuator)
    whole = [w.text for w in track.words_from(0.0)]
    assert whole == ["a", "b.", "C", "d", "e", "f.", "G", "h", "i", "j"]
    asked = len(punctuator._model.asked)
    # From the seventh word on (3 s): the same words, with the capital the sentence end before them gives,
    # and nothing new asked of the model, whose pieces fall where they did.
    assert [w.text for w in track.words_from(3.0)] == whole[6:]
    assert [w.text for w in track.words_from(1.0)] == whole[2:]
    assert len(punctuator._model.asked) == asked


def test_words_go_unpunctuated_when_the_model_joins_or_fails(monkeypatch):
    punctuator = _punctuator()
    punctuator._model.add_punctuation_with_case = lambda text: "one word"
    assert [w.text for w in _saying("a b c", punctuator).words_from(0.0)] == ["a", "b", "c"]

    def fail(text):
        raise RuntimeError("no model")

    punctuator = _punctuator()
    punctuator._model.add_punctuation_with_case = fail
    track = _saying("a b c", punctuator)
    assert [w.text for w in track.words_from(0.0)] == ["a", "b", "c"]
    assert track._punctuator is None  # not asked again
