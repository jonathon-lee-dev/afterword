"""The server's settings, from environment variables so the Docker image needs no config file."""

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from app.store.paths import MODELS_DIR, REPO_ROOT


def _number(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    try:
        number = float(value)
    except ValueError:
        raise SystemExit(f"{name} must be a number, not {value!r}") from None
    if number <= 0:
        raise SystemExit(f"{name} must be above 0")
    return number


def _switch(name: str) -> bool:
    value = (os.environ.get(name) or "").strip().lower()
    if value in ("", "0", "off", "no", "false"):
        return False
    if value in ("1", "on", "yes", "true"):
        return True
    raise SystemExit(f"{name} must be on or off, not {value!r}")


@dataclass
class Config:
    data_dir: Path  # devices.json, the jobs and the shared library
    models_dir: Path = MODELS_DIR
    workers: int = 1  # meetings processed at once; each needs about 6 CPU cores and 6 GB of memory (12 GB with engine cohere)
    max_track_bytes: int = 2 * 1024**3  # one track; an hour of the laptop's FLAC is about 100 to 200 MB
    max_request_bytes: int = 64 * 1024**2  # a new job: meeting.json and the job context
    keep_hours: float = 24.0  # a job is deleted this long after it was made, collected or not
    job_hours: float = 6.0  # the pipeline is stopped if one meeting takes longer than this
    # The command that processes a meeting folder. Tests put a stand-in here.
    pipeline: list[str] = field(default_factory=lambda: [sys.executable, "-m", "app.pipeline"])
    pipeline_cwd: Path = REPO_ROOT
    # The shared library (docs/shared-library-design.md): the server keeps meetings, people and voiceprints
    # for the computers that share them. Off unless switched on, because it changes what the server keeps.
    library: bool = False
    # The speech engine for every meeting (app.pipeline.transcribe.ENGINES), whatever the laptop chose. None: the
    # laptop's choice, as saved in meeting.json. "cohere" is the server's own (setup_models.py --cohere).
    engine: str | None = None
    max_file_bytes: int = 64 * 1024**2  # one of a kept meeting's files other than its sound: a transcript, say
    min_free_bytes: int = 2 * 1024**3  # a file is refused when keeping it would leave the disk with less than this
    # A kept meeting's sound is deleted this many days after the meeting, its transcript kept; 0 keeps it for good.
    keep_sound_days: float = 0.0

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def library_dir(self) -> Path:
        return self.data_dir / "library"

    @property
    def devices_file(self) -> Path:
        return self.data_dir / "devices.json"

    @classmethod
    def from_environment(cls) -> "Config":
        data = os.environ.get("AFTERWORD_SERVER_DATA")
        if not data:
            raise SystemExit("Set AFTERWORD_SERVER_DATA to the folder the server keeps its jobs and devices in.")
        config = cls(Path(data))
        config.workers = int(_number("AFTERWORD_SERVER_WORKERS", config.workers))
        config.max_track_bytes = int(_number("AFTERWORD_SERVER_MAX_TRACK_MB", config.max_track_bytes / 1024**2) * 1024**2)
        config.keep_hours = _number("AFTERWORD_SERVER_KEEP_HOURS", config.keep_hours)
        config.job_hours = _number("AFTERWORD_SERVER_JOB_HOURS", config.job_hours)
        config.library = _switch("AFTERWORD_SERVER_LIBRARY")
        config.min_free_bytes = int(_number("AFTERWORD_SERVER_MIN_FREE_MB", config.min_free_bytes / 1024**2) * 1024**2)
        config.keep_sound_days = max(0.0, _number("AFTERWORD_SERVER_KEEP_SOUND_DAYS", config.keep_sound_days))
        engine = (os.environ.get("AFTERWORD_SERVER_ENGINE") or "").strip().lower()
        if engine:
            from app.pipeline.transcribe import ENGINES

            if engine not in ENGINES:
                raise SystemExit(f"AFTERWORD_SERVER_ENGINE must be one of {', '.join(ENGINES)}, not {engine!r}")
            config.engine = engine
        command = os.environ.get("AFTERWORD_SERVER_PIPELINE")
        if command:
            config.pipeline = json.loads(command)
        return config
