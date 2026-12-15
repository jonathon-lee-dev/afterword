import numpy as np

from app.pipeline import pieces
from app.pipeline.audio import MODEL_SAMPLE_RATE, Track
from app.pipeline.pieces import ClipCache, PauseCutTranscript, find_cut, heard, settled_clips
from app.pipeline.run import _transcribe_by_speaker
from app.pipeline.types import SpeakerSegment, Word

RATE = MODEL_SAMPLE_RATE


class _Transcriber:
    """Hears one word in the middle of every piece it is given, and remembers how long each piece was."""

    name = "fake"

    def __init__(self):
        self.clips = []

    def transcribe(self, samples, sample_rate, *, is_speech=False):
        seconds = len(samples) / sample_rate
        self.clips.append((round(seconds, 2), is_speech))
        return [Word(f"w{len(self.clips)}", seconds / 2, seconds / 2 + 0.1, 0.9)]


class _Detector:
    """Hears speech wherever the samples are not zero."""

    def speech(self, samples, sample_rate):
        on = np.flatnonzero(np.diff(np.concatenate([[0], (samples != 0).astype(np.int8), [0]])))
        return [(start / sample_rate, end / sample_rate) for start, end in zip(on[::2], on[1::2])]


def test_a_piece_is_found_again_when_its_edges_moved_only_a_little():
    cache = ClipCache("fake")
    cache.add(10.0, 14.0, True, [Word("hello", 10.5, 11.0, 0.8)])

    assert [w.text for w in cache.find(10.08, 13.93, True)] == ["hello"]
    assert cache.find(10.2, 14.0, True) is None  # the start moved too far
    assert cache.find(10.0, 14.0, False) is None  # known speech and searched audio are kept apart


def test_words_from_the_cache_are_copies():
    cache = ClipCache("fake")
    cache.add(0.0, 1.0, True, [Word("hello", 0.2, 0.6)])
    cache.find(0.0, 1.0, True)[0].text = "changed"
    assert cache.find(0.0, 1.0, True)[0].text == "hello"


def test_the_cache_survives_saving_and_is_refused_for_another_engine(tmp_path):
    cache = ClipCache("fake")
    cache.add(1.0, 2.5, False, [Word("hello", 1.2, 1.6, None), Word("there", 1.6, 2.0, 0.75)])
    pieces.save_clips(tmp_path, "system", cache)

    loaded = pieces.load_clips(tmp_path, "system", "fake")
    assert loaded.find(1.0, 2.5, False) == [Word("hello", 1.2, 1.6, None), Word("there", 1.6, 2.0, 0.75)]
    assert pieces.load_clips(tmp_path, "system", "another-engine") is None
    assert pieces.load_clips(tmp_path, "mic", "fake") is None  # nothing was saved for this track


def test_heard_runs_the_engine_once_per_piece_and_counts_from_the_start_of_the_track():
    transcriber, cache = _Transcriber(), ClipCache("fake")
    samples = np.zeros(20 * RATE, dtype=np.float32)

    first = heard(transcriber, cache, samples, 4 * RATE, 8 * RATE, is_speech=True)
    again = heard(transcriber, cache, samples, 4 * RATE, 8 * RATE, is_speech=True)

    assert transcriber.clips == [(4.0, True)]
    assert [(w.text, w.start, w.end) for w in first] == [("w1", 6.0, 6.1)] == [(w.text, w.start, w.end) for w in again]
    assert (cache.transcribed_seconds, cache.reused_seconds) == (4.0, 4.0)


def test_heard_can_be_given_only_the_newest_part_of_a_track():
    transcriber = _Transcriber()
    tail = np.zeros(10 * RATE, dtype=np.float32)  # the track from 30 s to 40 s

    words = heard(transcriber, None, tail, 32 * RATE, 36 * RATE, is_speech=True, base=30 * RATE)

    assert transcriber.clips == [(4.0, True)]
    assert words[0].start == 34.0


