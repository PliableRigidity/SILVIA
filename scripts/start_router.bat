@echo off
title SILVIA — LFM2.5-350M Router (llama.cpp)

:: The router model is served by the worker's llama.exe service (port 8081).
:: llama.exe runs one service at a time, in router mode: it holds up to four
:: models at once and picks one by the name in each request. So this script
:: does not start a second service (that would stop the worker). It asks the
:: running service to load the router model next to the worker.
::
:: `silvia models serve --wait` does the same after starting the worker.

set PORT=8081
set HF_REPO=LiquidAI/LFM2.5-350M-GGUF:Q8_0

curl.exe -s -m 5 http://127.0.0.1:%PORT%/health >nul 2>&1
if errorlevel 1 (
  echo The llama service on port %PORT% is not running. Start the worker first:
  echo     scripts\start_worker.bat
  pause
  exit /b 1
)

echo Loading %HF_REPO% into the llama service on port %PORT%...
curl.exe -s -m 120 http://127.0.0.1:%PORT%/v1/chat/completions ^
  -H "Content-Type: application/json" ^
  -d "{\"model\":\"%HF_REPO%\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply OK.\"}],\"max_tokens\":1}" >nul
if errorlevel 1 (
  echo The router model did not load. See %APPDATA%\llama.cpp\service.log
  pause
  exit /b 1
)
echo Router model loaded. The worker keeps running.
