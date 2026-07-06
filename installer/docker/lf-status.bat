@echo off
echo LaborForge Docker Container Status
echo =================================
cd /d "%~dp0..\..\docker"
echo.
echo All containers:
docker ps -a --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
echo.
echo LaborForge containers only:
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" | findstr laborforge
echo.
echo Network status:
docker network ls | findstr laborforge
echo.
pause 