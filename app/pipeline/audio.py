"""Read one recorded track as 16 kHz mono, the form both models expect."""

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

MODEL_SAMPLE_RATE = 16_000

# A track whose loudest sample is below this is treated as silent and skipped.
SILENCE_PEAK_DBFS = -60.0

# A FLAC file says how long it is in its first header, but the length is only written there when the
# file is closed. A recording cut short by a crash says 0, "not known", and libsndfile can then neither
# say how long it is nor read it: the sound itself is all there, up to the last block written.
_FLAC_HEAD = 4 + 4 + 34  # "fLaC", a block header, then STREAMINFO, which holds the length
# Read in steps this small: a read that meets the cut-off end fails and returns nothing at all, so
# whatever else it had read is lost too. 4096 is the size of the blocks the recorder's files are made of.
_REPAIR_STEP_FRAMES = 4096


def unfinished(path: Path) -> bool:
    """Whether `path` is a FLAC file left without its length by a crash. Reads only its first bytes."""
    try:
        with open(path, "rb") as f:
            head = f.read(_FLAC_HEAD)
    except OSError:
        return False
    if len(head) < _FLAC_HEAD or head[:4] != b"fLaC" or head[4] & 0x7F != 0:
        return False
    return int.from_bytes(head[18:26], "big") & ((1 << 36) - 1) == 0  # the low 36 bits are the length


def repair(path: Path, into: Path | None = None) -> float:
    """Make a track cut short by a crash whole again and return how many seconds it holds: in place, or
    written to `into` with `path` left as it is.

    Every block of sound in it is read, as whole numbers, so nothing changes, and written to a new file
    that is closed properly, which then takes the old one's place. A last block cut off part way is lost:
    a fraction of a second. If anything goes wrong the old file is left as it was.

    A crash only ever cuts off the last block, so the new file comes out about as big as the old one. If
    it comes out much smaller, the reading stopped at damage part way through, and the sound after it may
    still be in the old file: that is kept beside it, as <name>.before-repair.flac, rather than lost.
    """
    path = Path(path)
    temporary = path.with_name(f"{path.stem}.repairing{path.suffix}") if into is None else Path(into)
    frames = 0
    try:
        with sf.SoundFile(str(path)) as source:
            # Told it cannot seek, soundfile reads until the sound runs out instead of asking libsndfile
            # where the end is, which is what fails.
            source.seekable = lambda: False
            with sf.SoundFile(
                str(temporary), "w", samplerate=source.samplerate, channels=source.channels, format="FLAC", subtype=source.subtype
            ) as out:
                while True:
                    try:
                        block = source.read(_REPAIR_STEP_FRAMES, dtype="int32", always_2d=True)
                    except RuntimeError:  # the last block was cut off part way
                        break
                    out.write(block)
                    frames += len(block)
                    if len(block) < _REPAIR_STEP_FRAMES:
                        break
            seconds = frames / source.samplerate
        if into is not None:
            return seconds
        if stopped_early(path, temporary):
            os.replace(path, kept_before_repair(path))
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return seconds


# The repaired file may come out this much smaller than the cut-off one (the last block, and the
# encoder's own small differences) before the reading is taken to have stopped at damage part way.
_REPAIRED_SHARE = 0.9
_SMALL_FILE_BYTES = 1_000_000  # below this a lost last block is a large share of the file, so size says nothing


def stopped_early(original: Path, repaired: Path) -> bool:
    size = Path(original).stat().st_size
    return size >= _SMALL_FILE_BYTES and Path(repaired).stat().st_size < size * _REPAIRED_SHARE


def kept_before_repair(path: Path) -> Path:
    return Path(path).with_name(f"{Path(path).stem}.before-repair{Path(path).suffix}")


@dataclass
class Track:
    name: str
    samples: np.ndarray  # float32, mono, 16 kHz
    duration: float  # seconds
    peak_dbfs: float  # of the original recording; -inf for digital silence

    @property
    def is_silent(self) -> bool:
        return self.peak_dbfs < SILENCE_PEAK_DBFS


def load_track(path: Path, name: str, repair_unfinished: bool = False) -> Track:
    """Read a recording block by block, so an hour of audio is never held at full rate.

    A FLAC file without its length (a recording cut short by a crash, or a file from a streaming encoder)
    is repaired first. Only processing a meeting's own recording passes `repair_unfinished`, which repairs
    the file in place; any other file, such as one the user chose for a voice sample, is only read, so it
    is repaired into a temporary copy that is read and then deleted.
    """
    if unfinished(path) and repair_unfinished:
        repair(path)
    elif unfinished(path):
        with tempfile.TemporaryDirectory(prefix="afterword-") as folder:
            copy = Path(folder) / "track.flac"
            repair(path, into=copy)
            return _read_track(copy, name)
    return _read_track(path, name)


def _read_track(path: Path, name: str) -> Track:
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
