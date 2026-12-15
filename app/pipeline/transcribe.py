"""Speech to text with word timestamps (plan.md section 7, step 2).

Every engine sits behind `Transcriber`, so comparing engines is a setting.
"""

import math
from pathlib import Path
from typing import Protocol

import numpy as np

from app.store.paths import COHERE_DIR, PARAKEET_DIR, SILERO_VAD_DIR, WHISPER_DIR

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


# The 8-bit build's files, kept in the same folder as the full build's.
PARAKEET_INT8_FILES = ("encoder-model.int8.onnx", "decoder_joint-model.int8.onnx")


def usable_engine(engine: str | None, models_dir: Path) -> str:
    """The engine to use for a meeting: the one asked for, unless it is the 8-bit build and that is not installed."""
    engine = engine or DEFAULT_ENGINE
    if engine == "parakeet-int8" and not int8_installed(models_dir):
        return "parakeet"
    return engine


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
        import onnxruntime

        # The model is tiny and is run once for every 32 ms of sound. On one thread it is a little
        # quicker than on all of them (19.5 s against 21.2 s for an hour of sound) and leaves the
        # other cores alone: with the default they spend five times the processor time waiting
        # for work. The result is the same.
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        self._vad = onnx_asr.load_vad("silero", vad_dir, sess_options=options)

    def speech(self, samples: np.ndarray, sample_rate: int) -> list[tuple[float, float]]:
        """The stretches of speech in `samples` (mono float32), as (start, end) in seconds."""
        if not len(samples):
            return []
        lengths = np.array([len(samples)], dtype=np.int64)
        found = next(iter(self._vad.segment_batch(samples[None, :], lengths, sample_rate)))
        return [(start / sample_rate, end / sample_rate) for start, end in found]

    def new_pass(self) -> "SpeechPass | None":
        """A reading of one track that can follow the recording (SpeechPass), or None if this
        version of the detector's library cannot be driven a frame at a time."""
        parts = ("_model", "_find_segments", "_merge_segments")
        return SpeechPass(self) if all(hasattr(self._vad, part) for part in parts) else None

    def _score(self, frame: np.ndarray, state: np.ndarray) -> tuple[np.float32, np.ndarray]:
        """How likely one frame of sound is speech, and the model's memory after hearing it."""
        output, state = self._vad._model.run(
            ["output", "stateN"], {"input": frame[None, :], "state": state, "sr": [SPEECH_SAMPLE_RATE]}
        )
        return output[0, 0], state

    def _stretches(self, scores: np.ndarray, total_samples: int) -> list[tuple[float, float]]:
        """The stretches of speech that the frames' scores add up to, as `speech` gives them."""
        found = self._vad._merge_segments(
            self._vad._find_segments(iter(scores), SPEECH_HOP), total_samples, SPEECH_SAMPLE_RATE
        )
        return [(start / SPEECH_SAMPLE_RATE, end / SPEECH_SAMPLE_RATE) for start, end in found]


# The speech detector hears 16 kHz sound in frames of this many samples, each with a little of the
# sound before it, and keeps a small memory from one frame to the next (Silero's design, as
# onnx_asr runs it). A frame's score depends only on the sound up to its end.
SPEECH_SAMPLE_RATE = 16_000
SPEECH_HOP = 512
SPEECH_CONTEXT = 64
_SPEECH_STATE_VERSION = 1


