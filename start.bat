@echo off
echo ========================================
echo Webhook Relay Service 启动脚本
echo ========================================
echo.

echo [1/3] 检查 Python 环境...
python --version
if errorlevel 1 (
    echo 错误: 未找到 Python，请先安装 Python 3.8+
    pause
    exit /b 1
)

echo.
echo [2/3] 安装依赖...
pip install -r requirements.txt

echo.
echo [3/3] 启动 Flask 应用...
echo.
echo 注意事项:
echo 1. 请确保 Redis 服务已启动 (默认端口 6379)
echo 2. 请在新的终端窗口启动 Celery worker:
echo    celery -A app.celery worker --loglevel=info --pool=solo
echo.
echo 按任意键启动 Flask 应用...
pause >nul

python app.py

pause