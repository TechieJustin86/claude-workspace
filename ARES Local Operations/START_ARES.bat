@echo off
setlocal
cd /d "%~dp0"
title ARES // LOCAL OPERATIONS NODE

echo.
echo ARES // LOCAL OPERATIONS OS v6.1
echo Starting loopback-only command node...
echo.

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 scripts\server.py --open
  goto :done
)

where python >nul 2>nul
if %errorlevel%==0 (
  python scripts\server.py --open
  goto :done
)

echo Python 3 was not found on PATH.
echo Install Python 3, then run START_ARES.bat again.
pause

:done
endlocal
