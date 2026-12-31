@echo off
title SILVIA — LFM2.5-8B-A1B Worker (llama.cpp)

set LLAMA_EXE=C:\Users\IshaanV\AppData\Local\Microsoft\WindowsApps\llama.exe
set HF_REPO=LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M
set PORT=8081
set GPU_LAYERS=35
set CTX=16384

echo Starting LFM2.5-8B-A1B worker on port %PORT%...
echo Model will be downloaded from HuggingFace on first run if not cached.
echo.

:: Stop any existing llama service so we can start on a different port.
:: Errors here are normal (service may not be running).
echo Stopping any existing llama service (if running)...
"%LLAMA_EXE%" service stop >nul 2>&1
:: A crashed service can leave a stale socket behind; while it exists every
:: new service/serve fails with "couldn't bind HTTP server socket ... service.sock".
if exist "%APPDATA%\llama.cpp\service.sock" (
  echo Removing stale service socket...
  del /f /q "%APPDATA%\llama.cpp\service.sock" >nul 2>&1
)
timeout /t 2 /nobreak >nul

echo Launching service on port %PORT%...
"%LLAMA_EXE%" service restart ^
  -hf %HF_REPO% ^
  --port %PORT% ^
  -ngl %GPU_LAYERS% ^
  -c %CTX% ^
  --host 127.0.0.1

if errorlevel 1 (
  echo.
  echo 'service restart' failed. Trying direct serve...
  "%LLAMA_EXE%" serve ^
    -hf %HF_REPO% ^
    --port %PORT% ^
    -ngl %GPU_LAYERS% ^
    -c %CTX% ^
    --host 127.0.0.1
)

if errorlevel 1 (
  echo.
  echo Worker server exited with an error.
  pause
)
