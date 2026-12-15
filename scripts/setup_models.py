"""Download the models into models/. This is the only step that needs internet.

    python scripts/setup_models.py [--whisper] [--cohere]

The speech models and the Nemotron speaker-separation model download freely.
The pyannote speaker-separation model, which also makes the voiceprints, is gated on
Hugging Face: accept its terms on the model page, create a read token, and
either sign in with `hf auth login` or set the token as the HF_TOKEN
environment variable before running this.

Every model is the exact one Afterword was tested with: each download is pinned to a commit
of its repository where the downloader allows it, and every file is checked against the
SHA-256 in scripts/model_hashes.json, after downloading and each time this runs. A file that
does not match is deleted and downloaded once more (a new release may have moved to a new model
file); if it still does not match, setup stops, so a model changed upstream (or damaged on the
way) never reaches the app. That matters most for the pyannote files, which PyTorch loads with
pickle and which could run code if replaced.

After moving to a new model version on purpose, record its hashes with --record-hashes.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.store.paths import (  # noqa: E402
    COHERE_DIR,
    DIARIZATION_DIR,
    MODELS_DIR,
    NEMOTRON_DIR,
    PARAKEET_DIR,
    SILERO_VAD_DIR,
    WHISPER_DIR,
)
from app.pipeline.streaming import PUNCT_DIR, PUNCT_FILES, STREAMING_DIR  # noqa: E402

HASHES_FILE = Path(__file__).with_name("model_hashes.json")

# The commit of each repository the models were tested at. onnx_asr (Parakeet, Silero) cannot be pinned;
# their files are checked against the hashes instead.
NEMOTRON_REVISION = "52a432672732425e4c19765b9fec9b5810e6f4ba"
DIARIZATION_REVISION = "3533c8cf8e369892e6b79ff1bf80f7b0286a54ee"
WHISPER_REVISION = "edaa852ec7e145841d8ffdb056a99866b5f0a478"
COHERE_REVISION = "e7a14c47621a0b2f905fe22e42f601ac0e218201"

# The folders under models/ whose files are checked. Files made on this computer from a model
# (app/pipeline/onnx_models.py) and Hugging Face's download notes are not models.
MODEL_FOLDERS = (PARAKEET_DIR, SILERO_VAD_DIR, NEMOTRON_DIR, DIARIZATION_DIR, WHISPER_DIR, STREAMING_DIR, PUNCT_DIR, COHERE_DIR)

# The processing server's speech engine (AFTERWORD_SERVER_ENGINE=cohere). Only the files transformers
# loads: the repository's fp8 scales are for vLLM, its README and pictures for people.
COHERE_REPO = "CohereLabs/cohere-transcribe-2.0"
COHERE_FILES = (
    "chat_template.jinja",
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "processor_config.json",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
)
MADE_HERE = ("segmentation/model.onnx", "embedding/backbone.onnx", "embedding/head.npz")

NEMOTRON_REPO = "nvidia/Nemotron-3-Diarization"
NEMOTRON_FILES = ("config.json", "model.safetensors", "processor_config.json")

# The live notes' streaming model (app/pipeline/streaming.py): NVIDIA Nemotron Speech Streaming EN 0.6B, 560 ms
# chunks, 8-bit, as sherpa-onnx exported it. Released files, so pinned by name and checked by hash.
STREAMING_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25.tar.bz2"
)
STREAMING_FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
# The model that adds the live notes' full stops (streaming.Punctuator): sherpa-onnx's English punctuation
# model, from Edge-Punct-Casing (Apache 2.0). The 8-bit build and its vocabulary are kept.
PUNCT_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/punctuation-models/"
    "sherpa-onnx-online-punct-en-2024-08-06.tar.bz2"
)

DIARIZATION_REPO = "pyannote/speaker-diarization-community-1"
DIARIZATION_FILES = (
    "config.yaml",
    "segmentation/pytorch_model.bin",
    "embedding/pytorch_model.bin",
    "plda/plda.npz",
    "plda/xvec_transform.npz",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def model_files(folder: str) -> list[Path]:
    """The model's own files in one folder under models/, as setup and the install zip treat them."""
    root = MODELS_DIR / folder
    if not root.is_dir():
        return []
    found = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file() and not relative.startswith(".cache/") and ".partial" not in path.name and relative not in MADE_HERE:
            found.append(path)
    return found


def known_hashes() -> dict[str, str]:
    return json.loads(HASHES_FILE.read_text(encoding="utf-8"))


def verify(folder: str, delete: bool = True) -> bool:
    """Check every file of a model folder against model_hashes.json. A file that does not match, or that
    the list does not know, is deleted (unless `delete` is False), so it can never be loaded. Returns
    whether all were right."""
    hashes = known_hashes()
    good = True
    for path in model_files(folder):
        name = path.relative_to(MODELS_DIR).as_posix()
        expected = hashes.get(name)
        if expected is None or sha256(path) != expected:
            why = "is not one of the files Afterword was tested with" if expected is None else "is not the tested file"
            if delete:
                path.unlink()
                why += ": deleted. Run setup again to download it afresh"
            print(f"  {name} {why}.", file=sys.stderr, flush=True)
            good = False
    return good


def fetched(download, *folders: str, made_here: bool = False) -> bool:
    """Download a model, check its files, and if any was wrong (and so deleted) download it once more.

    A new release of Afterword can move to a new model file: the copy already here then no longer matches,
    is deleted, and the second download fetches the new one, so updating never leaves the app without a
    model. `made_here`: the folder also holds files made on this computer from the model (MADE_HERE),
    which are deleted with it so they are made again from the new one. Returns whether all were right."""
    for attempt in range(2):
        if download() is False:  # it said it could not download (the optional ones say so)
            return False
        if all([verify(folder) for folder in folders]):
            return True
        if made_here:
            for folder in folders:
                for name in MADE_HERE:
                    (MODELS_DIR / folder / name).unlink(missing_ok=True)
        if attempt == 0:
            print("  downloading it afresh ...", flush=True)
    return False


