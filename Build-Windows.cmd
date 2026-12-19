@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (echo Install Python 3.10+ with the Windows Python launcher first. & pause & exit /b 1)
py -3 -m venv .build-venv || goto fail
.build-venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller || goto fail
.build-venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name Prediction-Lab --collect-submodules websockets app.py || goto fail
echo Standalone executable built in dist\Prediction-Lab.exe
pause
exit /b 0
:fail
echo Build failed. See the error above.
pause
exit /b 1
