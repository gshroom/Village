@echo off
setlocal
pushd "%~dp0"
py -3 -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 goto use_py
python -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 goto use_python
echo Install Python 3.10 or newer on the server PC and try again.
pause
popd
exit /b 1
:use_py
py -3 -B village_web\server.py --host 0.0.0.0 %*
goto finished
:use_python
python -B village_web\server.py --host 0.0.0.0 %*
:finished
set "server_status=%errorlevel%"
if not "%server_status%"=="0" pause
popd
exit /b %server_status%
