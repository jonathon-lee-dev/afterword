"""The Mac and Linux parts that can be checked on any computer: what is read from the sound system and
what is written for starting at login. None of it has been run on a Mac or on Linux yet."""

import plistlib
import sys

import numpy as np
import pytest

from app import autostart
from app.capture import CaptureError, system_linux
from app.store.paths import REPO_ROOT

PACTL_SINKS = """Sink #47
\tState: SUSPENDED
\tName: alsa_output.pci-0000_00_1f.3.analog-stereo
\tDescription: Built-in Audio Analog Stereo
\tDriver: PipeWire
\tProperties:
\t\tdevice.description = "Built-in Audio"

Sink #61
\tState: RUNNING
\tName: bluez_output.AA_BB_CC_DD_EE_FF.1
\tDescription: Jabra Evolve2 65
\tDriver: PipeWire

Sink #70
\tName: plain_sink
\tDriver: PipeWire
"""

PACTL_INFO = """Server String: /run/user/1000/pulse/native
Server Name: PulseAudio (on PipeWire 1.0.5)
Default Sink: bluez_output.AA_BB_CC_DD_EE_FF.1
Default Source: alsa_input.pci-0000_00_1f.3.analog-stereo
"""


def test_linux_outputs_are_read_from_pactl():
    assert system_linux.parse_sinks(PACTL_SINKS) == [
        ("alsa_output.pci-0000_00_1f.3.analog-stereo", "Built-in Audio Analog Stereo"),
        ("bluez_output.AA_BB_CC_DD_EE_FF.1", "Jabra Evolve2 65"),
        ("plain_sink", "plain_sink"),  # no description: shown by its name
    ]
    assert system_linux.parse_default_sink(PACTL_INFO) == "bluez_output.AA_BB_CC_DD_EE_FF.1"
    assert system_linux.parse_default_sink("Server Name: x\n") is None


def _fake_pactl(monkeypatch, parec=True):
    monkeypatch.setattr(system_linux.shutil, "which", lambda name: f"/usr/bin/{name}" if parec or name != "parec" else None)
    monkeypatch.setattr(system_linux, "_run", lambda *arguments: PACTL_SINKS if arguments[0] == "list" else PACTL_INFO)


def test_linux_output_list_marks_the_default(monkeypatch):
    _fake_pactl(monkeypatch)
    devices = system_linux.output_devices()
    assert [(d.name, d.is_default) for d in devices] == [
        ("Built-in Audio Analog Stereo", False), ("Jabra Evolve2 65", True), ("plain_sink", False),
    ]
    _fake_pactl(monkeypatch, parec=False)
    assert system_linux.output_devices() == []  # nothing to record with
    with pytest.raises(CaptureError):
        system_linux.SystemSource()


def test_linux_records_the_chosen_outputs_monitor(monkeypatch):
    _fake_pactl(monkeypatch)
    default = system_linux.SystemSource()
    assert default.device_name == "Jabra Evolve2 65" and default.sample_rate == 48_000
    assert "--device=@DEFAULT_MONITOR@" in default.command()
    assert "--device=@DEFAULT_MONITOR@" in system_linux.SystemSource("Jabra Evolve2 65").command()
    other = system_linux.SystemSource("Built-in Audio Analog Stereo")
    assert other.device_name == "Built-in Audio Analog Stereo"
    assert "--device=alsa_output.pci-0000_00_1f.3.analog-stereo.monitor" in other.command()
    assert "--format=float32le" in other.command() and "--raw" in other.command()
    gone = system_linux.SystemSource("A headset since unplugged")
    assert "--device=@DEFAULT_MONITOR@" in gone.command()


def test_linux_sound_bytes_become_frames_and_a_partial_frame_waits():
    samples = np.array([0.5, -0.5, 0.25, -0.25], dtype="<f4").tobytes()
    frames = system_linux.frames_from_bytes(samples + b"\x00\x00\x80")  # three bytes of the next frame
    assert frames.shape == (2, 2) and frames.dtype == np.float32
    assert frames.tolist() == [[0.5, -0.5], [0.25, -0.25]]


def test_a_mac_launch_agent_starts_the_app_hidden_from_its_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(autostart, "_platform", lambda: "darwin")
    monkeypatch.setattr(autostart.Path, "home", classmethod(lambda cls: tmp_path))
    assert autostart.available()
    assert autostart.shortcut_path() == tmp_path / "Library" / "LaunchAgents" / "afterword.app.plist"
    agent = plistlib.loads(autostart.mac_agent())
    program, arguments = autostart.command()
    assert agent["ProgramArguments"] == [program, "-X", "utf8", "-m", "app.main", "--tray"]
    assert agent["WorkingDirectory"] == str(REPO_ROOT) and agent["RunAtLoad"] is True

    settings = _Settings()
    autostart.turn_on(settings)
    assert autostart.is_on() and plistlib.loads(autostart.shortcut_path().read_bytes())["Label"] == "afterword.app"
    autostart.turn_off(settings)
    assert not autostart.shortcut_path().exists() and not autostart.is_on()


def test_a_linux_autostart_entry_and_its_off_switch(monkeypatch, tmp_path):
    monkeypatch.setattr(autostart, "_platform", lambda: "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    assert autostart.shortcut_path() == tmp_path / "config" / "autostart" / "afterword.desktop"
    settings = _Settings()
    autostart.turn_on(settings)
    text = autostart.shortcut_path().read_text(encoding="utf-8")
    assert text.startswith("[Desktop Entry]\n") and f"Path={REPO_ROOT}\n" in text
    assert "-m app.main --tray\n" in text
    assert autostart.is_on()

    # Turned off in the desktop's own startup settings: the file stays, but it is off, and is not remade.
    autostart.shortcut_path().write_text(text.replace("X-GNOME-Autostart-enabled=true", "X-GNOME-Autostart-enabled=false"), encoding="utf-8")
    assert not autostart.is_on()
    autostart.shortcut_path().write_text(text + "Hidden=true\n", encoding="utf-8")
    assert not autostart.is_on()
    autostart.turn_on(settings)  # switched on here: on again
    assert autostart.is_on()
    autostart.turn_off(settings)
    assert not autostart.shortcut_path().exists()


def test_desktop_entry_arguments_are_quoted():
    assert autostart.desktop_quote("/opt/afterword/.venv/bin/python") == "/opt/afterword/.venv/bin/python"
    assert autostart.desktop_quote("/home/alex/My Apps/Afterword") == '"/home/alex/My Apps/Afterword"'
    assert autostart.desktop_quote('/a "b" $c') == '"/a \\"b\\" \\$c"'
    assert autostart.desktop_quote("/100%/x") == "/100%%/x"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no GECOS field")
def test_the_owner_name_comes_from_the_account_elsewhere():
    from app import windows_name

    assert isinstance(windows_name.windows_name(), str)


class _Settings:
    def __init__(self):
        self.values = {}

    def get_setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value
