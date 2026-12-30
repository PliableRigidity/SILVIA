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

"%LLAMA_EXE%" serve ^
  -hf %HF_REPO% ^
  --port %PORT% ^
  -ngl %GPU_LAYERS% ^
  -c %CTX% ^
  --host 127.0.0.1

if errorlevel 1 (
  echo.
  echo Worker server exited with an error.
  pause
)
