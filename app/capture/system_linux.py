"""Computer sound on Linux: the monitor of a PulseAudio or PipeWire output, recorded with parec.

NOT YET RUN ON LINUX. Written on Windows and waiting for a first test.

PulseAudio, and PipeWire through its PulseAudio service (the default on Ubuntu 22.10+, Fedora 34+
and most current desktops), give every output device a "monitor": what that device is playing.
`parec` and `pactl` come with both (Debian and Ubuntu package: pulseaudio-utils). No driver is
installed and nothing joins the call. If either program is missing, the recorder carries on with
the microphone alone and the record view says why.

A monitor sends sound all the time, silence included, so a pause in it means the recording has
stopped (`steady`, as the microphone).
"""

import shutil
import subprocess
import threading
from collections.abc import Callable

import numpy as np

from . import CaptureError, Device

SAMPLE_RATE = 48_000  # parec converts whatever the device runs at to this
CHANNELS = 2
_BLOCK_FRAMES = SAMPLE_RATE // 20  # 50 ms a block, as on Windows
_DEFAULT_MONITOR = "@DEFAULT_MONITOR@"  # the default output's monitor, as it is when recording starts
_MISSING = (
    "Recording the computer sound needs PulseAudio or PipeWire, with the parec and pactl programs "
    "(package pulseaudio-utils). The microphone is still recorded."
)


def _run(*arguments: str) -> str:
    """The output of one pactl command. Raises CaptureError."""
    if shutil.which("pactl") is None:
        raise CaptureError(_MISSING)
    try:
        result = subprocess.run(["pactl", *arguments], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CaptureError(f"The sound system could not be asked about its devices: {error}") from error
    if result.returncode != 0:
        raise CaptureError(f"The sound system could not be asked about its devices: {result.stderr.strip()}")
    return result.stdout


def parse_sinks(text: str) -> list[tuple[str, str]]:
    """(name, description) of every output in `pactl list sinks`, in its order. The description is the
    name people see in the sound settings, "Built-in Audio Analog Stereo"; a sink without one is shown
    by its name."""
    sinks: list[tuple[str, str]] = []
    name = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Sink #"):
            name = None
        elif stripped.startswith("Name:") and name is None:
            name = stripped.partition(":")[2].strip()
            sinks.append((name, name))
        elif stripped.startswith("Description:") and name is not None and sinks and sinks[-1][0] == name:
            sinks[-1] = (name, stripped.partition(":")[2].strip() or name)
    return sinks


def parse_default_sink(info: str) -> str | None:
    """The default output's name from `pactl info`."""
    for line in info.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "Default Sink":
            return value.strip() or None
    return None


def _sinks() -> tuple[list[tuple[str, str]], str | None]:
    return parse_sinks(_run("list", "sinks")), parse_default_sink(_run("info"))


def output_devices() -> list[Device]:
    try:
        sinks, default = _sinks()
    except CaptureError:
        return []
    if shutil.which("parec") is None:
        return []
    return [Device(description, name == default) for name, description in sinks]


def frames_from_bytes(data: bytes, channels: int = CHANNELS) -> np.ndarray:
    """Packed float32 little-endian samples as frames shaped (frames, channels); a partial frame at the
    end is left out (the caller keeps it for the next block)."""
    samples = np.frombuffer(data[: len(data) // (4 * channels) * 4 * channels], dtype="<f4")
    return samples.reshape(-1, channels).astype(np.float32)


class SystemSource:
    """`device_name` None means the default output device (Teams may use another one)."""

    steady = True  # see recorder.Recorder.check_sources: it can be stopped and started again

    def __init__(self, device_name: str | None = None):
        if shutil.which("parec") is None:
            raise CaptureError(_MISSING)
        sinks, default = _sinks()
        by_description = {description: name for name, description in sinks}
        wanted = by_description.get(device_name) if device_name else None
        if wanted is None or wanted == default:
            # The default output's monitor: PulseAudio picks it when parec connects, so it is right even
            # if the list just read is out of date.
            self._monitor = _DEFAULT_MONITOR
            self.device_name = next((d for n, d in sinks if n == default), "Default output")
        else:
            self._monitor = f"{wanted}.monitor"
            self.device_name = device_name
        self.sample_rate = SAMPLE_RATE
        self._process: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None

    def command(self) -> list[str]:
        return [
            "parec", f"--device={self._monitor}", "--raw", "--format=float32le",
            f"--rate={SAMPLE_RATE}", f"--channels={CHANNELS}", "--latency-msec=50",
            "--client-name=Afterword", "--stream-name=Computer sound",
        ]

    def start(self, on_audio: Callable[[np.ndarray], None]) -> None:
        try:
            process = subprocess.Popen(self.command(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        except OSError as error:
            raise CaptureError(f"Could not record the computer sound: {error}") from error
        self._process = process

        def read() -> None:
            block = _BLOCK_FRAMES * CHANNELS * 4
            left = b""
            stream = process.stdout
            while True:
                data = stream.read1(block) if hasattr(stream, "read1") else stream.read(block)
                if not data:
                    return  # parec ended: stopped, or the device went (the recorder notices the silence)
                data = left + data
                frames = frames_from_bytes(data)
                left = data[len(frames) * CHANNELS * 4:]
                if len(frames):
                    on_audio(frames)

        self._reader = threading.Thread(target=read, name="computer sound", daemon=True)
        self._reader.start()

    def stop(self) -> None:
        process, self._process = self._process, None
        reader, self._reader = self._reader, None
        if process is None:
            return
        try:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        except OSError:
            pass  # gone already
        if reader is not None:
            reader.join(timeout=3)  # parec has ended, so the reader has its last block and stops
        if process.stdout is not None:
            process.stdout.close()
