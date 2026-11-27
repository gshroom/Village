@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
py -3 -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 goto create_py
python -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 goto create_python
echo Install Python 3.10 or newer, then run this file again.
goto failed
:create_py
py -3 -m venv .venv
if errorlevel 1 goto failed
goto install
:create_python
python -m venv .venv
if errorlevel 1 goto failed
:install
echo Installing the photo and MP4 tools. Internet access is needed for this step.
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -B setup_ai.py %*
if errorlevel 1 goto failed
echo.
echo Setup finished. Open start_web_server.cmd to begin.
pause
popd
exit /b 0
:failed
echo.
echo Setup did not finish. Check Python and your internet connection, then try again.
pause
popd
exit /b 1
