"""Computer sound on Windows: what an output device is playing (WASAPI loopback, PyAudioWPatch).

No driver is installed and nothing joins the call. Windows delivers no data
while nothing is playing; the recorder fills those gaps with silence.
"""

from collections.abc import Callable

import numpy as np

from . import CaptureError, Device

_LOOPBACK_SUFFIX = " [Loopback]"


def _display_name(info: dict) -> str:
    return info["name"].removesuffix(_LOOPBACK_SUFFIX)


def _loopback_devices(audio) -> tuple[list[dict], str | None]:
    """Every output device that can be recorded, and the name of the default one."""
    devices = list(audio.get_loopback_device_info_generator())
    try:
        default = _display_name(audio.get_default_wasapi_loopback())
    except (OSError, LookupError):
        default = None
    return devices, default


def output_devices() -> list[Device]:
    import pyaudiowpatch as pyaudio

    audio = pyaudio.PyAudio()
    try:
        devices, default = _loopback_devices(audio)
        return [Device(_display_name(d), _display_name(d) == default) for d in devices]
    finally:
        audio.terminate()


class SystemSource:
    """`device_name` None means the default output device (Teams may use another one)."""

    def __init__(self, device_name: str | None = None):
        import pyaudiowpatch as pyaudio

        self._audio = pyaudio.PyAudio()
        try:
            devices, default = _loopback_devices(self._audio)
        except Exception as error:
            self._audio.terminate()  # not left holding the sound system when the devices cannot be listed
            raise CaptureError(f"The output devices could not be listed to record the computer sound: {error}") from error
        wanted = device_name or default
        info = next((d for d in devices if _display_name(d) == wanted), None)
        if info is None:
            info = next((d for d in devices if _display_name(d) == default), None)
        if info is None:
            self._audio.terminate()
            raise CaptureError("No output device was found to record the computer sound from.")
        self._info = info
        self._channels = int(info["maxInputChannels"])
        self.device_name = _display_name(info)
        self.sample_rate = int(info["defaultSampleRate"])
        self._stream = None

    def start(self, on_audio: Callable[[np.ndarray], None]) -> None:
        import pyaudiowpatch as pyaudio

        channels = self._channels

        def callback(in_data, frame_count, time_info, status):
            on_audio(np.frombuffer(in_data, dtype=np.float32).reshape(-1, channels).copy())
            return None, pyaudio.paContinue

        try:
            self._stream = self._audio.open(
                format=pyaudio.paFloat32,
                channels=channels,
                rate=self.sample_rate,
                input=True,
                input_device_index=self._info["index"],
                frames_per_buffer=self.sample_rate // 20,
                stream_callback=callback,
            )
        except OSError as error:
            raise CaptureError(f"Could not record the sound of \"{self.device_name}\": {error}") from error

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        audio, self._audio = self._audio, None
        try:
            if stream is not None:
                try:
                    stream.stop_stream()
                finally:
                    stream.close()  # even if stopping failed (the device gone), so it stops delivering sound
        finally:
            if audio is not None:
                audio.terminate()
