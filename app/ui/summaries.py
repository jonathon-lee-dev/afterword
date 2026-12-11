"""Makes meeting summaries in the background, and notices when the computer comes online (app/summary.py).

How the app knows it is online: Qt's QNetworkInformation asks the operating system, which keeps
track already. On Windows that is the Network List Manager: Windows checks the connection itself
(the same check that puts "No internet" on the network icon by the clock) and tells any app that
asks when it changes. So Afterword sends nothing to find out and does not poll: it is told the
moment the computer goes online or offline. On a Mac Qt uses the system's own reachability
information in the same way.

"Online" by that measure does not promise that Anthropic can be reached: a hotel's Wi-Fi sign-in
page or an office firewall can stand in the way. Windows reports a sign-in page, and the app waits
while there is one. A summary that still fails for want of a connection stays waiting and is tried
again when the connection next changes, when the app starts, and every RETRY_MINUTES meanwhile.

One summary is made at a time, on a background thread, so the window never waits for Anthropic.
"""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from app import summary
from app.store.transcript import MeetingTranscript

RETRY_MINUTES = 10


class SummaryService(QObject):
    started = Signal(str)  # meeting folder
    finished = Signal(str, bool, str)  # meeting folder, whether a summary was saved, and if not, why
    _answered = Signal(str, str, object)  # from the worker thread: folder, the text sent, the answer or a SummaryError

    def __init__(self, db, data_dir: Path, parent: QObject | None = None, watch_network: bool = True):
        super().__init__(parent)
        self._db = db
        self._data_dir = Path(data_dir)
        self._queue: list[str] = []
        self._running: str | None = None
        self._own_prompt = False  # whether the summary being made uses the user's own prompt
        self._shut = False
        self.errors: dict[str, str] = {}  # the last failure for a meeting, shown when its summary is opened
        self.client = None  # tests put a stand-in for the Anthropic client here
        self.start_thread = lambda work: threading.Thread(target=work, name="summary", daemon=True).start()
        self._answered.connect(self._finish)  # queued onto the window's thread when emitted from the worker
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(RETRY_MINUTES * 60_000)
        self._retry.timeout.connect(self.run_pending)
        self._network = self._watch_network() if watch_network else None

    # The connection

    def _watch_network(self):
        """Ask Qt for the system's connectivity, and to be told when it changes. None if it cannot say."""
        try:
            from PySide6.QtNetwork import QNetworkInformation
        except ImportError:
            return None
        if not QNetworkInformation.loadBackendByFeatures(QNetworkInformation.Feature.Reachability):
            return None
        network = QNetworkInformation.instance()
        if network is None:
            return None
        network.reachabilityChanged.connect(self._connection_changed)
        if network.supports(QNetworkInformation.Feature.CaptivePortal):
            network.isBehindCaptivePortalChanged.connect(self._connection_changed)
        return network

    def online(self) -> bool | None:
        """Whether the computer is on the internet, as the system sees it; None when it cannot tell."""
        if self._network is None:
            return None
        from PySide6.QtNetwork import QNetworkInformation

        reachability = self._network.reachability()
        if reachability == QNetworkInformation.Reachability.Unknown:
            return None
        if reachability != QNetworkInformation.Reachability.Online:
            return False
        if self._network.supports(QNetworkInformation.Feature.CaptivePortal) and self._network.isBehindCaptivePortal():
            return False  # a Wi-Fi sign-in page stands between the computer and the internet
        return True

    def _connection_changed(self, *_) -> None:
        if self.online() is not False:
            self.run_pending()

    # What is being summarised

    def ready(self) -> bool:
        """Summaries are switched on and there is a key to send."""
        return summary.ready(self._db, self._data_dir)

    @property
    def running(self) -> str | None:
        return self._running

    def busy(self, folder: str) -> bool:
        return folder == self._running or folder in self._queue

    def waiting_behind(self, folder: str) -> bool:
        """Queued while another meeting's summary is being made."""
        return folder in self._queue

    # Asking for summaries

    def request(self, folder: str) -> None:
        """The user asked for this meeting's summary: it goes next, ahead of any waiting automatically."""
        folder = str(folder)
        if self.busy(folder):
            return
        self.errors.pop(folder, None)
        self._queue.insert(0, folder)
        self._next()

    def transcript_ready(self, folder: str) -> None:
        """A meeting finished processing. With automatic summaries on, it waits for one until the computer is online."""
        if summary.is_automatic(self._db) and summary.has_key(self._data_dir):
            summary.mark_pending(Path(folder))
            self.run_pending()

    def run_pending(self) -> None:
        """Summarise the meetings waiting for one, if summaries are automatic and the computer is online."""
        if self._shut or not summary.is_automatic(self._db) or not summary.has_key(self._data_dir):
            return
        if self.online() is False:
            return  # told again when the connection comes back
        for folder in summary.pending_folders(meeting.folder for meeting in self._db.meetings()):
            if not self.busy(folder):
                self._queue.append(folder)
        self._next()

    def forget(self, folder: str) -> None:
        """The meeting was deleted: drop it from the queue. A summary already on its way is not saved."""
        if folder in self._queue:
            self._queue.remove(folder)
        self.errors.pop(folder, None)

    def shut_down(self) -> None:
        """Stop starting summaries. One on its way finishes on its own thread, unsaved, when the app closes."""
        self._shut = True
        self._retry.stop()
        self._queue.clear()

    # Making one

    def _next(self) -> None:
        if self._shut or self._running or not self._queue:
            return
        folder = self._queue.pop(0)
        try:
            text = summary.transcript_text(MeetingTranscript(Path(folder)))
        except (OSError, ValueError, KeyError):
            self._fail(folder, summary.SummaryError("The transcript could not be read."))
            self._next()
            return
        key, prompt = summary.load_key(self._data_dir), summary.prompt(self._db)
        self._own_prompt = summary.has_own_prompt(self._db)
        self._running = folder
        self.started.emit(folder)
        self.start_thread(lambda: self._work(folder, text, prompt, key))

    def _work(self, folder: str, text: str, prompt: str, key: str | None) -> None:
        """On the worker thread: only the request, no database and no widgets."""
        try:
            answer = summary.summarise(text, prompt, key or "", self.client)
        except summary.SummaryError as error:
            answer = error
        except Exception as error:  # noqa: BLE001 - reported to the user instead of lost on a thread
            answer = summary.SummaryError(f"The summary could not be made ({type(error).__name__}: {error}).")
        try:
            self._answered.emit(folder, text, answer)
        except RuntimeError:
            pass  # the app closed while Anthropic was answering

    def _finish(self, folder: str, text: str, answer) -> None:
        self._running = None
        if self._shut:
            return
        if isinstance(answer, summary.SummaryError):
            self._fail(folder, answer)
        elif summary.save(Path(folder), summary.new_summary(text, answer, self._own_prompt)):
            self.errors.pop(folder, None)
            self.finished.emit(folder, True, "")
        else:
            self.finished.emit(folder, False, "The meeting was deleted before its summary was ready.")
        self._next()

    def _fail(self, folder: str, error: summary.SummaryError) -> None:
        self.errors[folder] = str(error)
        if error.final:
            summary.clear_pending(Path(folder))
        elif error.try_later and summary.is_pending(Path(folder)):
            self._retry.start()  # and again when the connection next changes, or the app starts
        self.finished.emit(folder, False, str(error))
