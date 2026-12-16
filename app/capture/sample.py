"""A voice sample: a short recording of one person reading aloud, for their voiceprint (People page).

It is held in memory while it is recorded and written to a file only long enough for the
voiceprint to be worked out from it.
"""

import math
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import soundfile as sf

from . import Source

_SILENCE_FLOOR_DBFS = -120.0


class VoiceSample:
    """Records one sound source into memory, with a level for the trace on screen."""

    def __init__(self, source: Source, clock: Callable[[], float] = time.monotonic):
        self._source = source
        self._clock = clock
        self._chunks: list[np.ndarray] = []
        self._peak = 0.0
        self._lock = threading.Lock()
        self._started: float | None = None

    @property
    def sample_rate(self) -> int:
        return self._source.sample_rate

    def start(self) -> None:
        """Start recording. Raises CaptureError if the device will not open."""
        self._started = self._clock()
        self._source.start(self._on_audio)

    def _on_audio(self, frames: np.ndarray) -> None:
        """Called from the sound system's thread."""
        mono = frames if frames.ndim == 1 else frames.mean(axis=1)
        peak = float(np.abs(mono).max()) if len(mono) else 0.0
        with self._lock:
            self._chunks.append(mono.astype(np.float32))
            self._peak = max(self._peak, peak)

    def elapsed(self) -> float:
        return 0.0 if self._started is None else self._clock() - self._started

    def level_dbfs(self) -> float:
        """The loudest sample since the last call, for the level trace."""
        with self._lock:
            peak, self._peak = self._peak, 0.0
        return 20 * math.log10(peak) if peak > 0 else _SILENCE_FLOOR_DBFS

    def stop(self) -> np.ndarray:
        """Stop recording and return everything recorded, as mono float32."""
        self._source.stop()
        with self._lock:
            chunks, self._chunks = self._chunks, []
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def louder(samples: np.ndarray, peak_dbfs: float = -3.0) -> np.ndarray:
    """The sample raised so its loudest point is at `peak_dbfs`; never made quieter.

    A headset whose Windows input level is low records clean speech far below full scale,
    and speech detection then finds too little of it."""
    peak = float(np.abs(samples).max()) if len(samples) else 0.0
    target = 10 ** (peak_dbfs / 20)
    if peak <= 0 or peak >= target:
        return samples
    return (samples * (target / peak)).astype(np.float32)


def write_sample(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    """Write a sample losslessly, as the recorder writes a meeting's tracks."""
    sf.write(str(path), samples, sample_rate, format="FLAC", subtype="PCM_24")
