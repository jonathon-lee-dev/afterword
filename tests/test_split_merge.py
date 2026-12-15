"""Splitting a transcript line and merging two voices, in the transcript view."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QPushButton  # noqa: E402

from app.store.db import Database  # noqa: E402
from app.ui import transcript_view as transcript_module  # noqa: E402
from app.ui.split_dialog import SplitDialog, words_before  # noqa: E402
from app.ui.transcript_view import TranscriptView  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _turn(start, speaker, text, track="system"):
    words = [{"w": w, "start": start + i, "end": start + i + 1, "conf": 0.9} for i, w in enumerate(text.split())]
    return {"start": start, "end": start + len(words), "speaker": speaker, "track": track, "text": text, "flags": [], "words": words}


def _speaker(sid, track, name=None, seconds=20.0):
    return {"id": sid, "track": track, "person_id": None, "name": name, "auto_named": False,
            "clip": {"start": 0.0, "end": 8.0}, "voice_seconds": seconds, "flags": []}


@pytest.fixture
def view(qapp, tmp_path):
    db = Database(tmp_path / "app.db")
    db.set_owner("Alex")
    folder = tmp_path / "meeting"
    folder.mkdir()
    transcript = {
        "meta": {"mode": "board-room", "low_confidence_below": 0.7},
        "speakers": [_speaker("S1", "mic"), _speaker("S2", "mic", seconds=4.0), _speaker("S3", "system")],
        "turns": [
            _turn(0, "S1", "Morning everyone, shall we start? Yes let's.", track="mic"),
            _turn(9, "S2", "Fine.", track="mic"),
            _turn(12, "S3", "Can you hear me?"),
        ],
    }
    (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
    (folder / "meeting.json").write_text(json.dumps({"mode": "board-room"}), encoding="utf-8")
    np.savez(folder / "embeddings.npz", S1=np.full(4, 1, "float32"), S2=np.full(4, 2, "float32"), S3=np.full(4, 3, "float32"))
    page = TranscriptView(db)
    page.open(str(folder))
    yield page
    db.close()


class _Picked:
    """Stands in for the split window: the person picked `at` words for the first part, or cancelled."""

    def __init__(self, at):
        self.picked = at

    def __call__(self, text, parent=None):
        self.text = text
        return self

    @property
    def at(self):
        return self.picked

    def exec(self):
        return self.picked is not None


# The split window


def test_the_split_point_is_the_word_the_cursor_is_in_or_before():
    text = "Shall we start? Yes let's."
    # Before "Shall", just after it, before "we", just after it, after "start?", before "Yes", at the end.
    assert [words_before(text, position) for position in (0, 5, 6, 8, 15, 16, len(text))] == [0, 1, 1, 2, 3, 3, 5]
    assert words_before(text, 2) == 0  # inside "Shall": it goes to the second part


def test_the_split_window_previews_both_parts_and_splits_only_between_words(qapp):
    dialog = SplitDialog("Morning everyone, shall we start? Yes let's.")
    assert dialog.at == 3 and dialog.split_button.isEnabled()  # it opens half-way, at the start of a word
    assert dialog.first.text() == "First part: Morning everyone, shall"
    assert dialog.second.text() == "Second part: we start? Yes let's."
    dialog.place_before(5)
    assert dialog.second.text() == "Second part: Yes let's."
    dialog.place_before(0)
    assert not dialog.split_button.isEnabled() and dialog.second.isHidden()
    dialog.place_before(7)  # after the last word
    assert not dialog.split_button.isEnabled()


def test_enter_splits_in_the_split_window(qapp):
    dialog = SplitDialog("Fine thanks.")
    dialog.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert dialog.result() == 1 and dialog.at == 1


def test_the_split_window_shows_a_line_as_plain_text(qapp):
    dialog = SplitDialog("Say <b>hello</b> to Priya")
    assert dialog.first.textFormat() == Qt.TextFormat.PlainText and "<b>hello</b>" in dialog.second.text() + dialog.first.text()


# In the transcript


def test_split_line_cuts_the_selected_line_and_selects_the_second_part(view, monkeypatch):
    picked = _Picked(5)
    monkeypatch.setattr(transcript_module, "SplitDialog", picked)
    view.select_row(0)
    assert view._buttons["split"].isEnabled()
    view._buttons["split"].click()
    assert picked.text == "Morning everyone, shall we start? Yes let's."
    assert [turn["text"] for turn in view.transcript.turns[:2]] == ["Morning everyone, shall we start?", "Yes let's."]
    assert view.current_row() == 1 and view._table.rowCount() == 4


def test_cancelling_the_split_window_changes_nothing(view, monkeypatch):
    monkeypatch.setattr(transcript_module, "SplitDialog", _Picked(None))
    view.select_row(0)
    view.split_line()
    assert len(view.transcript.turns) == 3


def test_a_one_word_line_cannot_be_split(view):
    view.select_row(1)  # "Fine."
    assert not view._buttons["split"].isEnabled()
    view.select_row(2)
    assert view._buttons["split"].isEnabled()


def _same_buttons(view):
    return [button for button in view.findChildren(QPushButton) if button.text() == "Same person as…" and button.isVisibleTo(view)]


def test_same_person_as_merges_two_voices_from_the_naming_panel(view, monkeypatch):
    asked = []

    def pick(parent, title, label, items, current, editable):
        asked.append((title, items))
        return items[0], True

    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(pick))
    view.merge_speaker("S2")
    assert asked == [("Same person as Speaker 2", ["Speaker 1"])]  # only the other voice on the room microphone
    transcript = view.transcript
    assert [s["id"] for s in transcript.speakers] == ["S1", "S3"]  # S1 had more speech, so it is kept
    assert [turn["speaker"] for turn in transcript.turns] == ["S1", "S1", "S3"]
    assert len(_same_buttons(view)) == 2  # a card for each voice still speaking


def test_a_voice_alone_on_its_track_has_no_one_to_merge_with(view):
    # The two voices on the room microphone, then the one on the computer's sound.
    assert [button.isEnabled() for button in _same_buttons(view)] == [True, True, False]


def test_cancelling_same_person_as_changes_nothing(view, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a: ("", False)))
    view.merge_speaker("S2")
    assert len(view.transcript.speakers) == 3
