#!/bin/bash
# Starts Afterword on Linux. Run scripts/install.sh once first (docs/INSTALL.md).
# NOT YET RUN ON LINUX.

cd "$(dirname "$0")" || exit 1

if [ ! -x ".venv/bin/python" ]; then
    echo
    echo " Afterword is not set up yet. Run scripts/install.sh first."
    echo
    exit 1
fi

export PYTHONUTF8=1
exec .venv/bin/python -X utf8 -m app.main "$@"
