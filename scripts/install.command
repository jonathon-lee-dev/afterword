#!/bin/bash
# One-time setup for Afterword on Mac (docs/INSTALL.md).
# Needs internet. Nothing after this step does.
# NOT YET RUN ON A MAC: written alongside the Windows script and waiting for a first test.

cd "$(dirname "$0")/.." || exit 1

fail() {
    echo
    echo " Setup did not finish. Check the internet connection and run this again;"
    echo " it carries on from where it stopped."
    echo
    read -n 1 -s -r -p " Press any key to close."
    exit 1
}

echo
echo " Afterword setup"
echo " ---------------"
echo " This downloads about 4.5 GB and can take 10 to 30 minutes."
echo " Leave this window open until it says \"Setup is finished\"."
echo

if command -v uv >/dev/null 2>&1; then
    echo " Step 1 of 3: uv is already installed."
else
    echo " Step 1 of 3: installing uv, the tool that installs everything else..."
    # One fixed version of uv, the one Afterword is tested with (as scripts/install.bat).
    UV_VERSION=0.13.10
    curl -LsSf "https://astral.sh/uv/$UV_VERSION/install.sh" | sh || fail
    export PATH="$HOME/.local/bin:$PATH"
    command -v uv >/dev/null 2>&1 || fail
fi

echo
echo " Step 2 of 3: installing Python and the app's libraries..."
uv sync --frozen --no-dev || fail

echo
echo " Step 3 of 3: downloading the speech model..."
PYTHONUTF8=1 .venv/bin/python scripts/setup_models.py || fail

# Start Afterword in the menu bar at every login, from the next one on. Only the first setup
# switches it on; once it is off in Settings, it stays off. Not worth failing over.
PYTHONUTF8=1 .venv/bin/python -X utf8 -m app.autostart >/dev/null 2>&1

echo
echo " Setup is finished. Double-click \"Start Afterword\" in the Afterword folder."
echo
read -n 1 -s -r -p " Press any key to close."
