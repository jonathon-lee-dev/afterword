import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from app.capture import CaptureError
from app.capture.mic_check import assess
from app.capture.recorder import Recorder, TrackWriter, silence_needed
from app.capture.system_mac import SystemSource, frames_from_buffer, output_devices
from app.pipeline.audio import load_track, repair, unfinished

RATE = 48_000

# Records a few seconds of a tone with the recorder's own track writer, then dies the way a crash
# does: no Stop, nothing closed.
_CRASHING_RECORDER = """
import os, sys
from pathlib import Path
import numpy as np
from app.capture.recorder import TrackWriter
clock = [0.0]
writer = TrackWriter(Path(sys.argv[1]), 48_000, 0.0, clock=lambda: clock[0])
writer.start()
for i in range(300):  # three seconds in 10 ms buffers
    clock[0] = (i + 1) / 100
    writer.push(np.full(480, 0.25 if i % 2 else -0.25, dtype=np.float32))
while writer.seconds_written < 3.0:
    pass
os._exit(1)
"""


def _crashed_recording(path: Path) -> Path:
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-c", _CRASHING_RECORDER, str(path)], cwd=root, check=False, timeout=60)
    return path


class _Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_no_silence_is_added_while_chunks_keep_up_with_the_clock():
    assert silence_needed(frames_written=RATE, chunk_frames=4800, arrival_seconds=1.1, sample_rate=RATE) == 0
    # A buffer that arrives a little late is jitter, not a gap.
    assert silence_needed(frames_written=RATE, chunk_frames=4800, arrival_seconds=1.25, sample_rate=RATE) == 0


def test_a_gap_in_delivery_is_filled_up_to_where_the_chunk_belongs():
    # One second written, then nothing for ten seconds, then a 0.1 s chunk arriving at 11.1 s.
    assert silence_needed(frames_written=RATE, chunk_frames=4800, arrival_seconds=11.1, sample_rate=RATE) == 10 * RATE


def test_track_keeps_the_shared_timeline_across_a_gap(tmp_path):
    clock = _Clock()
    writer = TrackWriter(tmp_path / "system.flac", RATE, started=clock.now, clock=clock)
    tone = np.full((4800, 2), 0.25, dtype=np.float32)  # stereo, mixed down to mono

    clock.now += 3.0  # nothing was playing for the first three seconds
    writer.push(tone)
    clock.now += 0.1
    writer.push(tone)
    clock.now += 5.0  # silence again
    writer.push(tone)
    clock.now += 1.0
    writer.start()
    writer.finish()

    samples, rate = sf.read(tmp_path / "system.flac", dtype="float32")
    assert rate == RATE and samples.ndim == 1
    assert len(samples) == round(9.1 * RATE)  # as long as the clock says the recording was
    assert not samples[: round(2.9 * RATE)].any()  # padded up to the first buffer
    assert np.allclose(samples[round(2.95 * RATE) : round(3.05 * RATE)], 0.25, atol=1e-4)
    assert not samples[round(3.2 * RATE) : round(7.9 * RATE)].any()  # the gap is silence
    assert np.allclose(samples[round(8.02 * RATE) : round(8.08 * RATE)], 0.25, atol=1e-4)


def test_level_meter_reports_the_peak_since_it_was_last_read(tmp_path):
    clock = _Clock()
    writer = TrackWriter(tmp_path / "mic.flac", RATE, started=clock.now, clock=clock)
    writer.start()
    clock.now += 0.1
    writer.push(np.full(4800, 0.5, dtype=np.float32))
    clock.now += 0.1
    writer.finish()
    assert round(writer.level_dbfs(), 1) == -6.0
    assert writer.level_dbfs() == -120.0


class _FakeSource:
    def __init__(self, name, rate):
        self.device_name, self.sample_rate = name, rate
        self.on_audio = None

    def start(self, on_audio):
        self.on_audio = on_audio

    def stop(self):
        self.on_audio = None


