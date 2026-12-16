"""Starts on a meeting's processing while it is still being recorded.

    python -m app.pipeline.live <meeting folder> --mode own-laptop --track mic=48000 --track system=48000

The app starts this beside a recording and writes the sound to its standard
input as it is captured (live_wire.py). It does the two jobs that can be done in
order (pieces.py): the first pass of speaker separation, and speech to text for
every piece that later sound can no longer change. What it finds is saved in
the meeting's `live` folder every few seconds.

When the recording stops, the app says so (live_wire.py). This carries on with
what it can still do, saves, and waits. Told to finish the meeting, it runs the
pipeline (run.py) itself, at full speed, with the models it already has in
memory: loading them again in a new program is most of the wait for a short
meeting. Its progress goes to its output, as the pipeline's own does.

If the pipe closes instead, this saves and exits at once, part way through or
not, and so it does if it is left waiting too long. The pipeline is then run on
its own, picks up whatever is in the folder and does the rest. If this never
ran, or crashed, the pipeline does everything, and the transcript is the same.

It can also be started before there is a meeting, to stand by:

    python -m app.pipeline.live --standby 600

It then loads the live notes' streaming model and waits, up to that many
seconds, for a message naming the meeting ({"do": "begin"}, live_wire.py).
Loading that model takes about five seconds, and the first words of the live
notes waited for it: started ahead (live_feed.Standby), they show about a
second after they are said. Its output goes to the meeting's log from then on.

While the meeting is recorded it runs at low priority on a few processor cores,
so the call keeps the computer. Like the pipeline, it has no access to the network.
"""

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

from app.store.paths import MODELS_DIR

from . import live_wire, pieces
from .align import assign_speakers, build_turns, coalesce_turns, spoken_segments
from .audio import MODEL_SAMPLE_RATE, RecordedTrack
from .offline import block_network
from .pieces import STRETCH_PADDING_SECONDS as STRETCH_PADDING
from .voiceprints import MIN_CHECK_SECONDS, clean_intervals, print_audio
from .transcribe import DEFAULT_ENGINE, PARAKEET_ENGINES
from .types import Word
from .run import _OWNER, MODES, Loaded, PipelineError, diarized_tracks, run

# What has been found is written to the meeting folder at least this often.
SAVE_EVERY_SECONDS = 5.0

# How far the live notes have got goes into the draft in steps of this many seconds (pieces.save_draft): so
# the draft is written at least this often, words or not, and the app can tell a worker held back by a busy
# computer from a meeting where nobody is talking.
HEARD_STEP_SECONDS = 2.0

# The draft the live notes show (pieces.save_draft) is written this often, when it has changed. Each look
# rebuilds only the newest words (SpeakersTrack.draft keeps the rest), so four a second cost little.
DRAFT_EVERY_SECONDS = 0.25

# The live notes' quick draft (QuickNotes): a cut is looked for every this many seconds of sound,
# at the last pause at least this long, or after this long without one at the longest shorter pause.
# Shorter pieces than the transcript's, so words show a few seconds after they are said.
QUICK_CHECK_SECONDS = 2.0
QUICK_MIN_PAUSE_SECONDS = 0.4
QUICK_MAX_WAIT_SECONDS = 8.0

# A quick draft this far behind (a slow or busy computer) skips to the newest sound: those words
# show later, when the transcript proper reaches them.
QUICK_MAX_BEHIND_SECONDS = 30.0

# The quick draft also skips while the track's own work is this far behind the sound: the speaker pass
# beyond the piece it reads at a time (27.2 s, and 3.2 s to look ahead), or the one-speaker transcript
# beyond its own look for a cut. On a computer too busy for both, the transcript comes first: with
# only a core to share, the quick draft once left the speaker pass two minutes behind and the wait
# after Stop went from 4 to 57 s.
QUICK_YIELD_SPEAKERS_SECONDS = 40.0
QUICK_YIELD_ONE_SPEAKER_SECONDS = 30.0

# The most sound kept in memory while waiting for one speaker stretch to end.
MAX_KEPT_SECONDS = 900.0

# A worker this far behind the recording (a slow or busy computer) stops, so the
# sound waiting for it does not fill the memory. The pipeline does the rest.
MAX_BEHIND_SECONDS = 600.0

# The speech detector reads a track about five seconds at a time (frames of 32 ms).
_SPEECH_FRAMES_AT_A_TIME = 160

# The second speaker pass (nemotron.py) starts during the meeting once the first pass has met
# everyone it has heard and then this long has gone by with nobody new. Starting at once, from the
# memory of voices as it is then, gave the same speakers on the three test meetings as starting at
# the end of the meeting (snap_exp.py, 14 Dec 2026): someone new speaking later only starts it again.
SECOND_PASS_AFTER_SECONDS = 0.0

# For the second pass the sound is kept from the start of the meeting until it has caught up.
# It is not started, or given up, when that would mean keeping more than this (about 115 MB).
SECOND_PASS_KEEP_SECONDS = 1800.0

# Each speaker's voiceprint is made during the meeting from the audio the pipeline would choose for it as things
# stand (voiceprints.print_audio), looked at again each time this much more has been scored. Chosen a minute
# before Stop, it was the same audio for all five speakers of the hour's test meeting (print_hits.py).
PRINTS_EVERY_SECONDS = 30.0

# After the recording stops, the worker keeps its models in memory this long for
# the app to say "finish the meeting". The app says it at once, or closes the
# worker when the meeting must wait behind another (record_view.stop); then the
# meeting is processed by the pipeline on its own. The wait is a safety net.
WAIT_TO_FINISH_SECONDS = 300.0

# A worker standing by (--standby) with no meeting named in this long goes, giving its memory back.
STANDBY_SECONDS = 600.0


