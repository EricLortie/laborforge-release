@echo off
echo Building all development containers (with cache)...
cd /d "%~dp0..\..\docker"

docker compose -f docker-compose.dev.yml build api frontend nginx postgres redis chroma voice

if %ERRORLEVEL% EQU 0 (
    echo.
    echo ✅ All containers built successfully!
) else (
    echo.
    echo ❌ Build failed! Check errors above.
)

pause 