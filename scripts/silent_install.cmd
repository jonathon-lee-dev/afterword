@echo off
rem Install Afterword for the signed-in person without asking anything (scripts\silent_install.ps1,
rem docs\IT-INSTALL.md). Add -Uninstall to remove it. Exit codes: 0 done, 1618 Afterword is open, 1 failed.
rem
rem 64-bit PowerShell even when started from a 32-bit program, as some IT tools are: otherwise uv and
rem Python could be installed in their 32-bit forms.
setlocal
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe" set "PS=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
rem PowerShell's exit code is passed on with call, which reads %errorlevel% after PowerShell has ended.
"%PS%" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0silent_install.ps1" %* & call exit /b %%errorlevel%%
