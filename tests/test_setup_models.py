"""scripts/setup_models.py: a model file that no longer matches is downloaded afresh, not just deleted."""

import hashlib
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "setup_models.py"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("setup_models_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "MODELS_DIR", tmp_path)
    return module


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_a_file_from_an_older_release_is_replaced_by_the_new_one(setup, tmp_path, monkeypatch):
    """The update to a release with a new model file: the old copy is here, so the first download fetches
    nothing; the check deletes it, and the second download brings the new one."""
    model = tmp_path / "speech" / "model.onnx"
    model.parent.mkdir()
    model.write_bytes(b"old model")
    made = tmp_path / "speech" / setup.MADE_HERE[0]
    made.parent.mkdir(parents=True, exist_ok=True)
    made.write_bytes(b"made from the old model")
    monkeypatch.setattr(setup, "known_hashes", lambda: {"speech/model.onnx": _hash(b"new model")})
    downloads = []

    def download():  # like onnx_asr: fetches a file only when it is missing
        downloads.append(1)
        if not model.exists():
            model.write_bytes(b"new model")

    assert setup.fetched(download, "speech", made_here=True)
    assert len(downloads) == 2 and model.read_bytes() == b"new model"
    assert not made.exists()  # to be made again from the new model


def test_a_file_that_never_matches_still_stops_setup(setup, tmp_path, monkeypatch):
    model = tmp_path / "speech" / "model.onnx"
    model.parent.mkdir()
    monkeypatch.setattr(setup, "known_hashes", lambda: {"speech/model.onnx": _hash(b"the tested model")})
    downloads = []

    def download():  # the source now serves something else every time
        downloads.append(1)
        model.write_bytes(b"something else")

    assert not setup.fetched(download, "speech")
    assert len(downloads) == 2 and not model.exists()  # never left where the app could load it


def test_an_optional_model_that_cannot_download_is_skipped(setup):
    assert not setup.fetched(lambda: False, "nemotron")