def default_threads() -> int:
    """Processor cores for the models: about half of the real ones, so the call is not starved."""
    return max(1, (os.cpu_count() or 4) // 4)


class Tail:
    """The newest part of a track at 16 kHz: sound that has arrived and may still be needed.

    The sound is kept in a buffer with room to spare, which doubles when it fills, so taking in a block
    costs the block alone. Copying everything kept for every block, as joining arrays does, took 33 ms a
    block once half an hour was kept ("Tail.append cost" in benchmarks/README.md). `samples` is a view
    of the buffer: it stays valid, as the buffer is only ever written past its end, or replaced."""

    def __init__(self):
        self.start = 0  # the track sample the kept audio begins at
        self._buffer = np.zeros(0, dtype=np.float32)
        self._first = 0  # where in the buffer the kept audio begins
        self._length = 0

    @property
    def samples(self) -> np.ndarray:
        return self._buffer[self._first : self._first + self._length]

    @property
    def end(self) -> int:
        return self.start + self._length

    def append(self, samples: np.ndarray) -> None:
        count = len(samples)
        if self._first + self._length + count > len(self._buffer):
            # A new buffer, twice what is needed, with the kept audio moved to its start.
            buffer = np.zeros(max(2 * (self._length + count), MODEL_SAMPLE_RATE), dtype=np.float32)
            buffer[: self._length] = self.samples
            self._buffer, self._first = buffer, 0
        self._buffer[self._first + self._length : self._first + self._length + count] = samples
        self._length += count

    def skip(self, count: int) -> None:
        """Count `count` samples of silence as received without keeping them. Only while nothing is kept."""
        self.start += count

    def drop_before(self, sample: int) -> None:
        if sample > self.start:
            sample = min(sample, self.end)
            self._first += sample - self.start
            self._length -= sample - self.start
            self.start = sample


def _middle(word: Word) -> float:
    return (word.start + word.end) / 2


class QuickNotes:
    """Speech to text for the live notes alone, a few seconds behind the sound.

    The transcript proper waits for longer pieces: on a track with several speakers, for the speaker
    pass to finish each stretch, which it reads about 30 seconds at a time. These words fill the
    notes from where it has reached to the newest sound, then give way to it. They are never saved
    as work, and the transcript after the meeting is made without them.

    With `own_thread` the work is done on a thread of its own, beside the worker's loop, which is
    busy with the speaker pass for seconds at a time. Done in the loop, it held the speaker pass
    back: on a 30-minute meeting the speakers came up to three minutes late, and the wait after
    Stop tripled (benchmarks, solution words-first-live-notes). The models allow it: ONNX Runtime
    runs a model for several threads at once."""

    def __init__(self, transcriber, detector, own_thread: bool = False, behind=lambda: False):
        """`behind` says when the track's own work is behind: the quick draft then skips to the newest sound."""
        self._behind = behind
        self._transcript = pieces.PauseCutTranscript(
            transcriber,
            detector,
            check_seconds=QUICK_CHECK_SECONDS,
            min_pause=QUICK_MIN_PAUSE_SECONDS,
            max_wait=QUICK_MAX_WAIT_SECONDS,
        )
        self._tail = Tail()
        self._lock = threading.Condition()
        self._closed = False
        self.own_thread = own_thread
        self._thread = None
        if own_thread:
            self._thread = threading.Thread(target=self._run, daemon=True, name="live-notes")
            self._thread.start()

    def receive(self, samples: np.ndarray) -> None:
        with self._lock:
            self._tail.append(samples)
            self._lock.notify()

    def work(self) -> bool:
        """Look for the next cut, and transcribe up to it. False when there is not yet the sound to look."""
        transcript = self._transcript
        behind = self._behind()
        with self._lock:
            if behind or (self._tail.end - transcript.done) / MODEL_SAMPLE_RATE > QUICK_MAX_BEHIND_SECONDS:
                transcript.done = transcript.checked = self._tail.end
                self._tail.drop_before(transcript.done)
            samples, start = self._tail.samples, self._tail.start
        stepped = transcript.step(samples, start)  # without the lock: the sound keeps arriving meanwhile
        with self._lock:
            self._tail.drop_before(transcript.done)
        return stepped

    def _run(self) -> None:
        try:
            while not self._closed:
                if not self.work():
                    with self._lock:
                        if not self._closed:
                            self._lock.wait(1.0)
        except Exception:  # noqa: BLE001 - the notes go without these words; the transcript is unaffected
            pass

    def close(self, wait: float = 10.0) -> None:
        """Stop the thread, after the piece it is on (at most a few seconds of sound)."""
        with self._lock:
            self._closed = True
            self._lock.notify()
        if self._thread is not None:
            self._thread.join(wait)

    def words_from(self, seconds: float) -> list[Word]:
        """The words said from `seconds` on, as fresh copies."""
        return [Word(w.text, w.start, w.end, w.conf) for w in list(self._transcript.words) if _middle(w) >= seconds]

    @property
    def heard_seconds(self) -> float:
        """How far into the track the quick draft has looked, words or not (skipped sound included)."""
        return max(self._transcript.done, self._transcript.checked) / MODEL_SAMPLE_RATE


class SingleTrack:
    """A track with one speaker: speech to text, cut at pauses."""

    def __init__(self, name: str, transcriber, detector, quick_thread: bool = False, streaming=None):
        """`streaming` (streaming.StreamingTrack, fed the track's sound from the pipe): the live notes' newest
        words come from it, not from the quick draft."""
        self.name = name
        self._transcript = pieces.PauseCutTranscript(transcriber, detector)
        self._engine = transcriber.name
        self._tail = Tail()
        self._changed = False
        behind = lambda: self.behind_seconds > QUICK_YIELD_ONE_SPEAKER_SECONDS  # noqa: E731
        if streaming is not None:
            streaming.behind = behind
            self._quick = streaming
        else:
            self._quick = QuickNotes(transcriber, detector, own_thread=quick_thread, behind=behind)

    def receive(self, samples: np.ndarray) -> None:
        self._tail.append(samples)
        self._quick.receive(samples)

    def work(self) -> bool:
        quick = not self._quick.own_thread and self._quick.work()
        if not self._transcript.step(self._tail.samples, self._tail.start):
            return quick
        self._tail.drop_before(self._transcript.done)
        self._changed = True
        return True

    def close(self) -> None:
        self._quick.close()

    @property
    def behind_seconds(self) -> float:
        return (self._tail.end - self._transcript.done) / MODEL_SAMPLE_RATE

    @property
    def notes_heard(self) -> float:
        """How far into the track the live notes have got (pieces.save_draft's `heard`)."""
        return self._quick.heard_seconds

    def save(self, folder: Path) -> None:
        if self._changed:
            pieces.save_single(folder, self.name, self._transcript, self._engine)
            self._changed = False

    def report(self) -> dict:
        return {"transcribed": round(self._transcript.done / MODEL_SAMPLE_RATE, 1), "words": len(self._transcript.words)}

    def draft(self, label: str) -> list:
        """The turns so far, all `label`'s (pieces.save_draft): the transcript's words, then the quick draft's
        for the sound the transcript has not reached."""
        until = self._transcript.done / MODEL_SAMPLE_RATE
        words = [Word(w.text, w.start, w.end, w.conf) for w in self._transcript.words if _middle(w) < until]
        words += self._quick.words_from(until)
        return build_turns(words, [label] * len(words), self.name)


class SpeakersTrack:
    """A track with several speakers: the first pass of speaker separation, then speech to text for
    each speaker stretch once it is settled, then the voiceprint of each settled speaker segment
    that the check after the meeting will want (voiceprints.check_segments). Beside those, the
    speech detector's reading of the track (transcribe.SpeechPass), which the pipeline uses to
    drop "speakers" that are not speech.

    Once the first pass has met everyone, and nobody new has spoken for SECOND_PASS_AFTER_SECONDS,
    the second pass starts from the memory of voices as it is then (nemotron.SecondPass), when
    nothing else is waiting. Once it has caught up with the first pass, the pieces to transcribe
    and print follow its labels. Someone new speaking later undoes it: the pipeline then makes
    the second pass after the meeting, as it would without this."""

    def __init__(
        self, name: str, nemotron, transcriber, embedder=None, detector=None, quick_thread: bool = False, streaming=None
    ):
        from .nemotron import SpeakerPass, segments_from_logits

        self.name = name
        self._segments_from_logits = segments_from_logits
        self._nemotron = nemotron
        self._pass = SpeakerPass(nemotron)
        self._second = None  # the second pass begun during the meeting (nemotron.SecondPass)
        self._second_fed = 0  # the track samples it has been given
        self._second_changed = False
        self._transcriber = transcriber
        self._cache = pieces.ClipCache(transcriber.name)
        self._tail = Tail()
        self._silence = 0  # samples of digital silence at the start of the track, not yet given to the model
        self._heard_sound = False
        self._waiting: list[tuple[float, float, bool]] = []
        self._handled: set[tuple[float, float, bool]] = set()
        self._keep_from = 0.0
        self._pass_changed = self._words_changed = self._prints_changed = False
        self._embedder = embedder
        self._prints = pieces.PrintCache()
        self._to_print: list[tuple[float, float]] = []
        self._printed: set[tuple[float, float]] = set()
        self._speech = detector.new_pass() if detector is not None else None
        self._speech_changed = False
        self.recorded = None  # the track as the file holds it (audio.RecordedTrack), set by follow
        self.made_prints: dict = {}  # each speaker's voiceprint, by the samples it was made from (run.Loaded.made_prints)
        self._prints_looked_at = 0.0
        self._prints_to_make: list = []
        self._quick = None
        behind = lambda: self.behind_seconds > QUICK_YIELD_SPEAKERS_SECONDS  # noqa: E731
        if streaming is not None:
            streaming.behind = behind
            self._quick = streaming
        elif detector is not None:
            self._quick = QuickNotes(transcriber, detector, own_thread=quick_thread, behind=behind)
        self._settled_to = 0.0  # where the first piece that can still change starts (pieces.settled_clips)
        self._labelled: tuple[tuple, list] = ((), [])  # the draft's labelled turns, and what they were made from

    def receive(self, samples: np.ndarray) -> None:
        if self._quick is not None:
            self._quick.receive(samples)
        if self._speech is not None:
            self._speech.feed(samples)  # silence included: the detector's reading must cover the whole track
            if self._speech.behind_seconds > MAX_KEPT_SECONDS:
                self._speech = None  # never reached; the pipeline finds the speech afterwards
        if not self._heard_sound:
            if not samples.any():
                # Nothing has played yet (Windows records exact silence then). The
                # model is not run on an empty track; the silence is only counted.
                self._silence += len(samples)
                self._tail.skip(len(samples))
                return
            self._heard_sound = True
            self._pass.feed(np.zeros(self._silence, dtype=np.float32))
        self._pass.feed(samples)
        self._tail.append(samples)

    def work(self) -> bool:
        # The detector is quick (a second of work for about three minutes of sound), so it goes first.
        # A few seconds at a time: woken for every block of sound, it would keep the processor busy.
        listened = self._speech is not None and self._speech.step(least_frames=_SPEECH_FRAMES_AT_A_TIME)
        self._speech_changed = self._speech_changed or listened
        # The live notes' words next (unless they have a thread of their own), before the speaker pass, which
        # works on about 30 seconds at a time: a few seconds of sound each, so the notes catch up at once.
        if self._quick is not None and not self._quick.own_thread and self._quick.work():
            return True
        return self._work_on_speakers() or listened

    def close(self) -> None:
        if self._quick is not None:
            self._quick.close()

    def _work_on_speakers(self) -> bool:
        if self._pass.step():
            self._pass_changed = True
            self._consider_second_pass()
            self._look_for_settled_pieces()
            return True
        while self._waiting:
            start, end, is_speech = clip = self._waiting.pop(0)
            self._handled.add(clip)
            first, last = pieces.clip_bounds(start, end, self._tail.end)
            if first < self._tail.start or last <= first:
                continue  # its sound is no longer kept; the pipeline transcribes it afterwards
            pieces.heard(self._transcriber, self._cache, self._tail.samples, first, last, is_speech, self._tail.start)
            self._words_changed = True
            self._drop_unneeded()
            return True
        while self._to_print:
            segment = self._to_print.pop(0)
            self._printed.add(segment)
            first, last = int(segment[0] * MODEL_SAMPLE_RATE), int(segment[1] * MODEL_SAMPLE_RATE)
            if first < self._tail.start or last > self._tail.end:
                continue  # its sound is no longer kept; the pipeline makes this voiceprint afterwards
            vector = self._embedder.embed(self._tail.samples[first - self._tail.start : last - self._tail.start])
            if vector is not None:
                self._prints.add(*segment, vector)
                self._prints_changed = True
            self._drop_unneeded()
            return True
        if self._second is not None and not self._second.done:
            self._feed_second_pass()
            if self._second.step(self._pass.logits()):
                self._second_changed = True
                if self._second.done:
                    self._look_for_settled_pieces()  # what to transcribe and print now follows its labels
                else:
                    self._drop_unneeded()
                return True
        return self._make_a_print()

    def _make_a_print(self) -> bool:
        """Make one speaker's voiceprint from the audio the pipeline would choose for it now, when nothing else is
        waiting. The pipeline uses it only if it chooses exactly the same samples, from this same copy of the
        track, so the print is the one it would make itself (voiceprints.speaker_print)."""
        if self.recorded is None or self._embedder is None or self._speech is None:
            return False
        if not self._prints_to_make and self._pass.scored_seconds - self._prints_looked_at >= PRINTS_EVERY_SECONDS:
            self._prints_looked_at = self._pass.scored_seconds
            self._prints_to_make = self._print_audio()
        while self._prints_to_make:
            chosen = self._prints_to_make.pop(0)
            if chosen in self.made_prints:
                continue
            parts = [self.recorded.samples_between(first, last) for first, last in chosen]
            if any(part is None for part in parts):
                continue
            vector = self._embedder.embed(np.concatenate(parts))
            if vector is not None:
                self.made_prints[chosen] = vector
            return True
        return False

    def _print_audio(self) -> list:
        """The audio each speaker's voiceprint would be made from now, among the segments that can no longer change."""
        settled = min(self._pass.scored_seconds, self._speech.scored_seconds) - pieces.SETTLE_SECONDS
        segments = [s for s in self._segments_from_logits(self._view()).full if s.end <= settled]
        usable = spoken_segments(segments, self._speech.speech_so_far())
        wanted = [print_audio(clean_intervals(usable, label)) for label in sorted({s.speaker for s in usable})]
        return [chosen for chosen in wanted if chosen and chosen not in self.made_prints]

    @property
    def _keeps_the_start(self) -> bool:
        """Whether the sound from the start of the track is still kept (digital silence at the start is never kept)."""
        return self._tail.start <= self._silence

    def _consider_second_pass(self) -> None:
        """Start the second pass when the first has met everyone and nobody new has spoken for a while;
        drop it when someone new speaks."""
        from .nemotron import FRAME_SECONDS, SecondPass, SpeakerPass, met_everyone_at

        met = met_everyone_at(self._pass.logits())
        if self._second is not None and self._second.met_everyone != met:
            self._second = None
            self._second_changed = True
        if (
            self._second is None
            and self._keeps_the_start
            and met > 0
            and (self._pass.scored_frames - met) * FRAME_SECONDS >= SECOND_PASS_AFTER_SECONDS
        ):
            self._second = SecondPass(SpeakerPass(self._nemotron, memory=self._pass.memory_now_for_second_pass()), met)
            self._second_fed = 0
            self._second_changed = True

    def _feed_second_pass(self) -> None:
        """Give the second pass the sound of its next piece, from what is kept."""
        reading = self._second.reading
        while reading.missing and self._second_fed < self._tail.end:
            start = self._second_fed
            if start < self._silence:
                count = min(self._silence, start + reading.missing) - start
                reading.feed(np.zeros(count, dtype=np.float32))
            else:
                last = min(self._tail.end, start + reading.missing)
                reading.feed(self._tail.samples[start - self._tail.start : last - self._tail.start])
                count = last - start
            self._second_fed += count

    def _drop_unneeded(self) -> None:
        """Let go of the sound before everything still waiting to be transcribed or printed, or read by the second pass."""
        needed = [self._keep_from] + [start for start, _ in self._to_print]
        if self._waiting:
            needed.append(min(start for start, _, _ in self._waiting) - STRETCH_PADDING)
        keep_from = int(max(min(needed), 0.0) * MODEL_SAMPLE_RATE)
        if self._keeps_the_start:
            # Kept from the start for the second pass, and for the pieces it labels differently,
            # which are transcribed and printed once it has caught up; and after that too, in
            # case someone new speaks and it has to start again.
            if (self._tail.end - self._silence) / MODEL_SAMPLE_RATE <= SECOND_PASS_KEEP_SECONDS:
                keep_from = min(keep_from, self._silence)
            elif self._second is not None and not self._second.done:
                self._second = None  # too far behind: the pipeline makes the second pass after the meeting
                self._second_changed = True
        self._tail.drop_before(keep_from)

    def _view(self):
        """The scores the pieces follow: the second pass's once it has caught up, else the first pass's."""
        logits = self._pass.logits()
        return self._second.logits(logits) if self._second is not None and self._second.done else logits

    def _look_for_settled_pieces(self) -> None:
        segments = self._segments_from_logits(self._view()).full
        clips, self._keep_from = pieces.settled_clips(segments, self._pass.scored_seconds)
        self._settled_to = self._keep_from
        # One person talking, or nobody, for longer than this is left for the pipeline.
        self._keep_from = max(self._keep_from, self._pass.scored_seconds - MAX_KEPT_SECONDS)
        self._waiting = [clip for clip in clips if clip not in self._handled]
        if self._embedder is not None:
            settled = pieces.settled_segments(segments, self._pass.scored_seconds, MIN_CHECK_SECONDS)
            self._to_print = [segment for segment in settled if segment not in self._printed]
        self._drop_unneeded()

    @property
    def behind_seconds(self) -> float:
        return self._tail.end / MODEL_SAMPLE_RATE - self._pass.scored_seconds if self._heard_sound else 0.0

    @property
    def notes_heard(self) -> float:
        """How far into the track the live notes have got (pieces.save_draft's `heard`)."""
        return self._quick.heard_seconds if self._quick is not None else self._pass.scored_seconds

    def save(self, folder: Path) -> None:
        if self._pass_changed:
            pieces.save_speaker_pass(folder, self.name, self._pass)
            self._pass_changed = False
        if self._words_changed:
            pieces.save_clips(folder, self.name, self._cache)
            self._words_changed = False
        if self._prints_changed:
            pieces.save_prints(folder, self.name, self._prints)
            self._prints_changed = False
        if self._speech_changed and self._speech is not None:
            pieces.save_speech_pass(folder, self.name, self._speech)
            self._speech_changed = False
        if self._second_changed:
            if self._second is not None:
                pieces.save_second_pass(folder, self.name, self._second)
            else:
                pieces.remove_second_pass(folder, self.name)
            self._second_changed = False

    @property
    def labelled_until(self) -> float:
        """Where the transcribed pieces end: before it every piece is transcribed, or never will be here."""
        return min([self._settled_to] + [start for start, _, _ in self._waiting])

    def draft(self, label: str = "") -> list:
        """The turns so far (pieces.save_draft): each transcribed word under the speaker the first pass gives
        it, then the quick draft's words for the sound not yet transcribed, under no speaker."""
        until = self.labelled_until
        made_from = (len(self._cache), self._pass.scored_seconds, until)
        if made_from != self._labelled[0]:
            words = [w for w in self._cache.words() if _middle(w) < until]
            segments = self._segments_from_logits(self._pass.logits()).full
            turns = coalesce_turns(build_turns(words, assign_speakers(words, segments), self.name)) if words and segments else []
            self._labelled = (made_from, turns)
        quick = self._quick.words_from(until) if self._quick is not None else []
        unknown = build_turns(quick, [pieces.UNKNOWN_SPEAKER] * len(quick), self.name)
        return self._labelled[1] + unknown

    def report(self) -> dict:
        return {
            "speech_found": round(self._speech.scored_seconds, 1) if self._speech is not None else 0.0,
            "speakers_scored": round(self._pass.scored_seconds, 1),
            "second_pass": None if self._second is None else round(self._second.reading.scored_seconds, 1),
            "second_pass_done": self._second is not None and self._second.done,
            "transcribed": round(self._cache.transcribed_seconds, 1),
            "pieces": len(self._cache),
            "voiceprints": len(self._prints),
        }


class _Inbox:
    """Blocks of sound and messages read from the pipe by one thread and taken by another."""

    def __init__(self):
        self._blocks: list[tuple[int, np.ndarray]] = []
        self._commands: list[dict] = []
        self._closed = False
        self._condition = threading.Condition()
        self._tap = None

    def tap(self, listener) -> None:
        """Have `listener(track, block)` hear every block of sound as it is read, from the first, besides the
        blocks being kept for `take`: the live notes start on them while the other models are still loading."""
        with self._condition:
            for track, body in self._blocks:
                listener(track, body)
            self._tap = listener

    def read_from(self, stream) -> None:
        try:
            for track, body in live_wire.read_messages(stream):
                with self._condition:
                    if track == live_wire.COMMAND:
                        self._commands.append(body)
                    else:
                        self._blocks.append((track, body))
                        if self._tap is not None:
                            try:
                                self._tap(track, body)
                            except Exception:  # noqa: BLE001 - the notes go without it; the work is unaffected
                                self._tap = None
                    self._condition.notify()
        finally:
            with self._condition:
                self._closed = True
                self._condition.notify()

    def take(self, wait: float = 0.0) -> tuple[list[tuple[int, np.ndarray]], list[dict], bool]:
        """The sound and the messages that have arrived, and whether the pipe has closed.
        Waits up to `wait` seconds for something."""
        with self._condition:
            if wait and not self._blocks and not self._commands and not self._closed:
                self._condition.wait(wait)
            blocks, self._blocks = self._blocks, []
            commands, self._commands = self._commands, []
            return blocks, commands, self._closed


def follow(
    folder: Path,
    mode: str,
    rates: dict[str, int],
    stream,
    models_dir: Path = MODELS_DIR,
    threads: int | None = None,
    report=lambda **_: None,
    engine: str = DEFAULT_ENGINE,
    diarizer: str = "auto",
    voiceprints: bool = True,
    wait_to_finish: float = WAIT_TO_FINISH_SECONDS,
    live_words: str | None = None,
    streaming_model=None,
) -> tuple[dict | None, Loaded]:
    """Process the sound arriving on `stream` until it closes, or until the app asks for the meeting to be
    finished. `rates` gives each track's sample rate, in the order the blocks number them.

    `diarizer` is the pipeline's choice (run.DIARIZERS). With "pyannote", tracks with several speakers
    are left for after the meeting, as pyannote reads a whole recording at once. `voiceprints=False`
    leaves the voiceprints for after the meeting too.

    `live_words` says where the live notes' newest words come from: "streaming" (streaming.py), or "quick"
    (QuickNotes). By default, AFTERWORD_LIVE_WORDS, else streaming when its model is installed.
    `streaming_model` is that model, already loaded (`standby`): the live notes then use it.

    Returns the app's "finish" message, or None if the pipe closed or the wait for it ran out, and the
    models that are in memory (see `finish`)."""
    import soxr

    from . import streaming as streaming_module

    live_words = "streaming" if streaming_model is not None else live_words or os.environ.get("AFTERWORD_LIVE_WORDS") or "auto"
    if live_words == "auto":
        live_words = "streaming" if streaming_module.available(models_dir) else "quick"

    from .nemotron import Nemotron, available
    from .transcribe import SpeechDetector, create_transcriber

    # Reading starts before the models are loaded, so the app is never kept waiting to hand over sound.
    inbox = _Inbox()
    threading.Thread(target=inbox.read_from, args=(stream,), daemon=True, name="live-reader").start()

    threads = threads or default_threads()
    names = list(rates)
    # The live notes' streaming model is loaded first and hears the sound straight from the pipe, so the
    # first words show within seconds, while the other models load (about ten seconds more).
    streaming = (streaming_model or _streaming_model(models_dir)) if live_words == "streaming" else None
    streams: dict = {}
    early = None
    if streaming is not None:
        streams = {name: streaming.track() for name in names}
        stream_resamplers = {
            name: soxr.ResampleStream(rates[name], MODEL_SAMPLE_RATE, 1, dtype="float32", quality="VHQ")
            for name in names
        }

        def hear(index: int, block: np.ndarray) -> None:
            if index < len(names):
                name = names[index]
                streams[name].feed(stream_resamplers[name].resample_chunk(block, last=False))

        inbox.tap(hear)
        early = _EarlyDrafts(folder, mode, streams)
    transcriber = create_transcriber(engine, models_dir, threads=threads)
    engine_name = transcriber.name
    detector = SpeechDetector(models_dir)
    # Read after the speech model has loaded, which gives the app a few seconds to
    # learn from the calendar who was invited. A track known to hold one person is
    # transcribed in pauses, as the pipeline will, and needs no speaker separation.
    one_speaker = set(pieces.load_hints(folder))
    several = [name for name in names if name in diarized_tracks(mode) and name not in one_speaker]
    nemotron = Nemotron(models_dir, threads) if several and diarizer != "pyannote" and available(models_dir) else None
    embedder = _embedder(models_dir, threads) if nemotron is not None and voiceprints else None

    tracks: dict[str, SingleTrack | SpeakersTrack] = {}
    for name in names:
        if name not in several:
            tracks[name] = SingleTrack(name, transcriber, detector, quick_thread=True, streaming=streams.get(name))
        elif nemotron is not None:
            tracks[name] = SpeakersTrack(
                name, nemotron, transcriber, embedder, detector, quick_thread=True, streaming=streams.get(name)
            )
    if early is not None:
        early.stop()  # the loop below writes the drafts from here on
    for name in set(streams) - set(tracks):
        streaming.drop(streams.pop(name))  # left for after the meeting: nothing here would show its words
    if streaming is not None and not tracks:
        streaming.close()
        streaming = None
    loaded = Loaded(nemotron=nemotron, embedder=embedder, detector=detector, transcriber=transcriber, engine=engine)
    if not tracks:
        del transcriber, detector  # nothing to do during this meeting: give the memory back
        loaded = Loaded()
    resamplers = {
        name: soxr.ResampleStream(rates[name], MODEL_SAMPLE_RATE, 1, dtype="float32", quality="VHQ") for name in tracks
    }
    # Every track as the file holds it, so the pipeline need not read the files again after Stop.
    loaded.recorded = {name: RecordedTrack(rates[name]) for name in names}
    # A track that separates speakers makes their voiceprints during the meeting from this copy.
    loaded.made_prints = {}
    for name, track in tracks.items():
        if hasattr(track, "made_prints"):
            track.recorded = loaded.recorded[name]
            loaded.made_prints[name] = track.made_prints
    report(
        stage="ready",
        tracks={name: type(track).__name__ for name, track in tracks.items()},
        threads=threads,
        engine=engine_name,
        one_speaker=sorted(one_speaker),
        diarizer=diarizer,
        voiceprints=embedder is not None,
        live_words="streaming" if streaming is not None else "quick",
    )

    saved = drafted = time.monotonic()
    draft = None  # the draft last written
    idle = False
    finish = None
    recording_over = False
    waiting_since = None
    while True:
        blocks, commands, closed = inbox.take(wait=0.5 if idle else 0.0)
        for index, samples in blocks:  # all of them, even when the meeting is finished below
            if index < len(names):
                loaded.recorded[names[index]].add(samples)
        for command in commands:
            if command.get("do") == "finish":
                finish = command
            elif command.get("do") == "stop":
                recording_over = True
        if finish is not None:
            break  # the rest is done at full speed (`finish`), from what is saved here
        if closed:
            break  # not wanted any more: the pipeline takes over from what is saved
        for index, samples in blocks:
            name = names[index] if index < len(names) else None
            if name in tracks:
                tracks[name].receive(resamplers[name].resample_chunk(samples, last=False))
        # One piece of work on each track, then back to the pipe, so stopping never waits long. Every track
        # gets its turn (a list, not any(), which would stop at the first busy one and starve the other).
        idle = not any([track.work() for track in tracks.values()])
        if time.monotonic() - drafted >= DRAFT_EVERY_SECONDS:
            draft = _save_draft(folder, mode, tracks, draft)
            drafted = time.monotonic()
        if time.monotonic() - saved >= SAVE_EVERY_SECONDS:
            for track in tracks.values():
                track.save(folder)
            saved = time.monotonic()
            report(stage="saved", **{name: track.report() for name, track in tracks.items()})
        if any(track.behind_seconds > MAX_BEHIND_SECONDS for track in tracks.values()):
            report(stage="too far behind")
            break
        if recording_over and idle:
            # Nothing more can be done until the app says to finish the meeting. Save, and wait for that.
            if waiting_since is None:
                for track in tracks.values():
                    track.save(folder)
                draft = _save_draft(folder, mode, tracks, draft)
                saved = waiting_since = time.monotonic()
                report(stage="waiting", **{name: track.report() for name, track in tracks.items()})
            elif time.monotonic() - waiting_since > wait_to_finish:
                report(stage="waited too long")
                break
    for track in tracks.values():
        track.close()  # the live notes are over: the pipeline, if it runs here, has the processor to itself
        track.save(folder)
    if streaming is not None:
        streaming.close()
    _save_draft(folder, mode, tracks, draft)
    report(stage="stopped", **{name: track.report() for name, track in tracks.items()})
    return finish, loaded


class _EarlyDrafts:
    """The live notes while the other models load: the streaming model's words alone, on a thread of its own,
    under the owner for the owner's own microphone in an online meeting, else under no speaker yet."""

    def __init__(self, folder: Path, mode: str, streams: dict):
        self._folder, self._mode, self._streams = folder, mode, streams
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="live-early-drafts")
        self._thread.start()

    def _run(self) -> None:
        last = None
        while not self._stopped.wait(DRAFT_EVERY_SECONDS):
            try:
                turns = []
                for name, stream in self._streams.items():
                    words = stream.words_from(0.0)
                    if not words:
                        continue
                    own = self._mode == "own-laptop" and name == "mic"
                    label = _OWNER if own else pieces.UNKNOWN_SPEAKER
                    turns += build_turns(words, [label] * len(words), name)
                heard = _heard([stream.heard_seconds for stream in self._streams.values()])
                if not self._stopped.is_set():
                    last = pieces.save_draft(self._folder, turns, unless=last, heard=heard)
            except Exception:  # noqa: BLE001 - a draft is a nicety
                pass

    def stop(self) -> None:
        self._stopped.set()
        self._thread.join(5.0)


