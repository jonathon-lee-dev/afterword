"""Command line: python -m app.pipeline <meeting folder>

Prints one JSON line per stage on standard output, so the app can show progress.
"""

import argparse
import json
import sys
from pathlib import Path

from app.store.paths import EXPORT_DIR, EXPORT_TXT, MODELS_DIR, TRANSCRIPT_JSON

from .run import MODES, PipelineError, run
from .transcribe import ModelMissingError


def _emit(**fields) -> None:
    print(json.dumps(fields), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.pipeline", description="Transcribe a recorded meeting folder.")
    parser.add_argument("folder", type=Path, help="meeting folder with mic.flac, system.flac and meeting.json")
    parser.add_argument("--mode", choices=MODES, help="override the mode in meeting.json")
    parser.add_argument(
        "--speakers", type=int, help="override the speaker count in meeting.json (people in the room, board-room mode)"
    )
    parser.add_argument("--engine", choices=["parakeet"], default="parakeet", help="speech-to-text engine")
    parser.add_argument("--models", type=Path, default=MODELS_DIR, help="folder holding the models")
    args = parser.parse_args(argv)
    if args.speakers is not None and args.speakers < 1:
        parser.error("--speakers must be 1 or more")

    try:
        run(args.folder, args.mode, args.speakers, args.engine, args.models, progress=_emit)
    except (PipelineError, ModelMissingError) as error:
        _emit(stage="error", message=str(error))
        return 1
    _emit(
        stage="done",
        transcript=str(args.folder / TRANSCRIPT_JSON),
        text=str(args.folder / EXPORT_DIR / EXPORT_TXT),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
