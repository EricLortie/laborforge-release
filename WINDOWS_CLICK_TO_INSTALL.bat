@echo off
:: ============================================
:: WINDOWS_CLICK_TO_INSTALL.bat
:: Double-click this file to install LaborForge
:: ============================================

title LaborForge Installer

:: Run PowerShell script with bypass
powershell -ExecutionPolicy Bypass -File "%~dp0WINDOWS_CLICK_TO_INSTALL.ps1"

:: If PowerShell fails, show manual instructions
if errorlevel 1 (
    echo.
    echo If the installer failed, try running manually:
    echo   cd cli
    echo   make local        ^(or: go build -o laborforge.exe ./cmd/laborforge^)
    echo   laborforge.exe
    echo.
    pause
)
