@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   智能旅行助手
echo ============================================
echo.
echo 正在启动，首次启动需要十几秒，请稍候...
echo 浏览器会自动打开；如果没有，请手动访问 http://localhost:8501
echo 关闭本窗口即可停止服务。
echo.

uv run streamlit run src/ui/app.py --server.headless=false

echo.
echo 服务已停止。如果上面有报错信息，请截图反馈。
pause

