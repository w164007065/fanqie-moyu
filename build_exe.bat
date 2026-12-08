@echo off
chcp 65001 >nul
cd /d "%~dp0"

python -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
  echo [X] 缺少 PyInstaller，请先执行: pip install -r requirements-dev.txt
  pause
  exit /b 1
)

python -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
  --name FanqieMoyu --icon fanqie_moyu.ico --add-data "fanqie_moyu.ico;." ^
  --exclude-module tkinter --exclude-module unittest --exclude-module pydoc ^
  --exclude-module test fanqie_moyu.py

echo.
echo 产物: dist\FanqieMoyu.exe （可自行改名为 番茄摸鱼条.exe）
echo 配置 fanqie_moyu.json 与日志 fanqie_moyu.log 会生成在 exe 同目录。
echo 分发时不要把个人配置一起打包。
pause
