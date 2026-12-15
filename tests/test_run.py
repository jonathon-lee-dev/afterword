import numpy as np

from app.export.txt import render_txt
from app.pipeline.audio import MODEL_SAMPLE_RATE, Track
from app.pipeline.run import (
    _speakers,
    _transcribe_by_speaker,
    _turn_rows,
    number_speakers,
    one_speaker,
    speaker_hints,
)
from app.pipeline.voiceprints import SpeakerPrint
from app.pipeline.types import SpeakerSegment, Turn, Word


def _transcript(turns, owner=None, prints=None, known=(), owner_id=None):
    ids = number_speakers(turns)
    speakers = _speakers(turns, ids, prints or {}, list(known), owner, owner_id, 0.7, 0.15)
    return {"speakers": speakers, "turns": _turn_rows(turns, ids)}


class _Known:
    def __init__(self, person_id, name, embedding):
        self.person_id, self.name, self.embedding = person_id, name, np.array(embedding, dtype="float32")


def test_known_voice_is_named_and_new_voice_is_not():
    turns = [
        Turn(0.0, 9.0, "SPEAKER_00", "mic", [Word("Hello.", 0.0, 9.0)]),
        Turn(10.0, 19.0, "SPEAKER_01", "mic", [Word("Hi.", 10.0, 19.0)]),
        Turn(20.0, 21.0, "SPEAKER_02", "mic", [Word("Yes.", 20.0, 21.0)]),
    ]
    prints = {
        "mic": {
            "SPEAKER_00": SpeakerPrint(np.array([1.0, 0.0], dtype="float32"), 9.0),
            "SPEAKER_01": SpeakerPrint(np.array([0.0, 1.0], dtype="float32"), 9.0),
            "SPEAKER_02": SpeakerPrint(np.array([1.0, 0.0], dtype="float32"), 1.0),  # too little audio to trust
        }
    }
    known = [_Known(7, "Priya", [0.96, 0.28]), _Known(8, "Tom", [0.6, -0.8])]
    speakers = _transcript(turns, prints=prints, known=known)["speakers"]
    assert [(s["id"], s["person_id"], s["name"], s["auto_named"]) for s in speakers] == [
        ("S1", 7, "Priya", True),
        ("S2", None, None, False),
        ("S3", None, None, False),
    ]
    assert speakers[0]["match"] == {"score": 0.96, "next": 0.6}


def test_two_speakers_matching_one_person_are_both_named_and_flagged():
    turns = [
        Turn(0.0, 9.0, "SPEAKER_00", "mic", [Word("Hello.", 0.0, 9.0)]),
        Turn(10.0, 19.0, "SPEAKER_01", "mic", [Word("Hi.", 10.0, 19.0)]),
    ]
    same = SpeakerPrint(np.array([1.0, 0.0], dtype="float32"), 9.0)
    speakers = _transcript(turns, prints={"mic": {"SPEAKER_00": same, "SPEAKER_01": same}}, known=[_Known(7, "Priya", [1, 0])])[
        "speakers"
    ]
    assert [(s["name"], s["flags"]) for s in speakers] == [("Priya", ["same-person"]), ("Priya", ["same-person"])]


def test_a_doubted_turn_carries_the_suggested_speaker():
    turns = [
        Turn(0.0, 2.0, "SPEAKER_00", "mic", [Word("Hello.", 0.0, 2.0)]),
        Turn(3.0, 5.0, "SPEAKER_01", "mic", [Word("Hi.", 3.0, 5.0)], ["speaker-doubt"], "SPEAKER_00"),
    ]
    rows = _transcript(turns)["turns"]
    assert "suggested_speaker" not in rows[0]
    assert rows[1]["suggested_speaker"] == "S1"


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

    # Two padded stretches as known speech, then the uncovered start and end of the track, less the
    # padding the stretches next to them already took in: a word there is not heard twice.
    assert transcriber.clips == [(3.2, True), (1.4, True), (0.9, False), (4.9, False)]
    assert [(t.speaker, t.text, t.start) for t in turns] == [
        ("A", "word", 2.5),
        ("B", "word stray", 4.4),  # the stray word at 5.3 s goes to the nearest speaker
    ]


