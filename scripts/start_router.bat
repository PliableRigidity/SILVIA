@echo off
title SILVIA — LFM2.5-350M Router (llama.cpp, CPU)

set LLAMA_EXE=C:\Users\IshaanV\AppData\Local\Microsoft\WindowsApps\llama.exe
set HF_REPO=LiquidAI/LFM2.5-350M-GGUF:Q8_0
set PORT=8082
set GPU_LAYERS=0
set CTX=4096

echo Starting LFM2.5-350M router on port %PORT% (CPU-only)...
echo.

"%LLAMA_EXE%" serve ^
  -hf %HF_REPO% ^
  --port %PORT% ^
  -ngl %GPU_LAYERS% ^
  -c %CTX% ^
  --host 127.0.0.1

if errorlevel 1 (
  echo.
  echo Router server exited with an error.
  pause
)