def test_a_stretch_is_settled_once_the_pause_after_it_is_longer_than_a_turn_gap():
    segments = [
        SpeakerSegment(1.0, 5.0, "A"),
        SpeakerSegment(5.5, 9.0, "B"),
        SpeakerSegment(18.5, 19.5, "A"),  # still within reach of what comes next
    ]
    clips, keep_from = settled_clips(segments, scored_seconds=20.0)

    # The silences between the stretches leave out the padding the stretches are given, so no word is heard twice.
    assert clips == [(0.0, 0.9, False), (0.9, 5.1, True), (5.1, 5.4, False), (5.4, 9.1, True)]
    assert keep_from == 9.1  # the silence before the open stretch ends where that stretch starts, so it is open too

    # Ten seconds later nothing more was said: the last stretch has settled.
    clips, keep_from = settled_clips(segments, scored_seconds=30.0)
    assert clips[-2:] == [(9.1, 18.4, False), (18.4, 19.6, True)]
    assert keep_from == 19.6  # the silence since then is still open


def test_a_speaker_still_talking_keeps_their_stretch_open_while_others_settle():
    segments = [SpeakerSegment(0.0, 30.0, "A"), SpeakerSegment(4.0, 5.0, "B")]
    clips, keep_from = settled_clips(segments, scored_seconds=30.0)
    assert clips == [(3.9, 5.1, True)]
    assert keep_from == 0.0


def test_cut_falls_in_the_middle_of_the_last_long_pause():
    assert find_cut([(1.0, 5.0), (6.0, 9.0), (9.2, 29.9)], 30.0) == 5.5  # 9.0 to 9.2 is too short a pause
    assert find_cut([(1.0, 5.0), (6.0, 20.0)], 30.0) == 25.0  # quiet since 20 s
    assert find_cut([], 30.0) == 30.0  # nothing said
    assert find_cut([(0.0, 30.0)], 30.0) is None  # still talking: wait


def test_cut_is_forced_at_the_longest_pause_after_a_long_wait():
    assert find_cut([(0.0, 40.0), (40.3, 70.0), (70.1, 90.0)], 90.0) == 40.15
    assert find_cut([(0.0, 90.0)], 90.0) == 90.0


def test_the_quick_draft_cuts_at_shorter_pauses_and_waits_less():
    speech = [(0.0, 3.0), (3.5, 7.0), (7.1, 8.0)]
    assert find_cut(speech, 8.0) is None  # the transcript's own: no pause of 0.6 s, and 8 s is no long wait
    assert find_cut(speech, 8.0, min_pause=0.4) == 3.25
    assert find_cut([(0.0, 3.0), (3.2, 8.0)], 8.0, min_pause=0.4, max_wait=8.0) == 3.1


def test_a_transcript_can_look_for_cuts_more_often_than_the_app_s_own():
    often = PauseCutTranscript(_Transcriber(), _Detector(), check_seconds=2.0)
    samples = _one_speaker_track()
    often.step(samples[: 5 * RATE])
    assert often.checked == 2 * RATE
    often.step(samples[: 5 * RATE])
    assert often.checked == 4 * RATE and not often.step(samples[: 5 * RATE])


def _one_speaker_track(seconds=100):
    samples = np.zeros(seconds * RATE, dtype=np.float32)
    for start, end in ((2, 12), (14, 27.5), (28, 44), (47, 58.2), (58.4, 71), (75, 99.5)):
        samples[int(start * RATE) : int(end * RATE)] = 0.1
    return samples


