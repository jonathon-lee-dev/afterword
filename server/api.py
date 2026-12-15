"""The server's web interface, under /v1 (docs/server-design.md, section 6.1).

Every call but /healthz needs a device token: "Authorization: Bearer aw_...". A device sees only its
own jobs; another device's job is answered as not found. Errors come back as {"error": "..."} with
words meant for the person using the laptop.

The shared library's calls, under /v1/library, are in library_api.py.
"""

import asyncio
import hashlib
import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse

from app import __version__
from app.job_context import voiceprint_model
from app.store.ids import MEETING, valid_uid

from .bodies import read_object
from .config import Config
from .devices import Device, Devices
from .jobs import DONE, FINISHED, JobError, JobStore
from .library import Library
from .library_api import add_library_routes, free_bytes

log = logging.getLogger("afterword.server")

API_VERSION = 1
TIDY_SECONDS = 3600  # how often the shared library's old sound is looked for
LONGEST_WAIT = 25.0  # seconds a request for progress may wait for the next line
POLL_SECONDS = 0.2  # how often a waiting request for progress looks again



def _gpu() -> bool:
    try:
        import onnxruntime
    except ImportError:
        return False
    return "CUDAExecutionProvider" in onnxruntime.get_available_providers()


def create_app(config: Config, start_workers: bool = True) -> FastAPI:
    devices = Devices(config.devices_file)
    library = Library(config) if config.library else None  # kept only when switched on (config.py)

    def file_tracks(filing: dict, folder) -> None:
        library.file_tracks(filing["library"], filing["uid"], filing["started_at"], filing["mode"], filing["device"], folder)

    store = JobStore(config, file_tracks=file_tracks if library is not None else None)
    model = voiceprint_model()
    gpu = _gpu()

    async def tidy_library() -> None:
        """Once an hour: the sound kept longer than AFTERWORD_SERVER_KEEP_SOUND_DAYS goes (Library.drop_old_sound)."""
        while True:
            try:
                await run_in_threadpool(library.drop_old_sound)
            except Exception:  # noqa: BLE001 - tried again in an hour; the server goes on
                log.exception("library: deleting old sound went wrong")
            await asyncio.sleep(TIDY_SECONDS)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        tidying = None
        if start_workers:
            store.start()
            if library is not None:
                tidying = asyncio.create_task(tidy_library())
        yield
        if tidying is not None:
            tidying.cancel()
        store.stop()
        if library is not None:
            library.close()

    app = FastAPI(title="Afterword processing server", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.state.devices = devices
    app.state.library = library

    @app.exception_handler(JobError)
    async def job_error(_request: Request, error: JobError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else None
        return JSONResponse({"error": str(error), **getattr(error, "extra", {})}, status_code=error.status, headers=headers)

    def device(request: Request) -> Device:
        scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
        found = devices.find(token.strip()) if scheme.lower() == "bearer" else None
        if found is None:
            raise JobError("This laptop is not set up to use the processing server, or its key was removed.", 401)
        return found

    @app.get("/healthz")
    def healthz() -> dict:
        """For Docker's health check: answers without a token and says nothing about the server."""
        return {"ok": True}

    @app.get("/v1/health")
    def health(_device: Device = Depends(device)) -> dict:
        return {
            "server": "afterword",
            "api": API_VERSION,
            "version": __version__,
            "voiceprint_model": model,
            "gpu": gpu,
            "workers": config.workers,
            **store.counts(),
            # Whether this server keeps a shared library, and how much room its disk has left for one.
            "library": library is not None,
            **({"library_free_bytes": free_bytes(config)} if library is not None else {}),
        }

    @app.post("/v1/jobs", status_code=201)
    async def create_job(request: Request, caller: Device = Depends(device)) -> dict:
        body = await read_object(request, config.max_request_bytes)
        meeting = body.get("meeting")
        filing = None
        # A laptop that shares its meetings asks for the tracks to be filed in its library once the job is done.
        if body.get("library") is True and library is not None and isinstance(meeting, dict) and valid_uid(MEETING, meeting.get("uid")):
            filing = {
                "library": caller.library,
                "uid": meeting["uid"],
                "started_at": meeting.get("started_at"),
                "mode": meeting.get("mode"),
                "device": caller.name,
            }
        job = await run_in_threadpool(store.create, caller.id, meeting, body.get("context"), filing)
        return {"id": job.id, "state": job.state, "library": filing is not None}

    def _status(job) -> dict:
        return {"id": job.id, "state": job.state, "error": job.error, "retry": job.retry, "position": store.position(job), "events": len(job.events)}

    @app.get("/v1/jobs/{job_id}")
    def job_status(job_id: str, caller: Device = Depends(device)) -> dict:
        return _status(store.get(caller.id, job_id))

    @app.put("/v1/jobs/{job_id}/tracks/{track}", status_code=204)
    async def put_track(job_id: str, track: str, request: Request, caller: Device = Depends(device)) -> None:
        job = store.get(caller.id, job_id)
        partial = store.partial_track(job, track)
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > config.max_track_bytes:
            raise JobError("The recording is larger than the server accepts.", 413)
        digest, size = hashlib.sha256(), 0
        try:
            with open(partial, "wb") as file:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > config.max_track_bytes:
                        raise JobError("The recording is larger than the server accepts.", 413)
                    digest.update(chunk)
                    await run_in_threadpool(file.write, chunk)  # off the event loop, so other laptops are not held up
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        store.accept_track(job, track, partial, digest.hexdigest(), request.headers.get("x-content-sha256"))

    @app.post("/v1/jobs/{job_id}/start")
    def start_job(job_id: str, caller: Device = Depends(device)) -> dict:
        job = store.get(caller.id, job_id)
        store.queue(job)
        return _status(job)

    @app.get("/v1/jobs/{job_id}/events")
    async def job_events(job_id: str, after: int = 0, wait: float = 0, caller: Device = Depends(device)) -> dict:
        job = store.get(caller.id, job_id)
        after = max(0, after)
        # Waited for here, on the event loop, rather than on a worker thread: every laptop processing a
        # meeting holds one of these open, and the thread pool (40 threads) also serves uploads, health
        # checks and the other calls, which would otherwise queue behind them.
        deadline = time.monotonic() + min(max(0.0, wait), LONGEST_WAIT)
        while True:
            found, state, error = store.events(job, after, 0)  # only looks: never waits
            if found or state in FINISHED or job.deleted or store.stopping or time.monotonic() >= deadline:
                break
            await asyncio.sleep(min(POLL_SECONDS, max(0.0, deadline - time.monotonic())))
        return {"events": found, "next": after + len(found), "state": state, "error": error, "retry": job.retry, "position": store.position(job)}

    @app.get("/v1/jobs/{job_id}/result")
    def job_result(job_id: str, caller: Device = Depends(device)) -> FileResponse:
        job = store.get(caller.id, job_id)
        path = store.result_path(job)
        if job.state != DONE or not path.is_file():
            raise JobError("This job has no transcript to collect.", 409)
        return FileResponse(path, media_type="application/zip", filename="result.zip")

    @app.delete("/v1/jobs/{job_id}", status_code=204)
    def delete_job(job_id: str, caller: Device = Depends(device)) -> None:
        store.delete(store.get(caller.id, job_id))

    add_library_routes(app, config, library, device, lambda: store.stopping)
    return app
