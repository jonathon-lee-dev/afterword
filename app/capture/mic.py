"""The microphone: laptop, headset or table microphone, through sounddevice."""

import sys
import threading
from collections.abc import Callable

import numpy as np

from . import CaptureError, Device

# Microphone streams open now. PortAudio lists the devices once, when it starts, so a headset plugged in
# later is missing until it starts again (rescan); that may only happen while none is open.
_open_streams = 0
_open_lock = threading.Lock()


def rescan() -> bool:
    """Read the list of microphones afresh, so one plugged in since the app started can be chosen.

    Restarts PortAudio, so it is skipped while a microphone is open (a recording, a check, a voice
    sample). Returns whether the list was read again."""
    import sounddevice as sd

    with _open_lock:
        if _open_streams:
            return False
        try:
            sd._terminate()
            sd._initialize()
        except Exception:  # noqa: BLE001 - the old list is still usable
            return False
    return True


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
        self._counted = False

    def start(self, on_audio: Callable[[np.ndarray], None]) -> None:
        global _open_streams
        import sounddevice as sd

        def callback(indata, frames, time, status):
            on_audio(indata.copy())

        with _open_lock:
            _open_streams += 1  # counted before it opens, so a rescan never restarts PortAudio under it
            self._counted = True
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
            self.stop()
            raise CaptureError(f"Could not open the microphone \"{self.device_name}\": {error}") from error
        except BaseException:
            self.stop()
            raise

    def stop(self) -> None:
        global _open_streams
        stream, self._stream = self._stream, None
        try:
            if stream is not None:
                try:
                    stream.stop()
                finally:
                    stream.close()  # even if stopping failed (the device unplugged), so it stops delivering sound
        finally:
            with _open_lock:
                if self._counted:
                    self._counted = False
                    _open_streams -= 1
