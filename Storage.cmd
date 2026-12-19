@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
 echo Run Prediction Lab once to create its Python environment.
 pause
 exit /b 1
)
if "%~1"=="" (
 "%~dp0.venv\Scripts\python.exe" "%~dp0storage.py" status
 echo For offline maintenance, close Prediction Lab and run Storage.cmd archive --days 7
 echo Add --apply to archive old resolved telemetry, or use compact --apply to reclaim free pages.
 pause
 exit /b
)
"%~dp0.venv\Scripts\python.exe" "%~dp0storage.py" %*
exit /b %errorlevel%
