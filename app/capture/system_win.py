"""Computer sound on Windows: what an output device is playing (WASAPI loopback, PyAudioWPatch).

No driver is installed and nothing joins the call. Windows delivers no data
while nothing is playing; the recorder fills those gaps with silence.

When the device recorded is Windows' default output, and the default changes
part way through (a headset put on in the middle of a call), the recording
follows the sound to the new device: see SystemSource.follow_default.
"""

import ctypes
import threading
import time
from collections.abc import Callable

import numpy as np

from . import CaptureError, Device

_LOOPBACK_SUFFIX = " [Loopback]"

# The device being recorded has sent no sound for this long before a new default device is followed,
# so a call that is plainly still playing through the old device is not interrupted to look.
QUIET_BEFORE_FOLLOWING_SECONDS = 3.0
# How often Windows is asked which device is the default, while the recorded one is quiet.
LOOK_EVERY_SECONDS = 2.0
# After following, the old device stays open too, and whichever of the two is playing is recorded:
# the other takes over, when it has sound, once the one in use has sent none for this long. So a pause
# in a call that stayed on the old device costs at most this much of what is said next.
TAKE_OVER_AFTER_SECONDS = 1.0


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


class _Guid(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


def default_output_id() -> str:
    """Windows' own id of the default output device, asked of Windows directly (about 10 ms).

    The sound library lists the devices once, when it starts, so it cannot say that the default has
    changed since. Raises OSError when Windows will not say."""
    ole32 = ctypes.OleDLL("ole32")  # our own handle, so the types set here affect nobody else
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    ole32.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(_Guid)]
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_Guid), ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None
    ole32.CoUninitialize.restype = None

    def guid(text: str) -> _Guid:
        value = _Guid()
        ole32.CLSIDFromString(text, ctypes.byref(value))
        return value

    def method(pointer: ctypes.c_void_p, index: int, *argtypes):
        """The index-th function of a COM object."""
        table = ctypes.cast(ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(table[index])

    try:
        ole32.CoInitializeEx(None, 0)
        ours = True
    except OSError:
        ours = False  # this thread uses COM another way already, which serves as well
    try:
        enumerator = ctypes.c_void_p()
        ole32.CoCreateInstance(
            ctypes.byref(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 0x17,  # MMDeviceEnumerator
            ctypes.byref(guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), ctypes.byref(enumerator),  # IMMDeviceEnumerator
        )
        try:
            device = ctypes.c_void_p()
            # GetDefaultAudioEndpoint(eRender, eConsole): the device ordinary sound plays through.
            method(enumerator, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(enumerator, 0, 0, ctypes.byref(device))
            try:
                text = ctypes.c_void_p()
                method(device, 5, ctypes.POINTER(ctypes.c_void_p))(device, ctypes.byref(text))  # GetId
                try:
                    return ctypes.wstring_at(text.value)
                finally:
                    ole32.CoTaskMemFree(text)
            finally:
                method(device, 2)(device)  # Release
        finally:
            method(enumerator, 2)(enumerator)
    finally:
        if ours:
            ole32.CoUninitialize()


class SystemSource:
    """`device_name` None means the default output device (Teams may use another one).

    `default_id` answers "which output device is Windows' default now?" (default_output_id), and
    `clock` tells the time; both are for tests."""

    def __init__(
        self,
        device_name: str | None = None,
        default_id: Callable[[], str] = default_output_id,
        clock: Callable[[], float] = time.monotonic,
    ):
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
        self.sample_rate = int(info["defaultSampleRate"])  # the track's rate: it stays, whatever device is followed to
        self._stream = None
        self._on_audio: Callable[[np.ndarray], None] | None = None
        self._clock = clock
        # Following the default device: only when the default is what is being recorded. A device the
        # user picked by name, because Teams plays through it, is theirs to keep.
        self._default_id = default_id
        self._follows = default is not None and self.device_name == default
        self._opened_as: str | None = None  # the default device's id when the stream was opened
        if self._follows:
            try:
                self._opened_as = default_id()
            except OSError:
                self._follows = False  # Windows will not say, so a change could never be seen
        self._last_look = 0.0
        self._last_sound = 0.0  # when the device in use last sent anything
        self._others: list[tuple[str, object]] = []  # (name, stream) of the device left behind, still listened to
        self._choosing = threading.Lock()  # held while a block is passed on, so two devices' blocks never mix
        self._closing = False

    def start(self, on_audio: Callable[[np.ndarray], None]) -> None:
        self._on_audio = on_audio
        self._closing = False
        self._last_sound = self._clock()
        self._stream = self._open(self._info, in_use=lambda sounding: True, native=True)

    def _open(self, info: dict, in_use: Callable[[bool], bool], native: bool):
        """Open one device's loopback. A block is passed on when `in_use(whether it holds any sound)` says
        so (asked under the lock). `native`: the device the track's rate came from, passed on as it
        arrives; any other is mixed down to one channel and resampled to the track's rate."""
        import pyaudiowpatch as pyaudio

        name, channels, rate = _display_name(info), int(info["maxInputChannels"]), int(info["defaultSampleRate"])
        resampler = None
        if not native and rate != self.sample_rate:
            import soxr

            resampler = soxr.ResampleStream(rate, self.sample_rate, 1, dtype="float32")

        def callback(in_data, frame_count, time_info, status):
            frames = np.frombuffer(in_data, dtype=np.float32).reshape(-1, channels).copy()
            sounding = bool(frames.any())  # not the silence Windows sends while a program holds a device and plays nothing
            with self._choosing:
                if not self._closing and in_use(sounding) and self._on_audio is not None:
                    if sounding:
                        self._last_sound = self._clock()
                    if not native:
                        frames = frames.mean(axis=1)
                        if resampler is not None:
                            frames = resampler.resample_chunk(frames)
                    if len(frames):
                        self._on_audio(frames)
            return None, pyaudio.paContinue

        try:
            return self._audio.open(
                format=pyaudio.paFloat32,
                channels=channels,
                rate=rate,
                input=True,
                input_device_index=info["index"],
                frames_per_buffer=rate // 20,
                stream_callback=callback,
            )
        except OSError as error:
            raise CaptureError(f"Could not record the sound of \"{name}\": {error}") from error

    def follow_default(self) -> str | None:
        """While recording, follow the sound to a new default output device: a headset put on part way
        through a call, which Windows and Teams then play through, leaving the device recorded so far
        silent for the rest of the meeting. Called every half second or so by the recorder's watcher.

        Nothing happens unless the default device is what was being recorded, it has sent no sound for
        QUIET_BEFORE_FOLLOWING_SECONDS (silence does not count: Windows goes on sending it for as long
        as any program holds the device), and Windows says the default is now another device. Then the
        new default is opened, and the old device again beside it if it is still there, and whichever
        of the two is playing is recorded. The sound library has to start afresh to see a device
        plugged in since it started, so about half a second is not listened to (0.59 s on the test PC).

        Returns the name of the device now recorded when it changed, else None. Raises CaptureError
        when the devices were let go and neither could be opened again."""
        if not self._follows or self._stream is None or self._on_audio is None:
            return None
        now = self._clock()
        if now - self._last_sound < QUIET_BEFORE_FOLLOWING_SECONDS or now - self._last_look < LOOK_EVERY_SECONDS:
            return None
        self._last_look = now
        try:
            default_id = self._default_id()
        except OSError:
            return None
        if default_id == self._opened_as:
            return None
        self._opened_as = default_id
        return self._follow()

    def _follow(self) -> str | None:
        import pyaudiowpatch as pyaudio

        before = self.device_name
        self._close_streams()
        self._audio.terminate()
        self._audio = pyaudio.PyAudio()  # lists the devices afresh
        try:
            devices, default = _loopback_devices(self._audio)
        except Exception as error:  # noqa: BLE001 - reported by the caller; the microphone records on
            raise CaptureError(f"The output devices could not be listed again: {error}") from error
        named = {_display_name(d): d for d in devices}
        first = named.get(default) or named.get(before)
        if first is None:
            raise CaptureError("No output device was found to record the computer sound from.")
        self._closing = False
        self._last_sound = self._clock()
        failed = None
        for name in dict.fromkeys((_display_name(first), before)):  # the new default, then the device left behind
            if name not in named:
                continue
            try:
                stream = self._open(named[name], in_use=self._in_use(name), native=False)
            except CaptureError as error:
                failed = failed or error
                continue
            if self._stream is None:
                self._stream, self.device_name = stream, name
            else:
                self._others.append((name, stream))
        if self._stream is None:
            raise failed or CaptureError("The computer sound could not be opened again.")
        return self.device_name if self.device_name != before else None

    def _in_use(self, name: str) -> Callable[[bool], bool]:
        """Whether blocks from the device `name` are the ones recorded now. The other device takes over
        when it sends sound while the one in use has sent none for TAKE_OVER_AFTER_SECONDS."""

        def in_use(sounding: bool) -> bool:
            if self.device_name == name:
                return True
            if not sounding or self._clock() - self._last_sound < TAKE_OVER_AFTER_SECONDS:
                return False
            self._swap_to(name)
            return True

        return in_use

    def _swap_to(self, name: str) -> None:
        for index, (other, stream) in enumerate(self._others):
            if other == name:
                self._others[index] = (self.device_name, self._stream)
                self._stream, self.device_name = stream, name
                return

    def _close_streams(self) -> Exception | None:
        """Stop and close every stream. Returns the first thing that went wrong, if anything did (a device
        that has gone cannot be stopped cleanly); the rest are closed all the same."""
        self._closing = True
        with self._choosing:  # not while a block is passed on, or one device takes over from the other
            streams = [self._stream, *(stream for _, stream in self._others)]
            self._stream, self._others = None, []
        # The lock is let go first: stopping a stream waits for its callback, which may be waiting for the lock.
        problem = None
        for stream in streams:
            if stream is None:
                continue
            try:
                try:
                    stream.stop_stream()
                finally:
                    stream.close()  # even if stopping failed (the device gone), so it stops delivering sound
            except Exception as error:  # noqa: BLE001 - the others still have to be closed
                problem = problem or error
        return problem

    def stop(self) -> None:
        audio, self._audio = self._audio, None
        try:
            problem = self._close_streams()
        finally:
            if audio is not None:
                audio.terminate()
        if problem is not None:
            raise problem
