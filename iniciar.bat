@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Crea el entorno primero: python -m venv .venv
  echo Luego: .venv\Scripts\pip install -r requirements.txt
  pause
  exit /b 1
)
if not exist ".env" (
  echo Copia .env.example a .env y pega GEMINI_API_KEY
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8000
