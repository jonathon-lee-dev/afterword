"""Word export: one paragraph per turn, the same lines as the text export (F9)."""

from pathlib import Path

from .txt import export_lines


def write_docx(transcript: dict, path: Path) -> None:
    from docx import Document

    document = Document()
    for label, words in export_lines(transcript):
        paragraph = document.add_paragraph()
        paragraph.add_run(label).bold = True
        paragraph.add_run(f" {words}")
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
