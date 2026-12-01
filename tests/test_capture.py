import numpy as np
import soundfile as sf

from app.capture.mic_check import assess
from app.capture.recorder import Recorder, TrackWriter, silence_needed

RATE = 48_000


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
