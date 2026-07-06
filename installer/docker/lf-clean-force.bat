@echo off
echo FORCE CLEANUP - Nuclear option for stubborn Docker resources
echo ===========================================================
cd /d "%~dp0..\..\docker"
echo.
echo This will forcefully remove ALL LaborForge containers and networks.
echo.
set /p confirm="Are you sure? This will stop ALL running containers! (y/N): "
if /i "%confirm%"=="y" (
    echo.
    echo Stopping all containers with project names...
    docker compose -f docker-compose.dev.yml -p laborforge-dev down --remove-orphans
    docker compose -f docker-compose.yml -p laborforge down --remove-orphans
    echo.
    echo Force removing ALL containers with laborforge in the name...
    for /f "tokens=*" %%i in ('docker ps -aq --filter "name=laborforge"') do (
        echo Stopping container: %%i
        docker stop %%i 2>nul
        echo Removing container: %%i
        docker rm -f %%i 2>nul
    )
    echo.
    echo Force removing ALL networks with laborforge in the name...
    for /f "tokens=*" %%i in ('docker network ls --filter "name=laborforge" --format "{{.ID}}"') do (
        echo Removing network: %%i
        docker network rm %%i 2>nul
    )
    echo.
    echo Cleaning up all unused resources...
    docker system prune -af
    echo.
    echo Force cleanup completed!
) else (
    echo Cleanup cancelled.
)
pause 