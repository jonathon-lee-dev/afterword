"""Speech to text with word timestamps (plan.md section 7, step 2).

Every engine sits behind `Transcriber`, so comparing engines is a setting.
"""

import math
from pathlib import Path
from typing import Protocol

import numpy as np

from app.store.paths import PARAKEET_DIR, SILERO_VAD_DIR, WHISPER_DIR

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


class SpeechDetector:
    """Where in a track somebody is actually speaking (Silero voice activity detection).

    The speaker-separation model also reacts to sounds that are not speech: a
    ringing phone was once returned as a "speaker" with 45 short turns. This is
    the second opinion that keeps such sounds out of the transcript.
    """

    def __init__(self, models_dir: Path):
        vad_dir = models_dir / SILERO_VAD_DIR
        if not vad_dir.is_dir():
            raise ModelMissingError(f"Voice activity model folder not found: {vad_dir}. Run scripts/setup_models.py.")

        import onnx_asr

        self._vad = onnx_asr.load_vad("silero", vad_dir)

    def speech(self, samples: np.ndarray, sample_rate: int) -> list[tuple[float, float]]:
        """The stretches of speech in `samples` (mono float32), as (start, end) in seconds."""
        if not len(samples):
            return []
        lengths = np.array([len(samples)], dtype=np.int64)
        found = next(iter(self._vad.segment_batch(samples[None, :], lengths, sample_rate)))
        return [(start / sample_rate, end / sample_rate) for start, end in found]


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
    probability of its least certain piece. Punctuation pieces are left out of
    that: the model is often unsure between a comma and a full stop after a word
    it heard perfectly.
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
        if not any(character.isalnum() for character in piece):
            logprob = None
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

    def __init__(self, models_dir: Path, threads: int | None = None):
        """`threads` limits how many processor cores the model uses (live.py does, to leave the call alone)."""
        model_dir = models_dir / PARAKEET_DIR
        vad_dir = models_dir / SILERO_VAD_DIR
        for folder in (model_dir, vad_dir):
            if not folder.is_dir():
                raise ModelMissingError(f"Speech model folder not found: {folder}. Run scripts/setup_models.py.")

        import onnx_asr

        options = None
        if threads:
            import onnxruntime

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = threads
        model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v2", model_dir, sess_options=options)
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


class WhisperTranscriber:
    """OpenAI Whisper large-v3 on CTranslate2 (faster-whisper): the comparison engine.

    Whisper accepts a prompt, so it is shown the attendee names and vocabulary
    before each piece of audio.
    """

    name = "whisper-large-v3"

    def __init__(self, models_dir: Path, terms: list[str] | None = None):
        model_dir = models_dir / WHISPER_DIR
        if not (model_dir / "model.bin").is_file():
            raise ModelMissingError(
                f"Whisper model folder not found: {model_dir}. Run scripts/setup_models.py --whisper."
            )

        from faster_whisper import WhisperModel

        self._model = WhisperModel(str(model_dir), device="cpu", compute_type="int8", local_files_only=True)
        self._prompt = f"Names and terms: {', '.join(terms)}." if terms else None

    def transcribe(self, samples: np.ndarray, sample_rate: int, *, is_speech: bool = False) -> list[Word]:
        if sample_rate != 16_000:
            raise ValueError("Whisper needs 16 kHz audio")
        segments, _ = self._model.transcribe(
            samples,
            language="en",
            word_timestamps=True,
            initial_prompt=self._prompt,
            # Each piece stands alone: text carried over from the piece before is
            # how Whisper starts repeating itself.
            condition_on_previous_text=False,
            vad_filter=not is_speech,
        )
        return [word for segment in segments for word in words_from_whisper(segment.words or [])]


def words_from_whisper(pieces: list) -> list[Word]:
    """Join one segment's Whisper word pieces into words.

    A piece that starts with a space starts a word. Whisper reports the rest
    ("%" after "82", ",000" after "$15") as pieces of their own.
    """
    words: list[Word] = []
    for piece in pieces:
        text = piece.word.strip()
        if not text:
            continue
        if words and not piece.word[:1].isspace():
            last = words[-1]
            last.text += text
            last.end = round(piece.end, 2)
            if any(character.isalnum() for character in text):
                last.conf = min(last.conf, round(piece.probability, 3))
        else:
            words.append(Word(text, round(piece.start, 2), round(piece.end, 2), round(piece.probability, 3)))
    return words


ENGINES = ("parakeet", "whisper")


def create_transcriber(
    engine: str, models_dir: Path, terms: list[str] | None = None, threads: int | None = None
) -> Transcriber:
    """Load a speech engine. `terms` are spellings to show an engine that accepts a prompt."""
    if engine == "parakeet":
        return ParakeetTranscriber(models_dir, threads)
    if engine == "whisper":
        return WhisperTranscriber(models_dir, terms)
    raise ValueError(f"Unknown speech engine: {engine}")
