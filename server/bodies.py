"""Reading what a laptop sends in a request, never more of it than the server accepts."""

import json

from fastapi import Request
from fastapi.concurrency import run_in_threadpool

from .jobs import JobError


async def read_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise JobError("The request is too large.", 413)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise JobError("The request is too large.", 413)
    return bytes(body)


async def read_object(request: Request, limit: int) -> dict:
    """The request's body as a JSON object."""
    raw = await read_body(request, limit)
    try:
        body = await run_in_threadpool(json.loads, raw)
    except ValueError:
        raise JobError("The request must be JSON.", 400) from None
    if not isinstance(body, dict):
        raise JobError("The request must be a JSON object.", 400)
    return body
