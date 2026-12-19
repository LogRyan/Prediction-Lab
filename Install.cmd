@echo off
setlocal
cd /d "%~dp0"
set "APP=%LOCALAPPDATA%\PredictionLab\app"
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -c "import sys,tkinter; assert sys.version_info >= (3,10)" >nul 2>&1
  if not errorlevel 1 goto usepy
)
where python >nul 2>&1
if not errorlevel 1 (
  python -c "import sys,tkinter; assert sys.version_info >= (3,10)" >nul 2>&1
  if not errorlevel 1 goto usepython
)
echo Python 3.10 or newer with Tk is required. Install a current Python 3 from python.org, including Tcl/Tk and PATH, then rerun this installer.
echo https://www.python.org/downloads/windows/
pause
exit /b 1
:usepy
set "PY=py -3"
goto install
:usepython
set "PY=python"
:install
if exist "%LOCALAPPDATA%\PredictionLab\journal.sqlite3" (
  echo Creating a backup of the existing paper journal...
  %PY% -c "import os,sqlite3,time; from pathlib import Path; p=Path(os.environ['LOCALAPPDATA'])/'PredictionLab'/'journal.sqlite3'; src=sqlite3.connect(p); dst=sqlite3.connect(str(p)+'.pre-5.1-'+str(time.time_ns())+'.bak'); src.backup(dst); dst.close(); src.close()" || goto fail
)
if not exist "%APP%" mkdir "%APP%"
if /i not "%CD%"=="%APP%" (
  copy /y "%~dp0*.py" "%APP%\" >nul || goto fail
  copy /y "%~dp0research.py" "%APP%\research.py" >nul || goto fail
  copy /y "%~dp0intelligence.py" "%APP%\intelligence.py" >nul || goto fail
  copy /y "%~dp0replay.py" "%APP%\replay.py" >nul || goto fail
  copy /y "%~dp0app.py" "%APP%\app.py" >nul || goto fail
  copy /y "%~dp0requirements.txt" "%APP%\requirements.txt" >nul || goto fail
  copy /y "%~dp0README.md" "%APP%\README.md" >nul || goto fail
  copy /y "%~dp0TEST-RESULTS-5.1.txt" "%APP%\TEST-RESULTS-5.1.txt" >nul || goto fail
  copy /y "%~dp0Launch.cmd" "%APP%\Launch.cmd" >nul || goto fail
)
%PY% -m venv "%APP%\.venv" || goto fail
"%APP%\.venv\Scripts\python.exe" -m pip install -r "%APP%\requirements.txt" || goto fail
powershell -NoProfile -Command "$w=New-Object -ComObject WScript.Shell; $p=Join-Path $env:LOCALAPPDATA 'PredictionLab\app'; $s=$w.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Prediction Lab.lnk')); $s.TargetPath=Join-Path $p 'Launch.cmd'; $s.WindowStyle=7; $s.WorkingDirectory=$p; $s.Save(); $m=Join-Path ([Environment]::GetFolderPath('Programs')) 'Prediction Lab.lnk'; $s=$w.CreateShortcut($m); $s.TargetPath=Join-Path $p 'Launch.cmd'; $s.WindowStyle=7; $s.WorkingDirectory=$p; $s.Save()"
if errorlevel 1 echo Shortcut creation failed; use Launch.cmd in %APP%.
echo Prediction Lab 5.1 installed. All trading is simulated.
"%APP%\.venv\Scripts\python.exe" -c "import sys; sys.path.insert(0, r'%APP%'); import app, decision, audit, learning, performance, rendering, continuity, shadow, exports" || goto fail
start "" "%APP%\Launch.cmd"
exit /b 0
:fail
echo Installation failed. Review the error above and retry.
pause
exit /b 1
