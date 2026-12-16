"""Time how quickly the app's own window answers: the desktop stand-in for a web page's Lighthouse test.

    python scripts/ui_speed.py [data folder] [--profile file] [--rounds N]

Opens the main window on a copy of a data folder (your own by default; the copy goes in a temporary
folder and is deleted afterwards, so nothing of yours changes), then does what a person does: clicks
down the meetings list, opens each transcript, goes to People and back, opens Settings, switches the
look, types a search, and resizes the window. Nothing is recorded, processed or sent anywhere: the AI
service, the shared library and the Teams check are left off.

For each step it prints the longest freeze: the longest time the window could not have answered a
click or a key, measured by a timer that ticks every millisecond and noting the longest gap between
its ticks (the step, then drawing the window again, then any work it leaves for later). This is what
Lighthouse calls a long task. Under 50 ms reads as instant, 50-100 ms is just noticeable, over 100 ms
is lag. "done after" is how long until all the step's work, including work done in slices, was over.

--profile writes Python's profile of the steps, or with --steps of only some (read it with `python -m pstats file`).
"""

import argparse
import cProfile
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
STARTED = time.perf_counter()

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from app.ui.message_box import MessageBox  # noqa: E402  (the app's own question boxes)

LEFT_OUT = {"openai-key.bin", "afterword.lock"}  # never copied: the key, and the running app's lock
QUIET_MS = 250  # a step is over once nothing has kept the window busy for this long
LONGEST_MS = 20_000  # and is given up on after this


def _copy(data: Path, into: Path) -> Path:
    target = into / "data"
    shutil.copytree(data, target, ignore=lambda _dir, names: [n for n in names if n in LEFT_OUT or n.endswith(".bak")])
    # The list keeps each meeting's whole path: point the copy's at the copied folders, never the originals.
    db = sqlite3.connect(target / "app.db")
    with db:
        db.execute("UPDATE meetings SET folder = replace(folder, ?, ?)", (str(data), str(target)))
    db.close()
    return target


class Steps:
    """Runs each step from the event loop, as a click would, and notes how long the window stayed frozen."""

    def __init__(self, application: QApplication, profile: cProfile.Profile | None):
        self.application, self.profile = application, profile
        self.window = None
        self.freezes: dict[str, list[float]] = {}
        self.done: dict[str, list[float]] = {}

    def run(self, name: str, step) -> None:
        loop = QEventLoop()
        beat = QTimer()
        beat.setTimerType(Qt.TimerType.PreciseTimer)
        beat.setInterval(1)
        state = {"last": 0.0, "longest": 0.0, "busy_until": 0.0}
        started = time.perf_counter()

        def tick():
            now = time.perf_counter()
            gap = now - state["last"]
            state["last"] = now
            state["longest"] = max(state["longest"], gap)
            if gap > 0.008:  # something other than the ticks ran in between
                state["busy_until"] = now
            if now - state["busy_until"] > QUIET_MS / 1000 or now - started > LONGEST_MS / 1000:
                loop.quit()

        def no_questions():
            # A step must never wait on an answer: any question box that opens is cancelled.
            for widget in self.application.topLevelWidgets():
                if isinstance(widget, (QMessageBox, MessageBox)) and widget.isVisible():
                    widget.reject()

        guard = QTimer()
        guard.setInterval(500)
        guard.timeout.connect(no_questions)
        guard.start()

        def go():
            state["last"] = state["busy_until"] = time.perf_counter()
            step()
            if self.window is not None:
                QTimer.singleShot(0, self.window.grab)  # draw the window again, as the screen would

        beat.timeout.connect(tick)
        state["last"] = time.perf_counter()
        beat.start()
        QTimer.singleShot(0, go)
        profiled = self.profile is not None and self.profiled_steps in name
        if profiled:
            self.profile.enable()
        loop.exec()
        if profiled:
            self.profile.disable()
        beat.stop()
        guard.stop()
        self.freezes.setdefault(name, []).append(state["longest"] * 1000)
        self.done.setdefault(name, []).append((state["busy_until"] - started) * 1000)

    def report(self) -> None:
        print(f"{'step':36} {'times':>5} {'freeze ms (median)':>19} {'worst':>6} {'done after ms':>14}")
        for name, values in self.freezes.items():
            done = statistics.median(self.done[name])
            print(f"{name:36} {len(values):5} {statistics.median(values):19.0f} {max(values):6.0f} {done:14.0f}")


