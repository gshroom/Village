@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || goto folder_error

if not exist "start_web_server.cmd" goto missing_server
if not exist "Village_1.0.0\Village.exe" goto missing_village
if not exist "Village_group_1.0.0\Village_group.exe" goto missing_group

set "server_url=http://127.0.0.1:8766/api/config"
curl.exe --noproxy "*" --fail --silent --max-time 2 --output NUL "%server_url%" 2>nul
if not errorlevel 1 goto launch_unity

ver >nul
start "Village v2 Web Server" "%ComSpec%" /d /c start_web_server.cmd
if errorlevel 1 goto server_error
echo Waiting for the Village v2 web server...
curl.exe --noproxy "*" --fail --silent --max-time 2 --retry 30 --retry-connrefused --retry-delay 1 --retry-max-time 30 --output NUL "%server_url%" 2>nul
if errorlevel 1 goto server_error

:launch_unity
start "Village" /d "%CD%\Village_1.0.0" "%CD%\Village_1.0.0\Village.exe"
if errorlevel 1 goto unity_error
start "Village Group" /d "%CD%\Village_group_1.0.0" "%CD%\Village_group_1.0.0\Village_group.exe"
if errorlevel 1 goto unity_error
popd
exit /b 0

:missing_server
echo [ERROR] Missing start_web_server.cmd.
goto failed

:missing_village
echo [ERROR] Missing Village_1.0.0\Village.exe.
goto failed

:missing_group
echo [ERROR] Missing Village_group_1.0.0\Village_group.exe.
goto failed

:server_error
echo [ERROR] The web server did not respond on port 8766.
echo Check the Village v2 Web Server window for the cause.
goto failed

:unity_error
echo [ERROR] A Unity executable could not be started.

:failed
popd
pause
exit /b 1

:folder_error
echo [ERROR] Could not open the Village v2 folder.
pause
exit /b 1
