"""The shared library's calls, under /v1/library (docs/shared-library-design.md, section 8.1).

Every call needs a device key, and reaches only the library that device belongs to. On a server that
keeps no library (the default) each answers 404 and says so.

    GET    /changes?after=N&wait=S          what changed after change N; waits up to S seconds for something
    PUT    /people/{id}                     add a person, or change their name or email
    DELETE /people/{id}                     forget a person everywhere
    PUT    /voiceprints/{id}                add a voiceprint, move it to the right person, or give it its clip
    GET    /voiceprints/{id}/clip           the few seconds of speech kept with it
    DELETE /voiceprints/{id}?forget=0       delete one; forget=0 leaves its voice in the meeting it was learned from
    PUT    /meetings/{id}                   add a meeting, so its files can be sent
    DELETE /meetings/{id}?forget_voices=1   delete a meeting everywhere
    PUT    /meetings/{id}/files/{name}?replaces=V     send one file, to replace version V (0: none yet)
    GET    /meetings/{id}/files/{name}      fetch one file
"""

import asyncio
import base64
import hashlib
import logging
import shutil
import time
from dataclasses import dataclass

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response

from app.job_context import ContextError, embedding_from_text
from app.store.ids import MEETING, PERSON, VOICEPRINT, valid_uid

from .bodies import read_object
from .config import Config
from .devices import Device
from .library import FILES, MAX_CLIP_BYTES, PAGE, SOUND, Library, LibraryError

log = logging.getLogger("afterword.server")

LONGEST_WAIT = 25.0  # seconds a request for changes may wait for one
POLL_SECONDS = 0.2  # how often a waiting request looks again
SMALL_BODY = 64 * 1024  # a person or a meeting
VOICEPRINT_BODY = 2 * MAX_CLIP_BYTES  # a voiceprint with its clip, as base64


@dataclass(frozen=True)
class Shared:
    """The library a request is for: the one the calling device belongs to."""

    library: Library
    name: str
    device: Device


def _id(kind: str, value: str, what: str) -> str:
    if not valid_uid(kind, value):
        raise LibraryError(f"That is not the id of {what}.", 400)
    return value


def free_bytes(config: Config) -> int:
    return shutil.disk_usage(config.library_dir).free


