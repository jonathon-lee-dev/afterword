"""Word export: the heading, then one paragraph per turn, the same lines as the text export (F9)."""

import re
from pathlib import Path

from .txt import export_lines

# Characters Word's XML cannot hold. A name pasted from elsewhere, or taken from a calendar or Teams, can
# carry one (a vertical tab, a form feed), and python-docx refuses the whole document because of it.
_NOT_IN_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def xml_safe(text: str) -> str:
    return _NOT_IN_XML.sub(" ", text)


def write_docx(transcript: dict, path: Path, header: list[str] | tuple[str, ...] = ()) -> None:
    """The first heading line is the document's heading; the rest (date, length) are plain lines under it."""
    from docx import Document

    document = Document()
    if header:
        document.add_heading(xml_safe(header[0]), level=1)
        for line in header[1:]:
            document.add_paragraph(xml_safe(line))
        document.add_paragraph()
    for label, words in export_lines(transcript):
        paragraph = document.add_paragraph()
        paragraph.add_run(xml_safe(label)).bold = True
        paragraph.add_run(f" {xml_safe(words)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
