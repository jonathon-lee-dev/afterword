"""Computer sound on Mac: Core Audio taps through the catap package (macOS 14.2 or later).

NOT YET RUN ON A MAC. This was written on Windows from catap 0.6's
documentation and needs a first test on a real Mac before anyone relies on it.
If anything here fails, the recorder carries on with the microphone alone and
the record view says why.

No virtual audio driver is installed and nothing joins the call. The first
recording makes macOS ask for permission to record system audio. If that was
denied, macOS reports no error and delivers silence; the record view warns
when the computer-sound track has been silent for a while.
"""

import platform
from collections.abc import Callable

import numpy as np

from . import CaptureError, Device

ALL_SOUND = "All computer sound"
_FALLBACK_RATE = 48_000


def _catap():
    version = tuple(int(part) for part in platform.mac_ver()[0].split(".")[:2] if part.isdigit())
    if version < (14, 2):
        raise CaptureError("Recording the computer sound needs macOS 14.2 or later. The microphone is still recorded.")
    try:
        import catap
    except ImportError as error:
        raise CaptureError(f"Recording the computer sound is not available ({error}). The microphone is still recorded.") from error
    return catap


def output_devices() -> list[Device]:
    """One choice on Mac: everything the computer plays, whichever device it plays through."""
    try:
        _catap()
    except CaptureError:
        return []
    return [Device(ALL_SOUND, True)]


def frames_from_buffer(data: bytes, channels: int, bits: int, sample_type: str) -> np.ndarray | None:
    """Turn one buffer of packed, interleaved PCM into float32 frames shaped (frames, channels).

    Returns None for a sample format this does not know how to read.
    """
    if sample_type == "float" and bits in (32, 64):
        samples = np.frombuffer(data, dtype=np.float32 if bits == 32 else np.float64).astype(np.float32)
    elif sample_type == "signed_integer" and bits in (16, 32):
        samples = np.frombuffer(data, dtype=np.int16 if bits == 16 else np.int32).astype(np.float32) / float(2 ** (bits - 1))
    else:
        return None
    channels = max(int(channels), 1)
    return samples[: len(samples) // channels * channels].reshape(-1, channels)


def _default_output_rate() -> int:
    try:
        import sounddevice as sd

        return int(sd.query_devices(kind="output")["default_samplerate"])
    except Exception:
        return _FALLBACK_RATE


class SystemSource:
    def __init__(self, device_name: str | None = None):
        self._catap = _catap()
        self.device_name = ALL_SOUND
        # The recorder needs the rate before the tap starts. The tap normally runs at
        # the output device's rate; if it turns out not to, the sound is converted.
        self.sample_rate = _default_output_rate()
        self._session = None
        self._converter = None
        self._converter_rate = None

    def start(self, on_audio: Callable[[np.ndarray], None]) -> None:
        def on_buffer(buffer) -> None:
            # Called on catap's worker thread, not the Core Audio thread.
            sound = buffer.format
            frames = frames_from_buffer(buffer.data, sound.num_channels, sound.bits_per_sample, sound.sample_type)
            if frames is None or not len(frames):
                return
            rate = int(round(sound.sample_rate))
            on_audio(frames if rate == self.sample_rate else self._convert(frames.mean(axis=1), rate))

        try:
            try:
                session = self._catap.record_system_audio(on_buffer=on_buffer, mute=False)
            except TypeError:  # a version whose system-wide recording takes no mute setting
                session = self._catap.record_system_audio(on_buffer=on_buffer)
            session.start()
        except Exception as error:
            raise CaptureError(f"Could not record the computer sound: {error}") from error
        self._session = session

    def _convert(self, mono: np.ndarray, rate: int) -> np.ndarray:
        import soxr

        if self._converter_rate != rate:
            self._converter = soxr.ResampleStream(rate, self.sample_rate, 1, dtype="float32")
            self._converter_rate = rate
        return self._converter.resample_chunk(mono.astype(np.float32))

    def stop(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            try:
                session.stop()
            except Exception:
                pass  # the microphone track and the files must still be closed properly
