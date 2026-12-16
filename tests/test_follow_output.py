"""The computer sound follows Windows' default output device when it changes part way through a recording
(a headset put on in the middle of a call): app/capture/system_win.py, SystemSource.follow_default."""

import sys
from types import SimpleNamespace

import numpy as np
import pytest

from app.capture import CaptureError, system_win
from app.capture.recorder import Recorder

SPEAKERS = {"name": "Speakers (Laptop)", "index": 3, "maxInputChannels": 2, "defaultSampleRate": 48_000.0}
HEADSET = {"name": "Headphones (USB headset)", "index": 7, "maxInputChannels": 2, "defaultSampleRate": 44_100.0}
MONITOR = {"name": "Monitor (HDMI)", "index": 5, "maxInputChannels": 2, "defaultSampleRate": 48_000.0}


class _Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class _Stream:
    def __init__(self, world, name, rate, channels, callback):
        self.world, self.name, self.rate, self.channels, self.callback = world, name, rate, channels, callback
        self.open = True

    def play(self, seconds: float = 0.1, level: float = 0.25) -> None:
        """The device plays: its loopback hands over a block, as Windows does while anything plays to it."""
        frames = np.full((int(self.rate * seconds), self.channels), level, dtype=np.float32)
        self.callback(frames.tobytes(), len(frames), None, 0)

    def stop_stream(self):
        if self.name in self.world.gone:
            raise OSError("Unanticipated host error")  # an unplugged device does not stop cleanly

    def close(self):
        self.open = False


class _World:
    """The computer's output devices, as they are now, and a stand-in for the pyaudiowpatch module.
    Like the real library, each PyAudio() sees the devices as they were when it was made."""

    paFloat32, paContinue = 1, 0

    def __init__(self, devices, default):
        self.devices, self.default = list(devices), default
        self.default_id = f"id of {default}"
        self.gone: set[str] = set()
        self.will_not_open: set[str] = set()
        self.streams: list[_Stream] = []
        self.started = self.ended = self.asked = 0
        world = self

        class PyAudio:
            def __init__(self):
                world.started += 1
                self.devices, self.default = [dict(d) for d in world.devices], world.default

            def get_loopback_device_info_generator(self):
                return ({**d, "name": d["name"] + " [Loopback]"} for d in self.devices)

            def get_default_wasapi_loopback(self):
                found = next((d for d in self.devices if d["name"] == self.default), None)
                if found is None:
                    raise LookupError("no default device")
                return {**found, "name": found["name"] + " [Loopback]"}

            def open(self, format, channels, rate, input, input_device_index, frames_per_buffer, stream_callback):
                device = next(d for d in self.devices if d["index"] == input_device_index)
                if device["name"] in world.will_not_open:
                    raise OSError("Invalid device")
                stream = _Stream(world, device["name"], rate, channels, stream_callback)
                world.streams.append(stream)
                return stream

            def terminate(self):
                world.ended += 1

        self.PyAudio = PyAudio

    def make_default(self, device, plugged_in=True):
        if plugged_in and device not in self.devices:
            self.devices.append(device)
        self.default, self.default_id = device["name"], f"id of {device['name']}"

    def which_default(self) -> str:
        self.asked += 1
        return self.default_id

    def stream(self, device) -> _Stream:
        return next(s for s in reversed(self.streams) if s.name == device["name"] and s.open)


@pytest.fixture
def world(monkeypatch):
    world = _World([SPEAKERS, MONITOR], SPEAKERS["name"])
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", world)
    return world


def _recording(world, device_name=None):
    clock, heard = _Clock(), []
    source = system_win.SystemSource(device_name, default_id=world.which_default, clock=clock)
    source.start(heard.append)
    return source, clock, heard