def _save_draft(folder: Path, mode: str, tracks: dict, last: str | None = None) -> str | None:
    """The transcript so far, for the live notes, and for the app to show from Stop until the real one is
    ready (pieces.save_draft). Not written again when it is the same as `last`. Returns what was written.

    Labels as run.py's: the owner's own microphone in an online meeting, else SPEAKER_00 for one person."""
    try:
        turns = []
        for name, track in tracks.items():
            turns += track.draft(_OWNER if mode == "own-laptop" and name == "mic" else "SPEAKER_00")
        return pieces.save_draft(folder, turns, unless=last, heard=_heard([track.notes_heard for track in tracks.values()]))
    except Exception:  # noqa: BLE001 - a draft is a nicety; the work saved beside it is what counts
        return last


def _heard(seconds: list[float]) -> float | None:
    """How far into the recording the live notes have got, on every track: in steps of HEARD_STEP_SECONDS,
    so the draft is written again for it no more often than that when no words change."""
    if not seconds:
        return None
    return min(seconds) // HEARD_STEP_SECONDS * HEARD_STEP_SECONDS


def finish(folder: Path, command: dict, models_dir: Path, loaded: Loaded, report=lambda **_: None) -> int:
    """Process the meeting in this program, as `python -m app.pipeline` would, with the models already in
    memory. `command` is the app's "finish" message; its "db" is the app's database, as --db is there.

    Returns the exit code. The reports are the pipeline's own, so the app shows them the same way."""
    from app.store.paths import EXPORT_DIR, EXPORT_DOCX, EXPORT_TXT, TRANSCRIPT_JSON

    from .transcribe import ModelMissingError

    normal_priority()
    if loaded.nemotron is not None:
        loaded.nemotron.use_all_threads()
    db = command.get("db")
    try:
        run(folder, models_dir=models_dir, db_path=Path(db) if db else None, progress=report, loaded=loaded)
    except (PipelineError, ModelMissingError) as error:
        report(stage="error", message=str(error))
        return 1
    report(
        stage="done",
        transcript=str(folder / TRANSCRIPT_JSON),
        text=str(folder / EXPORT_DIR / EXPORT_TXT),
        word=str(folder / EXPORT_DIR / EXPORT_DOCX),
    )
    return 0


