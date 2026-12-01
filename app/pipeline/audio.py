"""Read one recorded track as 16 kHz mono, the form both models expect."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

MODEL_SAMPLE_RATE = 16_000

# A track whose loudest sample is below this is treated as silent and skipped.
SILENCE_PEAK_DBFS = -60.0


@dataclass
class Track:
    name: str
    samples: np.ndarray  # float32, mono, 16 kHz
    duration: float  # seconds
    peak_dbfs: float  # of the original recording; -inf for digital silence

    @property
    def is_silent(self) -> bool:
        return self.peak_dbfs < SILENCE_PEAK_DBFS


def load_track(path: Path, name: str) -> Track:
    """Read a recording block by block, so an hour of audio is never held at full rate."""
    info = sf.info(path)
    resampler = soxr.ResampleStream(info.samplerate, MODEL_SAMPLE_RATE, 1, dtype="float32", quality="VHQ")
    peak = 0.0
    out = []
    with sf.SoundFile(path) as f:
        block_size = info.samplerate * 30
        while True:
            block = f.read(block_size, dtype="float32", always_2d=True)
            last = len(block) < block_size
            mono = block.mean(axis=1) if block.shape[1] > 1 else block[:, 0]
            if len(mono):
                peak = max(peak, float(np.abs(mono).max()))
            out.append(resampler.resample_chunk(mono, last=last))
            if last:
                break
    samples = np.concatenate(out) if out else np.zeros(0, dtype="float32")
    peak_dbfs = 20 * np.log10(peak) if peak > 0 else float("-inf")
    return Track(name, samples, info.frames / info.samplerate, float(peak_dbfs))
