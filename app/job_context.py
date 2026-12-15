"""What a laptop sends the processing server with a meeting, besides its recording (docs/server-design.md).

The pipeline reads a few things from the app's database: the vocabulary, the saved voiceprints, the
owner and some settings (app/pipeline/run.py). The laptop puts exactly those in a "job context", and
the server writes them into a temporary database of its own, so it can run the same pipeline command
the laptop runs, unchanged. The temporary database is deleted with the job.

Voice clips, meetings and every other setting stay on the laptop.
"""

import base64
import json
import math
import sqlite3
from pathlib import Path

import numpy as np

from app.store.db import Database
from app.store.paths import (
    DIARIZATION_DIR,
    EMBEDDINGS_NPZ,
    EXPORT_DIR,
    EXPORT_DOCX,
    EXPORT_TXT,
    MEETING_JSON,
    REPO_ROOT,
    TRANSCRIPT_JSON,
    TRANSCRIPT_RAW_JSON,
)

FORMAT = 1

# What the pipeline writes into a meeting folder, and so what the server sends back: nothing else is
# taken from its answer.
RESULT_FILES = (
    TRANSCRIPT_JSON,
    TRANSCRIPT_RAW_JSON,
    EMBEDDINGS_NPZ,
    MEETING_JSON,  # the pipeline adds the length of a recording cut short
    f"{EXPORT_DIR}/{EXPORT_TXT}",
    f"{EXPORT_DIR}/{EXPORT_DOCX}",
)

# Voiceprints can only be compared when they come from the same embedding model, so the laptop and the
# server must both have this exact file. Both check their models against scripts/model_hashes.json
# (scripts/setup_models.py), so its entry there stands for the model in use.
VOICEPRINT_MODEL_FILE = f"{DIARIZATION_DIR}/embedding/pytorch_model.bin"
MODEL_HASHES = REPO_ROOT / "scripts" / "model_hashes.json"


def voiceprint_model(hashes_file: Path = MODEL_HASHES) -> str | None:
    """The SHA-256 of the voiceprint model this copy of Afterword uses, or None if it is not known."""
    try:
        return json.loads(Path(hashes_file).read_text(encoding="utf-8")).get(VOICEPRINT_MODEL_FILE)
    except (OSError, ValueError, AttributeError):
        return None

# The settings the pipeline reads (run.py), and the only ones sent. Written out rather than imported
# from run.py and voiceprints.py, which would load the speech libraries into the server's web process;
# tests/test_job_context.py checks they still match.
SETTINGS = ("match_threshold", "match_margin", "speaker_separation", "fast_voiceprints")

# Limits on what a server accepts, well above anything real: a person keeps at most ten voiceprints.
MAX_PEOPLE = 5_000
MAX_VOICEPRINTS = 50_000
MAX_EMBEDDING = 4_096  # numbers in one voiceprint
MAX_VOCABULARY = 5_000
MAX_TEXT = 500  # characters in a name, an email, a vocabulary phrase or a setting


class ContextError(ValueError):
    """A job context the server cannot use, with what is wrong."""


def from_database(db: Database) -> dict:
    """The job context for a meeting processed now, from the laptop's database."""
    prints = db.voiceprints()
    owner = db.owner()
    people: dict[int, dict] = {}
    for voice in prints:
        people.setdefault(voice.person_id, {"id": voice.person_id, "name": voice.name, "email": voice.email, "is_owner": False})
    if owner is not None:
        people[owner.id] = {"id": owner.id, "name": owner.name, "email": owner.email, "is_owner": True}
    settings = {key: value for key in SETTINGS if (value := db.get_setting(key)) is not None}
    return {
        "format": FORMAT,
        "people": list(people.values()),
        "voiceprints": [
            {
                "person_id": voice.person_id,
                "embedding": base64.b64encode(np.asarray(voice.embedding, dtype="<f4").tobytes()).decode("ascii"),
                "track_type": voice.track_type,
            }
            for voice in prints
        ],
        "vocabulary": [[wrong, right] for wrong, right in db.vocabulary()],
        "settings": settings,
    }


