"""Where things live on disk (plan.md section 11)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "models"

# Folder names inside models/. scripts/setup_models.py fills them.
PARAKEET_DIR = "parakeet-tdt-0.6b-v2"
SILERO_VAD_DIR = "silero-vad"
DIARIZATION_DIR = "speaker-diarization-community-1"
WHISPER_DIR = "faster-whisper-large-v3"  # comparison engine; only with setup_models.py --whisper

# Files inside one meeting folder.
MEETING_JSON = "meeting.json"
TRACK_FILES = {"mic": "mic.flac", "system": "system.flac"}
TRANSCRIPT_RAW_JSON = "transcript.raw.json"
TRANSCRIPT_JSON = "transcript.json"
EXPORT_DIR = "export"
EXPORT_TXT = "transcript.txt"
EXPORT_DOCX = "transcript.docx"
