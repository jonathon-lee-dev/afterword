#!/bin/bash
# One-time setup for Afterword on Linux (docs/INSTALL.md).
# Needs internet. Nothing after this step does.
# NOT YET RUN ON LINUX: written alongside the Windows script and waiting for a first test.

cd "$(dirname "$0")/.." || exit 1

fail() {
    echo
    echo " Setup did not finish. Check the internet connection and run this again;"
    echo " it carries on from where it stopped. If it keeps failing, see the"
    echo " \"If something goes wrong\" section of docs/INSTALL.md."
    echo
    exit 1
}

echo
echo " Afterword setup"
echo " ---------------"
echo " This downloads about 4.5 GB (more on Linux, where the speech library brings"
echo " graphics-card code with it) and can take 10 to 30 minutes."
echo " Leave this window open until it says \"Setup is finished\"."
echo

# Programs the system has to provide: Afterword cannot install them without an administrator.
missing=()
has_library() { ldconfig -p 2>/dev/null | grep -q "$1"; }
has_library libportaudio.so || missing+=("libportaudio2 (records the microphone)")
command -v parec >/dev/null 2>&1 && command -v pactl >/dev/null 2>&1 || missing+=("pulseaudio-utils (records the computer sound)")
has_library libxcb-cursor.so || missing+=("libxcb-cursor0 (shows the window on X11)")
if [ ${#missing[@]} -gt 0 ]; then
    echo " These are missing. Afterword is set up all the same, but ask whoever looks"
    echo " after this computer to install them (Debian and Ubuntu package names):"
    for item in "${missing[@]}"; do echo "   - $item"; done
    echo
fi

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

chmod +x "Start Afterword.sh" 2>/dev/null

# Afterword in the applications menu, with its icon. Not worth failing setup over.
PYTHONUTF8=1 QT_QPA_PLATFORM=offscreen .venv/bin/python -X utf8 scripts/make_linux_entry.py >/dev/null 2>&1 \
    || echo " The menu entry could not be made. Start Afterword with \"Start Afterword.sh\" in the Afterword folder."

# Start Afterword in the notification area at every login, from the next one on. Only the
# first setup switches it on; once it is off in Settings, it stays off. Not worth failing over.
PYTHONUTF8=1 .venv/bin/python -X utf8 -m app.autostart >/dev/null 2>&1

echo
echo " Setup is finished. Start Afterword from the applications menu, or run"
echo " \"Start Afterword.sh\" in the Afterword folder."
echo
