@echo off
setlocal
cd /d "%~dp0"
echo Close any running Prediction Lab window before updating.
where git >nul 2>&1 || goto fail
git rev-parse --is-inside-work-tree >nul 2>&1 || goto fail
git pull --ff-only || goto fail
call "%~dp0Run.cmd"
exit /b %errorlevel%
:fail
echo Update did not complete. No forced reset was attempted.
echo For a ZIP download, download and extract a fresh copy instead.
pause
exit /b 1
