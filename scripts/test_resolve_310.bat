@echo off
echo Testing DaVinci Resolve scripting with Python 3.10
echo.

set RESOLVE_SCRIPT_API=C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting
set RESOLVE_SCRIPT_LIB=C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll
set PYTHONPATH=%RESOLVE_SCRIPT_API%\Modules;%PYTHONPATH%

echo Environment set:
echo RESOLVE_SCRIPT_API=%RESOLVE_SCRIPT_API%
echo PYTHONPATH=%PYTHONPATH%
echo.

echo Running Python test...
"C:\Users\webst\AppData\Local\Programs\Python\Python310\python.exe" -c "import sys; print('Python:', sys.version); sys.path.insert(0, r'C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\Modules'); import DaVinciResolveScript as dvr; print('Module loaded:', dvr); resolve = dvr.scriptapp('Resolve'); print('Resolve:', resolve)"

echo.
echo Exit code: %ERRORLEVEL%
pause
