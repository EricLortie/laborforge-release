@echo off
echo Starting LaborForge Development Environment...
cd /d "%~dp0..\..\docker"
echo Ensuring PostgreSQL and Redis (required by API, workers, LiveKit^)...
docker compose -f docker-compose.dev.yml up -d postgres redis
if not %ERRORLEVEL% EQU 0 goto fail
docker compose -f docker-compose.dev.yml up -d
if not %ERRORLEVEL% EQU 0 goto fail
echo Development environment started successfully!
echo.
echo Services available at (docker-compose.dev.yml host ports^):
echo - Frontend: http://localhost:17003
echo - API: http://localhost:17000
echo - Nginx: https://localhost (443^) / http://localhost (80^)
echo - PostgreSQL: localhost:17432
echo - Redis: localhost:17379
echo - Chroma: localhost:17001
echo - Ollama: localhost:11434
goto done
:fail
echo Failed to start development environment!
:done
pause 