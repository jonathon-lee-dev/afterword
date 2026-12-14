import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.store.db import Meeting  # noqa: E402
from app.ui import theme  # noqa: E402
from app.ui.badges import ICONS, WASH, badge_height, badge_width, draw_badge, tint  # noqa: E402
from app.ui.main_window import (  # noqa: E402
    STATUS_HINTS,
    STATUS_ICONS,
    STATUS_INKS,
    STATUS_TEXT,
    meeting_label,
    meeting_status,
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _meeting(status):
    return Meeting(1, "C:/meetings/2026-12-01_093000", "2026-12-01T09:30:00+11:00", "own-laptop", status)


def _font(qapp):
    font = QFont(qapp.font())
    font.setWeight(QFont.Weight.DemiBold)
    return font


def test_every_status_has_words_a_colour_an_icon_and_a_hint():
    assert set(STATUS_TEXT) == set(STATUS_INKS) == set(STATUS_ICONS) == set(STATUS_HINTS)
    assert all(STATUS_TEXT.values())  # a processed meeting has a badge too
    assert set(STATUS_ICONS.values()) <= set(ICONS)


def test_states_that_need_telling_apart_have_different_icons():
    # Waiting and processing share a colour; failed and interrupted ask for the same thing.
    shapes = {status: STATUS_ICONS[status] for status in ("recording", "waiting", "recorded", "processing", "done", "failed", "server-wait")}
    assert len(set(shapes.values())) == len(shapes)


@pytest.mark.parametrize("look", [theme.LIGHT, theme.DARK])
def test_finished_is_a_different_colour_from_still_going(qapp, look):
    theme.apply(qapp, look)
    done = theme.colour(STATUS_INKS["done"]).rgb()
    assert done not in {theme.colour(STATUS_INKS[s]).rgb() for s in ("waiting", "processing", "recording", "failed")}


def test_a_processed_meeting_says_so():
    assert meeting_status(_meeting("done")) == "done"
    assert meeting_label(_meeting("done"), "done") == "Tue 01 Dec 2026, 09:30\nOwn device · processed"


def test_a_meeting_in_line_is_waiting_even_when_it_was_processed_before():
    assert meeting_status(_meeting("recorded"), queued=True) == "waiting"
    assert meeting_status(_meeting("done"), queued=True) == "waiting"
    assert meeting_status(_meeting("recording"), queued=True, recording=True) == "recording"


def test_a_recording_or_run_cut_short_by_the_app_closing_is_interrupted():
    assert meeting_status(_meeting("recording"), recording=False) == "interrupted"
    assert meeting_status(_meeting("processing"), processing=False) == "interrupted"
    assert meeting_status(_meeting("recording"), recording=True) == "recording"
    assert meeting_status(_meeting("processing"), processing=True) == "processing"
    assert meeting_status(_meeting("failed"), recording=False, processing=False) == "failed"


@pytest.mark.parametrize("look", [theme.LIGHT, theme.DARK])
def test_a_badge_is_a_soft_fill_of_its_colour_with_no_edge(qapp, look):
    theme.apply(qapp, look)
    panel, ink = theme.colour("panel"), theme.colour(STATUS_INKS["done"])
    image = QImage(200, 40, QImage.Format.Format_ARGB32)
    image.fill(panel)
    painter = QPainter(image)
    box = draw_badge(painter, 10, 10, "Processed", _font(qapp), STATUS_INKS["done"], "check")
    painter.end()

    assert box.width() == badge_width("Processed", _font(qapp), "check") and box.height() == badge_height(_font(qapp))
    wash = tint(panel, ink, WASH).rgb()
    assert QColor(image.pixel(int(box.right() - 3), int(box.center().y()))).rgb() == wash
    # The fill runs right to its top edge, on whole pixels, with no line of another colour around it.
    assert QColor(image.pixel(int(box.center().x()), int(box.top()))).rgb() == wash
    assert QColor(image.pixel(int(box.center().x()), int(box.top()) - 1)).rgb() == panel.rgb()


@pytest.mark.parametrize("look", [theme.LIGHT, theme.DARK])
def test_the_transcript_flags_have_their_own_icons_and_draw(qapp, look):
    theme.apply(qapp, look)
    font = _font(qapp)
    image = QImage(300, 120, QImage.Format.Format_ARGB32)
    image.fill(theme.colour("panel"))
    painter = QPainter(image)
    drawn = []
    for row, (ink, wash, icon) in enumerate((("doubt_ink", "doubt_bg", "user"), ("cross_ink", "cross_bg", "people"), ("unsure_ink", "unsure_bg", "help"))):
        assert icon in ICONS
        drawn.append((draw_badge(painter, 10, 10 + 36 * row, "Talked over", font, ink, icon, wash=wash), wash))
    painter.end()
    for box, wash in drawn:
        assert QColor(image.pixel(int(box.right() - 3), int(box.center().y()))).rgb() == theme.colour(wash).rgb()


def test_the_icon_is_optional_and_takes_its_own_room(qapp):
    font = _font(qapp)
    assert badge_width("Speaker doubt", font, "alert") > badge_width("Speaker doubt", font) > 0


@pytest.mark.parametrize("look", [theme.LIGHT, theme.DARK])
def test_every_meeting_badge_draws_and_stays_inside_the_room_given(qapp, look):
    theme.apply(qapp, look)
    font = _font(qapp)
    image = QImage(400, 40 * len(STATUS_TEXT), QImage.Format.Format_ARGB32)
    image.fill(theme.colour("panel"))
    painter = QPainter(image)
    for row, status in enumerate(STATUS_TEXT):
        args = (STATUS_TEXT[status], font, STATUS_INKS[status], STATUS_ICONS[status])
        whole = draw_badge(painter, 10, 10 + 40 * row, *args, phase=0.3)
        assert whole.width() == badge_width(STATUS_TEXT[status], font, STATUS_ICONS[status])
        squeezed = draw_badge(painter, 200, 10 + 40 * row, *args, max_right=260)
        assert squeezed.right() <= 260
    painter.end()
