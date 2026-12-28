@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ======================================================
echo   Discord AI Mic v1.0 - Instalacao de Dependencias
echo ======================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERRO] Python nao encontrado no PATH.
    echo Instale Python 3.10, 3.11 ou 3.12 em https://www.python.org/downloads/
    echo Marque a opcao "Add Python to PATH" durante a instalacao.
    echo.
    pause
    exit /b 1
)

python --version
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Criando ambiente virtual (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERRO] Falha ao criar o ambiente virtual .venv.
        pause
        exit /b 1
    )
) else (
    echo [1/3] Ambiente virtual (.venv) ja existe.
)

echo [2/3] Atualizando pip...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo [AVISO] Nao foi possivel atualizar o pip. Continuando...
)

echo [3/3] Instalando dependencias Python (requirements.txt)...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERRO] Falha ao instalar dependencias. Verifique sua conexao com a internet.
    pause
    exit /b 1
)

echo.
echo ======================================================
echo   Tudo pronto! Agora abra "iniciar.bat" ou
echo   "discord-ai-mic.exe" para usar o Discord AI Mic.
echo ======================================================
echo.
pause