def test_recorder_writes_both_tracks_at_each_devices_own_rate(tmp_path):
    mic, system = _FakeSource("Table mic", 44_100), _FakeSource("Speakers", 48_000)
    recorder = Recorder(tmp_path / "meeting", mic, system)
    recorder.start()
    mic.on_audio(np.full(4410, 0.1, dtype=np.float32))
    system.on_audio(np.full((4800, 2), 0.2, dtype=np.float32))
    seconds = recorder.stop()

    assert recorder.devices == {"mic": "Table mic", "system": "Speakers"}
    assert recorder.errors() == {}
    mic_info, system_info = sf.info(tmp_path / "meeting" / "mic.flac"), sf.info(tmp_path / "meeting" / "system.flac")
    assert (mic_info.samplerate, system_info.samplerate) == (44_100, 48_000)
    assert mic_info.channels == system_info.channels == 1
    # Both files cover the same stretch of time.
    assert abs(mic_info.duration - system_info.duration) < 0.05
    assert abs(mic_info.duration - seconds) < 0.5


class _StuckSource(_FakeSource):
    """A device that fails to stop, as one unplugged mid-meeting can."""

    def stop(self):
        raise RuntimeError("Unanticipated host error")


def test_a_device_that_will_not_stop_still_lets_the_files_close(tmp_path):
    mic, system = _StuckSource("USB mic", RATE), _FakeSource("Speakers", RATE)
    recorder = Recorder(tmp_path / "meeting", mic, system)
    recorder.start()
    mic.on_audio(np.full(4800, 0.1, dtype=np.float32))
    recorder.stop()  # does not raise
    assert "did not stop cleanly" in recorder.errors()["mic"]
    assert system.on_audio is None  # the other device was stopped too
    assert sf.info(tmp_path / "meeting" / "mic.flac").frames > 0  # closed properly: readable
    mic.on_audio(np.full(4800, 0.1, dtype=np.float32))  # it keeps delivering: let go, not queued
    assert recorder._writers["mic"]._queue.empty()


def test_a_track_that_failed_to_write_stops_queueing_sound(tmp_path):
    clock = _Clock()
    writer = TrackWriter(tmp_path / "mic.flac", RATE, started=clock.now, clock=clock)
    writer.error = "No space left on the disk"
    writer.push(np.full(4800, 0.1, dtype=np.float32))
    assert writer._queue.empty()  # nothing piles up in memory for an hour


def test_a_file_that_cannot_be_made_stops_whatever_had_started(tmp_path, monkeypatch):
    import app.capture.recorder as recorder_module

    mic, system = _FakeSource("Mic", RATE), _FakeSource("Speakers", RATE)
    made = []

    def writer(path, *args, **kwargs):
        if made:
            raise OSError("Disk full")
        made.append(path)
        return TrackWriter(path, *args, **kwargs)

    monkeypatch.setattr(recorder_module, "TrackWriter", writer)
    with pytest.raises(CaptureError, match="could not start"):
        Recorder(tmp_path / "meeting", mic, system).start()
    assert mic.on_audio is None  # the microphone that had started is not left recording


def test_a_recording_cut_short_by_a_crash_can_still_be_processed(tmp_path):
    path = _crashed_recording(tmp_path / "mic.flac")
    assert unfinished(path)  # the crash left it without its length, which libsndfile cannot read past

    track = load_track(path, "mic", repair_unfinished=True)  # what processing does: it is repaired first

    assert not unfinished(path)
    # All but the block the encoder was still filling when it died (4096 frames, under 0.1 s).
    assert 2.9 <= track.duration <= 3.0
    assert sf.info(path).duration == pytest.approx(track.duration)
    assert round(track.peak_dbfs) == -12
    assert not list(tmp_path.glob("*.repairing*"))


def test_repair_keeps_every_sample_and_drops_only_a_block_cut_off_part_way(tmp_path):
    path = _crashed_recording(tmp_path / "mic.flac")
    whole = tmp_path / "whole.flac"
    whole.write_bytes(path.read_bytes())
    with open(path, "r+b") as f:  # a last block only partly on disk, as after a power cut
        f.truncate(path.stat().st_size - 100)

    seconds_whole, seconds_cut = repair(whole), repair(path)

    assert seconds_whole - seconds_cut == pytest.approx(4096 / RATE)
    kept, _ = sf.read(path, dtype="int32")
    original, _ = sf.read(whole, dtype="int32")
    assert np.array_equal(kept, original[: len(kept)])


