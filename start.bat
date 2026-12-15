@echo off
setlocal
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"

echo ============================================
echo   Smart Travel Assistant
echo ============================================
echo.

if not exist "%PY%" (
    echo [setup] Python environment not found. Running "uv sync" ...
    uv sync
    if errorlevel 1 goto fail
    echo.
)

echo Starting... first launch takes about 15 seconds.
echo Browser opens automatically. If not, open http://localhost:8501
echo Close this window to stop the service.
echo.

"%PY%" -m streamlit run "%~dp0src\ui\app.py" --server.headless=false

echo.
echo Service stopped.
pause
exit /b 0

:fail
echo.
echo [ERROR] Setup failed. Please check the messages above.
pause
exit /b 1

