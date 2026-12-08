@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 用 pythonw.exe 启动：无控制台窗口，任务栏也不会出现黑框
set "PYW="
for /f "delims=" %%i in ('where pythonw.exe 2^>nul') do if not defined PYW set "PYW=%%i"

if not defined PYW (
  echo [X] 没找到 pythonw.exe。请先安装 Python 3.9+ 并勾选 "Add Python to PATH"，
  echo     或者直接使用打包好的 exe。
  echo.
  pause
  exit /b 1
)

echo [OK] 正在启动番茄摸鱼条...（只显示托盘图标，无任务栏按钮）
echo      若弹出 UAC 授权窗口请点「是」：应用宝宿主是高完整性进程，需要管理员权限。
echo      日志: %~dp0fanqie_moyu.log
start "" "%PYW%" "%~dp0fanqie_moyu.py" %*
