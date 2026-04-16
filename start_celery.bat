@echo off
echo ========================================
echo Celery Worker 启动脚本
echo ========================================
echo.

echo 正在启动 Celery Worker...
echo.
echo 注意: 请确保 Redis 服务已启动
echo.

celery -A app.celery worker --loglevel=info --pool=solo

pause