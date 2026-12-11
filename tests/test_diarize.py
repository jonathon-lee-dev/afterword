import warnings
from types import SimpleNamespace

import numpy as np
import pytest

from app.pipeline import onnx_models
from app.pipeline.diarize import window_embeddings
from app.store.paths import DIARIZATION_DIR, MODELS_DIR

RATE = 16_000
MODEL_DIR = MODELS_DIR / DIARIZATION_DIR
needs_models = pytest.mark.skipif(
    not (MODEL_DIR / "config.yaml").is_file(), reason="the speaker-separation model is not in models/"
)


class _Windows:
    """Ten-second windows; window `i` starts at second `i`."""

    duration = 10.0

    def __getitem__(self, index):
        return index


class _FakePipeline:
    """Stands in for pyannote's pipeline: the "voice vector" of a speaker is how many frames their mask holds."""

    def __init__(self):
        import torch

        self.cropped = []
        pooled = lambda frames, weights: (None, weights.sum(dim=2, keepdim=True) * torch.ones(4))  # noqa: E731
        model = SimpleNamespace(
            compute_fbank=lambda waveforms: waveforms,
            resnet=SimpleNamespace(seg_1=SimpleNamespace(bias=torch.full((4,), -1.0)), forward_embedding=pooled),
        )
        self._embedding = SimpleNamespace(model_=model, min_num_samples=400, sample_rate=RATE)
        self._audio = SimpleNamespace(crop=self._crop)

    def _crop(self, file, window, mode):
        import torch

        self.cropped.append(window)
        return torch.zeros(1, 10 * RATE), RATE


def _segmentations(data):
    return SimpleNamespace(data=np.array(data, dtype=np.float32), sliding_window=_Windows())


def test_the_network_runs_once_per_window_with_speech():
    # Three windows of four frames and two speakers. Nobody speaks in the second.
    talk = [[1, 0], [1, 0], [1, 1], [0, 1]]
    quiet = [[0, 0]] * 4
    pipeline = _FakePipeline()
    backbone_calls = []

    def backbone(fbank):
        backbone_calls.append(fbank.shape)
        return fbank

    found = window_embeddings(pipeline, backbone, {}, _segmentations([talk, quiet, talk]))

    assert pipeline.cropped == [0, 2]
    assert len(backbone_calls) == 2
    assert found.shape == (3, 2, 4)
    assert found[0, :, 0].tolist() == [3.0, 2.0]  # frames each speaker talks in
    assert (found[1] == -1.0).all()  # the vector the network gives for silence


def test_overlapping_speech_is_left_out_when_enough_is_left():
    # 100 frames. Speaker 0 talks throughout; speaker 1 only ever talks over them.
    data = np.zeros((1, 100, 2))
    data[0, :, 0] = 1
    data[0, :10, 1] = 1
    pipeline = _FakePipeline()

    found = window_embeddings(pipeline, lambda fbank: fbank, {}, _segmentations(data), exclude_overlap=True)

    assert found[0, 0, 0] == 90.0  # the 90 frames speaker 0 has alone
    assert found[0, 1, 0] == 10.0  # nothing is left of speaker 1 alone, so all 10 frames are used


def test_a_failed_conversion_falls_back_to_pytorch(tmp_path, monkeypatch):
    def fail(model_dir):
        raise RuntimeError("no room on the disk")

    monkeypatch.setattr(onnx_models, "build", fail)
    assert not onnx_models.available(tmp_path)
    with pytest.warns(UserWarning, match="using PyTorch"):
        assert onnx_models.ensure(tmp_path) is False


@needs_models
def test_the_vectors_match_pyannote_in_both_runtimes():
    """The real networks on noise: pyannote's own loop, the shared loop in PyTorch, and in ONNX Runtime."""
    import torch
    from pyannote.core import SlidingWindow, SlidingWindowFeature

    from app.pipeline.diarize import Diarizer

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        diarizer = Diarizer(MODELS_DIR, onnx=False)
    pipeline = diarizer._pipeline
    generator = torch.Generator().manual_seed(0)
    file = {"waveform": 0.1 * torch.randn(1, 14 * RATE, generator=generator), "sample_rate": RATE}

    # Three windows two seconds apart. In the first, two speakers overlap for a
    # while; in the second, one speaks briefly; in the third, nobody speaks.
    frames = 589
    data = np.zeros((3, frames, 3), dtype=np.float32)
    data[0, 50:400, 0] = 1
    data[0, 300:560, 1] = 1
    data[1, 200:230, 2] = 1
    segmentations = SlidingWindowFeature(data, SlidingWindow(start=0.0, duration=10.0, step=2.0))

    expected = type(pipeline).get_embeddings(pipeline, file, segmentations, exclude_overlap=True)
    in_pytorch = pipeline.get_embeddings(file, segmentations, exclude_overlap=True)
    assert np.abs(in_pytorch - expected).max() < 1e-4

    assert onnx_models.ensure(MODEL_DIR)
    in_onnx = window_embeddings(
        pipeline, onnx_models.embedding_backbone(MODEL_DIR), file, segmentations, exclude_overlap=True
    )
    assert np.abs(in_onnx - expected).max() < 1e-4


@needs_models
def test_a_voiceprint_is_the_same_in_both_runtimes():
    from app.pipeline.voiceprints import Embedder

    samples = (0.1 * np.random.default_rng(0).standard_normal(3 * RATE)).astype(np.float32)
    in_pytorch = Embedder(MODELS_DIR, onnx=False).embed(samples)
    in_onnx = Embedder(MODELS_DIR, fast=False).embed(samples)
    assert np.abs(in_onnx - in_pytorch).max() < 1e-4
    # Without pyannote: the ONNX backbone with the filterbank, pooling and last layer done here.
    without = Embedder(MODELS_DIR)
    assert without._model is None
    for clip in (samples, samples[: RATE // 2 + 1], np.tile(samples, 5)):
        assert np.abs(without.embed(clip) - Embedder(MODELS_DIR, fast=False).embed(clip)).max() < 1e-5
