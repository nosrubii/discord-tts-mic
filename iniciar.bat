@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "discord-ai-mic.exe" (
    start "" "discord-ai-mic.exe"
) else if exist "tauri-app\src-tauri\target\release\discord-ai-mic.exe" (
    start "" "tauri-app\src-tauri\target\release\discord-ai-mic.exe"
) else (
    echo [ERRO] discord-ai-mic.exe nao encontrado.
    echo Baixe o executavel na pagina de Releases do GitHub:
    echo   https://github.com/nosrubii/discord-tts-mic/releases/latest
    echo E coloque-o nesta pasta, ou compile com "cargo build --release".
    echo.
    pause
    exit /b 1
)
