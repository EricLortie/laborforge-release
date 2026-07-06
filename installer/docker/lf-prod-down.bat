@echo off
echo Stopping LaborForge Production Environment...
cd /d "%~dp0..\..\docker"
docker compose -f docker-compose.yml down
if %ERRORLEVEL% EQU 0 (
    echo Production environment stopped successfully!
) else (
    echo Failed to stop production environment!
)
pause 