@echo off
echo Building LaborForge Production Containers
echo ========================================
cd /d "%~dp0..\..\docker"
echo.
echo Choose build option:
echo 1. Build with cache (faster)
echo 2. Build without cache (fresh)
echo.
set /p choice="Enter your choice (1-2): "
echo.

if "%choice%"=="1" (
    echo Building production containers with cache...
    docker compose -f docker-compose.yml build
) else if "%choice%"=="2" (
    echo Building production containers without cache...
    docker compose -f docker-compose.yml build --no-cache
) else (
    echo Invalid choice!
    goto :end
)

if %ERRORLEVEL% EQU 0 (
    echo.
    echo ✅ Production containers built successfully!
    echo.
    echo You can now start the production environment with: lf-prod-up
) else (
    echo.
    echo ❌ Build failed! Check the error messages above.
)

:end
pause 