@echo off
setlocal
set "PYTHONUTF8=1"
set "DS_PYTHON="
set "DS_OPT="
if "%~2"=="--no-gui" set "DS_OPT=--no-gui"
set "TOOL=%~dp0..\src\install.py"
if not defined VIRTUAL_ENV if exist "%~dp0..\.venv\Scripts\python.exe" set "VIRTUAL_ENV=%~dp0..\.venv"
if not exist "%TOOL%" (
    echo Extract the full Windows ZIP before running this file.
    goto fail
)
if defined VIRTUAL_ENV if exist "%VIRTUAL_ENV%\Scripts\python.exe" (
    "%VIRTUAL_ENV%\Scripts\python.exe" -I -B -c "import sys, tkinter; sys.exit(sys.version_info < (3,10))" 2>nul
    if not errorlevel 1 goto venv
)
where.exe py.exe >nul 2>&1
if not errorlevel 1 (
    py.exe -3 -I -B -c "import sys, tkinter; sys.exit(sys.version_info < (3,10))" 2>nul
    if not errorlevel 1 goto launcher
)
where.exe python.exe >nul 2>&1
if not errorlevel 1 (
    python.exe -I -B -c "import sys, tkinter; sys.exit(sys.version_info < (3,10))" 2>nul
    if not errorlevel 1 goto python
)
where.exe uv.exe >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%P in ('uv.exe python find --offline --managed-python ">=3.10" 2^>nul') do set "DS_PYTHON=%%P"
    if defined DS_PYTHON goto managed
)
echo Please install Python 3.10 or newer with Tcl/Tk from python.org.
goto fail

:managed
"%DS_PYTHON%" -I -B "%TOOL%" "%~1" %DS_OPT%
goto done
:venv
"%VIRTUAL_ENV%\Scripts\python.exe" -I -B "%TOOL%" "%~1" %DS_OPT%
goto done
:launcher
py.exe -3 -I -B "%TOOL%" "%~1" %DS_OPT%
goto done
:python
python.exe -I -B "%TOOL%" "%~1" %DS_OPT%
:done
if errorlevel 1 goto fail
exit /b 0
:fail
echo See docs\usage.md for troubleshooting.
pause
exit /b 1
