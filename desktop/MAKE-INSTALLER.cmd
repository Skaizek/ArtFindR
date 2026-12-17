@echo off
rem Makes ArtFindR-Setup-<version>.exe and a portable zip in desktop\dist, to give to other people.
rem Nothing is installed on this PC. Needs internet; no Docker, Node.js or Python needed.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build-windows.ps1" -Installer %*
echo.
if exist "%~dp0dist" explorer "%~dp0dist"
pause