def standby(models_dir: Path, stream, wait: float = STANDBY_SECONDS, report=lambda **_: None):
    """Get ready for a meeting not yet named: load the live notes' streaming model, then wait up to `wait`
    seconds for the app's {"do": "begin"} message on `stream`.

    Returns that message, or None if the pipe closed or the wait ran out, and the model (None when the
    quick draft fills the notes instead). Nothing is read past the message: the sound after it is `follow`'s."""
    from . import streaming as streaming_module

    live_words = os.environ.get("AFTERWORD_LIVE_WORDS") or "auto"
    model = None
    if live_words == "streaming" or (live_words == "auto" and streaming_module.available(models_dir)):
        model = _streaming_model(models_dir)
    # Loaded now rather than after Record: the libraries the other models need take a second or two to load.
    import soxr  # noqa: F401

    from . import nemotron, transcribe  # noqa: F401

    report(stage="standing by", live_words="streaming" if model is not None else "quick")
    found: dict = {}
    done = threading.Event()

    def read() -> None:
        try:
            for track, body in live_wire.read_messages(stream):
                if track == live_wire.COMMAND and body.get("do") == "begin":
                    found["begin"] = body
                    break  # the rest is the meeting's
        finally:
            done.set()

    threading.Thread(target=read, daemon=True, name="live-standby").start()
    done.wait(wait)
    return found.get("begin"), model


