# Discord AI Mic v1.0

Aplicativo desktop para **Windows 10/11** construído com **Tauri v2 + Rust + React/TypeScript** e ponte de áudio/IA em **Python**, feito para transformar texto, ditado por voz, efeitos sonoros e covers musicais em áudio direto no seu microfone virtual do **Discord** (e jogos).

---

## Principais Recursos

- **TTS Multi-Motor**: suporte a **Edge TTS** (gratuito, PT-BR e outros idiomas), **Kokoro ONNX** (offline), **Vozes do Windows** (offline), **OpenAI TTS**, **ElevenLabs** e **Vozes Clonadas locais**.
- **Vozes Clonadas + Aprimoramento Multi-Amostra**: clone vozes localmente, adicione múltiplas amostras para melhorar a naturalidade e teste com 1 clique.
- **AI Cover / Músicas**: baixe áudio por link ou arquivo local, reconheça título/autor/duração, recorte o trecho desejado, separe vocais/instrumental com **Demucs** (com cache automático de *stems* em `models/stems_cache/`) e converta o vocal com **Seed-VC** ou **ElevenLabs STS**.
- **Soundboard Completo**:
  - Categorias separadas: **Sons Importados**, **AI Cover** e **Gravações**.
  - **Gravador embutido** para capturar o **microfone** ou o **áudio do sistema** (loopback).
  - **Editor visual de forma de onda** (cortar, ganho, fade in/out, normalizar e prévia sincronizada).
  - **Favoritos**, **Tags**, busca rápida, renomear, arrastar e soltar arquivos do Explorador e **atalhos globais individuais por som**.
- **Overlays para Jogos & Produtividade**:
  - **Caixa Rápida (Quick Speak)** não-ativante (não tira o foco do jogo/app), com suporte a `Ctrl+C/V`, `Win+V`, `Win+.` e histórico.
  - **Menu Radial** personalizável por *drag and drop*, com modo **Cursor** e **Analógico Virtual** e **detecção automática de jogos**.
- **Efeitos de Voz em Tempo Real (DSP)**: *Rádio*, *Eco / Reverb*, *Robô*, *Megafone* e *Telefone* + **Normalização automática de volume (LUFS)**.
- **Ditado por Voz (STT)**: modo tradicional, **quase em tempo real** e **Push-to-Talk** (segurar o atalho para gravar e soltar para falar).
- **Perfis / Presets de Voz & Fila em Tempo Real**: salve combinações de motor, voz, velocidade, tom, volume e efeito; acompanhe tudo na janela animada de **Fila** no canto superior direito e no **VU Meter** da barra fixa.
- **Bandeja do Sistema & Backup**: minimize para a bandeja do Windows, ative **Iniciar com o Windows**, exporte/importe backups `.zip` e alterne entre 4 temas (**Escuro**, **Claro**, **Midnight** e **Glass**).
- **Assistente de Primeira Configuração (Onboarding)**: detecta automaticamente se o **VB-Audio Virtual Cable** está instalado e guia a configuração de saída, monitor e microfone.

---

## Requisitos

