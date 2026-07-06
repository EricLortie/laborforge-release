@echo off
setlocal
title Rebuild LaborForge Console

REM Durable, double-clickable rebuild helper for the LaborForge Console exe.
REM
REM Tracked source lives at cli\desktop\Rebuild-Console.bat. `wails build` also
REM copies it next to the exe at cli\desktop\build\bin\ (see postBuildHooks in
REM wails.json), and this script self-copies there after a successful build — so
REM it survives fresh clones, git clean, and build wipes. It works clicked from
REM EITHER location.

REM --- Locate the desktop module (the dir containing wails.json) ---
set "DESKTOP="
if exist "%~dp0wails.json" set "DESKTOP=%~dp0"
if not defined DESKTOP if exist "%~dp0..\..\wails.json" set "DESKTOP=%~dp0..\.."
if not defined DESKTOP (
  echo [ERROR] Could not find the desktop module ^(wails.json^) from this script's location.
  echo Run it from cli\desktop\ or cli\desktop\build\bin\.
  echo.
  pause
  exit /b 1
)
REM Normalize to clean absolute paths (resolve any ..\.. ). Separate lines are
REM required: on one line, %CD% would expand before pushd runs.
pushd "%DESKTOP%"
set "DESKTOP=%CD%"
popd
pushd "%DESKTOP%\..\.."
set "REPO=%CD%"
popd
set "BIN=%DESKTOP%\build\bin"

echo ============================================
echo   Rebuild LaborForge Console
echo ============================================
echo   Desktop : %DESKTOP%
echo   Repo    : %REPO%
echo.

REM A running Console locks its own exe, so the build can't overwrite it.
echo Stopping any running Console...
taskkill /IM LaborForge.exe /F >nul 2>nul

REM Prefer wails on PATH; fall back to the default `go install` location,
REM installing it there first if it's missing entirely (fresh machine, first
REM run after a clone). Requires Go to already be installed.
REM
REM NOTE: uses goto instead of nested "if (...)" blocks on purpose — this
REM script does not enable delayed expansion, so a variable set and read
REM inside the SAME parenthesized block would see its pre-block (stale)
REM value. Sequential top-level statements sidestep that entirely.
set "WAILS=wails"
where wails >nul 2>nul && goto :wails_found

set "WAILS=%USERPROFILE%\go\bin\wails.exe"
if exist "%WAILS%" goto :wails_found

echo Wails CLI not found on PATH or in %USERPROFILE%\go\bin.
where go >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Go is not installed either - install it from https://go.dev/dl/ first,
  echo then re-run this script.
  echo.
  pause
  exit /b 1
)
echo Installing Wails CLI via "go install" ^(one-time setup^)...
go install github.com/wailsapp/wails/v2/cmd/wails@latest
if errorlevel 1 (
  echo [ERROR] "go install github.com/wailsapp/wails/v2/cmd/wails@latest" failed.
  echo Check your network connection, then re-run this script.
  echo.
  pause
  exit /b 1
)
if not exist "%WAILS%" (
  echo [ERROR] Install succeeded but %WAILS% still doesn't exist.
  echo Check your GOBIN / GOPATH ^(run: go env GOPATH^) and re-run this script.
  echo.
  pause
  exit /b 1
)
echo [OK] Wails CLI installed.
echo.

:wails_found
echo.
echo Building with: %WAILS% build -s
echo (the first build after a pull can take a few minutes)
echo.
pushd "%DESKTOP%"
"%WAILS%" build -s
set "RC=%ERRORLEVEL%"
popd

echo.
if not "%RC%"=="0" (
  echo [FAILED] wails build exited with code %RC%
  echo.
  pause
  exit /b %RC%
)

REM Keep a clickable copy next to the freshly built exe (harmless no-op when this
REM script already IS that copy).
copy /Y "%~f0" "%BIN%\Rebuild-Console.bat" >nul 2>nul

echo [OK] Rebuilt: %BIN%\LaborForge.exe
echo.
choice /C YN /N /M "Launch the rebuilt Console now? [Y=yes / N=no] "
REM choice: Y=errorlevel 1, N=errorlevel 2. "if not errorlevel 2" => only on Y.
if not errorlevel 2 start "" /D "%REPO%" "%BIN%\LaborForge.exe"
echo.
exit /b 0