def test_speech_to_text_counts_its_pieces_for_the_progress():
    track = Track("system", np.zeros(10 * MODEL_SAMPLE_RATE, dtype="float32"), 10.0, -6.0)
    stretches = [SpeakerSegment(1.0, 4.0, "A"), SpeakerSegment(3.8, 5.0, "B")]
    counts = []
    _transcribe_by_speaker(_FakeTranscriber(), track, stretches, counted=lambda done, total: counts.append((done, total)))
    assert counts == [(0, 4), (1, 4), (2, 4), (3, 4), (4, 4)]  # two stretches and two gaps, then all done


def test_counts_within_a_step_are_reported_now_and_then_and_always_at_the_end(monkeypatch):
    from app.pipeline import run as run_module

    now = [0.0]
    monkeypatch.setattr(run_module.time, "monotonic", lambda: now[0])
    reports = []
    counted = run_module._counter(lambda **event: reports.append(event), "transcribe", "mic")
    for done in range(0, 11):
        counted(done, 10)
        now[0] += 0.2
    assert [r["done"] for r in reports] == [0, 3, 6, 9, 10]
    assert reports[0] == {"stage": "transcribe", "track": "mic", "done": 0, "of": 10}


def test_room_count_applies_to_the_board_room_microphone():
    assert speaker_hints("board-room", "mic", 5, ["A", "B"], "A") == {"num_speakers": 5}


def test_attendee_names_bound_the_remote_speakers_without_the_owner():
    assert speaker_hints("own-laptop", "system", None, ["Alex", "Priya", "Tom", "Mei"], "Alex") == {"max_speakers": 3}


def test_nothing_known_means_no_hint():
    assert speaker_hints("board-room", "mic", None, [], None) == {}
    assert speaker_hints("own-laptop", "system", None, [], None) == {}


def test_count_on_a_call_is_the_other_people_and_applies_to_the_computer_sound():
    assert speaker_hints("own-laptop", "system", 3, [], "Alex") == {"num_speakers": 3}
    # In the board room the count is the room; remote attendees on the other track are not counted.
    assert speaker_hints("board-room", "system", 5, [], None) == {}


def test_a_track_known_to_hold_one_person_is_not_separated():
    assert one_speaker(speaker_hints("own-laptop", "system", 1, [], "Alex"))
    assert one_speaker(speaker_hints("own-laptop", "system", None, ["Alex", "Priya"], "Alex"))
    assert not one_speaker(speaker_hints("own-laptop", "system", None, [], "Alex"))
    assert not one_speaker(speaker_hints("board-room", "mic", 5, [], None))


def test_flags_are_written_with_each_turn():
    turns = [
        Turn(1.0, 2.0, "SPEAKER_00", "mic", [Word("Hi.", 1.0, 2.0, 0.4)], ["low-confidence", "crosstalk"]),
        Turn(3.0, 4.0, "SPEAKER_01", "mic", [Word("Hello.", 3.0, 4.0, 0.9)]),
    ]
    assert [t["flags"] for t in _transcript(turns)["turns"]] == [["low-confidence", "crosstalk"], []]


def test_speakers_are_numbered_in_speaking_order_and_text_export_matches():
    turns = [
        Turn(1.0, 3.0, "OWNER", "mic", [Word("Morning", 1.0, 1.5), Word("everyone.", 1.5, 3.0)]),
        Turn(3700.0, 3715.0, "SPEAKER_01", "system", [Word("Yes.", 3700.0, 3715.0)]),
        Turn(3720.0, 3721.0, "SPEAKER_00", "system", [Word("Hi.", 3720.0, 3721.0)]),
    ]
    transcript = _transcript(turns, "Alex")

    assert [(s["id"], s["track"], s["name"], s["auto_named"]) for s in transcript["speakers"]] == [
        ("S1", "mic", "Alex", True),
        ("S2", "system", None, False),
        ("S3", "system", None, False),
    ]
    assert transcript["speakers"][1]["clip"] == {"start": 3700.0, "end": 3708.0}
    assert render_txt(transcript) == (
        "[00:00:01] Alex: Morning everyone.\n[01:01:40] Speaker 1: Yes.\n[01:02:00] Speaker 2: Hi.\n"
    )


def test_a_voice_is_compared_with_the_invited_people_first():
    turns = [Turn(0.0, 9.0, "SPEAKER_00", "system", [Word("Hello.", 0.0, 9.0)])]
    prints = {"system": {"SPEAKER_00": SpeakerPrint(np.array([1.0, 0.0], dtype="float32"), 9.0)}}
    # Priya was invited; Dana, who was not, sounds nearly as close.
    known = [_Known(7, "Priya", [0.96, 0.28]), _Known(8, "Dana", [0.9, 0.436])]
    ids = number_speakers(turns)
    unsure = _speakers(turns, ids, prints, known, None, None, 0.7, 0.15)
    assert unsure[0]["name"] is None
    named = _speakers(turns, ids, prints, known, None, None, 0.7, 0.15, {7})
    assert (named[0]["name"], named[0]["auto_named"]) == ("Priya", True)
    assert named[0]["match"] == {"score": 0.96, "next": None, "invited": True}


