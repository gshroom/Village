@echo off
call "%~dp0setup_ai.cmd" --provider gemini
exit /b %errorlevel%
