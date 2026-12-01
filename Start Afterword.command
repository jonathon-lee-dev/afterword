#!/bin/bash
# Starts Afterword on Mac. Run scripts/install.command once first (docs/INSTALL.md).
# NOT YET RUN ON A MAC.

cd "$(dirname "$0")" || exit 1

if [ ! -x ".venv/bin/python" ]; then
    echo
    echo " Afterword is not set up yet."
    echo " Open the \"scripts\" folder and double-click \"install\" first."
    echo
    read -n 1 -s -r -p " Press any key to close."
    exit 1
fi

# macOS asks for microphone and system-audio permission in the name of the
# program that started the app, which here is Terminal.
exec .venv/bin/python -m app.main
