"""The job context: what a laptop sends the processing server besides the recording (app/job_context.py)."""

import base64
import json
from dataclasses import replace

import numpy as np
import pytest

from app import job_context
from app.job_context import ContextError, check, from_database, voiceprint_model, write_database
from app.store.db import Database


@pytest.fixture
def laptop_db(tmp_path):
    db = Database(tmp_path / "laptop.db")
    owner = db.set_owner("Sam Owner")
    priya = db.get_or_add_person("Priya", "priya@example.org")
    db.get_or_add_person("Nobody Yet")  # no voiceprint: not needed by the pipeline, so not sent
    db.save_voiceprint(owner.id, np.arange(4, dtype=np.float32), "mic")
    db.save_voiceprint(priya.id, np.ones(4, dtype=np.float32) * 0.5, "system", clip=b"clip bytes")
    db.replace_vocabulary([("after word", "Afterword")])
    db.set_setting("match_threshold", "0.65")
    db.set_setting("speaker_separation", "pyannote")
    db.set_setting("ai_service", "claude")  # not one the pipeline reads: never sent
    yield db
    db.close()


def test_the_settings_sent_are_the_ones_the_pipeline_reads():
    from app.pipeline.run import DIARIZER_SETTING
    from app.pipeline.voiceprints import FAST_SETTING

    assert set(job_context.SETTINGS) == {"match_threshold", "match_margin", DIARIZER_SETTING, FAST_SETTING}


def test_context_carries_only_what_the_pipeline_reads(laptop_db):
    context = from_database(laptop_db)
    assert json.loads(json.dumps(context)) == context  # plain JSON
    assert sorted(p["name"] for p in context["people"]) == ["Priya", "Sam Owner"]
    assert [p["is_owner"] for p in context["people"] if p["name"] == "Sam Owner"] == [True]
    assert context["vocabulary"] == [["after word", "Afterword"]]
    assert context["settings"] == {"match_threshold": "0.65", "speaker_separation": "pyannote"}
    assert "clip" not in json.dumps(context)


def test_written_database_reads_back_as_the_laptop_s(laptop_db, tmp_path):
    write_database(from_database(laptop_db), tmp_path / "server.db")
    server = Database(tmp_path / "server.db")
    try:
        # The permanent ids are not sent: the pipeline reads people by number, and this copy goes with the job.
        assert replace(server.owner(), uid=None) == replace(laptop_db.owner(), uid=None)
        assert [(v.person_id, v.name, v.email, v.track_type) for v in server.voiceprints()] == [
            (v.person_id, v.name, v.email, v.track_type) for v in laptop_db.voiceprints()
        ]
        for mine, theirs in zip(laptop_db.voiceprints(), server.voiceprints()):
            np.testing.assert_array_equal(mine.embedding, theirs.embedding)
        assert server.vocabulary() == laptop_db.vocabulary()
        assert server.get_setting("match_threshold") == "0.65"
        assert server.get_setting("ai_service") is None
    finally:
        server.close()


def test_write_refuses_to_overwrite(laptop_db, tmp_path):
    (tmp_path / "server.db").write_bytes(b"")
    with pytest.raises(FileExistsError):
        write_database(from_database(laptop_db), tmp_path / "server.db")


def _print(values) -> str:
    return base64.b64encode(np.asarray(values, dtype="<f4").tobytes()).decode()


def _context(**changes) -> dict:
    context = {
        "format": 1,
        "people": [{"id": 1, "name": "A", "email": None, "is_owner": True}],
        "voiceprints": [{"person_id": 1, "embedding": _print([1, 2]), "track_type": "mic"}],
        "vocabulary": [],
        "settings": {},
    }
    context.update(changes)
    return context


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {"format": 2},
        _context(people=[{"id": 1, "name": "A"}, {"id": 1, "name": "B"}]),  # the same id twice
        _context(people=[{"id": "1", "name": "A"}]),
        _context(people=[{"id": 1, "name": "A", "is_owner": True}, {"id": 2, "name": "B", "is_owner": True}]),
        _context(voiceprints=[{"person_id": 9, "embedding": _print([1])}]),  # nobody sent has id 9
        _context(voiceprints=[{"person_id": 1, "embedding": _print([1, 2])}, {"person_id": 1, "embedding": _print([1])}]),
        _context(voiceprints=[{"person_id": 1, "embedding": _print([float("nan")])}]),
        _context(voiceprints=[{"person_id": 1, "embedding": "not base64!"}]),
        _context(vocabulary=[["only one"]]),
        _context(settings={"ai_service": "claude"}),
        _context(settings={"match_threshold": "high"}),
        _context(people=[{"id": 1, "name": "x" * 501}]),
    ],
)
def test_check_refuses_what_it_cannot_use(bad):
    with pytest.raises(ContextError):
        check(bad)


def test_voiceprint_model_is_the_pinned_embedding_file(tmp_path):
    assert voiceprint_model() is not None and len(voiceprint_model()) == 64
    assert voiceprint_model(tmp_path / "missing.json") is None
