@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo [错误] 未找到虚拟环境 .venv
    echo 请先执行：
    echo     py -3.12 -m venv .venv
    echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

if /i "%~1"=="debug" (
    rem 调试模式：保留控制台，能看到日志和报错
    ".venv\Scripts\python.exe" -m src.web.main
) else (
    rem 正常模式：无控制台窗口
    start "" ".venv\Scripts\pythonw.exe" -m src.web.main
)