def test_a_headset_put_on_mid_call_is_followed_once_the_speakers_fall_silent(world):
    source, clock, heard = _recording(world)
    assert source.device_name == SPEAKERS["name"] and source.sample_rate == 48_000
    world.stream(SPEAKERS).play()
    assert heard[0].shape == (4800, 2)  # the first device's sound is passed on as it arrives

    world.make_default(HEADSET)  # plugged in: Windows and Teams now play through it
    clock.now += 1.0
    assert source.follow_default() is None  # the speakers have only just stopped: not yet
    clock.now += 3.0
    assert source.follow_default() == HEADSET["name"]
    assert source.device_name == HEADSET["name"] and source.sample_rate == 48_000  # the track keeps its rate
    assert world.started == 2 and world.ended == 1  # the sound library started afresh, to see the headset

    del heard[:]
    for _ in range(10):
        world.stream(HEADSET).play()  # 44.1 kHz stereo
    sound = np.concatenate(heard)
    assert sound.ndim == 1 and abs(len(sound) - 48_000) < 2400  # one channel, at the track's 48 kHz
    assert abs(float(np.median(sound)) - 0.25) < 0.01
    source.stop()
    assert all(not stream.open for stream in world.streams) and world.ended == 2


def test_a_call_still_playing_through_the_speakers_is_not_left(world):
    source, clock, heard = _recording(world)
    world.make_default(HEADSET)
    for _ in range(10):  # Teams was set to the speakers and stays on them
        clock.now += 1.0
        world.stream(SPEAKERS).play()
        assert source.follow_default() is None
    assert source.device_name == SPEAKERS["name"] and world.started == 1 and len(heard) == 10
    source.stop()


def test_silence_still_arriving_from_the_speakers_does_not_hold_the_recording_there(world):
    """Another program holding the speakers open (a browser tab, say) makes Windows send silence from them
    for as long as it does: the call, now on the headset, must still be followed."""
    source, clock, heard = _recording(world)
    world.make_default(HEADSET)
    for _ in range(8):
        clock.now += 0.5
        world.stream(SPEAKERS).play(level=0.0)
        followed = source.follow_default()
        if followed:
            break
    assert followed == HEADSET["name"] and clock.now == pytest.approx(103.0)
    del heard[:]
    world.stream(SPEAKERS).play(level=0.0)  # the speakers' silence is not what is recorded now
    world.stream(HEADSET).play()
    assert len(heard) == 1 and float(np.abs(heard[0]).max()) > 0.2
    clock.now += 5.0
    world.stream(SPEAKERS).play(level=0.0)  # nor does it take over when the headset pauses
    assert len(heard) == 1 and source.device_name == HEADSET["name"]
    source.stop()


def test_nothing_is_asked_while_sound_arrives_and_only_now_and_then_while_it_does_not(world):
    source, clock, _ = _recording(world)
    asked_at_start = world.asked
    for _ in range(20):  # ten seconds of a call
        clock.now += 0.5
        world.stream(SPEAKERS).play()
        source.follow_default()
    assert world.asked == asked_at_start
    for _ in range(20):  # ten seconds of nothing playing
        clock.now += 0.5
        assert source.follow_default() is None  # the default has not changed
    assert 3 <= world.asked - asked_at_start <= 5
    assert world.started == 1  # and the sound library was never restarted
    source.stop()


def test_a_device_picked_by_name_is_kept(world):
    """The user chose the monitor because Teams plays through it: the default changing is no reason to leave it."""
    source, clock, _ = _recording(world, MONITOR["name"])
    world.make_default(HEADSET)
    clock.now += 60.0
    assert source.follow_default() is None and source.device_name == MONITOR["name"]
    assert world.asked == 0
    source.stop()


def test_whichever_of_the_two_devices_is_playing_is_recorded(world):
    source, clock, heard = _recording(world)
    world.make_default(HEADSET)
    clock.now += 4.0
    assert source.follow_default() == HEADSET["name"]
    world.stream(HEADSET).play()
    del heard[:]

    world.stream(SPEAKERS).play()  # a sound on the speakers while the headset is in use: not mixed in
    assert heard == [] and source.device_name == HEADSET["name"]
    clock.now += 2.0  # the headset has gone quiet, and the call is back on the speakers
    world.stream(SPEAKERS).play()
    assert len(heard) == 1 and heard[0].shape == (4800,) and source.device_name == SPEAKERS["name"]
    world.stream(HEADSET).play()  # and the other way round only after the speakers fall silent
    assert len(heard) == 1
    clock.now += 2.0
    world.stream(HEADSET).play()
    assert len(heard) == 2 and source.device_name == HEADSET["name"]
    source.stop()
    assert all(not stream.open for stream in world.streams)


