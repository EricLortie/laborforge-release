@echo off
echo Starting LaborForge Production Environment...
cd /d "%~dp0..\..\docker"
docker compose -f docker-compose.yml up -d
if %ERRORLEVEL% EQU 0 (
    echo Production environment started successfully!
    echo.
    echo Services available at:
    echo - Frontend: http://localhost:3000
    echo - API: http://localhost:8000
    echo - Nginx: http://localhost:8080
    echo - PostgreSQL: localhost:5433
    echo - Redis: localhost:6380
) else (
    echo Failed to start production environment!
)
pause 