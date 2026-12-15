"""The processing server (server/), with a stand-in for the pipeline so no model is loaded."""

import hashlib
import io
import json
import sys
import time
import zipfile

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from server.api import create_app  # noqa: E402
from server.config import Config  # noqa: E402
from server.devices import Devices  # noqa: E402
from server.jobs import FAILED, Job, JobStore  # noqa: E402

# Stands in for `python -m app.pipeline <folder> --db <db> --models <dir>`: reports progress as the
# pipeline does and writes its files. meeting.json's "fake" says how to behave.
FAKE_PIPELINE = r'''
import json, sqlite3, sys, time
from pathlib import Path
folder, db = Path(sys.argv[1]), sys.argv[sys.argv.index("--db") + 1]
meeting = json.loads((folder / "meeting.json").read_text(encoding="utf-8"))
print(json.dumps({"stage": "load", "track": "mic"}), flush=True)
if meeting.get("fake") == "slow":
    time.sleep(60)
if meeting.get("fake") == "fail":
    print(json.dumps({"stage": "error", "message": "No recording found"}), flush=True)
    sys.exit(1)
if meeting.get("fake") == "crash":
    print("Traceback: something broke", file=sys.stderr)
    sys.exit(3)
names = [row[0] for row in sqlite3.connect(db).execute("SELECT name FROM people ORDER BY id")]
print(json.dumps({"stage": "diarize"}), flush=True)
result = {"names": names, "tracks": sorted(p.name for p in folder.glob("*.flac"))}
if "--engine" in sys.argv:
    result["engine"] = sys.argv[sys.argv.index("--engine") + 1]
(folder / "transcript.json").write_text(json.dumps(result))
(folder / "transcript.raw.json").write_text("{}")
(folder / "export").mkdir()
(folder / "export" / "transcript.txt").write_text("words")
print(json.dumps({"stage": "done", "transcript": str(folder / "transcript.json")}), flush=True)
'''

FLAC = b"fLaC" + b"\x00" * 100

CONTEXT = {
    "format": 1,
    "people": [{"id": 7, "name": "Sam Owner", "email": None, "is_owner": True}],
    "voiceprints": [],
    "vocabulary": [],
    "settings": {},
}


@pytest.fixture
def config(tmp_path):
    script = tmp_path / "fake_pipeline.py"
    script.write_text(FAKE_PIPELINE, encoding="utf-8")
    return Config(tmp_path / "data", models_dir=tmp_path / "models", pipeline=[sys.executable, str(script)], pipeline_cwd=tmp_path)


@pytest.fixture
def tokens(config):
    devices = Devices(config.devices_file)
    return devices.add("Laptop one")[1], devices.add("Laptop two")[1]


@pytest.fixture
def client(config):
    with TestClient(create_app(config)) as client:
        yield client


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def make_job(client, token, fake=None, tracks=("mic", "system")) -> str:
    meeting = {"mode": "own-laptop", **({"fake": fake} if fake else {})}
    response = client.post("/v1/jobs", json={"meeting": meeting, "context": CONTEXT}, headers=auth(token))
    assert response.status_code == 201, response.text
    job = response.json()["id"]
    for track in tracks:
        headers = {**auth(token), "X-Content-SHA256": hashlib.sha256(FLAC).hexdigest()}
        assert client.put(f"/v1/jobs/{job}/tracks/{track}", content=FLAC, headers=headers).status_code == 204
    return job


def wait_until_finished(client, token, job) -> dict:
    after = 0
    for _ in range(100):
        body = client.get(f"/v1/jobs/{job}/events", params={"after": after, "wait": 5}, headers=auth(token)).json()
        after = body["next"]
        if body["state"] in ("done", "failed"):
            return body
    raise AssertionError("the job never finished")


def test_every_call_needs_a_device_key(client, tokens):
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/v1/health").status_code == 401
    assert client.get("/v1/health", headers=auth("aw_not-a-key")).status_code == 401
    assert client.post("/v1/jobs", json={}).status_code == 401
    health = client.get("/v1/health", headers=auth(tokens[0])).json()
    assert health["server"] == "afterword" and len(health["voiceprint_model"]) == 64


