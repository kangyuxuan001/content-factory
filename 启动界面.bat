@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM 用带依赖的解释器启动界面。
REM 关键点：ms-agent 只装在项目虚拟环境里，用系统 Python 启动会有界面、
REM 但真实模型后端一生成就全空（依赖是懒加载的，启动时不报错）。

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" if defined CONTENT_FACTORY_PYTHON set "PY=%CONTENT_FACTORY_PYTHON%"
if not exist "%PY%" set "PY=%USERPROFILE%\.workbuddy\binaries\python\envs\content-factory\Scripts\python.exe"

if not exist "%PY%" (
  echo [x] 没找到带依赖的 Python。
  echo     先在该解释器里执行：pip install -r requirements.txt
  echo     或用环境变量指定：set CONTENT_FACTORY_PYTHON=^<python.exe 路径^>
  pause
  exit /b 1
)

echo 解释器：%PY%
"%PY%" -c "import streamlit" >nul 2>&1 || (
  echo [x] 该解释器没有 streamlit，请先 pip install -r requirements.txt
  pause
  exit /b 1
)
"%PY%" -c "import ms_agent" >nul 2>&1
if errorlevel 1 (
  echo [!] 该解释器没有 ms_agent：界面能开，但「ModelScope-Agent」后端不可用。
  echo     先在界面里用「离线演示」，或 pip install ms-agent
)

echo 界面：http://127.0.0.1:8501  ^(Ctrl+C 停止^)
"%PY%" -m streamlit run app.py --server.port 8501 --server.address 127.0.0.1
