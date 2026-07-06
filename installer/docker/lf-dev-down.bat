@echo off
echo Stopping LaborForge Development Environment...
cd /d "%~dp0..\..\docker"
echo.
echo Stopping containers...
docker-compose -f docker-compose.dev.yml down
echo.
echo Force removing any lingering containers...
docker rm -f $(docker ps -aq --filter "name=laborforge-dev") 2>nul
echo.
echo Force removing networks...
docker network rm laborforge-dev_laborforge_network 2>nul
docker network rm laborforge_laborforge_network 2>nul
echo.
echo Cleaning up unused networks...
docker network prune -f
echo.
if %ERRORLEVEL% EQU 0 (
    echo Development environment stopped successfully!
) else (
    echo Failed to stop development environment!
)
pause 