"""Where things live on disk (plan.md section 11)."""

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "models"
ICON_FILE = REPO_ROOT / "app" / "assets" / "afterword.ico"  # drawn by scripts/make_icon.py
# Python under Afterword's own name, so Task Manager shows "Afterword" (made in .venv\Scripts by scripts/make_exe.py).
APP_EXE = "Afterword.exe"  # the window
PROCESSING_EXE = "AfterwordProcessing.exe"  # the processing, which writes its progress to a console stream
FONTS_DIR = REPO_ROOT / "app" / "assets" / "fonts"  # Inter, the typeface the whole app is set in

# Inside the app's data folder.
DB_FILE = "app.db"
MEETINGS_DIR = "meetings"


def app_data_dir() -> Path:
    """The folder holding app.db and the meetings. Everything the app stores stays here.

    Set AFTERWORD_DATA to use another folder (tests do).
    """
    override = os.environ.get("AFTERWORD_DATA")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "Afterword"


# Folder names inside models/. scripts/setup_models.py fills them.
PARAKEET_DIR = "parakeet-tdt-0.6b-v2"
SILERO_VAD_DIR = "silero-vad"
DIARIZATION_DIR = "speaker-diarization-community-1"  # also holds the voiceprint model
NEMOTRON_DIR = "nemotron-3-diarization"  # speaker separation that can start while the meeting is recorded
WHISPER_DIR = "faster-whisper-large-v3"  # comparison engine; only with setup_models.py --whisper

# Files inside one meeting folder.
MEETING_JSON = "meeting.json"
TRACK_FILES = {"mic": "mic.flac", "system": "system.flac"}
TRANSCRIPT_RAW_JSON = "transcript.raw.json"
TRANSCRIPT_JSON = "transcript.json"
EMBEDDINGS_NPZ = "embeddings.npz"  # one voice embedding per speaker in the transcript
LIVE_DIR = "live"  # work done while the meeting was recorded (app/pipeline/live_state.py)
EXPORT_DIR = "export"
EXPORT_TXT = "transcript.txt"
EXPORT_DOCX = "transcript.docx"
