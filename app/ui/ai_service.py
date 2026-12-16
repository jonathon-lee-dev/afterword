"""Asks the AI service (app/ai.py) in the background, for word corrections (app/corrections.py) and
summaries (app/summary.py), and notices when the computer comes online.

How the app knows it is online: Qt's QNetworkInformation asks the operating system, which keeps
track already. On Windows that is the Network List Manager: Windows checks the connection itself
(the same check that puts "No internet" on the network icon by the clock) and tells any app that
asks when it changes. So Afterword sends nothing to find out and does not poll: it is told the
moment the computer goes online or offline. On a Mac Qt uses the system's own reachability
information in the same way.

"Online" by that measure does not promise that the service can be reached: a hotel's Wi-Fi sign-in
page or an office firewall can stand in the way. Windows reports a sign-in page, and the app waits
while there is one. Work that still fails for want of a connection stays waiting and is tried again
when the connection next changes, when the app starts, and every RETRY_MINUTES meanwhile.

Requests go on background threads, so the window never waits for the service: one word check and
one summary at a time, side by side. A meeting checked and summarised automatically is checked
first and summarised once the check is done, because the check now changes the words itself: a
summary made alongside it would be written from the misheard words and be out of date at once. On a
30-minute meeting with OpenAI the two took about 55 s in all on its standard tier, and about 20 s on
its fast tier (Settings: Speed; tested 16 Dec 2026, benchmarks/README.md). If the check fails, the summary
goes ahead from the words as they are. Another meeting's check can run beside this one's summary.
The summary is written from the transcript as it is when asked for; names added afterwards make it
stale, and Summarise again includes them.

A summary is shown while it is written: the service streams it, and `draft` holds the text so far
(`writing` says when it grows, at most every WRITING_EVERY seconds). On a 30-minute meeting the first
words came after about 5 to 9 s, against about 30 s for the whole summary (about 3 s and 10 s on
OpenAI's fast tier). The draft is dropped when the
answer comes; what is saved and shown then is the answer.
"""

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from app import ai, ai_usage, corrections, learned_words, summary
from app.store.paths import TRANSCRIPT_JSON
from app.store.transcript import MeetingTranscript

RETRY_MINUTES = 10
WRITING_EVERY = 0.3  # seconds: how often the summary being written is shown again, at most
WORDS, SUMMARY = "words", "summary"  # the two kinds of job


def _pending_file(kind: str, folder: Path) -> Path:
    return Path(folder) / (corrections.PENDING_FILE if kind == WORDS else summary.PENDING_FILE)


