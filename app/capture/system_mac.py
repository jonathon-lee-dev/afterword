"""Computer sound on Mac (Core Audio taps, macOS 14.2+). Not built yet.

The Windows build came first (plan.md section 13, cut order). Until this is
written, a Mac records the microphone only, which covers board-room meetings;
own-laptop mode on Mac is a known gap against N2.
"""

from collections.abc import Callable

import numpy as np

from . import CaptureError, Device


def output_devices() -> list[Device]:
    return []


class SystemSource:
    def __init__(self, device_name: str | None = None):
        raise CaptureError("Recording the computer sound is not available on Mac yet. The microphone is still recorded.")

    def start(self, on_audio: Callable[[np.ndarray], None]) -> None: ...

    def stop(self) -> None: ...
