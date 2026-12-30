@echo off
title SILVIA — Ornith 1.5 35B-A3B (PolyStrata)

set POLYSTRATA_ROOT=C:\Users\IshaanV\PolyStrata-main\PolyStrata-main
set PYTHON=%POLYSTRATA_ROOT%\terminal\.venv\Scripts\python.exe
set SERVER=%POLYSTRATA_ROOT%\terminal\serve\server.py
set CONFIG=%POLYSTRATA_ROOT%\terminal\strata-ornith-apex-i-compact.json

echo Starting Ornith 1.5 35B-A3B via PolyStrata on port 8080...
echo Config: %CONFIG%
echo.

"%PYTHON%" "%SERVER%" --engine strata --config "%CONFIG%" --port 8080

if errorlevel 1 (
  echo.
  echo PolyStrata exited with an error. Check the config and model paths above.
  pause
)
