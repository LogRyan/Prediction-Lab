@echo off
setlocal
cd /d "%~dp0"
if not exist "%LOCALAPPDATA%\PredictionLab" mkdir "%LOCALAPPDATA%\PredictionLab" || goto fail
set "PYEXE=%~dp0.venv\Scripts\python.exe"
if exist "%PYEXE%" goto checkvenv
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -c "import sys,tkinter; assert sys.version_info >= (3,10)" >nul 2>&1
  if not errorlevel 1 (
    py -3 -m venv "%~dp0.venv" || goto fail
    goto checkvenv
  )
)
where python >nul 2>&1
if errorlevel 1 goto needpython
python -c "import sys,tkinter; assert sys.version_info >= (3,10)" >nul 2>&1 || goto needpython
python -m venv "%~dp0.venv" || goto fail
:checkvenv
"%PYEXE%" -c "import sys,tkinter; assert sys.version_info >= (3,10)" >nul 2>&1 || goto fail
if not exist "%~dp0.venv\requirements.installed.txt" goto dependencies
fc /b "%~dp0requirements.txt" "%~dp0.venv\requirements.installed.txt" >nul 2>&1
if errorlevel 1 goto dependencies
"%PYEXE%" -c "import websockets" >nul 2>&1 || goto dependencies
goto launch
:dependencies
echo Installing dependencies in the local virtual environment...
"%PYEXE%" -m pip install -r "%~dp0requirements.txt" || goto fail
copy /y "%~dp0requirements.txt" "%~dp0.venv\requirements.installed.txt" >nul || goto fail
:launch
call "%~dp0Launch.cmd"
exit /b %errorlevel%
:needpython
echo Python 3.10 or newer with Tk is required. Install Python from https://www.python.org/downloads/windows/
:fail
echo Prediction Lab could not launch. Review the above error and retry.
pause
exit /b 1
