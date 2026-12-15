"""The laptop's side of the processing server (app/remote.py), against a real server on this computer
running a stand-in for the pipeline."""

import datetime
import hashlib
import json
import ipaddress
import socket
import sys
import threading
import time
import zipfile

import numpy as np
import pytest
import soundfile as sf

pytest.importorskip("fastapi")
import uvicorn  # noqa: E402

from app import job_context, remote  # noqa: E402
from app.store.db import Database  # noqa: E402
from server.api import create_app  # noqa: E402
from server.config import Config  # noqa: E402
from server.devices import Devices  # noqa: E402
from tests.test_server import FAKE_PIPELINE  # noqa: E402


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Running:
    """A processing server on 127.0.0.1, in a thread, for as long as the test needs it."""

    def __init__(self, config: Config, certificate=None, key=None):
        self.port = free_port()
        settings = uvicorn.Config(
            create_app(config), host="127.0.0.1", port=self.port, log_level="warning", ssl_certfile=certificate, ssl_keyfile=key
        )
        self.server = uvicorn.Server(settings)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        scheme = "https" if certificate else "http"
        self.address = f"{scheme}://127.0.0.1:{self.port}"

    def __enter__(self):
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                return self
            time.sleep(0.02)
        raise RuntimeError("the test server did not start")

    def __exit__(self, *_):
        self.server.should_exit = True
        self.thread.join(10)


@pytest.fixture
def server_config(tmp_path):
    script = tmp_path / "fake_pipeline.py"
    script.write_text(FAKE_PIPELINE, encoding="utf-8")
    return Config(tmp_path / "server", models_dir=tmp_path / "models", pipeline=[sys.executable, str(script)], pipeline_cwd=tmp_path)


@pytest.fixture
def key(server_config):
    return Devices(server_config.devices_file).add("Test laptop")[1]


@pytest.fixture
def server(server_config):
    with Running(server_config) as running:
        yield running


@pytest.fixture
def laptop(tmp_path):
    """The laptop's data folder and database, with an owner whose voiceprint is saved."""
    data = tmp_path / "laptop"
    db = Database(data / "app.db")
    owner = db.set_owner("Sam Owner")
    db.save_voiceprint(owner.id, np.ones(4, dtype=np.float32), "mic")
    yield data, db
    db.close()


def use_server(db, data, server_address: str, key: str, fallback: str = remote.LAPTOP) -> None:
    db.set_setting(remote.WHERE_SETTING, remote.SERVER)
    db.set_setting(remote.ADDRESS_SETTING, server_address)
    db.set_setting(remote.FALLBACK_SETTING, fallback)
    remote.save_key(db, data, key, server_address)


def meeting(tmp_path, fake=None, duration=2.0):
    folder = tmp_path / "meetings" / "2026-12-14_10-00-00"
    folder.mkdir(parents=True)
    data = {"mode": "own-laptop", "attendee_names": ["Priya"], "duration": duration}
    if fake:
        data["fake"] = fake
    (folder / "meeting.json").write_text(json.dumps(data), encoding="utf-8")
    for name in ("mic.flac", "system.flac"):
        sf.write(str(folder / name), np.zeros(16_000, dtype=np.float32), 16_000, format="FLAC")
    return folder


def run(folder, data) -> remote.RemoteRun:
    job = remote.RemoteRun(folder, data / "app.db", data)
    job.start()
    job.join(60)
    assert not job.is_alive()
    return job


def stages(job) -> list[str]:
    found = []
    while not job.lines.empty():
        found.append(json.loads(job.lines.get_nowait())["stage"])
    return found


def test_a_meeting_comes_back_from_the_server(tmp_path, laptop, server, key, server_config):
    data, db = laptop
    use_server(db, data, server.address, key)
    folder = meeting(tmp_path, duration=None)
    job = run(folder, data)
    assert job.outcome == remote.DONE, job.message
    assert stages(job) == ["connect", "upload", "load", "diarize", "download", "done"]
    transcript = json.loads((folder / "transcript.json").read_text())
    assert transcript == {"names": ["Sam Owner"], "tracks": ["mic.flac", "system.flac"]}
    assert (folder / "export" / "transcript.txt").read_text() == "words"
    assert json.loads((folder / "meeting.json").read_text())["attendee_names"] == ["Priya"]  # still the laptop's own
    assert not list(folder.glob("*.partial"))
    assert list(server_config.jobs_dir.iterdir()) == []  # collected, so deleted on the server