def _text(value, what: str, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise ContextError(f"{what} must be text of at most {MAX_TEXT} characters")
    return value


def embedding_from_text(value) -> np.ndarray:
    """A voiceprint as it is sent (base64 of its numbers), checked. Raises ContextError when it cannot be used."""
    if not isinstance(value, str) or len(value) > MAX_EMBEDDING * 8:
        raise ContextError("a voiceprint's embedding must be base64 text")
    try:
        raw = base64.b64decode(value, validate=True)
    except ValueError:
        raise ContextError("a voiceprint's embedding is not valid base64") from None
    if not raw or len(raw) % 4 or len(raw) // 4 > MAX_EMBEDDING:
        raise ContextError("a voiceprint's embedding has the wrong size")
    embedding = np.frombuffer(raw, dtype="<f4")
    if not np.all(np.isfinite(embedding)):
        raise ContextError("a voiceprint's embedding holds a number that is not finite")
    return embedding.astype(np.float32)


def check(context) -> dict:
    """The context, checked: types, sizes and references. Raises ContextError when it cannot be used."""
    if not isinstance(context, dict) or context.get("format") != FORMAT:
        raise ContextError(f"the job context must be an object with format {FORMAT}")
    people = context.get("people", [])
    prints = context.get("voiceprints", [])
    vocabulary = context.get("vocabulary", [])
    settings = context.get("settings", {})
    if not isinstance(people, list) or len(people) > MAX_PEOPLE:
        raise ContextError(f"people must be a list of at most {MAX_PEOPLE}")
    if not isinstance(prints, list) or len(prints) > MAX_VOICEPRINTS:
        raise ContextError(f"voiceprints must be a list of at most {MAX_VOICEPRINTS}")
    if not isinstance(vocabulary, list) or len(vocabulary) > MAX_VOCABULARY:
        raise ContextError(f"vocabulary must be a list of at most {MAX_VOCABULARY}")
    if not isinstance(settings, dict):
        raise ContextError("settings must be an object")

    checked_people, ids, owners = [], set(), 0
    for person in people:
        if not isinstance(person, dict):
            raise ContextError("each person must be an object")
        person_id = person.get("id")
        if not isinstance(person_id, int) or isinstance(person_id, bool) or not 0 < person_id < 2**53 or person_id in ids:
            raise ContextError("each person needs a different whole-number id above 0")
        ids.add(person_id)
        is_owner = person.get("is_owner", False)
        if not isinstance(is_owner, bool):
            raise ContextError("is_owner must be true or false")
        owners += is_owner
        checked_people.append(
            {
                "id": person_id,
                "name": _text(person.get("name"), "a person's name"),
                "email": _text(person.get("email"), "a person's email", optional=True),
                "is_owner": is_owner,
            }
        )
    if owners > 1:
        raise ContextError("at most one person can be the owner")

    checked_prints, size = [], None
    for voice in prints:
        if not isinstance(voice, dict) or voice.get("person_id") not in ids:
            raise ContextError("each voiceprint must belong to one of the people sent")
        embedding = embedding_from_text(voice.get("embedding"))
        if size is not None and len(embedding) != size:
            raise ContextError("the voiceprints are not all the same size")
        size = len(embedding)
        checked_prints.append(
            {
                "person_id": voice["person_id"],
                "embedding": embedding,
                "track_type": _text(voice.get("track_type"), "a voiceprint's source", optional=True),
            }
        )

    checked_vocabulary = []
    for pair in vocabulary:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ContextError("each vocabulary entry must be a pair: what is written, and what to write")
        checked_vocabulary.append((_text(pair[0], "a vocabulary phrase"), _text(pair[1], "a vocabulary phrase")))

    checked_settings = {}
    for key, value in settings.items():
        if key not in SETTINGS:
            raise ContextError(f"the setting {key!r} is not one the pipeline uses")
        value = _text(value, f"the setting {key}")
        if key in ("match_threshold", "match_margin"):
            try:
                number = float(value)
            except ValueError:
                raise ContextError(f"the setting {key} must be a number") from None
            if not math.isfinite(number):
                raise ContextError(f"the setting {key} must be a number")
        checked_settings[key] = value

    return {"people": checked_people, "voiceprints": checked_prints, "vocabulary": checked_vocabulary, "settings": checked_settings}


def write_database(context, path: Path) -> None:
    """Write a checked job context into a new database at `path`, for `python -m app.pipeline --db`.

    The people keep the laptop's ids, so the names in the transcript point to the laptop's own people.
    Raises ContextError when the context cannot be used.
    """
    checked = check(context)
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    Database(path).close()  # the app's own layout, so the pipeline reads it as it reads a laptop's
    connection = sqlite3.connect(str(path))
    try:
        with connection:
            connection.executemany(
                "INSERT INTO people (id, name, is_owner, email) VALUES (?, ?, ?, ?)",
                [(p["id"], p["name"], int(p["is_owner"]), p["email"]) for p in checked["people"]],
            )
            connection.executemany(
                "INSERT INTO voiceprints (person_id, embedding, track_type, created_at) VALUES (?, ?, ?, '')",
                [(v["person_id"], v["embedding"].tobytes(), v["track_type"]) for v in checked["voiceprints"]],
            )
            connection.executemany("INSERT INTO vocabulary (wrong, right) VALUES (?, ?)", checked["vocabulary"])
            connection.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                list(checked["settings"].items()),
            )
    finally:
        connection.close()
