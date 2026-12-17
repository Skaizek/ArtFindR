@echo off
rem Builds ArtFindR and installs it for this Windows user. Needs internet; no Docker, Node.js or Python needed.
rem Takes 10-20 minutes the first time (about 1 GB of downloads, kept in desktop\.build for next time).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build-windows.ps1" %*
echo.
pause