class AIService(QObject):
    started = Signal(str, str)  # kind, meeting folder
    finished = Signal(str, str, bool, str)  # kind, meeting folder, whether it worked, and if not, why
    writing = Signal(str)  # meeting folder: more of its summary has been written (draft)
    _answered = Signal(str, str, object, object)  # from the worker thread: kind, folder, what was sent, the answer or an AIError
    _wrote = Signal(str, str)  # from the worker thread: folder, the summary written so far

    def __init__(self, db, data_dir: Path, parent: QObject | None = None, watch_network: bool = True):
        super().__init__(parent)
        self._db = db
        self._data_dir = Path(data_dir)
        self._queue: list[tuple[str, str]] = []  # (kind, folder)
        self._running: dict[str, tuple[str, str]] = {}  # the job running of each kind, by kind
        self._chosen: dict[str, ai.Choice] = {}  # the service each running job asked, by kind
        self._own_prompt = False  # whether the running summary uses the user's own prompt
        self._kind = ""  # and, when it does not, which kind of meeting the app's prompt is for (summary.meeting_kind)
        self._shut = False
        self.errors: dict[tuple[str, str], str] = {}  # the last failure, by (kind, folder), shown when it is next looked at
        self.client = None  # tests put a stand-in for the SDK client here
        self.start_thread = lambda work: threading.Thread(target=work, name="ai", daemon=True).start()
        self.writing_every = WRITING_EVERY
        self._drafts: dict[str, str] = {}  # the summary written so far, by folder, while it is being written
        self._answered.connect(self._finish)  # queued onto the window's thread when emitted from the worker
        self._wrote.connect(self._got_text)  # the same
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

    # Where things stand

    def ready(self) -> bool:
        """The AI service is switched on and set up."""
        return summary.ready(self._db, self._data_dir)

    def model_name(self) -> str:
        return ai.model_name(ai.model(self._db, ai.service_key(self._db)))

    def company(self) -> str:
        """Who the transcript is sent to."""
        service = ai.service_key(self._db)
        return ai.Choice(service, ai.base_url(self._db, service), "", None).company

    @property
    def running(self) -> tuple[str, str] | None:
        """The job started first of those running, if any (`running_jobs` has them all)."""
        return next(iter(self._running.values()), None)

    @property
    def running_jobs(self) -> list[tuple[str, str]]:
        return list(self._running.values())

    def busy(self, kind: str, folder: str) -> bool:
        return (kind, folder) in self._running.values() or (kind, folder) in self._queue

    def waiting_behind(self, kind: str, folder: str) -> bool:
        """Queued while another job runs."""
        return (kind, folder) in self._queue

    def draft(self, folder: str) -> str:
        """The meeting's summary as far as it has been written, while it is being written; "" otherwise."""
        return self._drafts.get(str(folder), "")

    # Asking

    def request(self, kind: str, folder: str) -> None:
        """The user asked for this: it goes next, ahead of work waiting automatically."""
        folder = str(folder)
        if self.busy(kind, folder):
            return
        self.errors.pop((kind, folder), None)
        self._queue.insert(0, (kind, folder))
        self._next()

    def transcript_ready(self, folder: str) -> None:
        """A meeting finished processing. With automatic work on, it waits for it until the computer is online."""
        if not summary.is_automatic(self._db) or not self.ready():
            return
        destination = ai.destination(self._db)
        if corrections.is_automatic(self._db):
            summary.write_marker(_pending_file(WORDS, folder), "Waiting to be checked when the computer is online.", destination)
        summary.mark_pending(Path(folder), destination)
        self.run_pending()

    def _automatic_work_can_run(self) -> bool:
        return not self._shut and summary.is_automatic(self._db) and self.ready() and self.online() is not False

    def run_pending(self) -> None:
        """Do the work waiting for the connection, if automatic work is on and the computer is online."""
        if not self._automatic_work_can_run():
            return  # if offline, told again when the connection comes back
        check_words = corrections.is_automatic(self._db)
        destination = ai.destination(self._db)
        for meeting in self._db.meetings():
            folder = meeting.folder
            if not (Path(folder) / TRANSCRIPT_JSON).is_file():
                continue
            if check_words:
                self._queue_waiting(WORDS, folder, destination)
            self._queue_waiting(SUMMARY, folder, destination)
        self._next()

    def _queue_waiting(self, kind: str, folder: str, destination: str) -> None:
        """Queue a meeting's automatic work of this kind, if it is waiting and not already on its way."""
        pending = _pending_file(kind, folder)
        if not pending.is_file() or self.busy(kind, folder):
            return
        if kind == SUMMARY and self.busy(WORDS, folder):
            return  # summarised from the corrected words: queued when the check is done (_finish)
        meant_for = summary.marked_for(pending)
        if meant_for is not None and meant_for != destination:
            # Waiting for a service the user has since switched away from: it is not sent to the new
            # one without being asked. The Summary or Check words button still sends it there.
            pending.unlink(missing_ok=True)
            return
        self._queue.append((kind, folder))

    def forget(self, folder: str) -> None:
        """The meeting was deleted: drop its work. A job already on its way is not saved."""
        self._queue = [job for job in self._queue if job[1] != folder]
        for kind in (WORDS, SUMMARY):
            self.errors.pop((kind, folder), None)

    def shut_down(self) -> None:
        """Stop starting work. A request on its way finishes on its own thread, unsaved, when the app closes."""
        self._shut = True
        self._retry.stop()
        self._queue.clear()

    # Doing it

    def _next(self) -> None:
        """Start the first job waiting of each kind that has none running."""
        while not self._shut:
            waiting = next((job for job in self._queue if job[0] not in self._running), None)
            if waiting is None:
                return
            self._queue.remove(waiting)
            self._start(*waiting)

    def _start(self, kind: str, folder: str) -> None:
        try:
            transcript = MeetingTranscript(Path(folder))
        except (OSError, ValueError, KeyError):
            self._fail(kind, folder, ai.AIError("The transcript could not be read."))
            return
        chosen = ai.choice(self._db, self._data_dir)
        self._chosen[kind] = chosen
        data_dir = self._data_dir

        def spent(usage: ai.Usage) -> None:  # on the worker thread, as soon as the service answers
            seconds = time.monotonic() - asked  # how long the service took, recorded beside the tokens
            ai_usage.record(data_dir, kind, folder, chosen, usage, seconds=seconds)  # kept in the background, never shown

        if kind == WORDS:
            owner = self._db.owner()
            vocabulary, owner_name = self._db.vocabulary(), owner.name if owner else None
            people = [person.name for person in self._db.people()]
            learned = learned_words.told(self._db)  # what earlier meetings' corrections taught
            sent = [turn["text"] for turn in transcript.turns]  # to check the lines still match when the answer comes
            work = lambda: corrections.check(
                transcript, vocabulary, owner_name, chosen, self.client, spent=spent, people=people, learned=learned,
                log=Path(folder) / corrections.CHECK_LOG,  # what was proposed and thrown out, kept in the background
            )
        else:
            text = summary.transcript_text(transcript)
            # The user's own prompt, or the app's prompt for this kind of meeting (minutes, a one-to-one, or general).
            prompt, self._kind = summary.prompt_for(self._db, transcript)
            self._own_prompt = summary.has_own_prompt(self._db)
            sent = text
            shown = [0.0]  # time.monotonic() when the draft was last passed on

            def on_text(written: str) -> None:  # on the worker thread, as the summary is written
                now = time.monotonic()
                if now - shown[0] < self.writing_every:
                    return
                shown[0] = now
                try:
                    self._wrote.emit(folder, written)
                except RuntimeError:
                    pass  # the app closed while the service was writing

            work = lambda: summary.summarise(text, prompt, chosen, self.client, spent, on_text)
        self._running[kind] = (kind, folder)
        self.started.emit(kind, folder)
        asked = time.monotonic()
        self.start_thread(lambda: self._work(kind, folder, sent, work))

    def _work(self, kind: str, folder: str, sent, work) -> None:
        """On the worker thread: only the request, no database and no widgets."""
        try:
            answer = work()
        except ai.AIError as error:
            answer = error
        except Exception as error:  # noqa: BLE001 - reported to the user instead of lost on a thread
            answer = ai.AIError(f"The request could not be made ({type(error).__name__}: {error}).")
        try:
            self._answered.emit(kind, folder, sent, answer)
        except RuntimeError:
            pass  # the app closed while the service was answering

    def _got_text(self, folder: str, written: str) -> None:
        if self._running.get(SUMMARY) == (SUMMARY, folder) and not self._shut:  # not after the answer came
            self._drafts[folder] = written
            self.writing.emit(folder)

    def _finish(self, kind: str, folder: str, sent, answer) -> None:
        self._running.pop(kind, None)
        chosen = self._chosen.pop(kind, None)
        if kind == SUMMARY:
            self._drafts.pop(folder, None)
        if self._shut:
            return
        if isinstance(answer, ai.AIError):
            self._fail(kind, folder, answer)
        elif not (Path(folder) / TRANSCRIPT_JSON).is_file():
            self.finished.emit(kind, folder, False, "The meeting was deleted before the answer came.")
        elif kind == WORDS:
            transcript = MeetingTranscript(Path(folder))
            # A line changed or deleted meanwhile is not corrected: its words are not the ones checked.
            found = {
                index: items for index, items in answer.items()
                if index < len(transcript.turns) and index < len(sent) and transcript.turns[index]["text"] == sent[index]
            }
            try:
                count = transcript.correct_words(found, chosen.model)
            except OSError:  # StaleTranscriptError too: written meanwhile, so these words may no longer be there
                self._fail(kind, folder, ai.AIError("The corrections could not be saved to the transcript.", try_later=True))
            else:
                _pending_file(WORDS, folder).unlink(missing_ok=True)
                self.errors.pop((kind, folder), None)
                # What was corrected is remembered for later meetings; a spelling corrected often enough
                # becomes a vocabulary rule, and the user is told.
                rules = learned_words.rules_text(learned_words.note_check(self._db, Path(folder).name, transcript.turns))
                made = f"{count} correction{'' if count == 1 else 's'} made."
                self.finished.emit(kind, folder, True, f"{made} {rules}".strip())
        else:
            summary.save(Path(folder), summary.new_summary(sent, answer, self._own_prompt, chosen.model, self._kind))
            self.errors.pop((kind, folder), None)
            self.finished.emit(kind, folder, True, "")
        if kind == WORDS and self._automatic_work_can_run():
            # This meeting's automatic summary, which waited for the corrected words. Only it: a check that failed
            # is tried again later (_fail), not straight away.
            self._queue_waiting(SUMMARY, folder, ai.destination(self._db))
        self._next()

    def _fail(self, kind: str, folder: str, error: ai.AIError) -> None:
        message = str(error)
        pending = _pending_file(kind, folder)
        if error.final:
            pending.unlink(missing_ok=True)
        elif error.answered and pending.is_file():
            # Asking again costs as much and will likely fail the same way: a few tries, then it stops waiting.
            # The Summary or Check words button still asks.
            if summary.count_try(pending) >= summary.MAX_TRIES:
                pending.unlink(missing_ok=True)
                what = "The words could not be checked" if kind == WORDS else "The summary could not be made"
                message = f"{what} after {summary.MAX_TRIES} tries: {error}"
        elif error.try_later and pending.is_file():
            self._retry.start()  # and again when the connection next changes, or the app starts
        self.errors[(kind, folder)] = message
        self.finished.emit(kind, folder, False, message)
