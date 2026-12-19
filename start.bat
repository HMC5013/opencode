@echo off
chcp 65001 >nul
rem 启动粘性路由（后台无窗口），再启动 OpenCode
start "" pythonw "%~dp0router.py"
timeout /t 1 >nul
where opencode >nul 2>nul
if %errorlevel%==0 (
  opencode %*
) else (
  echo 未找到 opencode 命令。请先安装 OpenCode，或从桌面端图标启动（路由已在后台运行）。
  pause
)
