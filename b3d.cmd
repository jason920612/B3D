@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
python -m b3d %*
exit /b %errorlevel%
