import numpy as np

from app.export.txt import render_txt
from app.pipeline.audio import MODEL_SAMPLE_RATE, Track
from app.pipeline.run import _speakers_and_turns, _transcribe_by_speaker, speaker_hints
from app.pipeline.types import SpeakerSegment, Turn, Word


class _FakeTranscriber:
    """Hears one word in the middle of every clip of known speech, and one stray word in silence."""

    name = "fake"

    def __init__(self):
        self.clips = []

    def transcribe(self, samples, sample_rate, *, is_speech=False):
        seconds = len(samples) / sample_rate
        self.clips.append((round(seconds, 2), is_speech))
        if is_speech:
            return [Word("word", seconds / 2, seconds / 2 + 0.1)]
        return [Word("stray", 0.2, 0.4)] if seconds > 2 else []


def test_each_speaker_stretch_is_transcribed_alone_and_keeps_its_speaker():
    track = Track("mic", np.zeros(10 * MODEL_SAMPLE_RATE, dtype="float32"), 10.0, -6.0)
    stretches = [SpeakerSegment(1.0, 4.0, "A"), SpeakerSegment(3.8, 5.0, "B")]
    transcriber = _FakeTranscriber()

    turns = _transcribe_by_speaker(transcriber, track, stretches)

    # Two padded stretches as known speech, then the uncovered start and end of the track.
    assert transcriber.clips == [(3.2, True), (1.4, True), (1.0, False), (5.0, False)]
    assert [(t.speaker, t.text, t.start) for t in turns] == [
        ("A", "word", 2.5),
        ("B", "word stray", 4.4),  # the stray word at 5.2 s goes to the nearest speaker
    ]


def test_room_count_applies_to_the_board_room_microphone():
    assert speaker_hints("board-room", "mic", 5, ["A", "B"], "A") == {"num_speakers": 5}


def test_attendee_names_bound_the_remote_speakers_without_the_owner():
    assert speaker_hints("own-laptop", "system", None, ["Alex", "Priya", "Tom", "Mei"], "Alex") == {"max_speakers": 3}


def test_nothing_known_means_no_hint():
    assert speaker_hints("board-room", "mic", None, [], None) == {}
    assert speaker_hints("own-laptop", "system", 4, [], None) == {}


def test_flags_are_written_with_each_turn():
    turns = [
        Turn(1.0, 2.0, "SPEAKER_00", "mic", [Word("Hi.", 1.0, 2.0, 0.4)], ["low-confidence", "crosstalk"]),
        Turn(3.0, 4.0, "SPEAKER_01", "mic", [Word("Hello.", 3.0, 4.0, 0.9)]),
    ]
    assert [t["flags"] for t in _speakers_and_turns(turns, None)["turns"]] == [["low-confidence", "crosstalk"], []]


def test_speakers_are_numbered_in_speaking_order_and_text_export_matches():
    turns = [
        Turn(1.0, 3.0, "OWNER", "mic", [Word("Morning", 1.0, 1.5), Word("everyone.", 1.5, 3.0)]),
        Turn(3700.0, 3715.0, "SPEAKER_01", "system", [Word("Yes.", 3700.0, 3715.0)]),
        Turn(3720.0, 3721.0, "SPEAKER_00", "system", [Word("Hi.", 3720.0, 3721.0)]),
    ]
    transcript = _speakers_and_turns(turns, "Alex")

    assert [(s["id"], s["track"], s["name"], s["auto_named"]) for s in transcript["speakers"]] == [
        ("S1", "mic", "Alex", True),
        ("S2", "system", None, False),
        ("S3", "system", None, False),
    ]
    assert transcript["speakers"][1]["clip"] == {"start": 3700.0, "end": 3708.0}
    assert render_txt(transcript) == (
        "[00:00:01] Alex: Morning everyone.\n[01:01:40] Speaker 1: Yes.\n[01:02:00] Speaker 2: Hi.\n"
    )
