"""Command line: python -m app.pipeline.enroll <sound file>

Makes a voiceprint from a recording of one person talking: a sample they read to the microphone
on the People page, or a sound file they chose. It is the same kind of voiceprint the pipeline
makes for each speaker of a meeting, from the same model, so the two can be compared.

Prints one JSON line per stage on standard output. The last is the voiceprint itself, or an error
with a message for the user. The sound file is only read.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from app.store import voice_clips
from app.store.paths import MODELS_DIR

from .audio import MODEL_SAMPLE_RATE, load_track
from .offline import block_network
from .transcribe import ModelMissingError, SpeechDetector
from .voiceprints import Embedder, SpeakerPrint, speaker_print

# A sample needs this much speech in it. A meeting's speaker needs only three seconds, but that
# voiceprint comes with a transcript to check it against; this one is trusted as it stands.
MIN_SAMPLE_SECONDS = 5.0


class SampleError(RuntimeError):
    """The recording cannot give a voiceprint, with a message for the user."""


def sample_print(embedder, samples: np.ndarray, speech: list[tuple[float, float]]) -> SpeakerPrint:
    """The voiceprint of a recording of one person, from the stretches where they speak."""
    found = speaker_print(embedder, samples, speech)
    if found is None or found.seconds < MIN_SAMPLE_SECONDS:
        heard = found.seconds if found else 0.0
        raise SampleError(
            f"Only {heard:.0f} seconds of speech were found, and a voiceprint needs at least "
            f"{MIN_SAMPLE_SECONDS:.0f}. Record a longer sample, closer to the microphone."
        )
    return found


def voiceprint_of(
    path: Path, models_dir: Path = MODELS_DIR, progress=lambda **_: None, clip_to: Path | None = None
) -> SpeakerPrint:
    """Read a sound file and make the voiceprint of the person talking in it.

    With `clip_to`, the few seconds of it with the most speech are written there as well
    (app/store/voice_clips.py), so the voiceprint can be played back.
    """
    progress(stage="load")
    try:
        track = load_track(path, "sample")
    except Exception as error:  # not a sound file, or a kind this computer cannot read
        raise SampleError(f"{Path(path).name} could not be read as a sound file. Try a WAV, FLAC or MP3 file.") from error
    if track.is_silent:
        raise SampleError("The recording is silent. Check that the microphone is not muted.")
    progress(stage="voiceprint")
    speech = SpeechDetector(models_dir).speech(track.samples, MODEL_SAMPLE_RATE)
    found = sample_print(Embedder(models_dir), track.samples, speech)
    if clip_to is not None:
        write_clip(Path(clip_to), track.samples, speech)
    return found


def write_clip(path: Path, samples: np.ndarray, speech: list[tuple[float, float]]) -> None:
    stretch = voice_clips.best_stretch(speech)
    if stretch is None:
        return
    start, end = (int(t * MODEL_SAMPLE_RATE) for t in stretch)
    clip = voice_clips.encode(samples[start:end], MODEL_SAMPLE_RATE)
    if clip:
        path.write_bytes(clip)


def _emit(**fields) -> None:
    print(json.dumps(fields), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.pipeline.enroll", description="Make a voiceprint from a recording of one person talking."
    )
    parser.add_argument("file", type=Path, help="a sound file holding one person's voice")
    parser.add_argument("--models", type=Path, default=MODELS_DIR, help="folder holding the models")
    parser.add_argument("--clip", type=Path, help="write a few seconds of the speech here, to play back")
    args = parser.parse_args(argv)

    block_network()  # this process has no business on the network (F10, N1)

    try:
        found = voiceprint_of(args.file, args.models, progress=_emit, clip_to=args.clip)
    except (SampleError, ModelMissingError) as error:
        _emit(stage="error", message=str(error))
        return 1
    _emit(stage="done", seconds=found.seconds, embedding=[float(value) for value in found.embedding])
    return 0


if __name__ == "__main__":
    sys.exit(main())