class _FakeSource:
    """Stands in for the microphone and the computer sound: a steady low hum, and no device opened."""

    steady = True

    def __init__(self, device_name=None):
        self.device_name, self.sample_rate = device_name or "Default device", 48_000

    def start(self, on_audio):
        import numpy as np

        on_audio(np.full(4800, 0.01, dtype=np.float32))

    def stop(self):
        pass


class _FakeSystem:
    SystemSource = _FakeSource

    @staticmethod
    def output_devices():
        from app.capture import Device

        return [Device("Headphones", True), Device("Speakers", False)]


def _answer_questions(application: QApplication) -> None:
    """Cancel the question box or pop-up that has just opened, once it is drawn."""
    def answer():
        for widget in application.topLevelWidgets():
            if isinstance(widget, QDialog) and widget.isVisible():
                widget.reject()
    QTimer.singleShot(0, answer)


def _recording_and_popups(steps: Steps, window, data: Path, biggest: Path | None, meetings) -> None:
    """Record and Stop, the live notes as they come in during an hour's meeting, and the pop-ups. The
    microphone and the computer sound are stand-ins, the new meeting goes in the copied data folder,
    and nothing is processed afterwards."""
    from types import SimpleNamespace

    from app.capture import Device
    from app.pipeline import pieces
    from app.ui import main_window as main_module
    from app.ui import record_view as record_module
    from app.ui import recording_notice

    application = steps.application
    record_module.input_devices = lambda: [Device("Headset", True), Device("Laptop mic", False)]
    record_module.rescan_microphones = lambda: True
    record_module.system_capture = _FakeSystem
    record_module.MicSource = _FakeSource
    record_module.app_data_dir = lambda: data  # the new meeting's folder: in the copy, never your own
    record_module.live_feed = lambda *args, **kwargs: None  # no live worker: its notes are fed in below
    window.process = lambda folder: None  # nothing processed after Stop
    view = window.record_view
    view._look_up_calendar = lambda: None  # no calendar asked over the internet

    steps.run("New recording page", window.show_record)
    view._last_press = 0.0
    steps.run("press Record", view._toggle)
    for _ in range(5):
        steps.run("recording: clock and meters tick", view._tick)
    # The live notes of an hour's meeting coming in, a few lines at a time, as the worker writes its drafts.
    if biggest is not None and view._folder is not None:
        import json

        turns = json.loads((biggest / "transcript.json").read_text(encoding="utf-8"))["turns"]
        view._begin_notes(True)
        for upto in range(10, len(turns) + 10, 25):
            shown = [SimpleNamespace(start=t["start"], end=t["end"], track=t.get("track", "mic"), speaker="",
                                     text=t["text"]) for t in turns[:upto]]
            pieces.save_draft(view._folder, shown, heard=shown[-1].end)
            steps.run("live notes: new words come in", view._refresh_notes)
    # By number: the list, and its rows, are made again as recording starts.
    ids = [m.id for m in window.db.meetings() if (Path(m.folder) / "transcript.json").is_file()][:3]

    def row_of(meeting_id):
        return next(i for i in range(window._list.count()) if window._list.item(i).data(Qt.ItemDataRole.UserRole) == meeting_id)

    steps.run("recording: see a meeting meanwhile", lambda: window._meeting_clicked(window._list.item(row_of(ids[0]))))
    steps.run("recording: back to the recording", window.show_record)
    view._last_press = 0.0
    steps.run("press Stop", view._toggle)

    # Pop-ups
    for _ in range(2):
        steps.run("note by the clock: shown", lambda: recording_notice.show_recording_notice(lambda: None))
        steps.run("note by the clock: hidden", recording_notice.hide_recording_notice)
    shown_menus = []

    def open_menu(menu, where):
        menu.popup(where)
        shown_menus.append(menu)
        QTimer.singleShot(0, menu.close)

    main_module.show_menu = open_menu
    for meeting_id in ids:
        steps.run("a meeting's ⋯ menu", lambda meeting_id=meeting_id: window._open_meeting_menu(row_of(meeting_id)))
    for _ in range(2):
        def dates():
            window._open_dates()
            QTimer.singleShot(0, window._date_popup.hide)
        steps.run("the dates pop-up", dates)
    recorded = next((m.folder for m in window.db.meetings() if not (Path(m.folder) / "transcript.json").is_file()), None)
    if recorded is not None:
        for _ in range(2):
            def ask():
                _answer_questions(application)  # Cancel: nothing is processed
                window._ask_to_process(recorded)
            steps.run("“Process this meeting?” question", ask)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("data", nargs="?", help="data folder to copy (default: your own)")
    parser.add_argument("--profile", help="write a profile of the steps here")
    parser.add_argument("--steps", default="", help="with --profile: only the steps whose names hold this")
    parser.add_argument("--rounds", type=int, default=2, help="times to go down the list (the first is colder)")
    args = parser.parse_args()

    from app.store.paths import app_data_dir

    source = Path(args.data) if args.data else app_data_dir()
    temp = Path(tempfile.mkdtemp(prefix="afterword-ui-speed-"))
    profile = cProfile.Profile() if args.profile else None
    try:
        data = _copy(source, temp)
        application = QApplication(sys.argv[:1])
        steps = Steps(application, profile)
        steps.profiled_steps = args.steps
        started = time.perf_counter()
        from app.ui import main_window as main_module
        from app.ui import meeting_header, theme
        from app.ui.ai_service import AIService

        imported = time.perf_counter()
        AIService.run_pending = lambda self: None  # no summaries asked for while timing
        main_module.MainWindow._start_library_sync = lambda self: None  # no shared library
        window = main_module.MainWindow(data_dir=data)
        built = time.perf_counter()
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.resize(1280, 800)
        window.show()
        window.grab()
        shown = time.perf_counter()
        steps.window = window
        print(f"Start: Python and Qt {1000 * (started - STARTED):.0f} ms, the app's code {1000 * (imported - started):.0f} ms, "
              f"building the window {1000 * (built - imported):.0f} ms, drawing it {1000 * (shown - built):.0f} ms\n")

        rows = [window._list.item(i) for i in range(window._list.count())]
        # Only processed meetings: one recorded but not processed yet asks whether to process it.
        processed = {m.id for m in window.db.meetings() if (Path(m.folder) / "transcript.json").is_file()}
        meetings = [row for row in rows if row.data(Qt.ItemDataRole.UserRole) in processed]
        for _ in range(args.rounds):
            for row in meetings:
                steps.run("click a meeting", lambda row=row: (window._list.setCurrentItem(row), window._meeting_clicked(row)))
                if window._stack.currentWidget() is window.meeting_preview:
                    steps.run("Transcript tab", lambda: window._tab_picked(meeting_header.TRANSCRIPT))
                    steps.run("Summary tab", lambda: window._tab_picked(meeting_header.SUMMARY))
            steps.run("People page", window.show_people)
            steps.run("back to Meetings", window.show_meetings)
            steps.run("New recording page", window.show_record)
        biggest = max((Path(m.folder) for m in window.db.meetings() if (Path(m.folder) / "transcript.json").is_file()),
                      key=lambda folder: (folder / "transcript.json").stat().st_size, default=None)
        if biggest is not None:
            steps.run("open the biggest transcript", lambda: window.open_transcript(str(biggest)))
            bars = window.transcript_view._table.verticalScrollBar()
            for step in range(10):
                steps.run("scroll the biggest transcript", lambda step=step: bars.setValue(bars.maximum() * (step + 1) // 10))
            for width in (900, 640, 1280, 1100, 1280):
                steps.run("resize, biggest transcript open", lambda width=width: window.resize(width, 800))
            for look in (theme.LIGHT, theme.DARK):
                steps.run("switch the look, biggest open", lambda look=look: window._use_look(look))
            steps.run("Focus on, biggest open", lambda: window._set_focus(True))
            steps.run("Focus off, biggest open", lambda: window._set_focus(False))

        def settings():
            def answer():
                dialog = next((w for w in application.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()), None)
                if dialog is not None:
                    dialog.reject()
            QTimer.singleShot(0, answer)  # cancelled straight after it is drawn; the freeze is its opening
            window.open_settings()

        window._use_look(theme.chosen_look(window._look_choice()))  # the saved look, which Cancel goes back to
        for _ in range(2):
            steps.run("open and cancel Settings", settings)
        steps.run("show a summary", lambda: window._meeting_clicked(meetings[0]))
        for look in (theme.LIGHT, theme.DARK):
            steps.run("switch the look", lambda look=look: window._use_look(look))
        for letter in "budget":
            steps.run("type a letter in Search", lambda letter=letter: window._search.setText(window._search.text() + letter))
        steps.run("clear Search", window._search.clear)
        for width in (900, 640, 1280):
            steps.run("resize the window", lambda width=width: window.resize(width, 800))
        _recording_and_popups(steps, window, data, biggest, meetings)

        print(f"{len(meetings)} meetings, the biggest transcript {biggest.name if biggest else '-'}\n")
        steps.report()
        if profile:
            profile.dump_stats(args.profile)
        window.shut_down()
        return 0
    finally:
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
