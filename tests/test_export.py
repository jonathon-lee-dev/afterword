from docx import Document

from app.export.docx import write_docx
from app.export.txt import render_txt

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
