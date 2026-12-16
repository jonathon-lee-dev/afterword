"""Microphone check before recording: a five-second level and noise test (plan.md section 3.2, lever 1)."""

import math
from dataclasses import dataclass

import numpy as np

CHECK_SECONDS = 5.0

# Speech peaking at or above this is clipping.
CLIPPING_DBFS = -1.0
# Speech quieter than this is too quiet to transcribe well.
QUIET_DBFS = -40.0
# Speech should stand at least this far above the room noise.
MIN_SPEECH_OVER_NOISE_DB = 15.0

_FRAME_SECONDS = 0.05
_FLOOR_DBFS = -120.0


@dataclass(frozen=True)
class MicCheck:
    verdict: str  # "ok", "clipping", "too-quiet", "noisy" or "silent"
    message: str
    peak_dbfs: float
    speech_dbfs: float
    noise_dbfs: float


def _dbfs(value: float) -> float:
    return 20 * math.log10(value) if value > 0 else _FLOOR_DBFS


def assess(samples: np.ndarray, sample_rate: int, quiet_dbfs: float = QUIET_DBFS) -> MicCheck:
    """Judge a few seconds of someone talking at the distance they will sit at.

    `quiet_dbfs` is the speech level below which it is too quiet: a voice sample, which is made
    louder before use, passes a lower one."""
    mono = samples if samples.ndim == 1 else samples.mean(axis=1)
    frame = max(int(_FRAME_SECONDS * sample_rate), 1)
    usable = len(mono) // frame * frame
    if usable == 0 or not np.any(mono):
        return MicCheck("silent", "The microphone is sending no sound. Check that it is not muted.", *[_FLOOR_DBFS] * 3)

    loudness = np.sqrt((mono[:usable].reshape(-1, frame) ** 2).mean(axis=1))
    peak = round(_dbfs(float(np.abs(mono).max())), 1)
    speech = round(_dbfs(float(np.percentile(loudness, 95))), 1)
    noise = round(_dbfs(float(np.percentile(loudness, 10))), 1)

    if peak >= CLIPPING_DBFS:
        verdict, message = "clipping", "Too loud: the sound is distorting. Lower the microphone level or move it further away."
    elif speech < quiet_dbfs:
        verdict, message = "too-quiet", "Too quiet. Raise the microphone level or move the microphone closer to the speakers."
    elif speech - noise < MIN_SPEECH_OVER_NOISE_DB:
        verdict, message = (
            "noisy",
            "The voice barely stands out from the background. Move the microphone closer, "
            "or check nobody was speaking during the test.",
        )
    else:
        verdict, message = "ok", "The microphone level is good."
    return MicCheck(verdict, message, peak, speech, noise)


def record_check(device_name: str | None = None, seconds: float = CHECK_SECONDS) -> MicCheck:
    """Record the chosen microphone for a few seconds and judge it. Blocks while recording."""
    from .mic import MicSource

    source = MicSource(device_name)
    chunks: list[np.ndarray] = []
    source.start(chunks.append)
    try:
        import time

        time.sleep(seconds)
    finally:
        source.stop()
    if not chunks:
        return assess(np.zeros(0, dtype=np.float32), source.sample_rate)
    return assess(np.concatenate(chunks), source.sample_rate)
