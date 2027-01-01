@echo off
title SILVIA — Model Launcher
echo.
echo  SILVIA Model Launcher
echo  =====================
echo.
echo  The worker's llama service (port 8081) also serves the LFM2.5-350M
echo  router model; it is loaded on the first request.
echo.
echo  Starting:
echo    [1/2] Ornith 1.5 35B  (PolyStrata, port 8080)
echo    [2/2] LFM2.5-8B       (worker,     port 8081)
echo.

set SCRIPTS=%~dp0

echo  [1/2] Ornith 1.5 35B  (PolyStrata)   port 8080 ...
start "SILVIA - Ornith (port 8080)" cmd /k "%SCRIPTS%start_polystrata.bat"
timeout /t 2 /nobreak >nul

echo  [2/2] LFM2.5-8B       (llama.cpp)    port 8081 ...
start "SILVIA - Worker (port 8081)" cmd /k "%SCRIPTS%start_worker.bat"

echo.
echo  2 server windows opened.
echo.
echo  Wait ~15-30s for models to load, then run:
echo     python -m silvia doctor
echo.
echo  To load the router model now instead of on first use:
echo     scripts\start_router.bat
echo.
pause
