@echo off
echo Cleaning up LaborForge Docker resources...
cd /d "%~dp0..\..\docker"
echo.
echo Stopping all LaborForge containers with correct project names...
docker compose -f docker-compose.dev.yml -p laborforge-dev down
docker compose -f docker-compose.yml -p laborforge down
echo.
echo Force removing any lingering containers...
docker rm -f $(docker ps -aq --filter "name=laborforge") 2>nul
docker rm -f $(docker ps -aq --filter "name=laborforge-dev") 2>nul
echo.
echo Cleaning up networks...
docker network prune -f
echo.
echo Removing unused Docker resources...
docker system prune -f
echo.
echo Cleanup completed!
pause 