### Para usar o app pronto (Release `v1.0.0`)
- **Windows 10 ou 11 (64-bit)**
- **[VB-Audio Virtual Cable](https://vb-audio.com/Cable/)** (gratuito) — necessário para enviar o áudio gerado para o Discord
- **[Python 3.10, 3.11 ou 3.12](https://www.python.org/downloads/)** (marque **"Add Python to PATH"** na instalação)
- **[FFmpeg](https://www.gyan.dev/ffmpeg/builds/)** no `PATH` *(recomendado para AI Cover, conversão de MP3/M4A e importação de áudio)*
  - Dica rápida via terminal (PowerShell): `winget install Gyan.FFmpeg`
- **Opcional — GPU NVIDIA com CUDA**: acelera **Vozes Clonadas** e **AI Cover (Seed-VC + Demucs)**.

### Apenas para compilar do código-fonte
- **[Node.js 18+](https://nodejs.org/)**
- **[Rust (rustup)](https://rustup.rs/)** + **Visual Studio 2022 Build Tools** (carga de trabalho *"Desenvolvimento para desktop com C++"*)

---

## Instalação do Zero (Passo a Passo)

### 1. Instalar o VB-Audio Virtual Cable e configurar o Discord
1. Baixe e instale o **[VB-Audio Virtual Cable](https://vb-audio.com/Cable/)** (extraia o `.zip`, execute `VBCABLE_Setup_x64.exe` como administrador e reinicie o PC se solicitado).
2. No **Discord**, abra **Configurações de Usuário → Voz e Vídeo**.
3. Em **Dispositivo de Entrada**, selecione **`CABLE Output (VB-Audio Virtual Cable)`**.
4. Desative ou ajuste **Supressão de ruído (Krisp)** caso note cortes no início de frases suaves ou músicas.

### 2. Baixar o projeto e o executável
1. Clone ou baixe o código deste repositório:
   ```powershell
   git clone https://github.com/nosrubii/discord-tts-mic.git
   cd discord-tts-mic
   ```
   *(Ou clique em **Code → Download ZIP** no GitHub e extraia para uma pasta fixa.)*
2. Na página de **[Releases (`v1.0.0`)](https://github.com/nosrubii/discord-tts-mic/releases/latest)**, baixe o arquivo **`discord-ai-mic.exe`** e coloque-o **na raiz da pasta do projeto** (junto de `backend_bridge.py` e `iniciar.bat`).

### 3. Instalar as dependências Python
Dê duplo clique em **`setup.bat`** (ele cria a pasta `.venv` automaticamente e instala tudo do `requirements.txt`).

Ou, se preferir fazer manualmente no PowerShell:
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 4. Iniciar o aplicativo
Execute **`discord-ai-mic.exe`** ou **`iniciar.bat`**.

No primeiro uso, o **Assistente Inicial** será aberto automaticamente:
- **Saída Virtual (VB-Cable)**: selecione `CABLE Input (VB-Audio Virtual Cable)`
- **Monitor (seu fone)**: selecione seu fone de ouvido (para ouvir o retorno)
- **Microfone para Ditado (STT)**: selecione seu microfone físico

> **Nota sobre o Windows SmartScreen / Smart App Control**: como o executável da release ainda não possui certificado EV pago, o Windows pode exibir um aviso na primeira execução. Clique em **Mais informações → Executar assim mesmo**.

---

## Compilando a partir do código-fonte

```powershell
# 1. Instalar dependências do frontend
npm --prefix tauri-app install

# 2. Gerar build de produção do frontend
npm --prefix tauri-app run build

# 3. Compilar o executável Tauri v2 (release)
cargo build --release --manifest-path tauri-app/src-tauri/Cargo.toml
```

O executável será gerado em:
`tauri-app\src-tauri\target\release\discord-ai-mic.exe`

---

## Atalhos Padrão

Todos os atalhos podem ser personalizados em **Configurações → Atalhos**:

| Ação | Atalho Padrão |
| --- | --- |
| Caixa Rápida (Quick Speak) | `Alt + T` |
| Menu Radial | `Alt + R` |
| Ditar por voz (STT / Push-to-Talk) | `Ctrl + M` |
| Focar aplicativo | `Ctrl + Shift + Espaço` |
| Parar tudo | `Esc` |
| Frases rápidas (1 a 10) | `Ctrl + Alt + 1..0` |

---

## APIs Opcionais

O app funciona **100% grátis** com **Edge TTS**, **Vozes do Windows** e **Kokoro ONNX**. Se quiser usar vozes pagas:
- Acesse **Configurações → APIs**.
- Cole sua chave da **OpenAI** ou **ElevenLabs** (elas ficam salvas apenas localmente no seu `config.json`, que é ignorado pelo Git).

---

## Solução de Problemas

- **Status "Offline" ou ponte não inicia**: verifique se o Python está instalado, se a pasta `.venv` existe e rode `setup.bat` novamente.
- **Ninguém me ouve no Discord**: confirme que no app a **Saída Virtual** está em **`CABLE Input`** e no Discord o **Dispositivo de Entrada** está em **`CABLE Output`**.
- **Erro ao importar MP3/M4A ou gerar AI Cover**: instale o FFmpeg (`winget install Gyan.FFmpeg`) e reinicie o aplicativo.
- **Ditado ou gravação de microfone falha com erro WDM-KS**: o app já evita automaticamente drivers WDM-KS problemáticos usando WASAPI/DirectSound/MME; se persistir, selecione explicitamente seu microfone em **Falar (TTS) → Roteamento de Áudio**.
- **Backup das configurações**: use **Configurações → Sobre → Exportar Backup (.zip)** para salvar tudo (atalhos, gírias, frases rápidas, presets, categorias e favoritos).
