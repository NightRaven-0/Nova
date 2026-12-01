@echo off
REM Always use this project's existing virtual environment.
set "NOVA_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%NOVA_PY%" (
  echo Nova's virtual-environment Python was not found: "%NOVA_PY%"
  exit /b 1
)
if /I "%~1"=="--check" goto console
if /I "%~1"=="--no-overlay" goto console
if /I "%~1"=="--help" goto console
set "NOVA_PYW=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%NOVA_PYW%" goto console
start "" "%NOVA_PYW%" "%~dp0nova.py" %*
exit /b
:console
"%NOVA_PY%" "%~dp0nova.py" %*
