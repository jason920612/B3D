@echo off
setlocal EnableExtensions DisableDelayedExpansion
"%~dp0setup.exe" %*
exit /b %errorlevel%