def test_the_pipeline_s_own_failure_is_not_given_to_the_laptop_again(tmp_path, laptop, server, key):
    data, db = laptop
    use_server(db, data, server.address, key)
    job = run(meeting(tmp_path, fake="fail"), data)
    assert job.outcome == remote.FAILED and job.message == "No recording found"


def test_quitting_part_way_takes_the_job_back_from_the_server(tmp_path, laptop, server, key, server_config):
    data, db = laptop
    use_server(db, data, server.address, key)
    job = remote.RemoteRun(meeting(tmp_path, fake="slow"), data / "app.db", data)
    job.start()
    for _ in range(500):
        if any(server_config.jobs_dir.iterdir()) and "load" in [json.loads(line)["stage"] for line in list(job.lines.queue)]:
            break
        time.sleep(0.02)
    job.cancel()
    job.join(10)
    assert job.outcome == remote.CANCELLED
    for _ in range(250):
        if not any(server_config.jobs_dir.iterdir()):
            break
        time.sleep(0.02)
    assert not any(server_config.jobs_dir.iterdir())  # stopped and deleted, not left running for a day


def test_no_server_means_the_laptop_takes_over(tmp_path, laptop, key):
    data, db = laptop
    use_server(db, data, f"http://127.0.0.1:{free_port()}", key)
    job = run(meeting(tmp_path), data)
    assert job.outcome == remote.FALLBACK and "could not be reached" in job.message
    assert job.unreachable  # worth waiting for


def test_a_key_the_server_does_not_know_means_the_laptop_takes_over(tmp_path, laptop, server):
    data, db = laptop
    use_server(db, data, server.address, "aw_not-this-one")
    job = run(meeting(tmp_path), data)
    assert job.outcome == remote.FALLBACK and "key" in job.message
    assert not job.unreachable  # it answered and refused: waiting would only repeat that


class _FailedJob:
    """A server whose job failed: with `retry`, for reasons of its own (it restarted part way)."""

    def __init__(self, retry: bool):
        self.retry = retry

    def events(self, job, after):
        return {"events": [], "next": 0, "state": "failed", "error": "The processing server restarted.", "retry": self.retry}

    def delete(self, job):
        pass


@pytest.mark.parametrize("retry, outcome, unreachable", [(True, remote.FALLBACK, True), (False, remote.FAILED, False)])
def test_a_job_the_server_lost_is_sent_again_not_failed(tmp_path, retry, outcome, unreachable):
    """After a restart the server marks the jobs it was running as failed, for the laptop to send again. A
    laptop set to wait for the server then waits and sends it again, as when the server gave no answer."""
    job = remote.RemoteRun(tmp_path, tmp_path / "app.db", tmp_path)
    job._client, job._job = _FailedJob(retry), "j_1"
    job._run = job._follow
    job.run()
    assert (job.outcome, job.unreachable) == (outcome, unreachable)
    assert job.message == "The processing server restarted."


def test_a_server_with_another_voice_model_is_not_used(tmp_path, laptop, server, key, monkeypatch):
    data, db = laptop
    use_server(db, data, server.address, key)
    monkeypatch.setattr(job_context, "voiceprint_model", lambda: "0" * 64)
    job = run(meeting(tmp_path), data)
    assert job.outcome == remote.FALLBACK and "voice model" in job.message


def test_a_key_only_goes_to_the_address_it_was_given_for(laptop):
    data, db = laptop
    remote.save_key(db, data, "aw_secret", "https://afterword.example.org:8443/")
    assert remote.saved_key(db, data, "HTTPS://Afterword.example.org:8443") == "aw_secret"
    assert remote.saved_key(db, data, "https://somewhere-else.example.org") is None
    if sys.platform == "win32":
        assert b"aw_secret" not in (data / remote.KEY_FILE).read_bytes()  # encrypted for the Windows user
    remote.forget_key(db, data)
    assert remote.saved_key(db, data, "https://afterword.example.org:8443") is None


