@echo off
title LaborForge - Source-Available AI Ecosystem
cd /d "%~dp0"
color 0F

set "HAS_GO=0"
where go >nul 2>nul
if %errorlevel% equ 0 (
    set "HAS_GO=1"
)

:: In a source checkout, always refresh the binary when Go is available.
if "%HAS_GO%"=="1" if exist "cmd\laborforge\main.go" (
    echo.
    echo   Building LaborForge CLI...
    echo.
    go build -o laborforge.exe ./cmd/laborforge
    if %errorlevel% neq 0 (
        if exist "laborforge.exe" (
            echo.
            echo   Build failed. Running existing laborforge.exe.
            echo.
        ) else (
            echo.
            echo   Build failed and no executable is available.
            echo.
            pause
            exit /b 1
        )
    ) else (
        echo   Build complete!
        echo.
    )
)

:: Fall back to prebuilt executable if available.
if not exist "laborforge.exe" (
    echo.
    echo  ========================================
    echo   LaborForge CLI
    echo  ========================================
    echo.
    if "%HAS_GO%"=="1" (
        echo   The executable is missing and build did not succeed.
    ) else (
        echo   The executable was not found and Go is not installed.
    )
    echo.
    echo   Options:
    echo     1. Download pre-built binary from GitHub releases
    echo     2. Install Go from https://go.dev/dl/ and re-run
    echo.
    pause
    exit /b 1
)

:run
:: Run the CLI
cls
laborforge.exe %*
if %errorlevel% neq 0 (
    echo.
    pause
)
