"""Draw the app's windows from a made-up meeting and write the pictures in docs/images. Run again after changing the look.

    python scripts/make_shots.py [--check folder]

Nothing is recorded or processed: the microphone, the computer sound and the pipeline are
stand-ins, and the meeting, its people and its words are invented. The app keeps its data in a
temporary folder for the run, so your own meetings are never touched or shown.
--check also draws both looks at several window sizes, the live recording and the processing
panel, and the settings dialog, to that folder, for checking a change everywhere at once.
"""

import argparse
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # draw without opening a window

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog  # noqa: E402

from app.capture import Device  # noqa: E402
from app.ui import meeting_list  # noqa: E402
from app.ui import record_view as record_module  # noqa: E402
from app.ui import theme  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.settings_dialog import SettingsDialog  # noqa: E402

DOCS_IMAGES = ROOT / "docs" / "images"
# The day the pictures are "taken": the Monday of the made-up meetings' last week, so the list's groups
# ("This week", "Last week") read the same whenever the pictures are drawn again.
TODAY = date(2026, 11, 30)


class _FakeSource:
    """Stands in for the microphone and the computer sound: a steady low hum, and no device opened."""

    def __init__(self, device_name=None):
        self.device_name, self.sample_rate = device_name or "Default device", 48_000

    def start(self, on_audio):
        on_audio(np.full(4800, 0.1, dtype=np.float32))

    def stop(self):
        pass


class _FakeLive:
    """Stands in for the live worker, so the recording picture has live notes: it makes none itself."""

    running = True

    def start(self, rates):
        return True

    def tap(self, track):
        return lambda frames: None

    def use_standby(self, standby):
        pass

    def recording_stopped(self):
        pass

    def finish(self, db_path):
        return False

    def close(self):
        pass

    def wait(self):
        pass


class _FakeSystem:
    SystemSource = _FakeSource

    @staticmethod
    def output_devices():
        return [Device("Headphones (USB Audio Device)", True), Device("Speakers (Realtek Audio)", False)]


def _stand_ins() -> None:
    record_module.input_devices = lambda: [Device("Headset (USB Audio Device)", True), Device("Microphone Array (Realtek Audio)", False)]
    record_module.system_capture = _FakeSystem
    record_module.MicSource = _FakeSource
    record_module.live_feed = lambda db, folder, mode, engine: _FakeLive()
    meeting_list.today = lambda: TODAY
    QInputDialog.getText = staticmethod(lambda *a, **k: ("3", True))  # any question asking for text


