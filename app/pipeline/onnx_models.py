"""The speaker-separation networks as ONNX files, run by ONNX Runtime.

pyannote ships the two networks of community-1 as PyTorch checkpoints. On a
processor, ONNX Runtime does the same arithmetic about twice as fast, so each
network is converted once and kept beside its checkpoint. The numbers that come
out agree with PyTorch's to about five decimal places; `build` checks that
before it keeps a file.

scripts/setup_models.py converts when the app is installed or updated. A models
folder from before this existed is converted the first time it is used. If the
conversion fails, the pipeline runs the same networks in PyTorch, only slower.
"""

import os
import warnings
from collections.abc import Callable
from pathlib import Path

import numpy as np

# Inside the speaker-separation model folder.
SEGMENTATION_ONNX = Path("segmentation") / "model.onnx"
EMBEDDING_ONNX = Path("embedding") / "backbone.onnx"

# The largest difference from PyTorch a converted network may show on the check
# input. Real differences are near 0.00001; a wrong conversion is out by 0.1 or more.
_TOLERANCE = 1e-3

_OPSET = 17


def available(model_dir: Path) -> bool:
    return (model_dir / SEGMENTATION_ONNX).is_file() and (model_dir / EMBEDDING_ONNX).is_file()


def ensure(model_dir: Path) -> bool:
    """True when both ONNX files are in place, converting first if they are not.

    Never raises: False means the networks have to run in PyTorch.
    """
    if available(model_dir):
        return True
    try:
        build(model_dir)
    except Exception as error:  # a missing package, a read-only folder, a failed check
        warnings.warn(f"Could not convert the speaker-separation networks to ONNX; using PyTorch. {error}")
        return False
    return True


def build(model_dir: Path) -> None:
    """Convert both networks and check each against PyTorch. Raises if either step fails."""
    import torch
    from pyannote.audio import Model

    segmentation = Model.from_pretrained(str(model_dir / "segmentation")).eval()
    embedding = Model.from_pretrained(str(model_dir / "embedding")).eval()
    generator = torch.Generator().manual_seed(0)
    seconds = segmentation.specifications.duration
    rate = segmentation.audio.sample_rate

    # The segmentation network always sees windows of one length, so only the
    # number of windows may vary.
    windows = 0.1 * torch.randn(2, 1, int(seconds * rate), generator=generator)
    _export(
        segmentation,
        windows,
        model_dir / SEGMENTATION_ONNX,
        "waveforms",
        "scores",
        {"waveforms": {0: "batch"}, "scores": {0: "batch"}},
        checks=[windows, windows[:1]],
    )

    class Backbone(torch.nn.Module):
        """The convolution layers of the embedding network: everything before its pooling layer."""

        def __init__(self, resnet):
            super().__init__()
            self.resnet = resnet

        def forward(self, fbank):
            return self.resnet.forward_frames(fbank)

    # The embedding network takes audio of any length (a 10-second window, or one
    # speaker turn for a voiceprint), so the number of frames may vary as well.
    with torch.inference_mode():
        long = embedding.compute_fbank(0.1 * torch.randn(2, 1, 10 * rate, generator=generator))
        short = embedding.compute_fbank(0.1 * torch.randn(1, 1, 3 * rate, generator=generator))
    _export(
        Backbone(embedding.resnet).eval(),
        long,
        model_dir / EMBEDDING_ONNX,
        "fbank",
        "frames",
        {"fbank": {0: "batch", 1: "time"}, "frames": {0: "batch", 3: "time"}},
        checks=[long, short],
    )


def _export(module, example, path: Path, input_name: str, output_name: str, axes: dict, checks: list) -> None:
    """Write `module` to `path` as ONNX, keeping the file only if it matches PyTorch on `checks`."""
    import torch

    with torch.inference_mode():
        expected = [module(check.clone()).numpy() for check in checks]

    partial = path.with_name(path.name + ".partial")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the exporter comments at length on every model
            torch.onnx.export(
                module,
                (example.clone(),),
                str(partial),
                input_names=[input_name],
                output_names=[output_name],
                dynamic_axes=axes,
                opset_version=_OPSET,
                dynamo=False,
            )
        run = session(partial)
        for check, want in zip(checks, expected, strict=True):
            got = run.run(None, {input_name: check.numpy()})[0]
            if got.shape != want.shape or float(np.abs(got - want).max()) > _TOLERANCE:
                raise RuntimeError(f"{path.name} does not match the PyTorch network it was made from")
        del run  # Windows will not rename a file that is still open
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)
        # The exporter leaves the module switched to training mode, which changes its results.
        module.eval()


def session(path: Path):
    """An ONNX Runtime session on the processor, using every physical core."""
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3  # errors only
    return onnxruntime.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


def segmentation_forward(model_dir: Path) -> Callable:
    """The segmentation network: windows of audio (batch, 1, samples) in, scores out, as torch tensors."""
    import torch

    run = session(model_dir / SEGMENTATION_ONNX)

    def forward(waveforms):
        return torch.from_numpy(run.run(None, {"waveforms": waveforms.numpy()})[0])

    return forward


def embedding_backbone(model_dir: Path) -> Callable:
    """The embedding network up to its pooling layer: fbank (batch, time, 80) in, frames out, as torch tensors."""
    import torch

    run = session(model_dir / EMBEDDING_ONNX)

    def backbone(fbank):
        return torch.from_numpy(run.run(None, {"fbank": np.ascontiguousarray(fbank.numpy())})[0])

    return backbone


