"""Speech to text with word timestamps (plan.md section 7, step 1).

Every engine sits behind `Transcriber`, so comparing engines is a setting.
"""

import math
from pathlib import Path
from typing import Protocol

import numpy as np

from app.store.paths import PARAKEET_DIR, SILERO_VAD_DIR

from .types import Word

# Punctuation that belongs to the word before it, even when the model emits it
# as a separate piece.
_CLOSING_PUNCTUATION = set(".,!?;:%)]}'\"")

# The model reports when each word piece starts, not when it ends. A word is
# taken to end where the next one starts, but no later than this long after its
# last piece, so a word before a pause does not stretch across the pause.
_MAX_WORD_TAIL_SECONDS = 0.4

# A stretch of known speech up to this long goes to the model in one piece.
# Longer audio is first cut at pauses by the voice activity detector.
_MAX_DIRECT_SECONDS = 20.0


class ModelMissingError(RuntimeError):
    """A model folder is not in models/. scripts/setup_models.py downloads them."""


class Transcriber(Protocol):
    name: str

    def transcribe(self, samples: np.ndarray, sample_rate: int, *, is_speech: bool = False) -> list[Word]:
        """Return the words spoken in `samples` (mono float32), in time order.

        `is_speech` says the audio is one stretch of speech already found by the
        diarizer, so the engine need not search it for speech first.
        """
        ...


def words_from_tokens(
    tokens: list[str],
    times: list[float],
    logprobs: list[float] | None,
    offset: float = 0.0,
    segment_end: float | None = None,
) -> list[Word]:
    """Merge word pieces into words.

    `tokens` are pieces where a leading space marks the start of a word, with one
    start time each, relative to the segment. `offset` is where the segment starts
    in the recording and `segment_end` where it ends. A word's confidence is the
    probability of its least certain piece.
    """
    groups: list[list] = []  # [text, start, time of last piece, lowest logprob]
    space_before = False
    for i, (token, time) in enumerate(zip(tokens, times, strict=True)):
        piece = token.strip()
        if not piece:
            # The model writes the space before a number as a piece of its own.
            space_before = space_before or bool(token)
            continue
        logprob = logprobs[i] if logprobs is not None else None
        starts_word = (space_before or token[:1].isspace()) and piece[0] not in _CLOSING_PUNCTUATION
        space_before = False
        if starts_word or not groups:
            groups.append([piece, time, time, logprob])
        else:
            group = groups[-1]
            group[0] += piece
            group[2] = time
            if logprob is not None:
                group[3] = logprob if group[3] is None else min(group[3], logprob)

    words = []
    for i, (text, start, last, logprob) in enumerate(groups):
        end = last + _MAX_WORD_TAIL_SECONDS
        if i + 1 < len(groups):
            end = min(end, groups[i + 1][1])
        elif segment_end is not None:
            end = min(end, segment_end - offset)
        end = max(end, start)
        conf = None if logprob is None else round(min(math.exp(logprob), 1.0), 3)
        words.append(Word(text, round(offset + start, 2), round(offset + end, 2), conf))
    return words


class ParakeetTranscriber:
    """NVIDIA Parakeet TDT 0.6B v2 on ONNX Runtime, with Silero VAD to cut long audio."""

    name = "parakeet-tdt-0.6b-v2"

    def __init__(self, models_dir: Path):
        model_dir = models_dir / PARAKEET_DIR
        vad_dir = models_dir / SILERO_VAD_DIR
        for folder in (model_dir, vad_dir):
            if not folder.is_dir():
                raise ModelMissingError(f"Speech model folder not found: {folder}. Run scripts/setup_models.py.")

        import onnx_asr

        model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v2", model_dir)
        vad = onnx_asr.load_vad("silero", vad_dir)
        self._direct = model.with_timestamps()
        self._with_vad = model.with_vad(vad).with_timestamps()

    def transcribe(self, samples: np.ndarray, sample_rate: int, *, is_speech: bool = False) -> list[Word]:
        duration = len(samples) / sample_rate
        if is_speech and duration <= _MAX_DIRECT_SECONDS:
            result = self._direct.recognize(samples, sample_rate=sample_rate)
            if not result.tokens:
                return []
            return words_from_tokens(result.tokens, result.timestamps, result.logprobs, segment_end=duration)

        words: list[Word] = []
        for segment in self._with_vad.recognize(samples, sample_rate=sample_rate):
            if not segment.tokens:
                continue
            words.extend(
                words_from_tokens(segment.tokens, segment.timestamps, segment.logprobs, segment.start, segment.end)
            )
        return words


def create_transcriber(engine: str, models_dir: Path) -> Transcriber:
    if engine == "parakeet":
        return ParakeetTranscriber(models_dir)
    raise ValueError(f"Unknown speech engine: {engine}")
