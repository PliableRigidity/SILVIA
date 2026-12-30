@echo off
title SILVIA — Model Launcher
echo.
echo  SILVIA Model Launcher
echo  =====================
echo  Starting all 3 inference servers in separate windows...
echo.

set SCRIPTS=%~dp0

echo  [1/3] Ornith 1.5 35B  (PolyStrata)   port 8080 ...
start "SILVIA - Ornith (port 8080)" cmd /k "%SCRIPTS%start_polystrata.bat"
timeout /t 2 /nobreak >nul

echo  [2/3] LFM2.5-8B       (llama.cpp)    port 8081 ...
start "SILVIA - Worker (port 8081)" cmd /k "%SCRIPTS%start_worker.bat"
timeout /t 1 /nobreak >nul

echo  [3/3] LFM2.5-350M     (llama.cpp CPU) port 8082 ...
start "SILVIA - Router (port 8082)" cmd /k "%SCRIPTS%start_router.bat"

echo.
echo  3 server windows opened. Wait ~15s for models to load, then run:
echo.
echo     python -m silvia doctor
echo.
echo  or:
echo.
echo     python -m silvia serve --wait
echo.
pause
