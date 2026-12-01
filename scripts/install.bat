@echo off
rem One-time setup for Afterword on Windows (docs\INSTALL.md).
rem Needs internet. Nothing after this step does.
setlocal
cd /d "%~dp0.."

echo.
echo  Afterword setup
echo  ---------------
echo  This downloads about 3.5 GB and can take 10 to 30 minutes.
echo  Leave this window open until it says "Setup is finished".
echo.

where uv >nul 2>nul
if not errorlevel 1 goto have_uv

echo  Step 1 of 3: installing uv, the tool that installs everything else...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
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

echo.
echo  Setup is finished. Double-click "Start Afterword" in the Afterword folder.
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
