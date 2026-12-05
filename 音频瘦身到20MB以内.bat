@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
title 讲卷鸭 · 音频瘦身到 20MB 以内

echo ==================================================
echo   讲卷鸭 · 听力音频一键瘦身工具（20MB 以内）
echo ==================================================
echo.

if "%~1"=="" (
    echo [用法] 直接把超大听力音频文件（WAV/MP3/M4A/FLAC）
    echo        鼠标拖到这个图标上松手即可，不用敲任何命令！
    echo.
    echo 转换后会在原文件旁边生成“原文件名_瘦身.mp3”
    echo （单声道 64kbps，人声清晰，20 分钟录音约 9.6MB）。
    echo.
    pause
    exit /b 0
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    if exist "%LOCALAPPDATA%\english-exam-studio\tools\bin\ffmpeg.exe" (
        set "FFMPEG_EXE=%LOCALAPPDATA%\english-exam-studio\tools\bin\ffmpeg.exe"
    ) else (
        echo [提示] 本机还没有找到 FFmpeg，无法自动压缩。
        echo.
        echo 更省事的替代办法（不用压缩也能传）：
        echo 1. 在桌面建一个文件夹，把试卷、答案、大录音全放进去；
        echo 2. 在 WorkBuddy 里把这个文件夹设为“工作区”；
        echo 3. 回去说“材料都在当前文件夹里了，按讲卷鸭开始”！
        echo.
        pause
        exit /b 1
    )
) else (
    set "FFMPEG_EXE=ffmpeg"
)

set "INPUT=%~1"
set "OUT=%~dpn1_瘦身.mp3"

echo 正在压缩：%INPUT%
echo 输出位置：%OUT%
echo 请稍候几秒...
echo.

"%FFMPEG_EXE%" -nostdin -v warning -y -i "%INPUT%" -vn -ac 1 -ar 24000 -c:a libmp3lame -b:a 64k "%OUT%"
if errorlevel 1 (
    echo.
    echo [失败] 音频压缩未成功，请确认拖入的是常见音频文件。
    pause
    exit /b 1
)

for %%A in ("%OUT%") do set "SIZE=%%~zA"
set /a MB=!SIZE! / 1048576
echo.
echo [完成] 已生成：%OUT%（约 !MB! MB）
if !MB! GEQ 20 (
    echo [提醒] 这段录音特别长，压缩后仍约 !MB! MB；建议改用“WorkBuddy 工作区文件夹”方式直接读取原文件。
) else (
    echo 现在可以直接把它上传到 WorkBuddy 了！
)
echo.
pause
exit /b 0
