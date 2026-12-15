"""Permanent ids for people, voiceprints and meetings (docs/shared-library-design.md, section 5.1).

Each computer numbers its people 1, 2, 3 on its own, so person 5 on one laptop is not person 5 on
another. A permanent id is made once, at random, and is the same wherever the person, voiceprint or
meeting is later copied: "p_" (a person), "v_" (a voiceprint) or "m_" (a meeting), then 32 hex digits.
The computer's own numbers stay in use on the computer; nothing reads the permanent ids yet.

The database fills in an id for any row saved without one (db.py, layout 4), in the same form.
"""

import json
import re
import secrets
from pathlib import Path

from .paths import MEETING_JSON

PERSON, VOICEPRINT, MEETING = "p", "v", "m"

# In a transcript that is shared, each named speaker carries the person's permanent id under this name, beside
# person_id, which is the number of the computer that wrote it.
PERSON_UID = "person_uid"

_FORM = re.compile(r"[pvm]_[0-9a-f]{32}")


def new_uid(kind: str) -> str:
    return f"{kind}_{secrets.token_hex(16)}"


def valid_uid(kind: str, value) -> bool:
    """Whether `value` is a permanent id of this kind, exactly as new_uid writes them."""
    return isinstance(value, str) and value.startswith(kind + "_") and _FORM.fullmatch(value) is not None


def meeting_uid_in(folder: Path) -> str | None:
    """The permanent id written in a meeting folder's meeting.json, or None when it has none it can use.
    A meeting recorded before these ids has none there; its id is in the database only."""
    try:
        meeting = json.loads((Path(folder) / MEETING_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    uid = meeting.get("uid") if isinstance(meeting, dict) else None
    return uid if valid_uid(MEETING, uid) else None
