"""Read one recorded track as 16 kHz mono, the form both models expect."""

import os
from bisect import bisect_right
import tempfile
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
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


# A track is read this much at a time, so an hour of audio is never held at full rate.
_BLOCK_SECONDS = 30

# Decoding the file is most of the time it takes to read a long track (2.3 of 3.0 s
# for an hour on the test PC), and blocks of it can be decoded side by side.
READ_THREADS = 4


@dataclass
class Track:
    name: str
    samples: np.ndarray  # float32, mono, 16 kHz
    duration: float  # seconds
    peak_dbfs: float  # of the original recording; -inf for digital silence

    @property
    def is_silent(self) -> bool:
        return self.peak_dbfs < SILENCE_PEAK_DBFS


def load_track(path: Path, name: str, repair_unfinished: bool = False, threads: int = READ_THREADS) -> Track:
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
            return _read_track(copy, name, threads)
    return _read_track(path, name, threads)


def _read_track(path: Path, name: str, threads: int = READ_THREADS) -> Track:
    """Read the file block by block. The blocks are decoded by `threads` threads at once and resampled in
    order, so the samples are the same as reading the file from start to end. Digital silence at the start
    of a track is not resampled until something follows it; a track silent throughout is not resampled
    at all."""
    info = sf.info(path)
    rate = info.samplerate
    block_size = rate * _BLOCK_SECONDS
    resampler = soxr.ResampleStream(rate, MODEL_SAMPLE_RATE, 1, dtype="float32", quality="VHQ")
    peak = 0.0
    out = []
    silent_blocks: list[int] = []  # sizes of the blocks of digital silence not yet given to the resampler
    heard = False
    for mono, last in _blocks(path, info.frames, block_size, threads):
        if len(mono):
            peak = max(peak, float(np.abs(mono).max()))
        if not heard and not mono.any():
            silent_blocks.append(len(mono))
            if not last:
                continue
            break  # nothing but digital silence
        heard = True
        for size in silent_blocks:
            out.append(resampler.resample_chunk(np.zeros(size, dtype=np.float32), last=False))
        silent_blocks = []
        out.append(resampler.resample_chunk(mono, last=last))
    if not heard:
        # What the resampler gives for silence: as many zeros as the rate change makes, rounded half up.
        frames = sum(silent_blocks)
        samples = np.zeros((2 * frames * MODEL_SAMPLE_RATE + rate) // (2 * rate), dtype=np.float32)
    else:
        samples = np.concatenate(out) if out else np.zeros(0, dtype="float32")
    peak_dbfs = 20 * np.log10(peak) if peak > 0 else float("-inf")
    return Track(name, samples, info.frames / rate, float(peak_dbfs))


STORED_SUBTYPE = "PCM_24"  # the recorder's files hold 24-bit samples (capture/recorder.py)
_FULL_SCALE = 1 << 23


def as_stored(samples: np.ndarray) -> np.ndarray:
    """The samples a 24-bit file holds for these, as reading it gives them back: rounded to the nearest
    step (halves to even, as libsndfile does) and kept inside full scale. Checked against writing and
    reading such a file on millions of samples, both edges and the halfway points included."""
    steps = np.rint(np.clip(np.asarray(samples, dtype=np.float64), -1.0, 1.0) * _FULL_SCALE)
    # + 0.0 turns -0.0 into 0.0: the file has no negative zero.
    return (np.clip(steps, -_FULL_SCALE, _FULL_SCALE - 1) / _FULL_SCALE + 0.0).astype(np.float32)


# The live worker keeps at most this much of a track's sound (MODEL_SAMPLE_RATE samples a second, four bytes
# each: about 230 MB an hour). Past it, the pipeline reads the file as it would without the worker.
RECORDED_MAX_SECONDS = 2 * 60 * 60


class RecordedTrack:
    """A track as load_track would read it from the file the recorder is writing, made from the sound the
    recorder hands the live worker as it writes it: the same 24-bit samples (as_stored), resampled by the
    same resampler in the same order. The resampler gives the same samples whatever the size of the blocks
    it is given, so `track()` is what reading the finished file gives, without the second or two that takes
    for an hour. Digital silence is counted rather than kept."""

    def __init__(self, rate: int, max_seconds: float = RECORDED_MAX_SECONDS):
        self.rate = rate
        self.frames = 0  # at the track's own rate
        self._resampler = soxr.ResampleStream(rate, MODEL_SAMPLE_RATE, 1, dtype="float32", quality="VHQ")
        self._parts: list = []  # arrays of samples, or a number of zeros
        self._starts: list[int] = []  # where each part begins in the track, in samples
        self.size = 0  # samples given out by the resampler so far
        self._kept = 0  # samples kept in arrays
        self._max_kept = int(max_seconds * MODEL_SAMPLE_RATE)
        self._peak = 0.0
        self._heard = False  # sound other than digital silence has been given
        self.too_long = False

    def add(self, samples: np.ndarray) -> None:
        if self.too_long:
            return
        stored = as_stored(samples)
        self.frames += len(stored)
        if len(stored):
            self._peak = max(self._peak, float(np.abs(stored).max()))
        if not self._heard and not stored.any():
            return  # silence before any sound: counted by frames, as load_track counts it
        if not self._heard:
            self._heard = True
            # The silence so far, given to the resampler as the file reader gives it (_read_track).
            if self.frames > len(stored):
                self._keep(self._resampler.resample_chunk(np.zeros(self.frames - len(stored), dtype=np.float32), last=False))
        self._keep(self._resampler.resample_chunk(stored, last=False))

    def _keep(self, out: np.ndarray) -> None:
        if not len(out):
            return
        if out.any():
            self._starts.append(self.size)
            self._parts.append(out)
            self._kept += len(out)
            if self._kept > self._max_kept:
                self.too_long, self._parts, self._starts = True, [], []
        elif self._parts and isinstance(self._parts[-1], int):
            self._parts[-1] += len(out)
        else:
            self._starts.append(self.size)
            self._parts.append(len(out))
        self.size += len(out)

    def samples_between(self, first: int, last: int) -> np.ndarray | None:
        """Samples `first` to `last` of the track so far (as `track()` will hold them), or None if they are not
        all here yet (the resampler holds back the last few) or the copy grew too long to keep."""
        if self.too_long or first < 0 or last > self.size or last < first:
            return None
        if not self._heard:
            return np.zeros(last - first, dtype=np.float32)
        out = []
        index = max(bisect_right(self._starts, first) - 1, 0)
        position = first
        while position < last:
            start, part = self._starts[index], self._parts[index]
            length = part if isinstance(part, int) else len(part)
            end = min(start + length, last)
            if isinstance(part, int):
                out.append(np.zeros(end - position, dtype=np.float32))
            else:
                out.append(part[position - start : end - start])
            position = end
            index += 1
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)

    def track(self, name: str) -> Track | None:
        """The finished track, or None if it grew too long to keep. Call once, after the last block."""
        if self.too_long:
            return None
        if not self._heard:
            samples = np.zeros((2 * self.frames * MODEL_SAMPLE_RATE + self.rate) // (2 * self.rate), dtype=np.float32)
        else:
            self._keep(self._resampler.resample_chunk(np.zeros(0, dtype=np.float32), last=True))
            if self.too_long:
                return None
            samples = np.concatenate(
                [np.zeros(part, dtype=np.float32) if isinstance(part, int) else part for part in self._parts]
            ) if self._parts else np.zeros(0, dtype=np.float32)
        self._parts = []
        peak_dbfs = 20 * np.log10(self._peak) if self._peak > 0 else float("-inf")
        return Track(name, samples, self.frames / self.rate, float(peak_dbfs))

    def matches(self, path: Path) -> bool:
        """Whether the file at `path` is finished and holds exactly the sound given here."""
        if self.too_long or unfinished(path):
            return False
        try:
            info = sf.info(path)
        except (RuntimeError, OSError):
            return False
        return (
            info.samplerate == self.rate
            and info.frames == self.frames
            and info.channels == 1
            and info.format == "FLAC"
            and info.subtype == STORED_SUBTYPE
        )


def _blocks(path: Path, frames: int, block_size: int, threads: int):
    """The file's blocks of `block_size` frames, in order, as mono, each with whether it is the last.

    The last block is shorter than the others, and empty when the frames divide
    exactly, as when the file is read straight through. A few blocks are decoded
    ahead, each thread with its own copy of the file open.
    """
    count = frames // block_size + 1
    if threads <= 1 or count <= 2:
        yield from _read_through(path, block_size)
        return
    local = threading.local()
    opened: list[sf.SoundFile] = []
    lock = threading.Lock()

    def read(index: int) -> np.ndarray:
        if not hasattr(local, "file"):
            local.file = sf.SoundFile(path)
            with lock:
                opened.append(local.file)
        local.file.seek(index * block_size)
        block = local.file.read(block_size, dtype="float32", always_2d=True)
        return block.mean(axis=1) if block.shape[1] > 1 else block[:, 0]

    try:
        with ThreadPoolExecutor(threads, thread_name_prefix="read-track") as pool:
            waiting: deque = deque()
            submitted = 0
            for index in range(count):
                while submitted < count and submitted < index + 2 * threads:
                    waiting.append(pool.submit(read, submitted))
                    submitted += 1
                mono = waiting.popleft().result()
                last = index == count - 1
                expected = block_size if not last else frames - index * block_size
                if len(mono) != expected:
                    # The file holds fewer frames than its header says. Read it straight through, as before.
                    for future in waiting:
                        future.cancel()
                    raise _Short
                yield mono, last
    except _Short:
        pass
    else:
        return
    finally:
        for file in opened:
            file.close()
    yield from _skip(_read_through(path, block_size), index)


class _Short(Exception):
    pass


def _skip(blocks, count: int):
    """`blocks` without its first `count`."""
    for index, item in enumerate(blocks):
        if index >= count:
            yield item


def _read_through(path: Path, block_size: int):
    with sf.SoundFile(path) as f:
        while True:
            block = f.read(block_size, dtype="float32", always_2d=True)
            last = len(block) < block_size
            yield (block.mean(axis=1) if block.shape[1] > 1 else block[:, 0]), last
            if last:
                break
