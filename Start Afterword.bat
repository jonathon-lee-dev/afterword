@echo off
rem Starts Afterword. Run scripts\install.bat once first (docs\INSTALL.md).
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" goto start

echo.
echo  Afterword is not set up yet.
echo  Open the "scripts" folder and double-click "install" first.
echo.
pause
exit /b 1

:start
set PYTHONUTF8=1
rem Afterword.exe is Python under Afterword's own name, so Task Manager shows "Afterword"
rem (scripts\make_exe.py). If it cannot be made, the app still starts as plain Python.
if not exist ".venv\Scripts\Afterword.exe" ".venv\Scripts\python.exe" scripts\make_exe.py >nul 2>nul
if not exist ".venv\Scripts\Afterword.exe" goto plain
start "" ".venv\Scripts\Afterword.exe" -m app.main
exit /b 0

:plain
start "" ".venv\Scripts\pythonw.exe" -m app.main
