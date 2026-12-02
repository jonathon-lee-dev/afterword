"""Speaker separation with pyannote community-1 (plan.md section 7, step 2)."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.store.paths import DIARIZATION_DIR

from .transcribe import ModelMissingError
from .types import SpeakerSegment


@dataclass
class Diarization:
    exclusive: list[SpeakerSegment]  # one speaker at a time; only saved in the raw output, for reference
    full: list[SpeakerSegment]  # overlapping speech kept; used for voiceprints, speaker stretches and crosstalk flags


class Diarizer:
    name = "pyannote/speaker-diarization-community-1"

    def __init__(self, models_dir: Path):
        model_dir = models_dir / DIARIZATION_DIR
        if not (model_dir / "config.yaml").is_file():
            raise ModelMissingError(
                f"Speaker-separation model folder not found: {model_dir}. Run scripts/setup_models.py."
            )

        from pyannote.audio import Pipeline

        self._pipeline = Pipeline.from_pretrained(str(model_dir))

    def diarize(
        self,
        samples: np.ndarray,
        sample_rate: int,
        num_speakers: int | None = None,
        max_speakers: int | None = None,
    ) -> Diarization:
        """Separate the speakers in `samples` (mono float32).

        The audio is passed from memory, so pyannote never has to decode a file
        (which would need ffmpeg on the laptop).
        """
        import torch

        audio = {"waveform": torch.from_numpy(samples).unsqueeze(0), "sample_rate": sample_rate}
        hints = {}
        if num_speakers:
            hints["num_speakers"] = num_speakers
        elif max_speakers:
            hints["max_speakers"] = max_speakers
        output = self._pipeline(audio, **hints)
        return Diarization(
            exclusive=_segments(output.exclusive_speaker_diarization),
            full=_segments(output.speaker_diarization),
        )


def _segments(annotation) -> list[SpeakerSegment]:
    return [
        SpeakerSegment(round(segment.start, 3), round(segment.end, 3), str(speaker))
        for segment, _, speaker in annotation.itertracks(yield_label=True)
    ]