def begun(command: dict) -> dict | None:
    """`follow`'s choices from the app's {"do": "begin"} message, or None if it cannot be used."""
    try:
        folder, mode, log = Path(command["folder"]), command["mode"], Path(command["log"])
        tracks = {str(name): int(rate) for name, rate in command["tracks"]}
    except (KeyError, TypeError, ValueError):
        return None
    if mode not in MODES or not tracks or min(tracks.values()) <= 0:
        return None
    engine = command.get("engine") if command.get("engine") in PARAKEET_ENGINES else DEFAULT_ENGINE
    diarizer = command.get("diarizer") if command.get("diarizer") in ("auto", "nemotron", "pyannote") else "auto"
    return {
        "folder": folder, "mode": mode, "rates": tracks, "log": log, "engine": engine, "diarizer": diarizer,
        "voiceprints": command.get("voiceprints") is not False,
    }


def log_to(path: Path) -> None:
    """Send this program's output, from now on, to `path`: the meeting's log, where the app reads it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sys.stdout.flush()
    sys.stderr.flush()
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0))
    try:
        os.dup2(handle, 1)
        os.dup2(handle, 2)
    finally:
        os.close(handle)


def _streaming_model(models_dir: Path):
    """The live notes' streaming model (streaming.StreamingModel), or None: the quick draft then fills the notes."""
    from .streaming import THREADS, StreamingModel

    try:
        return StreamingModel(models_dir, int(os.environ.get("AFTERWORD_STREAMING_THREADS") or THREADS))
    except Exception:  # noqa: BLE001 - the quick draft does the job instead
        return None


