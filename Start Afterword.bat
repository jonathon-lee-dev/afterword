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
start "" ".venv\Scripts\pythonw.exe" -m app.main
