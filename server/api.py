"""The server's web interface, under /v1 (docs/server-design.md, section 6.1).

Every call but /healthz needs a device token: "Authorization: Bearer aw_...". A device sees only its
own jobs; another device's job is answered as not found. Errors come back as {"error": "..."} with
words meant for the person using the laptop.
"""

import asyncio
import hashlib
import json
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse

from app import __version__
from app.job_context import voiceprint_model

from .config import Config
from .devices import Device, Devices
from .jobs import DONE, FINISHED, JobError, JobStore

API_VERSION = 1
LONGEST_WAIT = 25.0  # seconds a request for progress may wait for the next line
POLL_SECONDS = 0.2  # how often a waiting request for progress looks again


async def _read_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise JobError("The request is too large.", 413)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise JobError("The request is too large.", 413)
    return bytes(body)


def _gpu() -> bool:
    try:
        import onnxruntime
    except ImportError:
        return False
    return "CUDAExecutionProvider" in onnxruntime.get_available_providers()


def create_app(config: Config, start_workers: bool = True) -> FastAPI:
    devices = Devices(config.devices_file)
    store = JobStore(config)
    model = voiceprint_model()
    gpu = _gpu()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_workers:
            store.start()
        yield
        store.stop()

    app = FastAPI(title="Afterword processing server", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.state.devices = devices

    @app.exception_handler(JobError)
    async def job_error(_request: Request, error: JobError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else None
        return JSONResponse({"error": str(error)}, status_code=error.status, headers=headers)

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
        }

    @app.post("/v1/jobs", status_code=201)
    async def create_job(request: Request, caller: Device = Depends(device)) -> dict:
        raw = await _read_body(request, config.max_request_bytes)
        try:
            body = await run_in_threadpool(json.loads, raw)
        except ValueError:
            raise JobError("The request must be JSON.", 400) from None
        if not isinstance(body, dict):
            raise JobError("The request must be an object with meeting and context.", 400)
        job = await run_in_threadpool(store.create, caller.id, body.get("meeting"), body.get("context"))
        return {"id": job.id, "state": job.state}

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

    return app