def _embedder(models_dir: Path, threads: int):
    """The voiceprint model, if it can run without pyannote (voiceprints.Embedder). Otherwise the
    voiceprints are all made after the meeting: loading pyannote here would cost memory for little."""
    from . import onnx_models
    from .voiceprints import Embedder

    from app.store.paths import DIARIZATION_DIR

    if not onnx_models.embedding_ready(models_dir / DIARIZATION_DIR):
        return None
    try:
        return Embedder(models_dir, threads=threads)
    except Exception:  # noqa: BLE001 - the voiceprints are then made after the meeting
        return None


def lower_priority() -> None:
    """Let every other program go first: this work can wait, the call cannot."""
    _set_priority(0x00004000, 10)  # below normal


def normal_priority() -> None:
    """The recording is over: take the usual share of the computer, as the pipeline does.

    Only Windows lets a program raise its own priority again. Elsewhere it stays low,
    which costs nothing unless another program wants the processor."""
    _set_priority(0x00000020, None)


def _set_priority(windows_class: int, nice: int | None) -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), windows_class)
        elif nice is not None:
            os.nice(nice)
    except (OSError, AttributeError):
        pass


def _track(text: str) -> tuple[str, int]:
    name, _, rate = text.partition("=")
    if not name or not rate.isdigit() or int(rate) <= 0:
        raise argparse.ArgumentTypeError(f"expected name=rate, such as mic=48000; got {text!r}")
    return name, int(rate)


