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


@dataclass
class Config:
    data_dir: Path  # devices.json and the jobs
    models_dir: Path = MODELS_DIR
    workers: int = 1  # meetings processed at once; each needs about 6 CPU cores and 6 GB of memory
    max_track_bytes: int = 2 * 1024**3  # one track; an hour of the laptop's FLAC is about 100 to 200 MB
    max_request_bytes: int = 64 * 1024**2  # a new job: meeting.json and the job context
    keep_hours: float = 24.0  # a job is deleted this long after it was made, collected or not
    job_hours: float = 6.0  # the pipeline is stopped if one meeting takes longer than this
    # The command that processes a meeting folder. Tests put a stand-in here.
    pipeline: list[str] = field(default_factory=lambda: [sys.executable, "-m", "app.pipeline"])
    pipeline_cwd: Path = REPO_ROOT

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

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
        command = os.environ.get("AFTERWORD_SERVER_PIPELINE")
        if command:
            config.pipeline = json.loads(command)
        return config
