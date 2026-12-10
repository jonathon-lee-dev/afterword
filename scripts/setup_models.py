"""Download the models into models/. This is the only step that needs internet.

    python scripts/setup_models.py [--whisper]

The speech models and the Nemotron speaker-separation model download freely.
The pyannote speaker-separation model, which also makes the voiceprints, is gated on
Hugging Face: accept its terms on the model page, create a read token, and
either sign in with `hf auth login` or set the token as the HF_TOKEN
environment variable before running this.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.store.paths import (  # noqa: E402
    DIARIZATION_DIR,
    MODELS_DIR,
    NEMOTRON_DIR,
    PARAKEET_DIR,
    SILERO_VAD_DIR,
    WHISPER_DIR,
)

NEMOTRON_REPO = "nvidia/Nemotron-3-Diarization"
NEMOTRON_FILES = ("config.json", "model.safetensors", "processor_config.json")

DIARIZATION_REPO = "pyannote/speaker-diarization-community-1"
DIARIZATION_FILES = (
    "config.yaml",
    "segmentation/pytorch_model.bin",
    "embedding/pytorch_model.bin",
    "plda/plda.npz",
    "plda/xvec_transform.npz",
)


def download_speech_models() -> None:
    from onnx_asr.loader import create_asr_resolver, create_vad_resolver

    print(f"Speech model (Parakeet TDT 0.6B v2) -> {MODELS_DIR / PARAKEET_DIR}", flush=True)
    resolver = create_asr_resolver("nemo-parakeet-tdt-0.6b-v2", MODELS_DIR / PARAKEET_DIR, offline=False)
    resolver.resolve_model()
    print("  and its 8-bit build (about 630 MB), for the Settings choice of the smaller model", flush=True)
    resolver.resolve_model(quantization="int8")
    print(f"Voice activity model (Silero VAD) -> {MODELS_DIR / SILERO_VAD_DIR}", flush=True)
    create_vad_resolver("silero", MODELS_DIR / SILERO_VAD_DIR, offline=False).resolve_model()


def download_nemotron_model() -> bool:
    """The speaker-separation model that can start during the meeting. Free to download, no account needed.

    Without it the app still works: speaker separation then runs after the meeting with pyannote.
    """
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import HfHubHTTPError

    target = MODELS_DIR / NEMOTRON_DIR
    print(f"Speaker-separation model (NVIDIA Nemotron 3 Diarization, about 400 MB) -> {target}", flush=True)
    if all((target / name).is_file() for name in NEMOTRON_FILES):
        print("  already here, nothing to download.", flush=True)
        return True
    try:
        snapshot_download(NEMOTRON_REPO, local_dir=target, allow_patterns=list(NEMOTRON_FILES))
    except (HfHubHTTPError, OSError) as error:
        print(f"  could not download it ({error}). Speaker separation will run after the meeting instead.", flush=True)
        return False
    return True


def download_diarization_model() -> bool:
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import GatedRepoError, HfHubHTTPError

    target = MODELS_DIR / DIARIZATION_DIR
    print(f"Speaker-separation model (pyannote community-1) -> {target}", flush=True)
    if all((target / part).is_file() for part in DIARIZATION_FILES):
        # Shipped with the app (docs/INSTALL.md), so the person installing needs no account.
        print("  already here, nothing to download.", flush=True)
        return True
    try:
        snapshot_download(DIARIZATION_REPO, local_dir=target, token=os.environ.get("HF_TOKEN") or None)
    except (GatedRepoError, HfHubHTTPError) as error:
        print(
            "\nCould not download the speaker-separation model.\n"
            f"  1. Sign in at https://huggingface.co/{DIARIZATION_REPO} and accept the terms.\n"
            "  2. Create a read token at https://huggingface.co/settings/tokens.\n"
            "  3. Sign in with `hf auth login` (or set the token as the HF_TOKEN environment\n"
            "     variable) and run this script again.\n"
            f"\nDetail: {error}",
            file=sys.stderr,
        )
        return False
    return True


def convert_diarization_model() -> None:
    """Make the ONNX copies of the speaker-separation networks, which run about twice as fast."""
    from app.pipeline import onnx_models

    target = MODELS_DIR / DIARIZATION_DIR
    if onnx_models.available(target):
        return
    print("  converting it to ONNX for this computer (under a minute) ...", flush=True)
    try:
        onnx_models.build(target)
    except Exception as error:  # the app then runs the networks in PyTorch
        print(f"  could not convert it ({error}). Speaker separation will still work, but more slowly.", flush=True)


def download_whisper_model() -> None:
    from faster_whisper.utils import download_model

    target = MODELS_DIR / WHISPER_DIR
    print(f"Comparison speech model (Whisper large-v3, about 3 GB) -> {target}", flush=True)
    download_model("large-v3", output_dir=str(target))


def main() -> int:
    parser = argparse.ArgumentParser(description="Download the models into models/.")
    parser.add_argument(
        "--whisper", action="store_true", help="also download Whisper large-v3, the comparison speech engine"
    )
    args = parser.parse_args()

    MODELS_DIR.mkdir(exist_ok=True)
    download_speech_models()
    if args.whisper:
        download_whisper_model()
    download_nemotron_model()  # optional: the pyannote model below covers for it
    ok = download_diarization_model()
    if ok:
        convert_diarization_model()
    print("All models are in place." if ok else "Speech models are in place; speaker separation is not.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
