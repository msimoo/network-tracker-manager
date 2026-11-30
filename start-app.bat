@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   AD-NMS - DC Admin Controller Launcher
echo ============================================
echo.

if not exist ".env" (
    if exist ".env.example" (
        echo [!] .env not found. Copying .env.example to .env ...
        copy /y ".env.example" ".env" >nul
    )
)

echo [1/3] Applying database migrations...
uv run --project backend alembic -c backend/alembic.ini upgrade head
if errorlevel 1 (
    echo.
    echo [ERROR] Migration failed. Check that PostgreSQL is running and .env is configured.
    pause
    exit /b 1
)

echo [2/3] Starting Backend API on http://127.0.0.1:8010 ...
start "AD-NMS Backend (8010)" /D "%~dp0" cmd /k uv run --project backend uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8010

echo [3/3] Starting Frontend Console on http://127.0.0.1:5173 ...
start "AD-NMS Frontend (5173)" /D "%~dp0" cmd /k npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173

echo.
echo Waiting for servers to initialize...
timeout /t 4 /nobreak >nul
start "" "http://127.0.0.1:5173"

echo.
echo AD-NMS is running!
echo   Console: http://127.0.0.1:5173
echo   API:     http://127.0.0.1:8010
echo Close the two server windows when you want to stop the app.
endlocal