def test_the_owner_is_left_out_of_the_attendees_however_their_name_is_typed():
    assert speaker_hints("own-laptop", "system", None, ["alex  smith", "Priya"], "Alex Smith") == {"max_speakers": 1}
    assert one_speaker(speaker_hints("own-laptop", "system", None, ["ALEX", "Priya"], "Alex"))


def test_a_track_with_one_speaker_gets_a_voiceprint_from_all_its_turns(monkeypatch):
    from app.pipeline import run as run_module

    asked = []
    monkeypatch.setattr(run_module, "speaker_print", lambda embedder, samples, spans: asked.append(spans) or SpeakerPrint(np.ones(2), 9.0))
    one = [Turn(0.0, 2.0, "SPEAKER_00", "mic", [Word("Hi.", 0.0, 2.0)]), Turn(3.0, 9.0, "SPEAKER_00", "mic", [Word("Yes.", 3.0, 9.0)])]
    assert list(run_module._one_voice_print(None, np.zeros(10), one)) == ["SPEAKER_00"]
    assert asked == [[(0.0, 2.0), (3.0, 9.0)]]

    # A separated track none of whose speakers got a print: one print of all of it would mix two voices.
    two = [one[0], Turn(3.0, 9.0, "SPEAKER_01", "mic", [Word("Yes.", 3.0, 9.0)])]
    assert run_module._one_voice_print(None, np.zeros(10), two) == {}
    assert run_module._one_voice_print(None, np.zeros(10), []) == {}
    assert len(asked) == 1


def _meeting_folder(tmp_path, mic: bool = True):
    import json

    import soundfile as sf

    (tmp_path / "meeting.json").write_text(json.dumps({"mode": "own-laptop", "attendee_names": []}), encoding="utf-8")
    if mic:
        sf.write(tmp_path / "mic.flac", np.zeros(MODEL_SAMPLE_RATE, dtype=np.float32), MODEL_SAMPLE_RATE, format="FLAC")
    else:
        (tmp_path / "mic.flac").write_bytes(b"")
    (tmp_path / "system.flac").write_bytes(b"")  # a recording that never got going: no FLAC heading at all
    return tmp_path


def test_a_track_that_cannot_be_read_is_skipped_and_the_rest_still_processed(tmp_path):
    from app.pipeline import transcribe
    from app.pipeline.run import Loaded, run

    loaded = Loaded(
        nemotron=object(), embedder=object(), detector=object(), transcriber=object(), engine=transcribe.DEFAULT_ENGINE, recorded={}
    )
    transcript = run(_meeting_folder(tmp_path), models_dir=tmp_path, loaded=loaded)

    tracks = transcript["meta"]["tracks"]
    assert tracks["system"]["status"] == "unreadable" and tracks["system"]["error"]
    assert tracks["mic"]["status"] == "silent"
    assert (tmp_path / "transcript.json").is_file()
    # The live worker's models are let go of once used, so the memory goes back as the run goes on.
    assert (loaded.nemotron, loaded.embedder, loaded.detector, loaded.transcriber, loaded.recorded) == (None,) * 5


def test_a_meeting_with_no_track_that_can_be_read_says_so(tmp_path):
    import pytest

    from app.pipeline.run import PipelineError, run

    with pytest.raises(PipelineError, match="could not be read .mic.flac and system.flac"):
        run(_meeting_folder(tmp_path, mic=False), models_dir=tmp_path)


def test_work_queued_beside_the_main_steps_is_dropped_when_the_run_fails(tmp_path, monkeypatch):
    import pytest

    from app.pipeline import run as run_module

    stopped = []

    class Pool:
        def shutdown(self, wait=True, cancel_futures=False):
            stopped.append((wait, cancel_futures))

    def fails(pools, *args):
        pools.append(Pool())
        raise run_module.PipelineError("the speaker model failed")

    monkeypatch.setattr(run_module, "_run", fails)
    with pytest.raises(run_module.PipelineError):
        run_module.run(tmp_path)
    assert stopped == [(False, True)]  # not waited for, and what had not started is cancelled