@echo off
setlocal
cd /d "%~dp0"
set "LOG=%LOCALAPPDATA%\PredictionLab\launch.log"
if not exist "%~dp0.venv\Scripts\python.exe" (
 echo Python environment missing. Run Install.cmd again.
 pause
 exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0app.py" > "%LOG%" 2>&1
if errorlevel 1 (
 echo Prediction Lab could not start. Details:
 type "%LOG%"
 echo Log: %LOG%
 pause
 exit /b 1
)
