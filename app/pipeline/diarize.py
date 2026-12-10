"""Speaker separation with pyannote community-1 (plan.md section 7, step 2).

The method is pyannote's: a segmentation network marks who speaks inside each
10-second window, an embedding network turns each window's speakers into voice
vectors, and a clustering step groups the vectors of the whole recording. Two
things are done differently here, both for speed, and neither changes the
speaker segments that come out:

1. The embedding network runs once per window, not once per speaker in it, and
   not at all for a window with no speech (`window_embeddings`).
2. Both networks run in ONNX Runtime, not PyTorch (onnx_models.py).

The window can also be moved further each time (`SEGMENTATION_STEP`), which
does change the result and is left at pyannote's own setting.
"""

import functools
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.store.paths import DIARIZATION_DIR

from . import onnx_models
from .transcribe import ModelMissingError
from .types import SpeakerSegment

# How far the 10-second window moves each time, as a share of its length.
# pyannote's own setting is 0.1 (one second). At 0.2 there is half the work,
# and on the hour-long test meeting it cost nothing, but on the two-minute
# Teams call it merged two remote speakers and lost 19 of 329 words
# (benchmarks/README.md, 10 December 2026). So it stays at 0.1.
SEGMENTATION_STEP = 0.1


@dataclass
class Diarization:
    exclusive: list[SpeakerSegment]  # one speaker at a time; only saved in the raw output, for reference
    full: list[SpeakerSegment]  # overlapping speech kept; used for voiceprints, speaker stretches and crosstalk flags


class Diarizer:
    name = "pyannote/speaker-diarization-community-1"

    def __init__(self, models_dir: Path, step: float = SEGMENTATION_STEP, onnx: bool = True):
        """Load the pipeline. `onnx=False` keeps the networks in PyTorch, for comparing the two."""
        model_dir = models_dir / DIARIZATION_DIR
        if not (model_dir / "config.yaml").is_file():
            raise ModelMissingError(
                f"Speaker-separation model folder not found: {model_dir}. Run scripts/setup_models.py."
            )

        from pyannote.audio import Pipeline

        self._pipeline = Pipeline.from_pretrained(str(model_dir))
        self.step = step
        _set_step(self._pipeline, step)

        self.runtime = "pytorch"
        backbone = self._pipeline._embedding.model_.resnet.forward_frames
        if onnx and onnx_models.ensure(model_dir):
            self._pipeline._segmentation.model.forward = onnx_models.segmentation_forward(model_dir)
            backbone = onnx_models.embedding_backbone(model_dir)
            self.runtime = "onnxruntime"
        self._pipeline.get_embeddings = functools.partial(window_embeddings, self._pipeline, backbone)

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


def _set_step(pipeline, step: float) -> None:
    """Move the pipeline's analysis window by `step` of its length each time."""
    from pyannote.audio import Inference

    old = pipeline._segmentation
    pipeline._segmentation = Inference(
        old.model,
        duration=old.duration,
        step=step * old.duration,
        skip_aggregation=True,
        batch_size=old.batch_size,
    )
    pipeline.segmentation_step = step


def window_embeddings(pipeline, backbone, file, binary_segmentations, exclude_overlap: bool = False, hook=None):
    """One voice vector for every speaker of every window. Stands in for pyannote's `get_embeddings`.

    pyannote runs the whole embedding network once for each (window, speaker)
    pair: three times over the same 10 seconds of audio, also for a speaker who
    says nothing in that window. But only the network's last step, the pooling,
    looks at who is speaking. So `backbone` (everything before the pooling) runs
    once per window here, and the pooling once per speaker. A window in which
    nobody speaks is skipped; its speakers get the vector the network gives for
    silence, as they do in pyannote.

    Returns (windows, speakers, dimension), the same numbers as pyannote's.
    """
    import torch

    model = pipeline._embedding.model_
    window = binary_segmentations.sliding_window
    raw = binary_segmentations.data
    num_windows, num_frames, num_speakers = raw.shape

    # Each speaker's mask: the frames they speak in. With `exclude_overlap`, the
    # frames they speak in alone, unless that leaves too little to work with.
    masks = np.nan_to_num(raw, nan=0.0).astype(np.float32)
    if exclude_overlap:
        min_frames = math.ceil(
            num_frames * pipeline._embedding.min_num_samples / (window.duration * pipeline._embedding.sample_rate)
        )
        alone = np.nan_to_num(raw * (np.sum(raw, axis=2, keepdims=True) < 2), nan=0.0).astype(np.float32)
        enough = alone.sum(axis=1) > min_frames  # (windows, speakers)
        masks = np.where(enough[:, None, :], alone, masks)

    silence = model.resnet.seg_1.bias.detach().numpy()
    embeddings = np.tile(silence, (num_windows, num_speakers, 1))
    spoken = np.flatnonzero(masks.sum(axis=(1, 2)) > 0)

    if hook is not None:
        hook("embeddings", None, total=len(spoken), completed=0)
    with torch.inference_mode():
        for done, index in enumerate(spoken, 1):
            waveform, _ = pipeline._audio.crop(file, window[index], mode="pad")
            frames = backbone(model.compute_fbank(waveform[None]))
            weights = torch.from_numpy(masks[index].T.copy())[None]  # (1, speakers, frames)
            embeddings[index] = model.resnet.forward_embedding(frames, weights=weights)[1][0].numpy()
            if hook is not None:
                hook("embeddings", None, total=len(spoken), completed=done)
    return embeddings


def _segments(annotation) -> list[SpeakerSegment]:
    return [
        SpeakerSegment(round(segment.start, 3), round(segment.end, 3), str(speaker))
        for segment, _, speaker in annotation.itertracks(yield_label=True)
    ]
