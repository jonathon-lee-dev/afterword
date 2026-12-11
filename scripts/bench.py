"""Time the pipeline on a meeting folder (plan.md section 14, check N3).

    python scripts/bench.py <meeting folder> [--engine parakeet|whisper] [--diarizer auto|nemotron|pyannote]
                            [--no-live] [--record NAME]

Runs the whole pipeline once and reports the seconds spent in each stage and
how that compares with the length of the recording. It rewrites the folder's
transcript files, as a normal run does. Work the live worker left in the folder
during the recording is used, as the app uses it, unless --no-live is given.

With --record the run is also added to benchmarks/results.json, scored against
reference.json when the folder has one, and its raw output is copied to
test-data/benchmark-runs/ so a later run cannot overwrite it.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline.offline import block_network  # noqa: E402
from app.pipeline.run import DIARIZERS, run  # noqa: E402
from app.pipeline.transcribe import ENGINES  # noqa: E402

STAGES = (
    ("load", "Read the tracks"),
    ("diarize", "Speaker separation"),
    ("voiceprints", "Voiceprints"),
    ("transcribe", "Speech to text"),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Time the pipeline on a meeting folder.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--engine", choices=ENGINES, default="parakeet")
    parser.add_argument("--diarizer", choices=DIARIZERS, default="auto", help="the speaker separation model")
    parser.add_argument("--no-live", action="store_true", help="ignore work done while the meeting was recorded")
    parser.add_argument("--record", metavar="NAME", help="add the run to benchmarks/results.json under this name")
    parser.add_argument("--solution", help="with --record: the key in the results file's list of solutions")
    parser.add_argument("--note", action="append", default=[], help="with --record: something to remember about the run")
    args = parser.parse_args(argv)

    block_network()  # as the app runs it: any attempt to reach the network is refused and counted
    meta = run(args.folder, engine=args.engine, diarizer=args.diarizer, use_live=not args.no_live)["meta"]
    seconds = meta["seconds"]
    recording = max((track.get("duration") or 0.0) for track in meta["tracks"].values())

    print(f"\n{args.folder}  (engine: {meta['engine']}, speakers: {meta.get('diarizer', 'pyannote')})")
    print(f"  Recording length:    {recording / 60:6.1f} min")
    for key, label in STAGES:
        print(f"  {label + ':':20} {seconds[key] / 60:6.1f} min")
    print(f"  {'Total:':20} {seconds['total'] / 60:6.1f} min  ({seconds['total'] / recording:.2f} x the recording length)")
    memory = peak_memory_gb()
    if memory is not None:
        print(f"  {'Peak memory:':20} {memory:6.1f} GB")
    print(f"  {'Network attempts:':20} {meta['network_attempts_blocked']:6d}")
    if args.record:
        import benchlog

        record = benchlog.record_pipeline_run(args.folder, args.record, args.solution, args.note, memory)
        print(f"  Recorded as:         {record['id']}  (raw output kept in {record['raw']})")
    return 0


def peak_memory_gb() -> float | None:
    """The most memory this process has held at once."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (name, ctypes.c_size_t)
                for name in (
                    "PeakWorkingSetSize",
                    "WorkingSetSize",
                    "QuotaPeakPagedPoolUsage",
                    "QuotaPagedPoolUsage",
                    "QuotaPeakNonPagedPoolUsage",
                    "QuotaNonPagedPoolUsage",
                    "PagefileUsage",
                    "PeakPagefileUsage",
                )
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return None
        return counters.PeakWorkingSetSize / 1024**3
    try:
        import resource
    except ImportError:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1024**3 if sys.platform == "darwin" else peak / 1024**2


if __name__ == "__main__":
    sys.exit(main())
