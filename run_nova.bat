@echo off
REM Always use this project's existing virtual environment.
set "NOVA_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%NOVA_PY%" (
  echo Nova's virtual-environment Python was not found: "%NOVA_PY%"
  exit /b 1
)
"%NOVA_PY%" "%~dp0nova.py" %*