def add_library_routes(app: FastAPI, config: Config, library: Library | None, device, stopping) -> None:
    """Add the calls to the server. `device` is the server's check of the caller's key; `stopping()` says
    when the server is shutting down, so nothing is left waiting."""

    def shared(caller: Device = Depends(device)) -> Shared:  # the key is checked first: no key, no answer at all
        if library is None:
            raise LibraryError("This server does not keep a shared library.", 404)
        return Shared(library, caller.library, caller)

    def room_for(size: int) -> None:
        if free_bytes(config) - size < config.min_free_bytes:
            raise LibraryError("The server's disk is nearly full, so it cannot keep this file. Tell whoever looks after the server.", 507)

    @app.get("/v1/library/changes")
    async def changes(after: int = 0, wait: float = 0, limit: int = PAGE, use: Shared = Depends(shared)) -> dict:
        after = max(0, after)
        # Waited for on the event loop, as a job's progress is (api.py): every open app holds one of these.
        deadline = time.monotonic() + min(max(0.0, wait), LONGEST_WAIT)
        while use.library.latest(use.name) <= after and not stopping() and time.monotonic() < deadline:
            await asyncio.sleep(min(POLL_SECONDS, max(0.0, deadline - time.monotonic())))
        return await run_in_threadpool(use.library.changes, use.name, after, limit)

    # People

    @app.put("/v1/library/people/{uid}")
    async def put_person(uid: str, request: Request, use: Shared = Depends(shared)) -> dict:
        body = await read_object(request, SMALL_BODY)
        return await run_in_threadpool(use.library.put_person, use.name, _id(PERSON, uid, "a person"), body.get("name"), body.get("email"))

    @app.delete("/v1/library/people/{uid}", status_code=204)
    def forget_person(uid: str, use: Shared = Depends(shared)) -> None:
        use.library.forget_person(use.name, _id(PERSON, uid, "a person"))

    # Voiceprints

    @app.put("/v1/library/voiceprints/{uid}")
    async def put_voiceprint(uid: str, request: Request, use: Shared = Depends(shared)) -> dict:
        body = await read_object(request, VOICEPRINT_BODY)
        try:
            embedding = embedding_from_text(body.get("embedding"))
        except ContextError as error:
            raise LibraryError(f"The voiceprint cannot be used: {error}.", 400) from None
        clip = body.get("clip")
        if clip is not None:
            try:
                clip = base64.b64decode(clip, validate=True) if isinstance(clip, str) else None
            except ValueError:
                clip = None
            if clip is None:
                raise LibraryError("A voiceprint's clip must be base64 text.", 400)
        return await run_in_threadpool(
            use.library.put_voiceprint,
            use.name,
            _id(VOICEPRINT, uid, "a voiceprint"),
            _id(PERSON, body.get("person"), "a person"),
            embedding,
            body.get("track_type"),
            body.get("meeting"),
            body.get("created_at"),
            clip,
        )

    @app.get("/v1/library/voiceprints/{uid}/clip")
    def voice_clip(uid: str, use: Shared = Depends(shared)) -> Response:
        return Response(use.library.voice_clip(use.name, _id(VOICEPRINT, uid, "a voiceprint")), media_type="audio/flac")

    @app.delete("/v1/library/voiceprints/{uid}", status_code=204)
    def delete_voiceprint(uid: str, forget: bool = True, use: Shared = Depends(shared)) -> None:
        use.library.delete_voiceprint(use.name, _id(VOICEPRINT, uid, "a voiceprint"), forget)

    # Meetings and their files

    @app.put("/v1/library/meetings/{uid}")
    async def put_meeting(uid: str, request: Request, use: Shared = Depends(shared)) -> dict:
        body = await read_object(request, SMALL_BODY)
        return await run_in_threadpool(
            use.library.put_meeting, use.name, _id(MEETING, uid, "a meeting"), body.get("started_at"), body.get("mode"), use.device.name
        )

    @app.delete("/v1/library/meetings/{uid}", status_code=204)
    def delete_meeting(uid: str, forget_voices: bool = False, use: Shared = Depends(shared)) -> None:
        use.library.delete_meeting(use.name, _id(MEETING, uid, "a meeting"), forget_voices)

    @app.put("/v1/library/meetings/{uid}/files/{name}")
    async def put_file(uid: str, name: str, request: Request, replaces: int = 0, use: Shared = Depends(shared)) -> dict:
        expected = (request.headers.get("x-content-sha256") or "").strip().lower()
        if not expected:
            raise LibraryError("Send the file's SHA-256 in X-Content-SHA256, so the server can tell it arrived whole.", 400)
        partial = await run_in_threadpool(use.library.partial_file, use.name, _id(MEETING, uid, "a meeting"), name)
        limit = config.max_track_bytes if FILES[name] == SOUND else config.max_file_bytes
        digest, size = hashlib.sha256(), 0
        try:
            declared = request.headers.get("content-length")
            declared = int(declared) if declared is not None and declared.isdigit() else 0
            if declared > limit:
                raise LibraryError("The file is larger than the server accepts.", 413)
            room_for(declared)
            with open(partial, "wb") as file:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > limit:
                        raise LibraryError("The file is larger than the server accepts.", 413)
                    digest.update(chunk)
                    await run_in_threadpool(file.write, chunk)  # off the event loop, so other laptops are not held up
            if digest.hexdigest() != expected:
                raise LibraryError("The file did not arrive whole (its SHA-256 does not match). Send it again.", 400)
            room_for(0)  # sent without its length: the room is checked once it is here
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        saved = await run_in_threadpool(use.library.accept_file, use.name, uid, name, partial, expected, size, max(0, replaces))
        log.info("library %s: meeting %s %s version %d, %d bytes, from device %s", use.name, uid, name, saved["version"], size, use.device.id)
        return saved

    @app.get("/v1/library/meetings/{uid}/files/{name}")
    def get_file(uid: str, name: str, use: Shared = Depends(shared)) -> FileResponse:
        path, held = use.library.file(use.name, _id(MEETING, uid, "a meeting"), name)
        headers = {"X-Content-SHA256": held["sha256"], "X-File-Version": str(held["version"])}
        return FileResponse(path, media_type="application/octet-stream", headers=headers)
