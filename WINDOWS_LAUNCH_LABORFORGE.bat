@echo off
:: =============================================
:: WINDOWS_LAUNCH_LABORFORGE.bat
:: Double-click to open LaborForge management UI
:: (Run WINDOWS_CLICK_TO_INSTALL.bat first!)
:: =============================================

title LaborForge

:: Check if binary exists. This is the blessed dev-build path that
:: `make -C cli local` and cli\LaborForge.bat also produce/run, so the
:: README build and this double-click launcher recognize the same binary.
if exist "%~dp0cli\laborforge.exe" (
    "%~dp0cli\laborforge.exe" %*
) else (
    echo LaborForge CLI not built yet.
    echo Running installer...
    call "%~dp0WINDOWS_CLICK_TO_INSTALL.bat"
)
