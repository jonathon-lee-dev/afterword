"""A few seconds of the speech a voiceprint was made from, kept with it so the People page can play it back.

A voiceprint is a list of numbers that cannot be turned back into sound, so to hear what it was
made from the app keeps a short stretch of the recording beside it: up to eight seconds, as 16 kHz
mono FLAC, about 100 KB. It lives in the voiceprint's row of the database and is deleted with it.
"""

import io
import math

import numpy as np
import soundfile as sf
import soxr

CLIP_SECONDS = 8.0
CLIP_RATE = 16_000
_QUIET_DB = 50  # the range a clip's level is drawn over, below full scale


def encode(samples: np.ndarray, rate: int) -> bytes | None:
    """A clip from mono or multi-channel samples at any rate: at most CLIP_SECONDS, as FLAC. None if empty."""
    samples = np.asarray(samples, dtype=np.float32)
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    samples = samples[: int(CLIP_SECONDS * rate)]
    if not samples.size:
        return None
    if rate != CLIP_RATE:
        samples = soxr.resample(samples, rate, CLIP_RATE, quality="HQ")
    buffer = io.BytesIO()
    sf.write(buffer, np.clip(samples, -1.0, 1.0), CLIP_RATE, format="FLAC", subtype="PCM_16")
    return buffer.getvalue()


def cut(path, start: float, end: float) -> bytes | None:
    """The clip of a stretch of a sound file, from `start` for up to CLIP_SECONDS. None if it cannot be read."""
    end = min(end, start + CLIP_SECONDS)
    try:
        with sf.SoundFile(str(path)) as audio:
            rate = audio.samplerate
            audio.seek(min(max(int(start * rate), 0), audio.frames))
            samples = audio.read(max(int((end - start) * rate), 0), dtype="float32", always_2d=True)
    except (OSError, RuntimeError, ValueError):
        return None
    return encode(samples, rate)


def best_stretch(speech: list[tuple[float, float]], seconds: float = CLIP_SECONDS) -> tuple[float, float] | None:
    """The stretch of at most `seconds` that holds the most speech, starting as somebody starts talking.

    It is cut short after the last word in it, so the clip does not end in silence.
    """
    best, most = None, 0.0
    for start, _ in speech:
        window_end = start + seconds
        heard = sum(max(0.0, min(end, window_end) - max(begin, start)) for begin, end in speech)
        if heard > most:
            last = max(min(end, window_end) for begin, end in speech if begin < window_end and end > start)
            best, most = (start, last), heard
    return best


def decode(clip: bytes) -> tuple[np.ndarray, int]:
    samples, rate = sf.read(io.BytesIO(clip), dtype="float32")
    return samples, rate


def duration(clip: bytes) -> float:
    try:
        info = sf.info(io.BytesIO(clip))
    except (RuntimeError, ValueError):
        return 0.0
    return info.frames / info.samplerate if info.samplerate else 0.0


def as_wav(clip: bytes) -> bytes:
    """The same sound as a WAV file in memory, which every media player reads without help."""
    samples, rate = decode(clip)
    buffer = io.BytesIO()
    sf.write(buffer, samples, rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def levels(clip: bytes, bars: int) -> list[float]:
    """How loud each of `bars` equal slices of the clip is, from 0 (quiet) to 1 (full scale), for drawing it."""
    try:
        samples, _ = decode(clip)
    except (RuntimeError, ValueError):
        return []
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    if not samples.size or bars <= 0:
        return []
    out = []
    for piece in np.array_split(np.abs(samples), bars):
        peak = float(piece.max()) if piece.size else 0.0
        decibels = 20 * math.log10(peak) if peak > 0 else -_QUIET_DB
        out.append(max(0.0, min(1.0, 1 + decibels / _QUIET_DB)))
    return out
