"""Writing a meeting's files so that a crash, a power cut or an antivirus scan never leaves half of one."""

import json
import os
import time
from pathlib import Path

# Antivirus and indexing programs can hold a file for a moment just after it is written, so the rename that
# puts the new copy in place is tried a few times before giving up.
_TRIES = 5


def write_text_safely(path: Path, text: str) -> None:
    """Write `text` to a second file beside `path`, make sure it is on the disk, then put it in place of `path`.

    A reader, or the app after a crash, then finds either the old file or the new one, never one cut short.
    Raises OSError when it cannot be written; the old file is then left as it was."""
    path = Path(path)
    partial = path.with_name(path.name + ".partial")
    try:
        with open(partial, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        for attempt in range(_TRIES):
            try:
                os.replace(partial, path)
                return
            except PermissionError:
                if attempt == _TRIES - 1:
                    raise
                time.sleep(0.1 * (attempt + 1))
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def write_json(path: Path, data) -> None:
    """A JSON file the way the app writes them all: indented, not escaped, ending in a new line."""
    write_text_safely(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
