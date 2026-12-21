@echo off
setlocal
chcp 65001 >nul
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo 找不到项目 Python 环境，请检查同目录的 .venv 文件夹。
    pause
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -B "%~dp0start_erp.py"
set "result=%errorlevel%"
if not "%result%"=="0" echo 启动失败，请查看上方原因。
pause
exit /b %result%
