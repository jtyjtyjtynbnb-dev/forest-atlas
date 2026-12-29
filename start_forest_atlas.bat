@echo off
setlocal EnableExtensions
chcp 65001 >nul
set "ROOT=%~dp0"
set "LAUNCHER=%ROOT%forest_atlas\launcher.py"
set "PYTHON_EXE="
where py.exe >nul 2>nul && set "PYTHON_EXE=py.exe -3"
if not defined PYTHON_EXE if exist "%LocalAppData%\Programs\Python\Python313\python.exe" set "PYTHON_EXE=%LocalAppData%\Programs\Python\Python313\python.exe"
if not defined PYTHON_EXE if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PYTHON_EXE=%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PYTHON_EXE set "PYTHON_EXE=python.exe"
%PYTHON_EXE% -c "import streamlit" >nul 2>nul
if errorlevel 1 (
  echo 首次运行：正在安装依赖……
  %PYTHON_EXE% -m pip install -e "%ROOT%."
  if errorlevel 1 goto :failed
)
%PYTHON_EXE% "%LAUNCHER%" %*
if errorlevel 1 goto :failed
endlocal & exit /b 0
:failed
echo.
echo Forest Atlas 启动失败，请查看上方提示或 %%LOCALAPPDATA%%\ForestAtlas\logs\streamlit.log
pause
endlocal & exit /b 1