def test_a_meeting_goes_through_and_nothing_is_kept(client, tokens, config):
    job = make_job(client, tokens[0])
    assert client.post(f"/v1/jobs/{job}/start", headers=auth(tokens[0])).status_code == 200
    finished = wait_until_finished(client, tokens[0], job)
    assert finished["state"] == "done", finished
    stages = [event["stage"] for event in client.get(f"/v1/jobs/{job}/events", headers=auth(tokens[0])).json()["events"]]
    assert stages == ["load", "diarize", "done"]  # "done" said once the result is ready, without the server's paths

    response = client.get(f"/v1/jobs/{job}/result", headers=auth(tokens[0]))
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert sorted(archive.namelist()) == ["export/transcript.txt", "meeting.json", "transcript.json", "transcript.raw.json"]
    transcript = json.loads(archive.read("transcript.json"))
    assert transcript == {"names": ["Sam Owner"], "tracks": ["mic.flac", "system.flac"]}  # the context reached the pipeline

    folder = config.jobs_dir / job
    assert not (folder / "meeting").exists() and not (folder / "context.db").exists()  # recording and voices gone already
    assert client.delete(f"/v1/jobs/{job}", headers=auth(tokens[0])).status_code == 204
    assert not folder.exists()
    assert client.get(f"/v1/jobs/{job}", headers=auth(tokens[0])).status_code == 404


def test_the_server_can_transcribe_every_meeting_with_its_own_engine(config, tmp_path):
    config.engine = "cohere"
    devices = Devices(config.devices_file)
    token = devices.add("Laptop")[1]
    with TestClient(create_app(config)) as client:
        job = make_job(client, token)
        assert client.post(f"/v1/jobs/{job}/start", headers=auth(token)).status_code == 200
        assert wait_until_finished(client, token, job)["state"] == "done"
        archive = zipfile.ZipFile(io.BytesIO(client.get(f"/v1/jobs/{job}/result", headers=auth(token)).content))
    assert json.loads(archive.read("transcript.json"))["engine"] == "cohere"  # told to the pipeline as --engine


