@echo off
setlocal
set "ROOT=%~dp0.."
pushd "%ROOT%"
set "PYTHONPATH=%ROOT%\src;%PYTHONPATH%"
set "FGO_SERIAL=127.0.0.1:16448"
if not exist "%ROOT%\.venv\Scripts\python.exe" (
  echo fgo-agent venv Python was not found: %ROOT%\.venv\Scripts\python.exe
  pause
  exit /b 1
)
"%ROOT%\.venv\Scripts\python.exe" -X utf8 -c "import sys; sys.argv=['fgo-agent','desktop-win']; from fgo_agent import main; main()"
set "RC=%ERRORLEVEL%"
popd
if not "%RC%"=="0" pause
exit /b %RC%
