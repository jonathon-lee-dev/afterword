"""Command line: python -m app.pipeline <meeting folder>

Prints one JSON line per stage on standard output, so the app can show progress.
"""

import argparse
import json
import sys
from pathlib import Path

from app.store.paths import EXPORT_DIR, EXPORT_DOCX, EXPORT_TXT, MODELS_DIR, TRANSCRIPT_JSON

from .offline import block_network
from .run import DIARIZERS, MODES, PipelineError, run
from .transcribe import ENGINES, ModelMissingError
from .vocabulary import load_corrections


def _emit(**fields) -> None:
    print(json.dumps(fields), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.pipeline", description="Transcribe a recorded meeting folder.")
    parser.add_argument("folder", type=Path, help="meeting folder with mic.flac, system.flac and meeting.json")
    parser.add_argument("--mode", choices=MODES, help="override the mode in meeting.json")
    parser.add_argument(
        "--speakers",
        type=int,
        help="override the speaker count in meeting.json: people in the room (board-room), "
        "or other people on the call (own-laptop)",
    )
    parser.add_argument("--engine", choices=ENGINES, help="speech-to-text engine (default: the one chosen when the meeting was recorded)")
    parser.add_argument(
        "--vocabulary",
        type=Path,
        help='JSON list of {"wrong": ..., "right": ...} pairs: phrases the engine gets wrong and what to write instead',
    )
    parser.add_argument(
        "--db", type=Path, help="the app's database: its vocabulary is applied and its saved voiceprints name speakers"
    )
    parser.add_argument("--models", type=Path, default=MODELS_DIR, help="folder holding the models")
    parser.add_argument(
        "--diarizer",
        choices=DIARIZERS,
        help="speaker-separation model; auto is nemotron when it is installed, otherwise pyannote "
        "(default: the one chosen in Settings when --db is given, otherwise auto)",
    )
    parser.add_argument(
        "--voiceprints",
        choices=("fast", "pyannote"),
        help="how voiceprints are made: fast is without pyannote, reusing those made during the meeting "
        "(default: as chosen in Settings when --db is given, otherwise fast)",
    )
    parser.add_argument(
        "--no-live",
        action="store_true",
        help="ignore the work done while the meeting was recorded (its live folder) and do everything again",
    )
    args = parser.parse_args(argv)
    if args.speakers is not None and args.speakers < 1:
        parser.error("--speakers must be 1 or more")

    try:
        corrections = load_corrections(args.vocabulary) if args.vocabulary else []
    except ValueError as error:
        parser.error(str(error))

    block_network()  # this process has no business on the network (F10, N1)

    try:
        run(
            args.folder,
            args.mode,
            args.speakers,
            args.engine,
            args.models,
            corrections,
            args.db,
            progress=_emit,
            diarizer=args.diarizer,
            use_live=not args.no_live,
            fast_voiceprints=None if args.voiceprints is None else args.voiceprints == "fast",
        )
    except (PipelineError, ModelMissingError) as error:
        _emit(stage="error", message=str(error))
        return 1
    _emit(
        stage="done",
        transcript=str(args.folder / TRANSCRIPT_JSON),
        text=str(args.folder / EXPORT_DIR / EXPORT_TXT),
        word=str(args.folder / EXPORT_DIR / EXPORT_DOCX),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
