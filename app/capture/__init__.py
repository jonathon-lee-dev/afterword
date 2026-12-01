"""Recording: two sound sources written to two files on one timeline (plan.md section 6)."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np


class CaptureError(RuntimeError):
    """A sound device could not be opened, with a message for the user."""


@dataclass(frozen=True)
class Device:
    name: str
    is_default: bool


class Source(Protocol):
    """One stream of sound. The microphone and the computer sound look the same to the recorder."""

    sample_rate: int
    device_name: str

    def start(self, on_audio: Callable[[np.ndarray], None]) -> None:
        """Start delivering float32 frames, shaped (frames,) or (frames, channels).

        `on_audio` is called on the sound system's own thread and must return quickly.
        """
        ...

    def stop(self) -> None: ...
