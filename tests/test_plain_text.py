"""Text from outside the app is shown as it is, never read as HTML (app/ui/__init__.py): an invite's subject,
names from Teams, and what the AI service writes."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from app.ui import plain_tip
from app.ui.summary_dialog import show_markdown

SUBJECT = 'Budget <img src="file://attacker.example/share/x.png"> review'


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_a_label_shows_an_invite_subject_as_it_is(qapp):
    label = QLabel(f"Recording. Attendees from the calendar: {SUBJECT}.")
    assert label.textFormat() == Qt.TextFormat.PlainText
    assert "<img" in label.text()
    label.setTextFormat(Qt.TextFormat.RichText)  # the few that show HTML on purpose still can
    assert label.textFormat() == Qt.TextFormat.RichText


def test_message_boxes_show_names_as_they_are(qapp):
    box = QMessageBox(QMessageBox.Icon.Question, "Delete person", f"Delete {SUBJECT}?")
    assert box.textFormat() == Qt.TextFormat.PlainText
    seen = []

    def answer():
        shown = QApplication.activeModalWidget()
        seen.append(shown.textFormat())
        shown.button(QMessageBox.StandardButton.Yes).click()

    QTimer.singleShot(0, answer)
    assert QMessageBox.question(None, "Delete person", f"Delete {SUBJECT}?") == QMessageBox.StandardButton.Yes
    assert seen == [Qt.TextFormat.PlainText]


def test_a_tooltip_from_outside_is_escaped_with_its_line_breaks_kept():
    tip = plain_tip("Priya <b>Shah</b>\n3 voiceprints")
    assert "<b>" not in tip and "&lt;b&gt;Shah&lt;/b&gt;" in tip and "\n" in tip
    assert plain_tip("") == ""


def test_a_summary_keeps_its_formatting_but_no_links_pictures_or_html(qapp):
    document = QTextDocument()
    show_markdown(document, (
        "## Decisions\n\n"
        "- Read [the report](https://collector.example/?q=budget) by Friday\n"
        "- ![tracker](https://collector.example/pixel.png) <img src='file://attacker.example/s/x.png'>\n"
        "- See <https://collector.example/auto>\n"
    ))
    html = document.toHtml()
    assert "collector.example/?q" not in html and "pixel.png" not in html and "href" not in html
    assert "<img" not in html.replace("&lt;img", "")  # the HTML tag is shown as text, not drawn
    text = document.toPlainText()
    assert "Decisions" in text and "Read the report by Friday" in text
    assert "<img src='file://attacker.example/s/x.png'>" in text
