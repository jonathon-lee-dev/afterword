"""Word export: the heading, then one paragraph per turn, the same lines as the text export (F9)."""

from pathlib import Path

from .txt import export_lines


def write_docx(transcript: dict, path: Path, header: list[str] | tuple[str, ...] = ()) -> None:
    """The first heading line is the document's heading; the rest (date, length) are plain lines under it."""
    from docx import Document

    document = Document()
    if header:
        document.add_heading(header[0], level=1)
        for line in header[1:]:
            document.add_paragraph(line)
        document.add_paragraph()
    for label, words in export_lines(transcript):
        paragraph = document.add_paragraph()
        paragraph.add_run(label).bold = True
        paragraph.add_run(f" {words}")
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
