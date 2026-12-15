"""The microphone: laptop, headset or table microphone, through sounddevice."""

import sys
from collections.abc import Callable

import numpy as np

from . import CaptureError, Device


def _candidates() -> list[tuple[int, dict]]:
    """Input devices, once each.

    Windows lists every device once per sound system. Only the WASAPI entries
    are used: they carry the full device name and the device's own sample rate.
    """
    import sounddevice as sd

    devices = list(enumerate(sd.query_devices()))
    if sys.platform == "win32":
        wasapi = [i for i, api in enumerate(sd.query_hostapis()) if "WASAPI" in api["name"]]
        devices = [(i, d) for i, d in devices if d["hostapi"] in wasapi]
    return [(i, d) for i, d in devices if d["max_input_channels"] > 0]


def _default_index() -> int | None:
    import sounddevice as sd

    candidates = _candidates()
    if sys.platform == "win32":
        for api in sd.query_hostapis():
            if "WASAPI" in api["name"] and api["default_input_device"] >= 0:
                return api["default_input_device"]
    default = sd.default.device[0]
    if any(i == default for i, _ in candidates):
        return default
    return candidates[0][0] if candidates else None


def input_devices() -> list[Device]:
    default = _default_index()
    return [Device(d["name"], i == default) for i, d in _candidates()]


class MicSource:
    """`device_name` None means the system default microphone."""

    # It sends sound all the time, silence included, so a pause in it means the stream has stopped
    # (recorder.Recorder.check_sources). It can be stopped and started again.
    steady = True

    def __init__(self, device_name: str | None = None):
        candidates = _candidates()
        index = _default_index()
        if device_name:
            index = next((i for i, d in candidates if d["name"] == device_name), index)
        if index is None:
            raise CaptureError("No microphone was found. Plug one in or enable it in the sound settings.")
        info = dict(candidates)[index]
        self._index = index
        self._channels = min(int(info["max_input_channels"]), 2)
        self.device_name = info["name"]
        self.sample_rate = int(info["default_samplerate"])
        self._stream = None

    def start(self, on_audio: Callable[[np.ndarray], None]) -> None:
        import sounddevice as sd

        def callback(indata, frames, time, status):
            on_audio(indata.copy())

        try:
            self._stream = sd.InputStream(
                device=self._index,
                samplerate=self.sample_rate,
                channels=self._channels,
                dtype="float32",
                callback=callback,
            )
            self._stream.start()
        except sd.PortAudioError as error:
            raise CaptureError(f"Could not open the microphone \"{self.device_name}\": {error}") from error

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()  # even if stopping failed (the device unplugged), so it stops delivering sound
