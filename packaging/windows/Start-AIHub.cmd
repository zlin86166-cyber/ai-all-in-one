@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "HOST=127.0.0.1"
set "PORT=8765"
if defined AIHUB_PORT set "PORT=%AIHUB_PORT%"
echo Open http://127.0.0.1:%PORT%/ after "AI Hub running" appears.
echo Keep this window open. Press Ctrl+C to stop AI Hub.
"%~dp0runtime\node.exe" "%~dp0dist\server.js"
exit /b %errorlevel%
