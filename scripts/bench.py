"""Time the pipeline on a meeting folder (plan.md section 14, check N3).

    python scripts/bench.py <meeting folder> [--engine parakeet|whisper]

Runs the whole pipeline once and reports the seconds spent in each stage and
how that compares with the length of the recording. It rewrites the folder's
transcript files, as a normal run does.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline.run import run  # noqa: E402
from app.pipeline.transcribe import ENGINES  # noqa: E402

STAGES = (("load", "Read the tracks"), ("diarize", "Speaker separation"), ("transcribe", "Speech to text"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Time the pipeline on a meeting folder.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--engine", choices=ENGINES, default="parakeet")
    args = parser.parse_args(argv)

    meta = run(args.folder, engine=args.engine)["meta"]
    seconds = meta["seconds"]
    recording = max((track.get("duration") or 0.0) for track in meta["tracks"].values())

    print(f"\n{args.folder}  (engine: {meta['engine']})")
    print(f"  Recording length:    {recording / 60:6.1f} min")
    for key, label in STAGES:
        print(f"  {label + ':':20} {seconds[key] / 60:6.1f} min")
    print(f"  {'Total:':20} {seconds['total'] / 60:6.1f} min  ({seconds['total'] / recording:.2f} x the recording length)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
