@echo off
title SILVIA — Model Launcher
echo.
echo  SILVIA Model Launcher
echo  =====================
echo.
echo  NOTE: llama.exe (Windows App) supports only ONE active llama service.
echo  The worker (port 8081) and router (port 8082) cannot both run at once.
echo  The router is optional — SILVIA uses rule-based routing without it.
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
echo  To also start the optional router (stops worker first):
echo     scripts\start_router.bat
echo.
pause