@pytest.mark.parametrize(
    "address, ok",
    [
        ("https://afterword.example.org:8443", True),
        ("http://localhost:8080", True),  # on this computer
        ("http://afterword.example.org", False),  # recordings would travel unencrypted
        ("afterword.example.org", False),
        ("https://afterword.example.org/?token=1", False),
        ("https://user:pass@afterword.example.org", False),
    ],
)
def test_only_an_encrypted_address_will_do(address, ok):
    assert (remote.address_problem(address) is None) == ok


def test_a_fingerprint_can_be_typed_with_colons_or_spaces():
    hexed = "ab" * 32
    assert remote.normal_fingerprint(":".join(hexed[i : i + 2].upper() for i in range(0, 64, 2))) == hexed
    assert remote.normal_fingerprint("  ") is None
    with pytest.raises(ValueError):
        remote.normal_fingerprint("abc")


def test_only_the_pipeline_s_files_are_taken_from_the_answer(tmp_path):
    folder = tmp_path / "meeting"
    folder.mkdir()
    (folder / "meeting.json").write_text(json.dumps({"mode": "board-room", "attendee_names": ["Mine"]}))
    archive = tmp_path / "answer.zip"
    with zipfile.ZipFile(archive, "w") as out:
        out.writestr("transcript.json", "{}")
        out.writestr("../outside.txt", "no")
        out.writestr("mic.flac", "no")  # the laptop's recording is never replaced
        out.writestr("meeting.json", json.dumps({"mode": "own-laptop", "attendee_names": [], "duration": 61.5}))
    remote.unpack(archive, folder)
    assert sorted(p.name for p in folder.iterdir()) == ["meeting.json", "transcript.json"]
    assert not (tmp_path / "outside.txt").exists()
    assert json.loads((folder / "meeting.json").read_text()) == {"mode": "board-room", "attendee_names": ["Mine"], "duration": 61.5}

    with zipfile.ZipFile(archive, "w") as out:
        out.writestr("transcript.raw.json", "{}")
    with pytest.raises(remote.ServerError):
        remote.unpack(archive, folder)  # no transcript in it


def _certificate(folder):
    """A self-signed certificate for 127.0.0.1, like one a server might make for itself."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "afterword test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .sign(private, hashes.SHA256())
    )
    cert_path, key_path = folder / "cert.pem", folder / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return cert_path, key_path, hashlib.sha256(certificate.public_bytes(serialization.Encoding.DER)).hexdigest()


def test_a_server_s_own_certificate_is_trusted_only_by_its_fingerprint(tmp_path, server_config, key):
    cert, private, fingerprint = _certificate(tmp_path)
    with Running(server_config, certificate=str(cert), key=str(private)) as running:
        assert remote.Client(running.address, key, fingerprint).health()["server"] == "afterword"
        with pytest.raises(remote.ServerError, match="not the one set up"):
            remote.Client(running.address, key, "0" * 64).health()
        with pytest.raises(remote.ServerError, match="does not trust"):
            remote.Client(running.address, key).health()  # not issued by an authority this computer trusts


@pytest.mark.parametrize("error", [remote.ServerError("job not found"), remote.Unreachable("gone"), RuntimeError("closed")])
def test_a_request_failing_because_the_job_was_stopped_ends_as_cancelled(tmp_path, monkeypatch, error):
    """cancel() has the server delete the job at once; a request on its way then fails because the job is gone.
    That ends the run as cancelled, not as a server the laptop should take over from."""
    job = remote.RemoteRun(tmp_path, tmp_path / "app.db", tmp_path)

    def stopped_meanwhile():
        job.cancel()
        raise error

    monkeypatch.setattr(job, "_run", stopped_meanwhile)
    job.run()
    assert job.outcome == remote.CANCELLED and not job.message


def test_a_server_error_without_a_stop_still_hands_the_meeting_back(tmp_path, monkeypatch):
    job = remote.RemoteRun(tmp_path, tmp_path / "app.db", tmp_path)
    monkeypatch.setattr(job, "_run", lambda: (_ for _ in ()).throw(remote.Unreachable("no answer")))
    job.run()
    assert job.outcome == remote.FALLBACK and job.unreachable