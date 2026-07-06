@echo off
echo Restarting LaborForge Development Environment...
cd /d "%~dp0..\..\docker"
echo Stopping current environment...
docker compose -f docker-compose.dev.yml down
if not %ERRORLEVEL% EQU 0 (
    echo Failed to stop development environment!
    goto done
)
echo Starting fresh environment...
echo Ensuring PostgreSQL and Redis first (required by API, workers, LiveKit^)...
docker compose -f docker-compose.dev.yml up -d postgres redis
if not %ERRORLEVEL% EQU 0 (
    echo Failed to start PostgreSQL/Redis!
    goto done
)
docker compose -f docker-compose.dev.yml up -d
if not %ERRORLEVEL% EQU 0 (
    echo Failed to start development environment!
    goto done
)
echo Development environment restarted successfully!
echo.
echo Services available at (docker-compose.dev.yml host ports^):
echo - Frontend: http://localhost:17003
echo - API: http://localhost:17000
echo - Nginx: https://localhost (443^) / http://localhost (80^)
echo - PostgreSQL: localhost:17432
echo - Redis: localhost:17379
echo - Chroma: localhost:17001
echo - Ollama: localhost:11434
:done
pause 