@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

rem 在 Windows 上打包 CaseDeadlineReminder（onedir 目录版 + Inno Setup 安装包）
rem 用法：双击本脚本，或在命令行执行 build_windows.bat
rem 需要：Python 3.13；如需生成 Setup 安装包，还需安装 Inno Setup 6（https://jrsoftware.org/isdl.php）

set "APP_VERSION=1.5"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo ==^> 创建 Python 3 虚拟环境 .venv
    py -3.13 -m venv .venv 2>nul
    if not exist "%PY%" py -3 -m venv .venv 2>nul
    if not exist "%PY%" python -m venv .venv 2>nul
    if not exist "%PY%" (
        echo [错误] 未找到可用的 Python 3，请先安装 Python 3.13（安装时勾选 Add python.exe to PATH）：
        echo        https://www.python.org/downloads/
        pause
        exit /b 1
    )
)

echo ==^> 安装依赖（仅安装到项目 .venv）
"%PY%" -m pip install --upgrade pip
if errorlevel 1 goto :fail
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo ==^> 清理旧构建产物
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo ==^> PyInstaller 打包 Windows 可执行程序
"%PY%" -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --windowed ^
  --name "CaseDeadlineReminder" ^
  --icon "assets\app.ico" ^
  --add-data "assets;assets" ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all onnxruntime ^
  --collect-all pymupdf ^
  --hidden-import docx ^
  --hidden-import requests ^
  --hidden-import PIL ^
  --hidden-import cv2 ^
  --hidden-import numpy ^
  main.py
if errorlevel 1 goto :fail

if not exist "dist\CaseDeadlineReminder\CaseDeadlineReminder.exe" (
    echo [错误] 未生成 dist\CaseDeadlineReminder\CaseDeadlineReminder.exe
    goto :fail
)

echo.
echo 已生成绿色免安装版：dist\CaseDeadlineReminder\CaseDeadlineReminder.exe
echo 分发时请整体复制 dist\CaseDeadlineReminder 文件夹（不要只复制 exe）。

rem ---------- 生成绿色版 zip ----------
echo ==^> 生成绿色免安装压缩包
if exist "dist\CaseDeadlineReminder-Portable-%APP_VERSION%.zip" del /q "dist\CaseDeadlineReminder-Portable-%APP_VERSION%.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'dist\CaseDeadlineReminder' -DestinationPath 'dist\CaseDeadlineReminder-Portable-%APP_VERSION%.zip' -CompressionLevel Optimal"
if errorlevel 1 (
    echo [提示] 绿色压缩包生成失败，可手动压缩 dist\CaseDeadlineReminder 文件夹。
) else (
    echo 绿色免安装压缩包：dist\CaseDeadlineReminder-Portable-%APP_VERSION%.zip
)

rem ---------- 查找 Inno Setup 编译器 ----------
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"

if not defined ISCC (
    echo.
    echo [提示] 未检测到 Inno Setup 6，已跳过 Setup 安装包生成。
    echo        如需生成安装包：安装 Inno Setup 6（命令行：winget install --id JRSoftware.InnoSetup -e），
    echo        安装后重新运行 build_windows.bat 即可。
    goto :done
)

echo ==^> 使用 Inno Setup 生成 Windows 安装包
"%ISCC%" "installer.iss"
if errorlevel 1 goto :fail

if not exist "dist\CaseDeadlineReminder-Setup-%APP_VERSION%.exe" (
    echo [错误] 未生成 dist\CaseDeadlineReminder-Setup-%APP_VERSION%.exe
    goto :fail
)
echo.
echo 安装包：dist\CaseDeadlineReminder-Setup-%APP_VERSION%.exe

:done
echo.
echo 打包完成。数据固定保存在 %%USERPROFILE%%\CaseDeadlineReminder\data.db，覆盖安装或替换程序不会丢失历史数据。
pause
exit /b 0

:fail
echo.
echo [错误] 打包失败，请查看上方日志。
pause
exit /b 1