class SpeechPass:
    """The speech detector's reading of one track, in order, as the sound arrives.

    `SpeechDetector.speech` reads a whole track at once, which takes about 20
    seconds for an hour of sound. The detector only ever looks backwards, so
    the same reading can be made while the meeting is recorded: `feed` takes
    the next samples (16 kHz mono float32) and `step` scores the frames that
    are complete. `finish`, given the whole track, scores what is left and
    returns the stretches of speech, the same ones `speech` returns.
    `state` and `restore` let a reading begun in one process end in another.
    """

    def __init__(self, detector: SpeechDetector, scores: np.ndarray | None = None, memory: np.ndarray | None = None):
        self._detector = detector
        self._scores = [np.asarray(scores, dtype=np.float32)] if scores is not None and len(scores) else []
        self._frames = sum(len(part) for part in self._scores)
        self._memory = np.zeros((2, 1, 128), dtype=np.float32) if memory is None else np.asarray(memory, dtype=np.float32)
        self._waiting = np.zeros(0, dtype=np.float32)
        self._waiting_start = 0  # where in the track the waiting sound begins, in samples
        self._fed = self._frames * SPEECH_HOP

    @property
    def scored_seconds(self) -> float:
        return self._frames * SPEECH_HOP / SPEECH_SAMPLE_RATE

    @property
    def behind_seconds(self) -> float:
        """How much sound has been fed and not scored yet."""
        return (self._fed - self._frames * SPEECH_HOP) / SPEECH_SAMPLE_RATE

    def feed(self, samples: np.ndarray) -> None:
        if self._fed == self._frames * SPEECH_HOP and not len(self._waiting):
            self._waiting_start = self._fed  # nothing is waiting: a restored reading carries on from here
        self._waiting = np.concatenate([self._waiting, np.asarray(samples, dtype=np.float32)])
        self._fed += len(samples)

    def step(self, most_frames: int = 1000, least_frames: int = 1) -> bool:
        """Score up to `most_frames` of the frames that are complete, if at least `least_frames` are.
        False if none was scored."""
        ready = self._fed // SPEECH_HOP - self._frames
        if ready < max(least_frames, 1):
            return False
        ready = min(ready, most_frames)
        self._score(self._waiting, self._waiting_start, ready)
        # The next frame begins with the end of this one.
        keep_from = min(max(self._frames * SPEECH_HOP - SPEECH_CONTEXT, self._waiting_start), self._fed)
        self._waiting, self._waiting_start = self._waiting[keep_from - self._waiting_start :], keep_from
        return True

    def _score(self, sound: np.ndarray, sound_start: int, count: int) -> None:
        """Score the next `count` frames from `sound`, which begins at sample `sound_start` of the track."""
        scores = np.empty(count, dtype=np.float32)
        for index in range(count):
            first = self._frames * SPEECH_HOP - SPEECH_CONTEXT - sound_start
            frame = sound[max(first, 0) : first + SPEECH_CONTEXT + SPEECH_HOP]
            if first < 0:  # the start of the track, or a reading restored without the sound before it
                frame = np.concatenate([np.zeros(-first, dtype=np.float32), frame])
            scores[index], self._memory = self._detector._score(frame, self._memory)
            self._frames += 1
        self._scores.append(scores)

    def speech_so_far(self) -> list[tuple[float, float]]:
        """The stretches of speech in what has been scored so far, in seconds. The last may still grow."""
        scores = np.concatenate(self._scores) if self._scores else np.zeros(0, dtype=np.float32)
        return self._detector._stretches(scores, self._frames * SPEECH_HOP)

    def finish(self, samples: np.ndarray) -> list[tuple[float, float]]:
        """Score the rest of the track, given all of it, and return its stretches of speech in seconds."""
        if len(samples) < SPEECH_CONTEXT + SPEECH_HOP or self._frames * SPEECH_HOP > len(samples):
            return self._detector.speech(samples, SPEECH_SAMPLE_RATE)
        samples = np.asarray(samples, dtype=np.float32)
        self._score(samples, 0, len(samples) // SPEECH_HOP - self._frames)
        scores = np.concatenate(self._scores)
        if left := len(samples) % SPEECH_HOP:
            # The last, shorter frame is filled out with silence. It is not kept: more sound may follow it.
            frame = np.concatenate([samples[-left - SPEECH_CONTEXT :], np.zeros(SPEECH_HOP - left, dtype=np.float32)])
            last, _ = self._detector._score(frame, self._memory)
            scores = np.append(scores, last)
        return self._detector._stretches(scores, len(samples))

    def state(self) -> dict[str, np.ndarray]:
        """Everything needed to carry on from here, as arrays (see `restore`)."""
        return {
            "version": np.array(_SPEECH_STATE_VERSION),
            "hop": np.array(SPEECH_HOP),
            "scores": np.concatenate(self._scores) if self._scores else np.zeros(0, dtype=np.float32),
            "memory": self._memory,
        }

    @classmethod
    def restore(cls, detector: SpeechDetector, state) -> "SpeechPass | None":
        """A reading picked up where `state` left it, or None if the state is not one this version wrote."""
        try:
            if int(state["version"]) != _SPEECH_STATE_VERSION or int(state["hop"]) != SPEECH_HOP:
                return None
            scores, memory = np.array(state["scores"], dtype=np.float32), np.array(state["memory"], dtype=np.float32)
        except (KeyError, TypeError, ValueError):
            return None
        if scores.ndim != 1 or memory.shape != (2, 1, 128) or detector.new_pass() is None:
            return None
        return cls(detector, scores, memory)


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


def int8_installed(models_dir: Path) -> bool:
    """Whether the 8-bit build of the speech model has been downloaded beside the full one."""
    return all((models_dir / PARAKEET_DIR / name).is_file() for name in PARAKEET_INT8_FILES)


class ParakeetTranscriber:
    """NVIDIA Parakeet TDT 0.6B v2 on ONNX Runtime, with Silero VAD to cut long audio.

    `int8` loads the 8-bit build of the same model: 631 MB instead of 2.4 GB, about
    1.4 GB less memory, and on the build PC about a fifth faster. Its words differ
    from the full build's in a few places, so the two have different names and
    words found by one are never reused for the other.
    """

    def __init__(self, models_dir: Path, threads: int | None = None, int8: bool = False):
        """`threads` limits how many processor cores the model uses (live.py does, to leave the call alone)."""
        model_dir = models_dir / PARAKEET_DIR
        vad_dir = models_dir / SILERO_VAD_DIR
        for folder in (model_dir, vad_dir):
            if not folder.is_dir():
                raise ModelMissingError(f"Speech model folder not found: {folder}. Run scripts/setup_models.py.")
        if int8 and not int8_installed(models_dir):
            raise ModelMissingError(f"The 8-bit speech model is not in {model_dir}. Run scripts/setup_models.py.")
        self.name = "parakeet-tdt-0.6b-v2-int8" if int8 else "parakeet-tdt-0.6b-v2"

        import onnx_asr

        options = None
        if threads:
            import onnxruntime

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = threads
        model = onnx_asr.load_model(
            "nemo-parakeet-tdt-0.6b-v2", model_dir, quantization="int8" if int8 else None, sess_options=options
        )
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


# Sound kept on each side of the speech the detector finds, so first and last sounds are not clipped.
_COHERE_PADDING = 0.1


class CohereTranscriber:
    """Cohere Transcribe 2 (2B, Apache 2.0) on PyTorch through transformers: the processing server's engine.

    More accurate than Parakeet (benchmarks/README.md, 15 Dec 2026: through the whole pipeline 10.5% of words
    wrong against 14.1% on a real recording of technical talk), but the pipeline took up to three times as long
    on a processor and needed 9 GB of memory, so the laptops keep Parakeet and a server chooses this one
    (AFTERWORD_SERVER_ENGINE). It runs on the graphics
    card when there is one. It takes no prompt or word list; the vocabulary list still applies afterwards.
    """

    name = "cohere-transcribe-2.0"

    def __init__(self, models_dir: Path, threads: int | None = None):
        model_dir = models_dir / COHERE_DIR
        if not (model_dir / "model.safetensors").is_file():
            raise ModelMissingError(
                f"Cohere Transcribe model folder not found: {model_dir}. Run scripts/setup_models.py --cohere."
            )

        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

        if threads:
            torch.set_num_threads(threads)
        self._torch = torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.bfloat16 if device == "cuda" else torch.float32
        self._processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
        self._model = AutoModelForSpeechSeq2Seq.from_pretrained(model_dir, local_files_only=True, dtype=dtype)
        self._model.to(device).eval()
        self._detector = SpeechDetector(models_dir)

    def transcribe(self, samples: np.ndarray, sample_rate: int, *, is_speech: bool = False) -> list[Word]:
        if sample_rate != 16_000:
            raise ValueError("Cohere Transcribe needs 16 kHz audio")
        if is_speech:
            return self._read(samples, sample_rate)
        # Audio not known to be speech (between speaker stretches) is searched for speech first, as Parakeet's is:
        # given room noise alone, the model wrote "thank you" in it (02-board-room, 15 Dec 2026).
        words: list[Word] = []
        for start, end in self._detector.speech(samples, sample_rate):
            first, last = max(int((start - _COHERE_PADDING) * sample_rate), 0), int((end + _COHERE_PADDING) * sample_rate)
            offset = first / sample_rate
            for word in self._read(samples[first:last], sample_rate):
                words.append(Word(word.text, round(word.start + offset, 2), round(word.end + offset, 2), word.conf))
        return words

    def _read(self, samples: np.ndarray, sample_rate: int) -> list[Word]:
        if len(samples) < sample_rate // 10:
            return []
        processor, model = self._processor, self._model
        # Verbatim, as Parakeet writes: "uh" and repeated words are kept, as the transcript has always had them.
        inputs = processor.apply_transcription_request(samples, language="en", transcript_mode="verbatim")
        inputs = inputs.to(model.device, dtype=model.dtype)
        with self._torch.inference_mode():
            # With the alignment logits, generate returns a dict of outputs itself; scores give word confidence.
            out = model.generate(**inputs, return_alignment_logits=True, output_scores=True)
        texts = processor.decode(out.sequences, skip_special_tokens=True)
        timed = processor.align_word_timestamps(
            texts, out.alignment_logits, inputs["attention_mask"], language="en",
            audio_chunk_index=inputs["audio_chunk_index"],
        )
        chunks = [chunk for part in (timed if isinstance(timed, list) else [timed]) for chunk in part["chunks"]]
        return words_from_cohere(chunks, self._token_probabilities(out), len(samples) / sample_rate)

    def _token_probabilities(self, out) -> list[tuple[str, float]]:
        """Each token the model wrote, with how sure it was of it. Only for audio read in one piece: a longer
        recording is split by the processor, and its tokens are then not matched to words (no confidence)."""
        if out.sequences.shape[0] != 1 or not out.scores:
            return []
        sequence = out.sequences[0]
        first = len(sequence) - len(out.scores)
        tokenizer = self._processor.tokenizer
        found = []
        for step, logits in enumerate(out.scores):
            token = int(sequence[first + step])
            if token in tokenizer.all_special_ids:
                continue
            probability = float(self._torch.softmax(logits[0].float(), dim=-1)[token])
            found.append((tokenizer.convert_ids_to_tokens(token), probability))
        return found


def words_from_cohere(chunks: list[dict], tokens: list[tuple[str, float]], duration: float) -> list[Word]:
    """The app's words from Cohere's timed words (`chunks`: text and (start, end)) and its tokens.

    A token starting with "▁" starts a word, as SentencePiece writes them. A word's confidence is the
    probability of its least certain token, leaving punctuation out (as words_from_tokens). When the
    tokens do not add up to the same words as the timed ones, the words carry no confidence rather
    than a wrong one."""
    confidences: list[float | None] = []
    for piece, probability in tokens:
        text = piece.replace("▁", " ")
        alnum = any(character.isalnum() for character in text)
        if text.startswith(" ") and text.strip() and text.strip()[0] not in _CLOSING_PUNCTUATION or not confidences:
            confidences.append(probability if alnum else None)
        elif alnum:
            last = confidences[-1]
            confidences[-1] = probability if last is None else min(last, probability)
    if len(confidences) != len(chunks):
        confidences = [None] * len(chunks)
    words = []
    for chunk, confidence in zip(chunks, confidences, strict=True):
        text = str(chunk.get("text", "")).strip()
        start, end = chunk.get("timestamp") or (None, None)
        if not text or start is None:
            continue
        end = start if end is None else end
        start, end = min(max(float(start), 0.0), duration), min(max(float(end), 0.0), duration)
        conf = None if confidence is None else round(min(confidence, 1.0), 3)
        words.append(Word(text, round(start, 2), round(max(end, start), 2), conf))
    return words


ENGINES = ("parakeet", "parakeet-int8", "whisper", "cohere")

# The engines whose words the live worker can find during the meeting (pieces.py).
PARAKEET_ENGINES = ("parakeet", "parakeet-int8")
DEFAULT_ENGINE = "parakeet"

# The app's choice of engine (the settings table), saved in each meeting.json when recording starts.
ENGINE_SETTING = "speech_engine"


def create_transcriber(
    engine: str, models_dir: Path, terms: list[str] | None = None, threads: int | None = None
) -> Transcriber:
    """Load a speech engine. `terms` are spellings to show an engine that accepts a prompt."""
    if engine in PARAKEET_ENGINES:
        return ParakeetTranscriber(models_dir, threads, int8=engine == "parakeet-int8")
    if engine == "whisper":
        return WhisperTranscriber(models_dir, terms)
    if engine == "cohere":
        return CohereTranscriber(models_dir, threads)
    raise ValueError(f"Unknown speech engine: {engine}")
