import pytest
from docx import Document

from app.export.docx import write_docx
from app.export.txt import header_lines, render_txt
from app.pipeline import run as run_module
from app.store.paths import EXPORT_DIR, EXPORT_TXT

TRANSCRIPT = {
    "speakers": [{"id": "S1", "name": "Alex"}, {"id": "S2", "name": None}],
    "turns": [
        {"start": 1.2, "speaker": "S1", "text": "Morning everyone."},
        {"start": 3725.0, "speaker": "S2", "text": "Yes, loud and clear."},
    ],
}


def test_text_export_has_one_line_per_turn():
    assert render_txt(TRANSCRIPT) == "[00:00:01] Alex: Morning everyone.\n[01:02:05] Speaker 1: Yes, loud and clear.\n"


def test_word_export_matches_the_text_export_line_for_line(tmp_path):
    path = tmp_path / "export" / "transcript.docx"
    write_docx(TRANSCRIPT, path)
    paragraphs = [p.text for p in Document(str(path)).paragraphs]
    assert paragraphs == render_txt(TRANSCRIPT).splitlines()


def test_the_heading_says_when_the_meeting_was_and_how_long_it_lasted(tmp_path):
    meeting = {"started_at": "2026-12-01T10:00:00+10:00", "duration": 3900.4}
    header = header_lines(meeting, TRANSCRIPT)
    assert header == ["Meeting transcript", "Date: Tuesday 1 December 2026, 10:00", "Length: 1 hour 5 minutes",
                      "Speakers: Alex, Speaker 1"]
    assert render_txt(TRANSCRIPT, header).startswith(
        "Meeting transcript\nDate: Tuesday 1 December 2026, 10:00\nLength: 1 hour 5 minutes\n"
        "Speakers: Alex, Speaker 1\n\n[00:00:01] Alex:")

    # The Word file has the same lines, the title as its heading.
    path = tmp_path / "transcript.docx"
    write_docx(TRANSCRIPT, path, header)
    document = Document(str(path))
    assert [p.text for p in document.paragraphs] == render_txt(TRANSCRIPT, header).splitlines()
    assert document.paragraphs[0].style.name == "Heading 1"

    # No start written down: the folder's name gives it. No length: it runs to the last line said.
    folder = tmp_path / "2026-11-30_141500"
    said = {"speakers": [{"id": "S1", "name": "Helen"}],
            "turns": [{"speaker": "S1", "end": 700.0}, {"speaker": "S1", "end": 1500.0}]}
    assert header_lines({}, said, folder) == [
        "Meeting transcript", "Date: Monday 30 November 2026, 14:15", "Length: 25 minutes", "Speakers: Helen"]
    assert header_lines({}, {"speakers": [], "turns": []}) == ["Meeting transcript"]


def test_characters_word_cannot_hold_do_not_stop_the_export(tmp_path):
    """A name pasted from elsewhere can carry a vertical tab or a form feed; python-docx refuses those."""
    odd = {"speakers": [{"id": "S1", "name": "Priya\x0bNair"}], "turns": [{"start": 0.0, "speaker": "S1", "text": "Hello\x0cthere"}]}
    path = tmp_path / "transcript.docx"
    write_docx(odd, path, ["Meeting transcript", "Speakers: Priya\x0bNair"])
    assert [p.text for p in Document(str(path)).paragraphs][-1] == "[00:00:00] Priya Nair: Hello there"


def test_a_copy_that_cannot_be_written_does_not_fail_the_meeting(tmp_path, monkeypatch, capsys):
    """The old Word copy is open in Word, which locks it: the text copy is still written, and nothing is raised."""

    def locked(transcript, path, header):
        raise PermissionError(13, "The file is open in another program", str(path))

    monkeypatch.setattr(run_module, "write_docx", locked)
    run_module.write_exports(TRANSCRIPT, {"duration": 3730.0}, tmp_path)
    assert (tmp_path / EXPORT_DIR / EXPORT_TXT).read_text(encoding="utf-8").endswith("Yes, loud and clear.\n")
    assert "transcript itself is saved" in capsys.readouterr().err


def test_a_second_meeting_in_the_same_second_still_reads_its_date_from_its_folder(tmp_path):
    """A recording started in the same second as the one before is in 2026-11-30_141500-2 (new_meeting_folder)."""
    from app.store.paths import meeting_folder_time

    said = {"speakers": [{"id": "S1", "name": "Helen"}], "turns": [{"speaker": "S1", "end": 60.0}]}
    assert header_lines({}, said, tmp_path / "2026-11-30_141500-2")[1] == "Date: Monday 30 November 2026, 14:15"
    assert meeting_folder_time("2026-11-30_141500").minute == 15
    with pytest.raises(ValueError):
        meeting_folder_time("2026-11-30")