def test_a_file_chosen_by_the_user_is_only_read_even_without_its_length(tmp_path):
    path = _crashed_recording(tmp_path / "sample.flac")  # like a file from a streaming encoder
    before = path.read_bytes()

    track = load_track(path, "sample")  # what a voice sample from a file does

    assert 2.9 <= track.duration <= 3.0
    assert path.read_bytes() == before and unfinished(path)
    assert sorted(item.name for item in tmp_path.iterdir()) == ["sample.flac"]


def test_repair_keeps_the_original_when_it_stops_at_damage_part_way(tmp_path):
    path = tmp_path / "mic.flac"
    noise = np.random.default_rng(1).uniform(-0.5, 0.5, RATE * 90).astype(np.float32)  # noise packs badly: a big file
    sf.write(path, noise, RATE, format="FLAC")
    size = path.stat().st_size
    assert size > 1_000_000
    with open(path, "r+b") as f:  # damage a third of the way in
        f.seek(size // 3)
        f.write(b"\xff" * 4096)

    repair(path)

    kept = tmp_path / "mic.before-repair.flac"
    assert kept.is_file() and kept.stat().st_size == size
    assert path.stat().st_size < size * 0.9


def test_a_finished_recording_is_not_touched(tmp_path):
    clock = _Clock()
    writer = TrackWriter(tmp_path / "mic.flac", RATE, started=clock.now, clock=clock)
    writer.start()
    clock.now += 1.0
    writer.push(np.full(RATE, 0.25, dtype=np.float32))
    writer.finish()
    before = (tmp_path / "mic.flac").stat().st_mtime_ns

    assert not unfinished(tmp_path / "mic.flac")
    assert load_track(tmp_path / "mic.flac", "mic").duration == pytest.approx(1.0)
    assert (tmp_path / "mic.flac").stat().st_mtime_ns == before
    assert not unfinished(tmp_path / "missing.flac")


def test_mac_tap_buffers_become_float_frames():
    stereo = np.array([[0.5, -0.5], [0.25, 0.0]], dtype=np.float32)
    assert np.array_equal(frames_from_buffer(stereo.tobytes(), 2, 32, "float"), stereo)

    whole = np.array([16384, -32768, 0], dtype=np.int16)
    assert np.allclose(frames_from_buffer(whole.tobytes(), 1, 16, "signed_integer")[:, 0], [0.5, -1.0, 0.0])

    assert frames_from_buffer(b"\x00" * 6, 1, 24, "signed_integer") is None  # a format it cannot read


def test_mac_capture_says_so_plainly_when_it_cannot_run_here():
    # On anything but macOS 14.2 or later the microphone-only fallback applies.
    if sys.platform != "darwin":
        assert output_devices() == []
        with pytest.raises(CaptureError, match="microphone is still recorded"):
            SystemSource()


def _speech(level, noise, seconds=5):
    rng = np.random.default_rng(1)
    samples = rng.standard_normal(seconds * RATE).astype(np.float32) * noise
    burst = slice(RATE, 3 * RATE)
    samples[burst] += np.sin(np.arange(2 * RATE) * 2 * np.pi * 200 / RATE).astype(np.float32) * level
    return samples


def test_microphone_check_verdicts():
    assert assess(_speech(0.2, 0.001), RATE).verdict == "ok"
    assert assess(_speech(0.005, 0.0001), RATE).verdict == "too-quiet"
    assert assess(np.clip(_speech(1.5, 0.001), -1, 1), RATE).verdict == "clipping"
    assert assess(_speech(0.05, 0.03), RATE).verdict == "noisy"
    assert assess(np.zeros(RATE, dtype=np.float32), RATE).verdict == "silent"


def test_the_microphone_list_is_read_afresh_only_while_no_microphone_is_open(monkeypatch):
    """PortAudio lists the devices once, when it starts. Restarting it shows a headset plugged in since, but
    must never happen under an open stream (a recording, a check, a voice sample)."""
    import sounddevice as sd

    from app.capture import mic

    restarted = []
    monkeypatch.setattr(sd, "_terminate", lambda: restarted.append("stop"))
    monkeypatch.setattr(sd, "_initialize", lambda: restarted.append("start"))
    monkeypatch.setattr(mic, "_open_streams", 1)
    assert not mic.rescan() and restarted == []
    monkeypatch.setattr(mic, "_open_streams", 0)
    assert mic.rescan() and restarted == ["stop", "start"]