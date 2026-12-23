@echo off
rem ClipMaker: double-click this file to start (Windows). Keep the window open while you use ClipMaker.
setlocal
cd /d "%~dp0"
title ClipMaker

set "UV="
where uv >nul 2>nul && set "UV=uv"
if not defined UV if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "UV=%USERPROFILE%\.cargo\bin\uv.exe"
if defined UV goto have_uv

echo.
echo ClipMaker needs uv, a small free tool that sets up Python for it (about 30 MB).
choice /C YN /M "Install uv now"
if errorlevel 2 goto declined
powershell -ExecutionPolicy ByPass -NoProfile -Command "irm https://astral.sh/uv/install.ps1 | iex"
if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV goto no_uv

:have_uv
echo Getting ClipMaker ready. The first time takes a few minutes; after that it's quick.
"%UV%" sync --frozen --no-dev
if errorlevel 1 goto sync_failed
"%UV%" run --frozen --no-dev --no-sync python -m backend.main
if errorlevel 1 goto crashed
exit /b 0

:declined
echo OK, nothing was installed. ClipMaker can't start without uv.
pause
exit /b 1

:no_uv
echo uv didn't install. See README.md, section "If something goes wrong".
pause
exit /b 1

:sync_failed
echo.
echo Setting up didn't finish. Check your internet connection and double-click this file again.
pause
exit /b 1

:crashed
echo.
echo ClipMaker stopped unexpectedly. The details are in the data\logs folder.
pause
exit /b 1