def record_hashes() -> None:
    """For a developer moving to new model versions on purpose: write model_hashes.json from models/."""
    hashes = {}
    for folder in MODEL_FOLDERS:
        for path in model_files(folder):
            hashes[path.relative_to(MODELS_DIR).as_posix()] = sha256(path)
    HASHES_FILE.write_text(json.dumps(hashes, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Recorded {len(hashes)} files in {HASHES_FILE}")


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
        snapshot_download(NEMOTRON_REPO, revision=NEMOTRON_REVISION, local_dir=target, allow_patterns=list(NEMOTRON_FILES))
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
        snapshot_download(
            DIARIZATION_REPO, revision=DIARIZATION_REVISION, local_dir=target, token=os.environ.get("HF_TOKEN") or None
        )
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


def download_streaming_model() -> bool:
    """The live notes' streaming model (about 440 MB). Optional: without it the live notes use the quick draft."""
    return _download_archive(
        STREAMING_URL, STREAMING_DIR, STREAMING_FILES, "Live notes model (Nemotron Speech Streaming, about 440 MB)",
        "the live notes will use the quick draft",
    )  # fmt: skip


def download_punctuation_model() -> bool:
    """The model that adds the live notes' full stops (about 30 MB to download, 8 MB kept). Optional."""
    return _download_archive(
        PUNCT_URL, PUNCT_DIR, PUNCT_FILES, "Live notes punctuation model (about 30 MB)",
        "the live notes will show fewer full stops",
    )  # fmt: skip


def _download_archive(url: str, folder: str, files: tuple[str, ...], what: str, without: str) -> bool:
    """Download a .tar.bz2 and keep the named files from it in models/`folder`. False if it could not be done."""
    import tarfile
    import urllib.request

    target = MODELS_DIR / folder
    if all((target / name).is_file() for name in files):
        return True
    print(f"{what} -> {target}", flush=True)
    target.mkdir(parents=True, exist_ok=True)
    archive = target / "download.partial"
    try:
        urllib.request.urlretrieve(url, archive)
        with tarfile.open(archive, "r:bz2") as tar:
            for member in tar.getmembers():
                name = Path(member.name).name
                if member.isfile() and name in files:  # only these, by name: nothing else is written
                    with tar.extractfile(member) as source, open(target / name, "wb") as out:
                        shutil.copyfileobj(source, out)
    except (OSError, tarfile.TarError) as error:
        print(f"  Could not download it ({error}); {without}.", file=sys.stderr)
        return False
    finally:
        archive.unlink(missing_ok=True)
    return True


def download_whisper_model() -> None:
    from faster_whisper.utils import download_model

    target = MODELS_DIR / WHISPER_DIR
    print(f"Comparison speech model (Whisper large-v3, about 3 GB) -> {target}", flush=True)
    download_model("large-v3", output_dir=str(target), revision=WHISPER_REVISION)


def download_cohere_model() -> None:
    """The processing server's speech engine. Free to download (Apache 2.0), no account needed."""
    from huggingface_hub import snapshot_download

    target = MODELS_DIR / COHERE_DIR
    print(f"Server speech model (Cohere Transcribe 2, about 4.3 GB) -> {target}", flush=True)
    snapshot_download(COHERE_REPO, revision=COHERE_REVISION, local_dir=target, allow_patterns=list(COHERE_FILES))


def main() -> int:
    parser = argparse.ArgumentParser(description="Download the models into models/.")
    parser.add_argument(
        "--whisper", action="store_true", help="also download Whisper large-v3, the comparison speech engine"
    )
    parser.add_argument(
        "--cohere", action="store_true", help="also download Cohere Transcribe 2, the processing server's speech engine"
    )
    parser.add_argument(
        "--record-hashes", action="store_true", help="write model_hashes.json from the models here (after updating a model on purpose)"
    )
    parser.add_argument(
        "--verify", action="store_true", help="only check the models here against model_hashes.json, deleting nothing"
    )
    args = parser.parse_args()

    if args.record_hashes:
        record_hashes()
        return 0
    if args.verify:
        return 0 if all([verify(folder, delete=False) for folder in MODEL_FOLDERS]) else 1

    MODELS_DIR.mkdir(exist_ok=True)
    speech_ok = fetched(download_speech_models, PARAKEET_DIR, SILERO_VAD_DIR)
    if args.whisper:
        speech_ok &= fetched(download_whisper_model, WHISPER_DIR)
    if args.cohere:
        speech_ok &= fetched(download_cohere_model, COHERE_DIR)
    fetched(download_streaming_model, STREAMING_DIR)  # optional: without it, the live notes use the quick draft
    fetched(download_punctuation_model, PUNCT_DIR)  # optional: without it, the live notes show fewer full stops
    fetched(download_nemotron_model, NEMOTRON_DIR)  # optional: without it, speaker separation runs after the meeting
    ok = fetched(download_diarization_model, DIARIZATION_DIR, made_here=True)
    if ok:
        convert_diarization_model()
    if not speech_ok:
        print("A speech model file did not match, even downloaded afresh, and was deleted. Run setup again.", file=sys.stderr)
        return 1
    print("All models are in place." if ok else "Speech models are in place; speaker separation is not.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
