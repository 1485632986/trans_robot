@echo off
setlocal
cd /d "%~dp0"

set "HTTPPORT=8777"
set "PYCMD="

where py >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD (
  where python >nul 2>nul && set "PYCMD=python"
)

if not defined PYCMD goto NOPY

echo.
echo ==========================================
echo   激光雷达上位机
echo   本地服务: http://127.0.0.1:%HTTPPORT%
echo ==========================================
echo.
echo 正在启动本地服务...
start "" /min cmd /c "%PYCMD% -m http.server %HTTPPORT% --bind 127.0.0.1"
timeout /t 2 >nul

rem 让 Python 自己在当前目录找 html 并用默认浏览器打开，
rem 避免命令行传中文文件名时编码出错
%PYCMD% -c "import webbrowser,glob,os; fs=glob.glob('*.html'); webbrowser.open('http://127.0.0.1:8777/'+os.path.basename(fs[0])) if fs else print('没找到 html')"

echo.
echo 浏览器已打开。
echo 用完后，把任务栏里那个最小化的黑色窗口关掉，本地服务就停了。
echo.
pause
exit /b 0

:NOPY
echo.
echo [提示] 没有检测到 Python。
echo        先直接打开本地页面试试。
echo        如果页面提示"不支持 Web Serial"，装个 Python 后重新运行本脚本，
echo        或者用 Chrome / Edge 89 以上版本再试。
echo.
for %%f in ("%~dp0*.html") do start "" "%%~ff"
pause
exit /b 0
