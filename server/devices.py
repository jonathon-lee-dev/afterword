"""The laptops allowed to use the server, each with its own key (a device token).

An administrator adds a laptop on the server (python -m server add-device "Reception laptop"). The
token is shown once, and only its SHA-256 is kept, so the file cannot be used to make requests. A lost
laptop is removed the same way, and its token stops working at once.
"""

import hashlib
import hmac
import json
import os
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

TOKEN_PREFIX = "aw_"  # so a token pasted in the wrong place is recognisable


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    created: str


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Devices:
    """devices.json, read again whenever it changes, so a device added from the command line works
    without restarting the server."""

    def __init__(self, path: Path):
        self._path = Path(path)
        self._lock = threading.Lock()
        self._stamp: tuple[int, int] | None = None
        self._entries: list[dict] = []

    def _load(self) -> list[dict]:
        try:
            stat = self._path.stat()
        except FileNotFoundError:
            self._stamp, self._entries = None, []
            return self._entries
        stamp = (stat.st_mtime_ns, stat.st_size)
        if stamp != self._stamp:
            self._entries = json.loads(self._path.read_text(encoding="utf-8"))
            self._stamp = stamp
        return self._entries

    def _save(self, entries: list[dict]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        partial = self._path.with_suffix(".partial")
        partial.unlink(missing_ok=True)
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(entries, file, indent=2)
        partial.replace(self._path)
        self._stamp = None

    def all(self) -> list[Device]:
        with self._lock:
            return [Device(e["id"], e["name"], e["created"]) for e in self._load()]

    def add(self, name: str) -> tuple[Device, str]:
        """Add a laptop. Returns it and its token, which is not kept and cannot be shown again."""
        name = name.strip()
        if not name:
            raise ValueError("Give the laptop a name, so it can be told apart and removed later.")
        with self._lock:
            entries = list(self._load())
            if any(e["name"].lower() == name.lower() for e in entries):
                raise ValueError(f"There is already a device called {name!r}.")
            token = TOKEN_PREFIX + secrets.token_urlsafe(32)
            device = Device("d_" + secrets.token_hex(6), name, datetime.now(timezone.utc).isoformat(timespec="seconds"))
            entries.append({"id": device.id, "name": device.name, "created": device.created, "token_sha256": _digest(token)})
            self._save(entries)
        return device, token

    def remove(self, id_or_name: str) -> Device | None:
        with self._lock:
            entries = list(self._load())
            for entry in entries:
                if id_or_name in (entry["id"], entry["name"]):
                    entries.remove(entry)
                    self._save(entries)
                    return Device(entry["id"], entry["name"], entry["created"])
        return None

    def find(self, token: str | None) -> Device | None:
        """The device this token belongs to, or None."""
        if not token or not token.startswith(TOKEN_PREFIX):
            return None
        digest = _digest(token)
        with self._lock:
            entries = self._load()
        found = None
        for entry in entries:  # every entry is compared, in constant time, so timing says nothing
            if hmac.compare_digest(entry["token_sha256"], digest):
                found = entry
        return Device(found["id"], found["name"], found["created"]) if found else None
