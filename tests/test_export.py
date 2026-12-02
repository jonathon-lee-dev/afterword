from docx import Document

from app.export.docx import write_docx
from app.export.txt import header_lines, render_txt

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
