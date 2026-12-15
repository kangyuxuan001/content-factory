@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
title 自媒体内容工厂 · 界面

REM ============================================================
REM 双击这个文件就能打开项目界面，不需要别人帮忙起服务。
REM
REM 两个必须处理好的点：
REM 1) 解释器：ms-agent 只装在项目虚拟环境里，用系统 Python 启动时
REM    界面照样能开，但一切到「ModelScope-Agent」生成就六个阶段全空
REM    （依赖是懒加载的，启动时不报错）。所以这里按顺序挑解释器。
REM 2) 端口：上次的窗口没关干净时 8501 会被占，Streamlit 会直接退出。
REM    这里自动往后找空闲端口，并把真实地址打印出来。
REM
REM 注意：本文件存成 GBK（cp936）。Windows 控制台默认代码页就是 936，
REM 存 UTF-8 会让 cmd 把中文注释读成乱码，进而当成命令去执行。
REM ============================================================

REM ---- 1. 挑解释器：项目 .venv → 环境变量 → 本机虚拟环境 → PATH ----
set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY if defined CONTENT_FACTORY_PYTHON if exist "%CONTENT_FACTORY_PYTHON%" set "PY=%CONTENT_FACTORY_PYTHON%"
if not defined PY if exist "%USERPROFILE%\.workbuddy\binaries\python\envs\content-factory\Scripts\python.exe" set "PY=%USERPROFILE%\.workbuddy\binaries\python\envs\content-factory\Scripts\python.exe"
if not defined PY where python >nul 2>&1 && set "PY=python"

if not defined PY (
  echo [x] 没找到 Python 解释器。
  echo     1^) 装依赖：pip install -r requirements.txt
  echo     2^) 或指定解释器：set CONTENT_FACTORY_PYTHON=D:/path/to/python.exe
  pause
  exit /b 1
)

echo 解释器：%PY%
"%PY%" -c "import streamlit" >nul 2>&1
if errorlevel 1 (
  echo [x] 该解释器没有 streamlit，请先执行：pip install -r requirements.txt
  pause
  exit /b 1
)

"%PY%" -c "import ms_agent" >nul 2>&1
if errorlevel 1 (
  echo [!] 该解释器没有 ms_agent：界面能打开，但「ModelScope-Agent」后端会不可用。
  echo     界面里请先用「离线演示」，或执行：pip install ms-agent
)

REM ---- 1.5 没配 Key 时默认走「离线演示」，避免首次打开就红字 ----
set "HASKEY="
if defined DASHSCOPE_API_KEY set "HASKEY=1"
if not defined HASKEY if exist ".env" (
  findstr /b /r /c:"DASHSCOPE_API_KEY=sk-" ".env" >nul 2>&1
  if not errorlevel 1 set "HASKEY=1"
)
if not defined HASKEY (
  set "DEFAULT_BACKEND=mock"
  echo [i] 没检测到 DASHSCOPE_API_KEY，默认使用「离线演示」后端（不联网、不耗 token）。
  echo     想用真实模型：把 Key 写进同目录 .env，或在界面侧栏把后端切回 ModelScope-Agent。
)

REM ---- 2. 找空闲端口：8501 起，最多试到 8510 ----
set "PORT=8501"
:findport
netstat -ano | findstr /r /c:":!PORT! .*LISTENING" >nul
if not errorlevel 1 (
  set /a PORT+=1
  if !PORT! GTR 8510 (
    echo [x] 8501-8510 都被占用。先把旧的界面窗口关掉再双击本文件。
    pause
    exit /b 1
  )
  goto findport
)

echo.
echo ============================================================
echo   界面地址： http://127.0.0.1:!PORT!
echo   停止服务： 在本窗口按 Ctrl+C，或直接关掉这个窗口
echo ============================================================
echo.

REM 不加 --server.headless，让它自己打开浏览器；想手动开就复制上面的地址
"%PY%" -m streamlit run app.py --server.port !PORT! --server.address 127.0.0.1

echo.
echo 服务已停止。按任意键关闭窗口。
pause >nul