def test_the_engine_setting_is_checked_when_the_server_starts(tmp_path, monkeypatch):
    monkeypatch.setenv("AFTERWORD_SERVER_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("AFTERWORD_SERVER_ENGINE", "Cohere ")
    assert Config.from_environment().engine == "cohere"
    monkeypatch.setenv("AFTERWORD_SERVER_ENGINE", "")
    assert Config.from_environment().engine is None  # each meeting keeps the laptop's choice
    monkeypatch.setenv("AFTERWORD_SERVER_ENGINE", "gpt")
    with pytest.raises(SystemExit, match="AFTERWORD_SERVER_ENGINE"):
        Config.from_environment()


def test_a_device_cannot_see_another_device_s_job(client, tokens):
    job = make_job(client, tokens[0])
    for call in (client.get, client.delete):
        assert call(f"/v1/jobs/{job}", headers=auth(tokens[1])).status_code == 404
    assert client.post(f"/v1/jobs/{job}/start", headers=auth(tokens[1])).status_code == 404


def test_a_removed_device_s_key_stops_working(client, tokens, config):
    Devices(config.devices_file).remove("Laptop one")
    assert client.get("/v1/health", headers=auth(tokens[0])).status_code == 401
    assert client.get("/v1/health", headers=auth(tokens[1])).status_code == 200


def test_uploads_are_checked(client, tokens, config):
    response = client.post("/v1/jobs", json={"meeting": {}, "context": CONTEXT}, headers=auth(tokens[0]))
    job = response.json()["id"]
    url = f"/v1/jobs/{job}/tracks/mic"
    wrong_hash = {**auth(tokens[0]), "X-Content-SHA256": "0" * 64}
    assert client.put(url, content=FLAC, headers=wrong_hash).status_code == 400
    assert client.put(url, content=b"RIFF....WAVE", headers=auth(tokens[0])).status_code == 400
    assert client.put(f"/v1/jobs/{job}/tracks/video", content=FLAC, headers=auth(tokens[0])).status_code == 404
    config.max_track_bytes = 50
    assert client.put(url, content=FLAC, headers=auth(tokens[0])).status_code == 413
    assert not list((config.jobs_dir / job / "meeting").glob("*.flac*"))  # nothing half-written is left


def test_a_job_needs_a_track_and_a_usable_context(client, tokens):
    bad = client.post("/v1/jobs", json={"meeting": {}, "context": {"format": 99}}, headers=auth(tokens[0]))
    assert bad.status_code == 400 and "context" in bad.json()["error"]
    job = make_job(client, tokens[0], tracks=())
    assert client.post(f"/v1/jobs/{job}/start", headers=auth(tokens[0])).status_code == 409


def test_a_failure_comes_back_with_the_pipeline_s_words(client, tokens):
    job = make_job(client, tokens[0], fake="fail")
    client.post(f"/v1/jobs/{job}/start", headers=auth(tokens[0]))
    finished = wait_until_finished(client, tokens[0], job)
    assert finished["state"] == "failed" and finished["error"] == "No recording found"
    assert finished["retry"] is False  # the meeting's own problem: processing it elsewhere would not help
    assert client.get(f"/v1/jobs/{job}/result", headers=auth(tokens[0])).status_code == 409


def test_a_crash_comes_back_with_its_last_line(client, tokens):
    job = make_job(client, tokens[0], fake="crash")
    client.post(f"/v1/jobs/{job}/start", headers=auth(tokens[0]))
    assert wait_until_finished(client, tokens[0], job)["error"] == "Traceback: something broke"


def test_deleting_a_running_job_stops_it(client, tokens, config):
    job = make_job(client, tokens[0], fake="slow")
    client.post(f"/v1/jobs/{job}/start", headers=auth(tokens[0]))
    for _ in range(100):
        if client.get(f"/v1/jobs/{job}", headers=auth(tokens[0])).json()["state"] == "running":
            break
        time.sleep(0.05)
    started = time.monotonic()
    assert client.delete(f"/v1/jobs/{job}", headers=auth(tokens[0])).status_code == 204
    for _ in range(100):
        if not (config.jobs_dir / job).exists():
            break
        time.sleep(0.05)
    assert not (config.jobs_dir / job).exists()
    assert time.monotonic() - started < 10  # killed, not waited out
    other = make_job(client, tokens[0])  # the worker is free for the next one
    client.post(f"/v1/jobs/{other}/start", headers=auth(tokens[0]))
    assert wait_until_finished(client, tokens[0], other)["state"] == "done"


def test_a_job_cut_off_by_a_restart_is_marked_failed(config):
    store = JobStore(config)
    job = store.create("d_1", {"mode": "own-laptop"}, CONTEXT)
    (store.meeting_folder(job) / "mic.flac").write_bytes(FLAC)
    job.state = "running"
    store._write_record(job)
    again = JobStore(config)  # the server starts again
    recovered = again.get("d_1", job.id)
    assert recovered.state == FAILED and "restarted" in recovered.error
    assert recovered.retry  # the server's problem: the laptop may process it itself
    assert not store.meeting_folder(job).exists()  # its recording is not kept


def test_a_job_is_saved_even_when_windows_holds_its_record_for_a_moment(config, monkeypatch):
    # On Windows a scan or a reader can hold job.json just as the new copy goes in: once, this failed a test job.
    import os

    store = JobStore(config)
    job = store.create("d_1", {"mode": "own-laptop"}, CONTEXT)
    real_replace, refused = os.replace, []

    def held_once(source, target):
        if str(target).endswith("job.json") and not refused:
            refused.append(target)
            raise PermissionError(13, "Access is denied")
        return real_replace(source, target)

    monkeypatch.setattr(os, "replace", held_once)
    job.state, job.error = FAILED, "Traceback: something broke"
    store._write_record(job)
    assert refused  # the first try was refused, the next one went in
    saved = json.loads((store.folder(job) / "job.json").read_text(encoding="utf-8"))
    assert saved["state"] == FAILED and saved["error"] == "Traceback: something broke"
    assert sorted(p.name for p in store.folder(job).iterdir() if "partial" in p.name) == []


def test_old_jobs_are_cleaned_away(config):
    store = JobStore(config)
    old = store.create("d_1", {}, CONTEXT)
    new = store.create("d_1", {}, CONTEXT)
    (config.jobs_dir / "leftover").mkdir()
    old.created -= 25 * 3600
    assert store.clean() == 1
    assert sorted(p.name for p in config.jobs_dir.iterdir()) == [new.id]


def test_the_device_file_never_holds_a_key(config):
    devices = Devices(config.devices_file)
    device, token = devices.add("Reception laptop")
    assert token.startswith("aw_") and token not in config.devices_file.read_text()
    assert Devices(config.devices_file).find(token) == device  # another process sees it
    with pytest.raises(ValueError):
        devices.add("reception LAPTOP")
    assert devices.find(token[:-1] + "x") is None and devices.find(None) is None


def test_queue_position_counts_the_jobs_ahead(config):
    store = JobStore(config)  # no workers started, so nothing leaves the queue
    jobs = []
    for _ in range(3):
        job = store.create("d_1", {}, CONTEXT)
        job.tracks.add("mic")
        store.queue(job)
        jobs.append(job)
    assert [store.position(job) for job in jobs] == [0, 1, 2]
    store.delete(jobs[0])
    assert store.position(jobs[2]) == 1
    assert isinstance(jobs[0], Job)


def test_a_damaged_progress_file_does_not_stop_the_server_starting(config):
    store = JobStore(config)
    job = store.create("d_1", {}, CONTEXT)
    (store.folder(job) / "events.jsonl").write_text('{"stage": "load"}\n{"stage": "dia', encoding="utf-8")  # cut off
    job.state = "done"
    store._write_record(job)
    assert JobStore(config).get("d_1", job.id).events == [{"stage": "load"}]


def test_the_clean_up_leaves_meetings_in_progress_alone(config):
    store = JobStore(config)
    job = store.create("d_1", {}, CONTEXT)
    job.tracks.add("mic")
    store.queue(job)
    job.created -= 25 * 3600
    assert store.clean() == 0 and store.get("d_1", job.id) is job


def test_one_laptop_cannot_fill_the_server(config):
    from server.jobs import MAX_JOBS_PER_DEVICE, JobError

    store = JobStore(config)
    for _ in range(MAX_JOBS_PER_DEVICE):
        store.create("d_1", {}, CONTEXT)
    with pytest.raises(JobError) as refused:
        store.create("d_1", {}, CONTEXT)
    assert refused.value.status == 429
    store.create("d_2", {}, CONTEXT)  # another laptop is not held up


def test_a_meeting_cut_off_by_the_server_stopping_may_be_done_elsewhere(client, tokens, config):
    store = client.app.state.store
    job_id = make_job(client, tokens[0], fake="slow")
    client.post(f"/v1/jobs/{job_id}/start", headers=auth(tokens[0]))
    job = store._jobs[job_id]
    for _ in range(200):
        if job.process is not None:
            break
        time.sleep(0.02)
    store.stop()
    for _ in range(250):
        if job.state == FAILED:
            break
        time.sleep(0.02)
    assert job.state == FAILED and job.retry


def test_laptops_waiting_for_progress_hold_no_thread(client, tokens):
    """Each laptop processing a meeting keeps a request for progress open. Were each to hold one of the
    server's threads, 40 of them would leave none for uploads and health checks."""
    import anyio.to_thread
    from concurrent.futures import ThreadPoolExecutor

    def one_thread() -> None:
        anyio.to_thread.current_default_thread_limiter().total_tokens = 1

    client.portal.call(one_thread)  # as if every other thread were taken already
    job = make_job(client, tokens[0])  # never started: no progress comes
    with ThreadPoolExecutor(3) as pool:
        waiting = [pool.submit(client.get, f"/v1/jobs/{job}/events", params={"wait": 3}, headers=auth(tokens[0])) for _ in range(2)]
        time.sleep(0.3)
        began = time.monotonic()
        assert client.get("/v1/health", headers=auth(tokens[0])).status_code == 200
        assert time.monotonic() - began < 1.5  # not held up behind the waiting requests
        answers = [future.result().json() for future in waiting]
    assert all(answer["state"] == "created" and answer["events"] == [] for answer in answers)


def test_progress_comes_as_soon_as_it_is_there(client, tokens):
    job = make_job(client, tokens[0])
    assert client.post(f"/v1/jobs/{job}/start", headers=auth(tokens[0])).status_code == 200
    began = time.monotonic()
    body = client.get(f"/v1/jobs/{job}/events", params={"wait": 20}, headers=auth(tokens[0])).json()
    assert body["events"] and time.monotonic() - began < 15  # answered with the first line, not after the wait


@pytest.mark.parametrize(
    "arguments, host",
    [
        (["--certificate", "c.pem", "--key", "k.pem"], "0.0.0.0"),
        (["--behind-proxy"], "127.0.0.1"),  # plain HTTP: only the proxy on this machine
        (["--behind-proxy", "--host", "0.0.0.0"], "0.0.0.0"),  # in a container, the proxy is outside it
        (["--certificate", "c.pem", "--key", "k.pem", "--host", "10.0.0.5"], "10.0.0.5"),
    ],
)
def test_the_address_the_server_listens_on(tmp_path, monkeypatch, arguments, host):
    import uvicorn

    from server.__main__ import main

    monkeypatch.setenv("AFTERWORD_SERVER_DATA", str(tmp_path / "data"))
    started = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: started.update(options))
    assert main(["serve", "--skip-model-check", *arguments]) == 0
    assert started["host"] == host


def test_onnx_runtime_is_told_not_to_send_usage_data():
    # Its Linux build sends usage events to Microsoft from native code that block_network cannot stop
    # (seen from the server image, 15 Dec 2026). The image and every pipeline turn that off.
    import os
    from pathlib import Path

    import app.pipeline  # noqa: F401 - importing it sets the environment

    assert os.environ.get("ORT_DISABLE_TELEMETRY") == "1"
    dockerfile = (Path(__file__).resolve().parents[1] / "server" / "Dockerfile").read_text(encoding="utf-8")
    assert "ORT_DISABLE_TELEMETRY=1" in dockerfile
