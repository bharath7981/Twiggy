@echo off
setlocal
cd /d "%~dp0"

if "%PORT%"=="" set PORT=8000

if not exist .venv\Scripts\python.exe (
  where py >nul 2>&1
  if not errorlevel 1 (
    py -3.12 -m venv .venv >nul 2>&1 || python -m venv .venv
  ) else (
    where python >nul 2>&1 || (
      echo ERROR: Python 3.11/3.12 not found in PATH. Install Python and retry.
      pause
      exit /b 1
    )
    python -m venv .venv
  )
  if errorlevel 1 (
    echo ERROR: Failed to create virtual environment .venv.
    pause
    exit /b 1
  )
  echo Installing dependencies from requirements.txt...
  .venv\Scripts\python.exe -m pip install -r requirements.txt || (
    echo ERROR: Dependency installation failed.
    pause
    exit /b 1
  )
) else (
  .venv\Scripts\python.exe -c "import fastapi, uvicorn, mcp, sqlalchemy, pydantic_settings, httpx" >nul 2>&1 || (
    echo Installing missing dependencies from requirements.txt...
    .venv\Scripts\python.exe -m pip install -r requirements.txt || (
      echo ERROR: Dependency installation failed.
      pause
      exit /b 1
    )
  )
)

if not "%PORT%"=="8000" (
  set "MCP_URL=http://127.0.0.1:%PORT%/mcp"
  set "PUBLIC_ORIGIN=http://127.0.0.1:%PORT%"
)
echo Starting Twiggy Genie on http://127.0.0.1:%PORT%
.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port %PORT%
if errorlevel 1 (
  echo.
  echo ERROR: Server failed to start. If port %PORT% is busy, run with: set PORT=8001 ^&^& start.bat
)
pause
