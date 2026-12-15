"""Jobs: one meeting each, from upload to the laptop collecting its transcript.

A job's folder holds the meeting as the pipeline expects it (meeting.json and the two tracks), the
temporary database made from the job context (app/job_context.py), the pipeline's progress lines and,
at the end, a zip of what it wrote. The recording and the database are deleted as soon as the pipeline
has finished with them; the zip goes when the laptop deletes the job, or after Config.keep_hours.

States: created (waiting for its tracks) -> queued -> running -> done or failed.
"""

import json
import logging
import os
import secrets
import shutil
import subprocess
import threading
import time
import zipfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from app.job_context import RESULT_FILES, write_database
from app.store.files import write_text_safely
from app.store.paths import MEETING_JSON, TRACK_FILES

from .config import Config

log = logging.getLogger("afterword.server")

CREATED, QUEUED, RUNNING, DONE, FAILED = "created", "queued", "running", "done", "failed"
FINISHED = (DONE, FAILED)

RESULT_ZIP = "result.zip"
MAX_MEETING_JSON = 1024**2
MAX_EVENTS = 10_000  # progress lines kept per job; the pipeline prints a few dozen
CLEAN_EVERY_SECONDS = 300
MAX_JOBS_PER_DEVICE = 10  # jobs one laptop may hold at once; it uses one at a time


