@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "discord-ai-mic.exe" (
    start "" "discord-ai-mic.exe"
) else if exist "tauri-app\src-tauri\target\release\discord-ai-mic.exe" (
    start "" "tauri-app\src-tauri\target\release\discord-ai-mic.exe"
) else if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "discord_tts_mic.py"
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "discord_tts_mic.py"
) else (
    python "discord_tts_mic.py"
)
