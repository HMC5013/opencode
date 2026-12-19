@echo off
rem llama.cpp backend for qwen3:8b (daily model). Put llama-server.exe,
rem cudart DLLs and model.gguf in the llamacpp folder next to this file.
if not exist "%~dp0llamacpp\llama-server.exe" (
  echo Missing llamacpp\llama-server.exe - download llama.cpp Windows CUDA release first.
  pause
  exit /b 1
)
if not exist "%~dp0llamacpp\model.gguf" (
  echo Missing llamacpp\model.gguf - run: python setup_llama.py
  pause
  exit /b 1
)
start "llama.cpp qwen3" "%~dp0llamacpp\llama-server.exe" -m "%~dp0llamacpp\model.gguf" --alias qwen3:8b --host 127.0.0.1 --port 8080 -ngl 99 -c 12288 -fa on --cache-type-k q4_0 --cache-type-v q4_0 --parallel 1
echo llama.cpp starting on http://127.0.0.1:8080 - router will use it automatically.
timeout /t 3 >nul
curl.exe -s http://127.0.0.1:8080/health
echo.
pause
