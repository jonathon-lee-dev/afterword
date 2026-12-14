"""How the app talks to the live worker (live.py): blocks on a pipe.

Each block is five bytes of heading, then its body. A block of sound:

    1 byte    which track (its place in the worker's --track list)
    4 bytes   how many samples follow, little-endian
    4 bytes each: the samples, mono float32, little-endian, at the track's own sample rate

A message to the worker has COMMAND in place of the track, the length of its
body in bytes in place of the count, and a JSON object as its body:

    {"do": "stop"}                  the recording is over: no more sound will come
    {"do": "finish", "db": "..."}   process the meeting now, with the models already loaded

The pipe closing means the worker is no longer wanted: it saves what it has and goes.
"""

import json
import struct

import numpy as np

_HEADING = struct.Struct("<BI")

# In the track byte: the block is a message, not sound.
COMMAND = 255


def pack(track: int, samples: np.ndarray) -> bytes:
    """One block of sound, ready to write to the pipe."""
    samples = np.ascontiguousarray(samples, dtype="<f4")
    return _HEADING.pack(track, len(samples)) + samples.tobytes()


def pack_command(command: dict) -> bytes:
    """One message to the worker, ready to write to the pipe."""
    body = json.dumps(command).encode("utf-8")
    return _HEADING.pack(COMMAND, len(body)) + body


def read_messages(stream):
    """Yield everything on `stream` until it closes: (track, samples) for sound, (COMMAND, dict) for a message.

    A block cut short is dropped, and so is a message that cannot be read."""
    while True:
        heading = _read_exactly(stream, _HEADING.size)
        if heading is None:
            return
        track, count = _HEADING.unpack(heading)
        body = _read_exactly(stream, count if track == COMMAND else count * 4)
        if body is None:
            return
        if track != COMMAND:
            yield track, np.frombuffer(body, dtype="<f4").astype(np.float32)
            continue
        try:
            command = json.loads(body.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(command, dict):
            yield COMMAND, command


def read_blocks(stream):
    """Yield (track, samples) for each block of sound on `stream` until it closes."""
    for track, body in read_messages(stream):
        if track != COMMAND:
            yield track, body


def _read_exactly(stream, size: int) -> bytes | None:
    parts = []
    while size > 0:
        part = stream.read(size)
        if not part:
            return None
        parts.append(part)
        size -= len(part)
    return b"".join(parts)
