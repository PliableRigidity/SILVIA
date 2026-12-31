@echo off
title SILVIA — LFM2.5-350M Router (llama.cpp, CPU)

:: NOTE: llama.exe (Windows App) only supports ONE active service at a time.
:: Starting this router will STOP the worker on port 8081.
:: Use this script only if you don't need the worker, or if you want to
:: temporarily swap the service to the router for testing.
::
:: In normal SILVIA operation the router is optional — deterministic rule-based
:: routing works fine without it. Run the worker instead.

set LLAMA_EXE=C:\Users\IshaanV\AppData\Local\Microsoft\WindowsApps\llama.exe
set HF_REPO=LiquidAI/LFM2.5-350M-GGUF:Q8_0
set PORT=8082
set GPU_LAYERS=0
set CTX=4096

echo.
echo  WARNING: Starting the router will stop the worker on port 8081.
echo  The router is optional — SILVIA uses rule-based routing without it.
echo  Press Ctrl+C to cancel, or any key to continue.
echo.
pause

echo Stopping any existing llama service...
"%LLAMA_EXE%" service stop >nul 2>&1
:: A crashed service can leave a stale socket behind; while it exists every
:: new service/serve fails with "couldn't bind HTTP server socket ... service.sock".
if exist "%APPDATA%\llama.cpp\service.sock" (
  echo Removing stale service socket...
  del /f /q "%APPDATA%\llama.cpp\service.sock" >nul 2>&1
)
timeout /t 2 /nobreak >nul

echo Starting LFM2.5-350M router on port %PORT% (CPU-only)...
"%LLAMA_EXE%" service restart ^
  -hf %HF_REPO% ^
  --port %PORT% ^
  -ngl %GPU_LAYERS% ^
  -c %CTX% ^
  --host 127.0.0.1

if errorlevel 1 (
  "%LLAMA_EXE%" serve ^
    -hf %HF_REPO% ^
    --port %PORT% ^
    -ngl %GPU_LAYERS% ^
    -c %CTX% ^
    --host 127.0.0.1
)

if errorlevel 1 (
  echo.
  echo Router server exited with an error.
  pause
)
