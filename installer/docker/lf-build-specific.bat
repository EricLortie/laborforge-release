@echo off
echo LaborForge Container Builder
echo ===========================
cd /d "%~dp0..\..\docker"
echo.
echo Available containers to build:
echo 1. API (laborforge-dev-api)
echo 2. Frontend (laborforge-dev-frontend)
echo 3. Nginx (laborforge-dev-nginx)
echo 4. PostgreSQL (laborforge-dev-postgres)
echo 5. Redis (laborforge-dev-redis)
echo 6. Chroma (laborforge-dev-chroma)
echo 7. Voice (laborforge-dev-voice)
echo.
set /p choice="Enter container number (1-7): "
echo.
set /p use_cache="Use cache? (Y/n): "

if /i "%use_cache%"=="n" (
    set cache_flag=--no-cache
    echo Building WITHOUT cache...
) else (
    set cache_flag=
    echo Building WITH cache...
)
echo.

if "%choice%"=="1" (
    echo Building API container...
    docker compose -f docker-compose.dev.yml build %cache_flag% api
) else if "%choice%"=="2" (
    echo Building Frontend container...
    docker compose -f docker-compose.dev.yml build %cache_flag% frontend
) else if "%choice%"=="3" (
    echo Building Nginx container...
    docker compose -f docker-compose.dev.yml build %cache_flag% nginx
) else if "%choice%"=="4" (
    echo Building PostgreSQL container...
    docker compose -f docker-compose.dev.yml build %cache_flag% postgres
) else if "%choice%"=="5" (
    echo Building Redis container...
    docker compose -f docker-compose.dev.yml build %cache_flag% redis
) else if "%choice%"=="6" (
    echo Building Chroma container...
    docker compose -f docker-compose.dev.yml build %cache_flag% chroma
) else if "%choice%"=="7" (
    echo Building Voice container...
    docker compose -f docker-compose.dev.yml build %cache_flag% voice
) else (
    echo Invalid choice!
    goto :end
)

if %ERRORLEVEL% EQU 0 (
    echo.
    echo ✅ Container built successfully!
) else (
    echo.
    echo ❌ Build failed! Check the error messages above.
)

:end
pause 