class JobError(Exception):
    """A request the job cannot take now; `status` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


@dataclass
class Job:
    id: str
    device: str
    created: float
    state: str = CREATED
    error: str = ""
    tracks: set[str] = field(default_factory=set)
    events: list[dict] = field(default_factory=list)
    process: subprocess.Popen | None = None
    deleted: bool = False
    # Failed because of the server, not the meeting (a restart, an unexpected error): the laptop may
    # process the meeting itself instead. A failure the pipeline reports would happen there too.
    retry: bool = False
    # For a laptop that shares its meetings: where its tracks are filed in the shared library once the job is
    # done (library, meeting id, start, mode, device name), instead of being deleted. None: deleted, as ever.
    filing: dict | None = None


class JobStore:
    def __init__(self, config: Config, file_tracks=None):
        """`file_tracks(filing, folder)` files a done job's tracks in the shared library (Job.filing)."""
        self.config = config
        self._file_tracks = file_tracks
        self._jobs: dict[str, Job] = {}
        self._queue: deque[str] = deque()
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)  # a job's state, events or the queue changed
        self._stopping = False
        self._threads: list[threading.Thread] = []
        config.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._recover()

    # Starting and stopping

    def start(self) -> None:
        for number in range(self.config.workers):
            thread = threading.Thread(target=self._work, name=f"worker-{number + 1}", daemon=True)
            thread.start()
            self._threads.append(thread)
        cleaner = threading.Thread(target=self._clean_regularly, name="cleaner", daemon=True)
        cleaner.start()
        self._threads.append(cleaner)

    @property
    def stopping(self) -> bool:
        return self._stopping

    def stop(self) -> None:
        with self._changed:
            self._stopping = True
            running = [job.process for job in self._jobs.values() if job.process is not None]
            self._changed.notify_all()
        for process in running:
            process.kill()

    def _recover(self) -> None:
        """Jobs left by a server that stopped: finished ones are kept for collection; any it was still
        working on are marked failed, so the laptop sends the meeting again or processes it itself."""
        for folder in self.config.jobs_dir.iterdir():
            record = folder / "job.json"
            try:
                data = json.loads(record.read_text(encoding="utf-8"))
                job = Job(data["id"], data["device"], float(data["created"]), data["state"], data.get("error", ""))
                job.retry = bool(data.get("retry", False))
            except (OSError, ValueError, KeyError, TypeError):
                shutil.rmtree(folder, ignore_errors=True)
                continue
            if job.id != folder.name:
                shutil.rmtree(folder, ignore_errors=True)
                continue
            if job.state not in FINISHED:
                job.state, job.error = FAILED, "The processing server restarted while this meeting was being processed."
                job.retry = True
                self._discard_inputs(job)
                self._write_record(job)
            job.events = self._read_events(job)
            self._jobs[job.id] = job

    # Paths

    def folder(self, job: Job) -> Path:
        return self.config.jobs_dir / job.id

    def meeting_folder(self, job: Job) -> Path:
        return self.folder(job) / "meeting"

    def result_path(self, job: Job) -> Path:
        return self.folder(job) / RESULT_ZIP

    def _write_record(self, job: Job) -> None:
        record = {"id": job.id, "device": job.device, "created": job.created, "state": job.state, "error": job.error, "retry": job.retry}
        # As the app saves its own files: a scan or a reader holding job.json for a moment on Windows does not fail the job.
        write_text_safely(self.folder(job) / "job.json", json.dumps(record))

    def _read_events(self, job: Job) -> list[dict]:
        try:
            lines = (self.folder(job) / "events.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        events = []
        for line in lines[:MAX_EVENTS]:
            try:
                event = json.loads(line)
            except ValueError:
                continue  # a line cut off by a power cut or a kill: the rest still count
            if isinstance(event, dict):
                events.append(event)
        return events

    # Requests

    def create(self, device: str, meeting: dict, context: dict, filing: dict | None = None) -> Job:
        """A new job for a device, from meeting.json and the job context. Raises JobError (400) when
        either cannot be used. `filing` says where its tracks go once it is done (Job.filing)."""
        if not isinstance(meeting, dict):
            raise JobError("meeting must be the meeting.json object", 400)
        text = json.dumps(meeting, ensure_ascii=False)
        if len(text.encode("utf-8")) > MAX_MEETING_JSON:
            raise JobError("meeting.json is too large", 400)
        job = Job("j_" + secrets.token_hex(16), device, time.time(), filing=filing)
        folder = self.folder(job)
        with self._lock:
            # One laptop cannot fill the server's disk: it collects and deletes each job as it finishes.
            if sum(1 for other in self._jobs.values() if other.device == device) >= MAX_JOBS_PER_DEVICE:
                raise JobError("This laptop has too many meetings on the processing server already. Try again later.", 429)
            self._jobs[job.id] = job  # known before its folder exists, so the clean-up never takes the folder for a leftover
        try:
            self.meeting_folder(job).mkdir(parents=True)
            (self.meeting_folder(job) / MEETING_JSON).write_text(text, encoding="utf-8")
            write_database(context, folder / "context.db")
            self._write_record(job)
        except BaseException as error:
            with self._lock:
                self._jobs.pop(job.id, None)
            shutil.rmtree(folder, ignore_errors=True)
            if isinstance(error, ValueError):  # ContextError is a ValueError
                raise JobError(f"The job context cannot be used: {error}", 400) from None
            raise
        log.info("job %s created by device %s", job.id, device)
        return job

    def get(self, device: str, job_id: str) -> Job:
        """A device's own job. Another device's job is answered as not found, the same as no job."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None or job.deleted or job.device != device:
            raise JobError("No such job.", 404)
        return job

    def partial_track(self, job: Job, track: str) -> Path:
        if track not in TRACK_FILES:
            raise JobError(f"The track must be one of {', '.join(TRACK_FILES)}.", 404)
        if job.state != CREATED:
            raise JobError("This job has started; its tracks can no longer change.")
        # Its own name for each upload, so two uploads of the same track at once cannot mix.
        return self.meeting_folder(job) / f"{TRACK_FILES[track]}.{secrets.token_hex(4)}.partial"

    def accept_track(self, job: Job, track: str, partial: Path, digest: str, expected: str | None) -> None:
        """Put an uploaded track in place once it is known to have arrived whole."""
        try:
            if expected is not None and digest != expected.strip().lower():
                raise JobError("The track did not arrive whole (its SHA-256 does not match). Send it again.", 400)
            with open(partial, "rb") as file:
                if file.read(4) != b"fLaC":
                    raise JobError("The track must be a FLAC file.", 400)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        with self._lock:
            if job.deleted or job.state != CREATED:
                partial.unlink(missing_ok=True)
                raise JobError("This job has started; its tracks can no longer change.")
            os.replace(partial, self.meeting_folder(job) / TRACK_FILES[track])
            job.tracks.add(track)

    def queue(self, job: Job) -> None:
        with self._changed:
            if job.state != CREATED:
                raise JobError("This job has already been started.")
            if not job.tracks:
                raise JobError("Send at least one track before starting the job.")
            job.state = QUEUED
            self._write_record(job)
            self._queue.append(job.id)
            self._changed.notify_all()
        log.info("job %s queued", job.id)

    def position(self, job: Job) -> int | None:
        """How many jobs are ahead of a queued one, counting the ones being processed."""
        with self._lock:
            if job.state != QUEUED or job.id not in self._queue:
                return None
            running = sum(1 for other in self._jobs.values() if other.state == RUNNING)
            return running + list(self._queue).index(job.id)

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {"queued": len(self._queue), "running": sum(1 for job in self._jobs.values() if job.state == RUNNING)}

    def events(self, job: Job, after: int, wait: float) -> tuple[list[dict], str, str]:
        """The progress lines after the first `after`, waiting up to `wait` seconds for one if there are
        none yet. Returns them with the job's state and error (see Job.retry for whether to try elsewhere)."""
        deadline = time.monotonic() + max(0.0, wait)
        with self._changed:
            while len(job.events) <= after and job.state not in FINISHED and not job.deleted and not self._stopping:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._changed.wait(remaining)
            return list(job.events[after:]), job.state, job.error

    def delete(self, job: Job) -> None:
        """Delete a job and everything in it; a running pipeline is stopped."""
        with self._changed:
            job.deleted = True
            self._jobs.pop(job.id, None)
            if job.id in self._queue:
                self._queue.remove(job.id)
            process = job.process
            self._changed.notify_all()
        if process is not None:
            process.kill()
        else:
            shutil.rmtree(self.folder(job), ignore_errors=True)  # a running job's worker removes it when the pipeline has gone
        log.info("job %s deleted", job.id)

    # Processing

    def _work(self) -> None:
        while True:
            with self._changed:
                while not self._queue and not self._stopping:
                    self._changed.wait()
                if self._stopping:
                    return
                job = self._jobs.get(self._queue.popleft())
                if job is None or job.deleted:
                    continue
                job.state = RUNNING
                self._changed.notify_all()
            try:
                self._write_record(job)
                self._process(job)
            except Exception:  # a worker must never die: the next job would wait for ever
                log.exception("job %s: unexpected error", job.id)
                job.retry = True
                self._finish(job, FAILED, "The processing server had an unexpected error.")

    def _add_event(self, job: Job, event: dict) -> None:
        with self._changed:
            if len(job.events) >= MAX_EVENTS:
                return
            job.events.append(event)
            self._changed.notify_all()
        try:
            with open(self.folder(job) / "events.jsonl", "a", encoding="utf-8") as file:
                file.write(json.dumps(event) + "\n")
        except OSError:
            pass  # deleted meanwhile

    def _process(self, job: Job) -> None:
        folder = self.folder(job)
        command = [
            *self.config.pipeline,
            str(self.meeting_folder(job)),
            "--db",
            str(folder / "context.db"),
            "--models",
            str(self.config.models_dir),
        ]
        if self.config.engine:
            command += ["--engine", self.config.engine]
        environment = dict(os.environ, PYTHONUTF8="1", HF_HUB_OFFLINE="1")
        started = time.monotonic()
        with open(folder / "stderr.txt", "wb") as stderr:
            process = subprocess.Popen(
                command,
                cwd=str(self.config.pipeline_cwd),
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=stderr,
            )
            with self._lock:
                job.process = process
                deleted = job.deleted
            if deleted:
                process.kill()
            timer = threading.Timer(self.config.job_hours * 3600, process.kill)
            timer.daemon = True
            timer.start()
            done, error = False, ""
            try:
                for raw in process.stdout:
                    try:
                        event = json.loads(raw.decode("utf-8", errors="replace"))
                    except ValueError:
                        continue
                    if not isinstance(event, dict) or not isinstance(event.get("stage"), str):
                        continue
                    if event["stage"] == "done":
                        done = True  # said once the result is ready to collect, below; its paths are the server's
                        continue
                    if event["stage"] == "error":
                        error = str(event.get("message", ""))[:2000]
                    self._add_event(job, event)
                code = process.wait()
            finally:
                timer.cancel()
                if process.poll() is None:  # something went wrong here part way: the pipeline is not left running
                    process.kill()
                    process.wait()
                with self._lock:
                    job.process = None
        took = time.monotonic() - started
        if job.deleted:
            shutil.rmtree(folder, ignore_errors=True)
            return
        if code == 0 and done:
            self._pack(job)
            self._file(job)
            self._discard_inputs(job)
            self._finish(job, DONE, "")
            self._add_event(job, {"stage": "done"})
            log.info("job %s done in %.0f s", job.id, took)
            return
        if self._stopping or code < 0:
            # Stopped by the server shutting down, or killed by the system (out of memory, say): not the
            # meeting's fault, so the laptop may process it itself.
            job.retry = True
            error = "The processing server stopped while this meeting was being processed."
        elif not error:
            if took >= self.config.job_hours * 3600:
                error = "Processing took longer than the server allows, so it was stopped."
            else:
                last = (folder / "stderr.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines()
                error = last[-1][:2000] if last else "Processing stopped unexpectedly."
        self._discard_inputs(job)
        self._finish(job, FAILED, error)
        log.info("job %s failed after %.0f s (exit code %s)", job.id, took, code)

    def _pack(self, job: Job) -> None:
        meeting = self.meeting_folder(job)
        partial = self.folder(job) / f"{RESULT_ZIP}.partial"
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in RESULT_FILES:
                if (meeting / name).is_file():
                    archive.write(meeting / name, name)
        partial.replace(self.result_path(job))

    def _file(self, job: Job) -> None:
        """A laptop that shares its meetings: the tracks it sent go into the shared library, so it need not send
        them again. Anything that goes wrong is only logged: the laptop then sends them itself."""
        if job.filing is None or self._file_tracks is None:
            return
        try:
            self._file_tracks(job.filing, self.meeting_folder(job))
        except Exception:  # noqa: BLE001 - the job itself is done; filing is a saving, not a need
            log.exception("job %s: its tracks could not be filed in the shared library", job.id)

    def _discard_inputs(self, job: Job) -> None:
        """The recording and the voiceprints are not kept once the pipeline is done with them."""
        (self.folder(job) / "context.db").unlink(missing_ok=True)
        shutil.rmtree(self.meeting_folder(job), ignore_errors=True)
        (self.folder(job) / "stderr.txt").unlink(missing_ok=True)

    def _finish(self, job: Job, state: str, error: str) -> None:
        with self._changed:
            job.state, job.error = state, error
            if not job.deleted:
                try:
                    self._write_record(job)
                except OSError:
                    pass
            self._changed.notify_all()

    # Clean-up

    def clean(self, now: float | None = None) -> int:
        """Delete every job older than Config.keep_hours, except one queued or being processed (which
        Config.job_hours limits instead). Returns how many went."""
        cutoff = (now or time.time()) - self.config.keep_hours * 3600
        with self._lock:
            old = [job for job in self._jobs.values() if job.created < cutoff and job.state not in (QUEUED, RUNNING)]
        for job in old:
            self.delete(job)
        # Folders with no job (a delete that could not finish, perhaps because a file was in use). The
        # folders are listed before the jobs: a job is known before its folder is made, so a job made
        # in between is not taken for a leftover.
        folders = list(self.config.jobs_dir.iterdir())
        with self._lock:
            known = set(self._jobs)
        for folder in folders:
            if folder.name not in known:
                shutil.rmtree(folder, ignore_errors=True)
        return len(old)

    def _clean_regularly(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._stopping, timeout=CLEAN_EVERY_SECONDS)
                if self._stopping:
                    return
            try:
                self.clean()
            except Exception:
                log.exception("clean-up failed")