def test_an_unplugged_device_is_left_for_the_new_default(world):
    source, clock, heard = _recording(world)
    world.gone.add(SPEAKERS["name"])  # a dock unplugged: its speakers are gone, the laptop's monitor takes over
    world.devices.remove(SPEAKERS)
    world.make_default(MONITOR)
    clock.now += 4.0
    assert source.follow_default() == MONITOR["name"]  # the old stream not stopping cleanly does not matter
    world.stream(MONITOR).play()
    assert len(heard) == 1
    source.stop()


def test_the_old_device_is_recorded_on_when_the_new_one_cannot_be_opened(world):
    source, clock, heard = _recording(world)
    world.make_default(HEADSET)
    world.will_not_open.add(HEADSET["name"])
    clock.now += 4.0
    assert source.follow_default() is None and source.device_name == SPEAKERS["name"]
    world.stream(SPEAKERS).play()
    assert len(heard) == 1
    clock.now += 60.0
    assert source.follow_default() is None and world.started == 2  # not tried again for the same default
    source.stop()


def test_the_recording_says_so_when_neither_device_can_be_opened(world, tmp_path):
    clock = _Clock()
    system = system_win.SystemSource(default_id=world.which_default, clock=clock)
    mic = SimpleNamespace(device_name="Mic", sample_rate=48_000, start=lambda on_audio: None, stop=lambda: None)
    recorder = Recorder(tmp_path / "meeting", mic, system, clock=clock)
    recorder.start()
    recorder.check_sources()
    assert recorder.errors() == {}

    world.make_default(HEADSET)
    world.will_not_open.update({HEADSET["name"], SPEAKERS["name"]})
    clock.now += 4.0
    recorder.check_sources()
    assert "the sound moved to another output device, which could not be recorded" in recorder.errors()["system"]
    clock.now += 4.0
    recorder.check_sources()  # nothing more to try, and nothing breaks
    recorder.stop()
    assert world.ended == world.started


def test_the_recorder_follows_the_sound_and_names_the_device_recorded_last(world, tmp_path):
    clock = _Clock()
    system = system_win.SystemSource(default_id=world.which_default, clock=clock)
    mic = SimpleNamespace(device_name="Mic", sample_rate=48_000, start=lambda on_audio: None, stop=lambda: None)
    recorder = Recorder(tmp_path / "meeting", mic, system, clock=clock)
    recorder.start()
    world.make_default(HEADSET)
    clock.now += 4.0
    recorder.check_sources()
    assert recorder.devices == {"mic": "Mic", "system": HEADSET["name"]} and recorder.errors() == {}
    for _ in range(20):
        clock.now += 0.1
        world.stream(HEADSET).play()
    recorder.stop()
    import soundfile as sf

    sound, rate = sf.read(str(tmp_path / "meeting" / "system.flac"), dtype="float32")
    assert rate == 48_000 and abs(len(sound) / rate - 6.0) < 0.2  # four silent seconds, then two from the headset
    assert float(np.abs(sound[: 3 * rate]).max()) == 0.0 and abs(float(np.median(sound[-rate:])) - 0.25) < 0.01


def test_windows_not_saying_which_device_is_the_default_changes_nothing(world):
    def cannot_say():
        raise OSError("COM is not available")

    clock = _Clock()
    source = system_win.SystemSource(default_id=cannot_say, clock=clock)
    source.start(lambda frames: None)
    world.make_default(HEADSET)
    clock.now += 60.0
    assert source.follow_default() is None and world.started == 1
    source.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_says_which_output_device_is_the_default_on_this_computer():
    try:
        first = system_win.default_output_id()
    except OSError:
        pytest.skip("this computer has no output device")
    assert first and system_win.default_output_id() == first
