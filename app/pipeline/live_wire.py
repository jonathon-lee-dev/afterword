"""How the app hands the recording to the live worker (live.py): blocks of sound on a pipe.

Each block is five bytes of heading, then the samples:

    1 byte    which track (its place in the worker's --track list)
    4 bytes   how many samples follow, little-endian
    4 bytes each: the samples, mono float32, little-endian, at the track's own sample rate

The pipe closing means the recording has stopped.
"""

import struct

import numpy as np

_HEADING = struct.Struct("<BI")


def pack(track: int, samples: np.ndarray) -> bytes:
    """One block, ready to write to the pipe."""
    samples = np.ascontiguousarray(samples, dtype="<f4")
    return _HEADING.pack(track, len(samples)) + samples.tobytes()


def read_blocks(stream):
    """Yield (track, samples) for each block on `stream` until it closes. A block cut short is dropped."""
    while True:
        heading = _read_exactly(stream, _HEADING.size)
        if heading is None:
            return
        track, count = _HEADING.unpack(heading)
        body = _read_exactly(stream, count * 4)
        if body is None:
            return
        yield track, np.frombuffer(body, dtype="<f4").astype(np.float32)


def _read_exactly(stream, size: int) -> bytes | None:
    parts = []
    while size > 0:
        part = stream.read(size)
        if not part:
            return None
        parts.append(part)
        size -= len(part)
    return b"".join(parts)