def test_one_speaker_track_reads_the_same_however_the_audio_arrives():
    samples = _one_speaker_track()
    whole = PauseCutTranscript(_Transcriber(), _Detector())
    whole.finish(samples)

    fed = PauseCutTranscript(_Transcriber(), _Detector())
    tail_start = 0
    for end in range(RATE // 2, len(samples) + 1, RATE // 2):  # half a second at a time
        while fed.step(samples[tail_start:end], tail_start):
            tail_start = fed.done  # everything before `done` can be forgotten
    fed.finish(samples[tail_start:], tail_start)

    assert [(w.start, w.end) for w in fed.words] == [(w.start, w.end) for w in whole.words]
    assert fed.done == whole.done == len(samples)
    assert len(whole.words) == 4  # cut at 13 s, 45.5 s and 73 s, then the rest


def test_one_speaker_track_begun_during_the_meeting_is_finished_afterwards(tmp_path, monkeypatch):
    monkeypatch.setattr(pieces, "CHECK_SECONDS", 30.0)  # the track is laid out for a look every 30 s
    samples = _one_speaker_track()
    whole = PauseCutTranscript(_Transcriber(), _Detector())
    whole.finish(samples)

    during = PauseCutTranscript(_Transcriber(), _Detector())
    while during.step(samples[: 70 * RATE]):  # the recording stopped being sent at 70 s
        pass
    pieces.save_single(tmp_path, "mic", during, "fake")

    transcriber = _Transcriber()
    after = pieces.load_single(tmp_path, "mic", transcriber, _Detector(), "fake", len(samples))
    assert after.started_at == during.done == int(45.5 * RATE)
    words = after.finish(samples)

    assert [(w.start, w.end) for w in words] == [(w.start, w.end) for w in whole.words]
    assert len(transcriber.clips) == 2  # only what was left


def test_saved_one_speaker_work_is_refused_when_it_does_not_fit(tmp_path, monkeypatch):
    monkeypatch.setattr(pieces, "CHECK_SECONDS", 30.0)  # so the work saved at 40 s reaches past 20 s
    during = PauseCutTranscript(_Transcriber(), _Detector())
    during.step(_one_speaker_track()[: 40 * RATE])
    pieces.save_single(tmp_path, "mic", during, "fake")

    assert pieces.load_single(tmp_path, "mic", _Transcriber(), _Detector(), "another-engine", 100 * RATE) is None
    assert pieces.load_single(tmp_path, "mic", _Transcriber(), _Detector(), "fake", 20 * RATE) is None  # a shorter track
    assert pieces.load_single(tmp_path, "system", _Transcriber(), _Detector(), "fake", 100 * RATE) is None


def test_stretches_transcribed_during_the_meeting_are_not_transcribed_again():
    track = Track("mic", np.zeros(30 * RATE, dtype="float32"), 30.0, -6.0)
    first_pass = [SpeakerSegment(1.0, 9.0, "A"), SpeakerSegment(12.0, 20.0, "A"), SpeakerSegment(22.0, 28.0, "B")]
    during, cache = _Transcriber(), ClipCache("fake")
    for start, end, is_speech in settled_clips(first_pass, scored_seconds=30.0)[0]:
        first, last = pieces.clip_bounds(start, end, len(track.samples))
        heard(during, cache, track.samples, first, last, is_speech)

    # The second pass found that the first stretch was two people; the rest is unchanged.
    final = [
        SpeakerSegment(1.0, 4.0, "A"),
        SpeakerSegment(4.0, 9.0, "C"),
        SpeakerSegment(12.03, 20.0, "A"),
        SpeakerSegment(22.0, 27.96, "B"),
    ]
    after = _Transcriber()
    turns = _transcribe_by_speaker(after, track, final, cache)

    # Only the two halves of the stretch that changed, and the silence at the end, which was still open
    # (from the end of the padding of the stretch before it).
    assert after.clips == [(3.2, True), (5.2, True), (1.94, False)]
    # Each stretch's word (heard at its middle) has the speaker the second pass gave the stretch.
    speaker_at = {word.start: turn.speaker for turn in turns for word in turn.words}
    assert [speaker_at[middle] for middle in (2.5, 6.5, 16.0, 25.0)] == ["A", "C", "A", "B"]


def test_a_damaged_file_from_the_meeting_is_ignored_and_the_work_done_again(tmp_path):
    """After a power cut a file in the live folder can be empty or cut short. np.load then raises EOFError or
    BadZipFile; the meeting must still be processed, from the recording, not fail every time."""
    live = pieces.live_dir(tmp_path)
    live.mkdir()
    whole = tmp_path / "whole.npz"
    np.savez(whole, version=np.array(1), values=np.zeros(1000))
    loaders = {
        "system.prints.npz": lambda: pieces.load_prints(tmp_path, "system"),
        "system.speakers.npz": lambda: pieces.load_speaker_pass(tmp_path, "system", None, 10**9),
        "system.second.npz": lambda: pieces.load_second_pass(tmp_path, "system", None, 10**9),
        "system.speech.npz": lambda: pieces.load_speech_pass(tmp_path, "system", None, 10**9),
    }
    for name, load in loaders.items():
        (live / name).write_bytes(b"")  # empty
        assert load() is None, name
        (live / name).write_bytes(whole.read_bytes()[:200])  # cut short
        assert load() is None, name