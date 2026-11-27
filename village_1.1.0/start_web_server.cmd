@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0"
set "PYTHONUTF8=1"
if not exist "village_web\media.py" goto missing_media
if not exist "village_web\static\media.js" goto missing_buttons
if exist ".venv\Scripts\python.exe" goto use_venv
py -3 -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 goto use_py
python -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 goto use_python
echo Install Python 3.10 or newer on the server PC and try again.
pause
popd
exit /b 1
:missing_buttons
echo.
echo [실행 파일 누락] village_web\static\media.js 파일을 찾지 못했어요.
echo 이미지와 움직임 버튼에 필요한 파일이에요.
echo 새 ZIP 파일 전체를 압축 해제한 뒤 프로그램 파일을 함께 복사해 주세요.
echo.
pause
popd
exit /b 1
:use_venv
".venv\Scripts\python.exe" -B village_web\server.py --host 0.0.0.0 --open-browser --village-placement-site silver_rock_clearing %*
goto finished
:use_py
py -3 -B village_web\server.py --host 0.0.0.0 --open-browser --village-placement-site silver_rock_clearing %*
goto finished
:use_python
python -B village_web\server.py --host 0.0.0.0 --open-browser --village-placement-site silver_rock_clearing %*
:finished
set "server_status=%errorlevel%"
if not "%server_status%"=="0" pause
popd
exit /b %server_status%
:missing_media
echo.
echo [실행 파일 누락] village_web\media.py 파일을 찾지 못했어요.
echo media.py를 village_web 폴더의 server.py 옆에 넣어 주세요.
echo 또는 새 ZIP 파일 전체를 새 폴더에 압축 해제한 뒤 실행해 주세요.
echo.
pause
popd
exit /b 1
