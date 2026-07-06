@echo off
echo LaborForge Docker Logs
echo =====================
cd /d "%~dp0..\..\docker"
echo.
echo Choose which service logs to view:
echo 1. API
echo 2. Frontend
echo 3. PostgreSQL
echo 4. Redis
echo 5. All LaborForge containers
echo.
set /p choice="Enter your choice (1-5): "
echo.
if "%choice%"=="1" (
    echo Showing API logs (press Ctrl+C to exit)...
    docker logs laborforge-dev-api-1 --tail 50 -f
) else if "%choice%"=="2" (
    echo Showing Frontend logs (press Ctrl+C to exit)...
    docker logs laborforge-dev-frontend-1 --tail 50 -f
) else if "%choice%"=="3" (
    echo Showing PostgreSQL logs (press Ctrl+C to exit)...
    docker logs laborforge-dev-postgres-1 --tail 50 -f
) else if "%choice%"=="4" (
    echo Showing Redis logs (press Ctrl+C to exit)...
    docker logs laborforge-dev-redis-1 --tail 50 -f
) else if "%choice%"=="5" (
    echo Showing all LaborForge container logs (press Ctrl+C to exit)...
    docker logs --tail 50 -f $(docker ps --format "{{.Names}}" | findstr laborforge)
) else (
    echo Invalid choice!
)
pause 