def _meeting_folder(data: Path, owner_id: int) -> Path:
    """A finished meeting with a line of each kind to check: a doubted speaker, talking over, an unsure word."""

    def turn(start, speaker, text, flags=(), suggested=None, track="system", conf=0.9, low=()):
        words = [{"w": w, "start": start + i, "end": start + i + 1, "conf": 0.3 if w.strip(".,?") in low else conf}
                 for i, w in enumerate(text.split())]
        row = {"start": start, "end": start + len(words), "speaker": speaker, "track": track, "text": text,
               "flags": list(flags), "words": words}
        if suggested:
            row["suggested_speaker"] = suggested
        return row

    def speaker(sid, track, name=None, person_id=None, auto=False, flags=()):
        return {"id": sid, "track": track, "person_id": person_id, "name": name, "auto_named": auto,
                "clip": {"start": 0.0, "end": 8.0}, "voice_seconds": 20.0, "flags": list(flags)}

    folder = data / "meetings" / "2026-11-27_093000"
    folder.mkdir(parents=True)
    transcript = {
        "meta": {"mode": "own-laptop", "low_confidence_below": 0.7},
        "speakers": [speaker("S1", "mic", "Alex Chen", owner_id), speaker("S2", "system", "Priya Nair", auto=True),
                     speaker("S3", "system", "Sam Okafor"), speaker("S4", "system", flags=["same-person"])],
        "turns": [
            turn(4, "S1", "Thanks for joining, everyone. Let's start with the venue for the March forum.", track="mic"),
            turn(12, "S2", "The community hall has confirmed the booking, but we still need the insurance certificate by Friday."),
            turn(27, "S4", "I can chase that. Who signs off on the catering budget?", flags=["speaker-doubt"], suggested="S3"),
            turn(35, "S2", "That would be the treasurer. I think it was approved at the last", flags=["crosstalk"]),
            turn(38, "S3", "Sorry, yes, it was approved. Up to four thousand.", flags=["crosstalk"]),
            turn(49, "S1", "Great. Can we get the Kaleido flyers translated before the mail-out?", flags=["low-confidence"],
                 track="mic", low=("Kaleido",)),
            turn(62, "S3", "Two languages are done. The third is with the volunteer translators."),
            turn(75, "S2", "I'll send the room layout tonight so we can confirm numbers."),
            turn(84, "S1", "Perfect. Next item is the volunteer roster.", track="mic"),
            turn(91, "S4", "We are four people short for the Saturday.", flags=["speaker-doubt"]),
            turn(98, "S3", "I can ask the youth group. They offered last time."),
        ],
    }
    (folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
    meeting = {"mode": "own-laptop", "duration": 2880, "attendee_names": ["Priya Nair", "Sam Okafor", "Mei Tanaka"]}
    (folder / "meeting.json").write_text(json.dumps(meeting), encoding="utf-8")
    np.savez(folder / "embeddings.npz", **{s: np.full(4, i + 1, "float32") for i, s in enumerate(("S1", "S2", "S3", "S4"))})
    return folder


def _windows_fonts() -> None:
    """Drawn off screen, Qt sees none of the computer's fonts: load Windows' Segoe UI, so the pictures show
    the typeface the app has on Windows rather than Inter, which it falls back to without it."""
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name in ("SegUIVar.ttf", "segoeui.ttf", "seguisb.ttf", "segoeuib.ttf", "seguisym.ttf"):
        if (fonts / name).exists():
            QFontDatabase.addApplicationFont(str(fonts / name))


def _settle(application: QApplication) -> None:
    for _ in range(4):  # layouts settle over a few passes: the column widths, then the row heights
        application.processEvents()


def _shot(application, widget, path: Path, width: int, height: int) -> None:
    widget.resize(width, height)
    focused = application.focusWidget()
    if focused is not None:
        focused.clearFocus()  # no keyboard-focus outline on whichever button happened to have it
    _settle(application)
    widget.grab().save(str(path))
    print(path)


def _recording(window, on: bool) -> None:
    """The record screen mid-meeting: a running clock and meters with some movement in them."""
    view = window.record_view
    if on and not view.is_recording:
        view.start(detected=True)
        view._timer.stop()
        rng = np.random.default_rng(3)
        _live_notes(view, rng)
        for i in range(56):
            view._meters["mic"].setValue(int(8 + 44 * rng.random() * (0.5 + 0.5 * np.sin(i / 4))))
            view._meters["system"].setValue(int(6 + 40 * rng.random() * (0.5 + 0.5 * np.cos(i / 5))))
        view._clock.setText("0:12:34")
        view._status.setText("Stops by itself when the Teams meeting ends.")
    elif not on and view.is_recording:
        view.stop()


def _live_notes(view, rng) -> None:
    """A few minutes of made-up live notes, the last words just said by a voice not told apart yet."""
    from app.pipeline import pieces
    from app.pipeline.types import Turn, Word

    def turn(start, speaker, track, text):
        words = [Word(word, start + i * 0.4, start + i * 0.4 + 0.35) for i, word in enumerate(text.split())]
        return Turn(start, words[-1].end, speaker, track, words)

    pieces.save_draft(view._folder, [
        turn(727.0, "OWNER", "mic", "Okay, let's get started. Thanks everyone for joining."),
        turn(731.0, "SPEAKER_01", "system", "First item is last month's figures. Enrolments are up about four per cent."),
        turn(737.0, "SPEAKER_02", "system", "Do we know how much of that came from the new outreach program?"),
        turn(742.0, "SPEAKER_01", "system", "Roughly half, from what the team has told me."),
        turn(746.0, "OWNER", "mic", "Great. Can we put the building works on the agenda for next quarter?"),
        turn(751.0, "", "system", "Yes, I'll check the quotes with facilities and"),
    ])  # fmt: skip
    view._recorder.elapsed = lambda: 754.0
    view._refresh_notes()
    view.notes.set_live(True)
    view.notes._fade.stop()
    view.notes._fade_from = None
    view.notes._paint_from(0)  # the words as they look once faded in
    for _ in range(12):
        view._tick()
        view._people.set_speaking("?", int(20 + 30 * rng.random()))


def draw_docs(application, window, folder: Path) -> None:
    """The two pictures in docs/INSTALL.md: the light look, at a common laptop size, nothing being processed."""
    window.set_theme(theme.LIGHT)
    window.show_record()
    _shot(application, window, DOCS_IMAGES / "record.png", 1280, 800)
    window.open_transcript(str(folder))
    window.transcript_view.select_row(2)  # the doubted line, with its two answers
    _shot(application, window, DOCS_IMAGES / "transcript.png", 1280, 800)


def draw_check(application, window, folder: Path, out: Path) -> None:
    """Both looks at several sizes, down to a narrow phone-like width and a short laptop screen, plus the settings dialog."""
    out.mkdir(parents=True, exist_ok=True)
    panel = window.processing_view  # as it looks part way through a run
    panel._title.setText("Mon 30 Nov 2026, 14:00")
    panel._stage.setText("Working out who spoke when (the longest step)…")
    panel._elapsed.setText("Working for 6 min 12 s. Expect about 25 minutes in total.")
    panel.set_waiting(["Thu 26 Nov 2026, 16:15"])
    panel.show()

    for look in (theme.DARK, theme.LIGHT):
        window.set_theme(look)
        window.show_record()
        _shot(application, window, out / f"{look}-record-ready-1200x760.png", 1200, 760)
        _recording(window, True)
        for size in ((1200, 760), (1024, 600), (420, 780)):
            _shot(application, window, out / f"{look}-record-live-{size[0]}x{size[1]}.png", *size)
        window.open_transcript(str(folder))
        window.transcript_view.select_row(2)
        # (853, 493) is a 1280 x 800 laptop at 150% text size: short, so the stacked transcript must still show lines.
        for size in ((1200, 760), (1366, 768), (900, 700), (853, 493), (420, 780)):
            _shot(application, window, out / f"{look}-transcript-{size[0]}x{size[1]}.png", *size)
        window.show_sidebar()
        _shot(application, window, out / f"{look}-sidebar-420x780.png", 420, 780)
        window.show_record()
        _recording(window, False)
        # The meetings list with one meeting's summary, a week picked in the calendar (its chip has a close
        # icon), and the People page: with the pages above, every page of the app in each look.
        window.show_meetings()
        window.open_preview(str(folder))
        window.show_dates((date(2026, 11, 23), date(2026, 11, 29)))
        _shot(application, window, out / f"{look}-meetings-summary-1366x768.png", 1366, 768)
        window.show_dates(None)
        window.show_people()
        _shot(application, window, out / f"{look}-people-1366x768.png", 1366, 768)
        window.show_record()
    panel.hide()

    # Each settings page, and the narrow window, where a drop-down stands in for the list of pages.
    # A new dialog for each look, as its list's icons are drawn in the look's colours when it opens.
    for look in (theme.LIGHT, theme.DARK):
        window.set_theme(look)
        dialog = SettingsDialog(window.db, window)
        dialog.show()
        for page in range(dialog._stack.count()):
            dialog._show_page(page)
            _shot(application, dialog, out / f"{look}-settings-{page + 1}.png", 800, 680)
        _shot(application, dialog, out / f"{look}-settings-narrow-400x700.png", 400, 700)
        dialog.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", type=Path, help="also draw every look and size to this folder")
    arguments = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="afterword-shots-", ignore_cleanup_errors=True) as temporary:
        data = Path(temporary)
        os.environ["AFTERWORD_DATA"] = str(data)  # the app's database, settings and meetings, for this run only
        _stand_ins()
        application = QApplication(sys.argv)
        _windows_fonts()
        window = MainWindow()
        window.db.set_owner("Alex Chen")
        folder = _meeting_folder(data, window.db.owner().id)
        for name, when, mode, status in (
            ("2026-11-23_133000", "2026-11-23T13:30:00+11:00", "board-room", "done"),
            ("2026-11-25_110000", "2026-11-25T11:00:00+11:00", "own-laptop", "failed"),
            ("2026-11-26_161500", "2026-11-26T16:15:00+11:00", "board-room", "recorded"),
            ("2026-11-27_093000", "2026-11-27T09:30:00+11:00", "own-laptop", "done"),
            ("2026-11-30_140000", "2026-11-30T14:00:00+11:00", "board-room", "processing"),
        ):
            window.db.add_meeting(data / "meetings" / name, when, mode, status)
        window.refresh_meetings()  # the list was drawn when the window opened, before these were added
        window.process = lambda folder: None  # never start the real pipeline
        window.show()

        draw_docs(application, window, folder)  # first: the check set records, which adds meetings to the list
        if arguments.check:
            draw_check(application, window, folder, arguments.check)
        window.close()
        window.db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