def _emit(**fields) -> None:
    print(json.dumps(fields), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.pipeline.live", description="Start processing a meeting while it is being recorded."
    )
    parser.add_argument("folder", type=Path, nargs="?", help="the meeting folder being recorded into")
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--track", type=_track, action="append", help="a track and its sample rate, as name=rate; in block order")
    parser.add_argument(
        "--standby",
        type=float,
        metavar="SECONDS",
        help="no meeting yet: load the live notes' model and wait this long to be told the meeting, its tracks and choices",
    )
    parser.add_argument("--models", type=Path, default=MODELS_DIR, help="folder holding the models")
    parser.add_argument("--threads", type=int, help="processor cores to use (default: about half)")
    parser.add_argument("--engine", choices=PARAKEET_ENGINES, default=DEFAULT_ENGINE, help="speech-to-text engine")
    parser.add_argument(
        "--diarizer",
        choices=("auto", "nemotron", "pyannote"),
        default="auto",
        help="the pipeline's speaker-separation model; with pyannote, tracks with several speakers wait for the pipeline",
    )
    parser.add_argument("--no-voiceprints", action="store_true", help="leave the voiceprints for after the meeting")
    args = parser.parse_args(argv)
    if args.standby is None and (args.folder is None or args.mode is None or not args.track):
        parser.error("a meeting folder, --mode and --track are needed, unless standing by (--standby)")

    block_network()
    lower_priority()
    from .transcribe import ModelMissingError

    model = None
    if args.standby is None:
        folder, mode, rates = args.folder, args.mode, dict(args.track)
        engine, diarizer, voiceprints = args.engine, args.diarizer, not args.no_voiceprints
    else:
        command, model = standby(args.models, sys.stdin.buffer, args.standby, report=_emit)
        if command is None:
            return 0  # no meeting came: the memory goes back
        chosen = begun(command)
        if chosen is None:
            _emit(stage="error", message=f"Not a meeting to follow: {command!r}")
            return 1
        log_to(chosen["log"])
        folder, mode, rates = chosen["folder"], chosen["mode"], chosen["rates"]
        engine, diarizer, voiceprints = chosen["engine"], chosen["diarizer"], chosen["voiceprints"]
    try:
        command, loaded = follow(
            folder, mode, rates, sys.stdin.buffer, args.models, args.threads,
            report=_emit, engine=engine, diarizer=diarizer, voiceprints=voiceprints, streaming_model=model,
        )
    except ModelMissingError as error:
        _emit(stage="error", message=str(error))
        return 1
    if command is None:
        return 0
    return finish(folder, command, args.models, loaded, report=_emit)


if __name__ == "__main__":
    sys.exit(main())
