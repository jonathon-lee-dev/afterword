@echo off
rem One-time setup for Afterword on Windows (docs\INSTALL.md).
rem Needs internet. Nothing after this step does.
setlocal
cd /d "%~dp0.."

echo.
echo  Afterword setup
echo  ---------------
echo  This downloads about 4.5 GB and can take 10 to 30 minutes.
echo  Leave this window open until it says "Setup is finished".
echo.

where uv >nul 2>nul
if not errorlevel 1 goto have_uv

echo  Step 1 of 3: installing uv, the tool that installs everything else...
rem The installer of one fixed version of uv, the one Afterword is tested with, so a new uv release
rem (or a changed installer) cannot change what setup runs. Keep it in step with required-version in pyproject.toml.
set "UV_VERSION=0.13.10"
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/%UV_VERSION%/install.ps1 | iex"
if errorlevel 1 goto failed
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul
if errorlevel 1 goto failed
goto sync

:have_uv
echo  Step 1 of 3: uv is already installed.

:sync
echo.
echo  Step 2 of 3: installing Python and the app's libraries...
uv sync --frozen --no-dev
if errorlevel 1 goto failed

echo.
echo  Step 3 of 3: downloading the speech model...
set PYTHONUTF8=1
".venv\Scripts\python.exe" scripts\setup_models.py
if errorlevel 1 goto failed

rem Afterword.exe, so Task Manager shows "Afterword" and not "Python". Not worth failing
rem setup over either: without it the app runs as plain Python.
".venv\Scripts\python.exe" scripts\make_exe.py >nul

rem Start Afterword in the notification area at every login, from the next one on. Only the
rem first setup switches it on; once it is off in Settings, it stays off. Not worth failing over.
".venv\Scripts\python.exe" -X utf8 -m app.autostart >nul 2>&1

rem A missing shortcut is not worth failing setup over: "Start Afterword" still works.
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1 >nul
if errorlevel 1 goto no_shortcut

echo.
echo  Setup is finished. Start Afterword from the shortcut on your desktop
echo  or in the Start menu.
echo.
pause
exit /b 0

:no_shortcut
echo.
echo  Setup is finished, but the desktop shortcut could not be made.
echo  Double-click "Start Afterword" in the Afterword folder instead.
echo.
pause
exit /b 0

:failed
echo.
echo  Setup did not finish. Check the internet connection and run this again;
echo  it carries on from where it stopped. If it keeps failing, see the
echo  "If something goes wrong" section of docs\INSTALL.md.
echo.
pause
exit /b 1
