"""
Managed headless VoiceStudio (voicestudio.sh / OmniVoice) client & voice-profile manager.
Automatically starts/stops the local VoiceStudio FastAPI backend in `voicestudio_backend/`
and syncs `cloned_voices/` into VoiceStudio voice profiles.
"""

import asyncio
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Dict, List, Optional, Tuple

import numpy as np
import soundfile as sf

from audio_engine import resample_audio
from config_store import (
    BASE_DIR,
    CLONED_VOICES_DIR,
    VOICESTUDIO_DATA_DIR,
    VOICESTUDIO_DIR,
    ensure_cloned_voices_dir,
)


VOICESTUDIO_PYTHON = os.path.join(VOICESTUDIO_DIR, ".venv", "Scripts", "python.exe")
VOICESTUDIO_MAIN = os.path.join(VOICESTUDIO_DIR, "backend", "main.py")
VOICESTUDIO_PORT = 3900
VOICESTUDIO_BASE_URL = f"http://127.0.0.1:{VOICESTUDIO_PORT}"
CLONED_SAMPLES_DIR = os.path.join(CLONED_VOICES_DIR, "_samples")
OMNIVOICE_REPO_ID = "k2-fsa/OmniVoice"
OMNIVOICE_LICENSE_REPOS = ("k2-fsa/OmniVoice", "eustlb/higgs-audio-v2-tokenizer")


class ModelLicenseRequiredError(RuntimeError):
    """Raised when VoiceStudio requires accepting the OmniVoice model licence."""

SUPPORTED_CLONE_EXTS = (
    ".wav",
    ".mp3",
    ".ogg",
    ".flac",
    ".m4a",
    ".aac",
    ".mp4",
    ".webm",
    ".mkv",
    ".mov",
)

CLONE_SAMPLE_TEXT_PT = (
    "Olá pessoal, tudo bem com vocês? Eu estou gravando esta amostra de voz em português "
    "do Brasil para testar a entonação, o ritmo natural da conversa, as pausas e a clareza "
    "de cada palavra. Muito bom falar com a galera aqui na call!"
)

_CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def clone_runtime_available() -> bool:
    if os.path.isfile(VOICESTUDIO_PYTHON) and os.path.isfile(VOICESTUDIO_MAIN):
        return True
    return _CLIENT.is_healthy()


def prewarm_clone_engine() -> Dict:
    """Asynchronously start/warm the local VoiceStudio backend if available."""
    if not clone_runtime_available():
        return {
            "ok": False,
            "started": False,
            "message": "VoiceStudio não está instalado em voicestudio_backend/.",
        }
    if _CLIENT.loaded or _CLIENT.is_healthy():
        return {
            "ok": True,
            "started": False,
            "message": "Motor de voz clonada já está aquecido.",
        }

    def _bg() -> None:
        try:
            _CLIENT.warmup()
        except Exception:
            pass

    threading.Thread(target=_bg, daemon=True).start()
    return {
        "ok": True,
        "started": True,
        "message": "Pré-aquecimento do VoiceStudio iniciado em segundo plano.",
    }


def list_cloned_voices() -> List[Tuple[str, str]]:
    """
    Return sorted [(display_name, ref), ...] combining cached VoiceStudio profiles
    and local audio files in `cloned_voices/`. Never blocks on HTTP at startup.
    """
    ensure_cloned_voices_dir()
    by_name: Dict[str, str] = {}
    for fname in sorted(os.listdir(CLONED_VOICES_DIR), key=str.lower):
        ext = os.path.splitext(fname)[1].lower()
        if ext in (".wav", ".mp3", ".ogg", ".flac"):
            full = os.path.join(CLONED_VOICES_DIR, fname)
            if os.path.isfile(full):
                by_name[os.path.splitext(fname)[0]] = full

    for name, pid in _CLIENT.cached_profiles():
        if name not in by_name:
            by_name[name] = pid

    return sorted(by_name.items(), key=lambda kv: kv[0].lower())


def sanitize_voice_name(raw_name: str) -> str:
    name = (raw_name or "").strip()
    name = re.sub(r"\s*\((?:generated|cloned|premade|professional|high_quality)\)\s*$", "", name, flags=re.IGNORECASE)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name[:64] or "Voz Clonada"


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in (
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "ffmpeg.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "ffmpeg", "bin", "ffmpeg.exe"),
    ):
        if candidate and os.path.isfile(candidate):
            return candidate
    return ""


def _read_sidecar_transcript(audio_path: str) -> str:
    txt_path = os.path.splitext(audio_path)[0] + ".txt"
    if os.path.isfile(txt_path):
        try:
            with open(txt_path, "r", encoding="utf-8") as f:
                return f.read().strip()
        except Exception:
            pass
    return ""


def _ensure_ref_transcript(audio_path: str, explicit_text: str = "") -> str:
    """Return a non-empty reference transcript (from explicit_text, .txt sidecar, or STT)."""
    clean = (explicit_text or "").strip()
    if clean:
        return clean
    cached = _read_sidecar_transcript(audio_path)
    if cached:
        return cached
    transcript = ""
    try:
        import io
        import speech_recognition as sr_lib

        data, sr = sf.read(audio_path, dtype="float32", always_2d=True)
        mono = np.mean(data, axis=1)
        if sr != 16000 and len(mono) > 8:
            mono = resample_audio(mono[:, np.newaxis], sr, 16000, 1)[:, 0]
            sr = 16000
        wav_buf = io.BytesIO()
        sf.write(wav_buf, mono, sr, subtype="PCM_16", format="WAV")
        wav_buf.seek(0)
        flac_buf = io.BytesIO()
        sf.write(flac_buf, mono, sr, subtype="PCM_16", format="FLAC")
        flac_bytes = flac_buf.getvalue()
        rec = sr_lib.Recognizer()
        with sr_lib.AudioFile(wav_buf) as source:
            audio_data = rec.record(source)
        audio_data.get_flac_data = lambda convert_rate=None, convert_width=None: flac_bytes
        transcript = (rec.recognize_google(audio_data, language="pt-BR") or "").strip()
    except Exception:
        transcript = ""
    if not transcript:
        transcript = "Olá, esta é uma amostra da minha voz para clonagem."
    try:
        with open(os.path.splitext(audio_path)[0] + ".txt", "w", encoding="utf-8") as tf:
            tf.write(transcript)
    except Exception:
        pass
    return transcript


def _clean_audio_to_wav(src_path: str, dst_path: str, max_seconds: float = 18.0) -> None:
    """Convert any audio/video file into a broadcast-clean mono 22.05 kHz PCM16 WAV."""
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        filter_clean = (
            "highpass=f=75,lowpass=f=10000,"
            "afftdn=nf=-28:tn=1,"
            "silenceremove=start_periods=1:start_threshold=-40dB:"
            "stop_periods=-1:stop_duration=0.45:stop_threshold=-40dB,"
            "loudnorm=I=-18:TP=-2.0:LRA=11"
        )
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            os.path.abspath(src_path),
            "-vn",
            "-t",
            f"{max(3.0, float(max_seconds)):.2f}",
            "-ac",
            "1",
            "-ar",
            "22050",
            "-af",
            filter_clean,
            "-c:a",
            "pcm_s16le",
            dst_path,
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=_CREATION_FLAGS,
        )
        too_short = True
        if proc.returncode == 0 and os.path.isfile(dst_path):
            try:
                info = sf.info(dst_path)
                too_short = info.duration < 1.5
            except Exception:
                too_short = os.path.getsize(dst_path) < 32000

        if proc.returncode != 0 or too_short:
            cmd_plain = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                os.path.abspath(src_path),
                "-vn",
                "-t",
                f"{max(3.0, float(max_seconds)):.2f}",
                "-ac",
                "1",
                "-ar",
                "22050",
                "-af",
                "highpass=f=75,lowpass=f=10000",
                "-c:a",
                "pcm_s16le",
                dst_path,
            ]
            proc2 = subprocess.run(
                cmd_plain,
                capture_output=True,
                text=True,
                timeout=60,
                creationflags=_CREATION_FLAGS,
            )
            if proc2.returncode != 0 or not os.path.isfile(dst_path):
                err = (proc2.stderr or proc.stderr or "Falha ao converter áudio.").strip()
                raise RuntimeError(f"FFmpeg: {err[:140]}")
    else:
        data, sr = sf.read(src_path, dtype="float32", always_2d=True)
        mono = np.mean(data, axis=1, keepdims=True)
        max_frames = int(sr * max(3.0, float(max_seconds)))
        if len(mono) > max_frames:
            mono = mono[:max_frames]
        resampled = resample_audio(mono, sr, 22050, 1)[:, 0]
        sf.write(dst_path, resampled, 22050, subtype="PCM_16")


def _audio_duration_safe(path: str) -> float:
    try:
        return round(float(sf.info(path).duration or 0.0), 2)
    except Exception:
        return 0.0


def _sample_dir_for(voice_name: str) -> str:
    return os.path.join(CLONED_SAMPLES_DIR, sanitize_voice_name(voice_name))


def get_voice_samples(voice_name: str) -> List[Dict]:
    """Return reference audio samples for a cloned voice."""
    base_name = sanitize_voice_name(voice_name)
    sdir = _sample_dir_for(base_name)
    if os.path.isdir(sdir):
        wavs = sorted(fn for fn in os.listdir(sdir) if fn.lower().endswith(".wav"))
        if wavs:
            items: List[Dict] = []
            for fn in wavs:
                full = os.path.join(sdir, fn)
                if not os.path.isfile(full):
                    continue
                stem = os.path.splitext(fn)[0]
                display = re.sub(r"^\d+_", "", stem).replace("_", " ").strip() or stem
                if display.lower() == "original":
                    display = "Amostra original"
                items.append(
                    {
                        "id": fn,
                        "filename": fn,
                        "name": display,
                        "path": full,
                        "duration": _audio_duration_safe(full),
                    }
                )
            if items:
                return items

    base_wav = os.path.join(CLONED_VOICES_DIR, f"{base_name}.wav")
    if os.path.isfile(base_wav):
        return [
            {
                "id": "base",
                "filename": f"{base_name}.wav",
                "name": "Amostra original",
                "path": base_wav,
                "duration": _audio_duration_safe(base_wav),
            }
        ]
    return []


def rebuild_enhanced_voice(voice_name: str) -> Dict:
    """Composite up to 6 reference WAV clips into one normalized 22.05 kHz WAV + combined transcript."""
    base_name = sanitize_voice_name(voice_name)
    sdir = _sample_dir_for(base_name)
    if not os.path.isdir(sdir):
        raise FileNotFoundError(f"Nenhuma pasta de amostras encontrada para '{base_name}'.")

    wav_files = sorted(
        os.path.join(sdir, fn)
        for fn in os.listdir(sdir)
        if fn.lower().endswith(".wav") and os.path.isfile(os.path.join(sdir, fn))
    )[:6]
    if not wav_files:
        raise ValueError("Uma voz clonada precisa manter pelo menos 1 amostra.")

    target_sr = 22050
    per_clip_max = min(14.0, 26.0 / float(len(wav_files)))
    pause_pad = np.zeros(int(target_sr * 0.220), dtype=np.float32)
    tail_pad = np.zeros(int(target_sr * 0.250), dtype=np.float32)

    pieces: List[np.ndarray] = []
    transcripts: List[str] = []

    for idx, wpath in enumerate(wav_files):
        data, sr = sf.read(wpath, dtype="float32")
        mono = np.mean(data, axis=1) if data.ndim > 1 else np.asarray(data, dtype=np.float32)
        if int(sr) != target_sr and len(mono) > 8:
            mono = resample_audio(mono[:, np.newaxis], int(sr), target_sr, 1)[:, 0]
        max_len = int(round(per_clip_max * target_sr))
        if len(mono) > max_len:
            mono = mono[:max_len]
        if len(mono) == 0:
            continue

        # RMS-normalize cleanly (target 0.11, peak-safe <= 0.85)
        rms = float(np.sqrt(np.mean(mono * mono)))
        if rms > 1e-5:
            mono = mono * min(4.0, 0.11 / rms)
        peak = float(np.max(np.abs(mono)))
        if peak > 0.85:
            mono = mono * (0.85 / peak)

        # 15ms fade-in/out
        fn_len = min(len(mono), max(1, int(target_sr * 0.015)))
        if fn_len > 1:
            mono = mono.copy()
            mono[:fn_len] *= np.linspace(0.0, 1.0, fn_len, dtype=np.float32)
            mono[-fn_len:] *= np.linspace(1.0, 0.0, fn_len, dtype=np.float32)

        pieces.append(mono.astype(np.float32))
        if idx < len(wav_files) - 1:
            pieces.append(pause_pad)

        txt = _read_sidecar_transcript(wpath)
        if txt:
            transcripts.append(txt)

    if not pieces:
        raise RuntimeError("Não foi possível processar as amostras de áudio.")

    pieces.append(tail_pad)
    combined = np.clip(np.concatenate(pieces), -1.0, 1.0).astype(np.float32)

    ensure_cloned_voices_dir()
    dst_path = os.path.join(CLONED_VOICES_DIR, f"{base_name}.wav")
    tmp_path = os.path.join(CLONED_VOICES_DIR, f".__rebuild_{int(time.time() * 1000)}.wav")
    sf.write(tmp_path, combined, target_sr, subtype="PCM_16", format="WAV")
    os.replace(tmp_path, dst_path)

    combined_transcript = " ".join(t.strip() for t in transcripts if t.strip()).strip()
    if combined_transcript:
        try:
            with open(os.path.splitext(dst_path)[0] + ".txt", "w", encoding="utf-8") as tf:
                tf.write(combined_transcript)
        except Exception:
            pass

    if _CLIENT.loaded or _CLIENT.is_healthy():
        try:
            _CLIENT.refresh_profile_for_audio(base_name, dst_path, ref_text=combined_transcript)
        except Exception:
            pass

    total_dur = round(len(combined) / float(target_sr), 2)
    return {
        "voice_name": base_name,
        "path": dst_path,
        "sample_count": len(wav_files),
        "total_duration": total_dur,
        "samples": get_voice_samples(base_name),
    }


def enhance_cloned_voice(
    voice_name: str,
    src_path: str,
    sample_name: str = "",
    ref_text: str = "",
) -> Dict:
    """Add an additional reference sample (up to 6 total) to an existing cloned voice and rebuild."""
    if not src_path or not os.path.isfile(src_path):
        raise FileNotFoundError(f"Arquivo de amostra não encontrado: {src_path}")

    base_name = sanitize_voice_name(voice_name)
    base_wav = os.path.join(CLONED_VOICES_DIR, f"{base_name}.wav")
    if not os.path.isfile(base_wav):
        raise FileNotFoundError(f"Voz clonada '{base_name}' não encontrada.")

    sdir = _sample_dir_for(base_name)
    os.makedirs(sdir, exist_ok=True)
    existing = sorted(fn for fn in os.listdir(sdir) if fn.lower().endswith(".wav"))

    if not existing:
        orig_dst = os.path.join(sdir, "01_original.wav")
        shutil.copy2(base_wav, orig_dst)
        orig_txt = os.path.splitext(base_wav)[0] + ".txt"
        if os.path.isfile(orig_txt):
            shutil.copy2(orig_txt, os.path.splitext(orig_dst)[0] + ".txt")
        existing = ["01_original.wav"]

    if len(existing) >= 6:
        raise ValueError("Limite de 6 amostras por voz atingido. Remova uma antes de adicionar outra.")

    max_idx = 0
    for fn in existing:
        m = re.match(r"^(\d+)_", fn)
        if m:
            max_idx = max(max_idx, int(m.group(1)))
    next_idx = max_idx + 1 if max_idx > 0 else len(existing) + 1

    raw_label = (sample_name or os.path.splitext(os.path.basename(src_path))[0]).strip()
    clean_label = sanitize_voice_name(raw_label).replace(" ", "_")[:32] or f"amostra_{next_idx}"
    dst_sample = os.path.join(sdir, f"{next_idx:02d}_{clean_label}.wav")
    _clean_audio_to_wav(src_path, dst_sample, max_seconds=18.0)

    clean_ref = (ref_text or "").strip()
    if clean_ref:
        try:
            with open(os.path.splitext(dst_sample)[0] + ".txt", "w", encoding="utf-8") as tf:
                tf.write(clean_ref)
        except Exception:
            pass
    else:
        try:
            _ensure_ref_transcript(dst_sample)
        except Exception:
            pass

    return rebuild_enhanced_voice(base_name)


def delete_voice_sample(voice_name: str, sample_id: str) -> Dict:
    """Remove a reference sample from an enhanced cloned voice and rebuild."""
    base_name = sanitize_voice_name(voice_name)
    sdir = _sample_dir_for(base_name)
    if not os.path.isdir(sdir):
        raise ValueError("Uma voz clonada precisa manter pelo menos 1 amostra.")

    existing = sorted(fn for fn in os.listdir(sdir) if fn.lower().endswith(".wav"))
    if len(existing) <= 1:
        raise ValueError("Uma voz clonada precisa manter pelo menos 1 amostra.")

    sid = os.path.basename((sample_id or "").strip())
    target = os.path.join(sdir, sid)
    if not sid or not os.path.isfile(target):
        raise FileNotFoundError(f"Amostra não encontrada: {sid}")

    os.remove(target)
    sidecar = os.path.splitext(target)[0] + ".txt"
    if os.path.isfile(sidecar):
        try:
            os.remove(sidecar)
        except OSError:
            pass

    return rebuild_enhanced_voice(base_name)


def import_cloned_voice(
    src_path: str,
    desired_name: Optional[str] = None,
    max_seconds: float = 18.0,
    ref_text: str = "",
) -> Tuple[str, str]:
    """
    Convert any audio/video file into a broadcast-clean mono 22.05 kHz PCM16 .wav inside cloned_voices/
    and register it in VoiceStudio if the backend is running.
    """
    if not src_path or not os.path.isfile(src_path):
        raise FileNotFoundError(f"Arquivo não encontrado: {src_path}")

    ensure_cloned_voices_dir()
    base_name = sanitize_voice_name(desired_name or os.path.splitext(os.path.basename(src_path))[0])
    dst_path = os.path.join(CLONED_VOICES_DIR, f"{base_name}.wav")

    _clean_audio_to_wav(src_path, dst_path, max_seconds=max_seconds)

    # Append 250ms clean silence (+ 15ms fade-out) to reference clip so OmniVoice
    # never bleeds the final phoneme of the reference into the start of synthesized speech.
    try:
        ref_arr, ref_sr = sf.read(dst_path, dtype="float32")
        if ref_arr.ndim > 1:
            ref_arr = np.mean(ref_arr, axis=1)
        fade_n = min(len(ref_arr), max(1, int(ref_sr * 0.015)))
        if fade_n > 1:
            ref_arr = ref_arr.copy()
            ref_arr[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)
        tail_pad = np.zeros(int(ref_sr * 0.250), dtype=np.float32)
        sf.write(dst_path, np.concatenate([ref_arr, tail_pad]), ref_sr, subtype="PCM_16")
    except Exception:
        pass

    clean_ref = (ref_text or "").strip()
    if clean_ref:
        try:
            with open(os.path.splitext(dst_path)[0] + ".txt", "w", encoding="utf-8") as tf:
                tf.write(clean_ref)
        except Exception:
            pass

    if _CLIENT.loaded or _CLIENT.is_healthy():
        try:
            _CLIENT.ensure_profile_for_audio(base_name, dst_path, ref_text=clean_ref)
        except Exception:
            pass

    return base_name, dst_path


async def clone_from_elevenlabs_voice(
    api_key: str,
    voice_id: str,
    voice_name: str,
    model_id: str = "eleven_multilingual_v2",
) -> Tuple[str, str]:
    """
    Generate one ~14s clean PT-BR reference clip from ElevenLabs and import it
    into VoiceStudio with the exact matching Portuguese transcript.
    """
    from tts_engines import synthesize_elevenlabs

    mp3_bytes = await synthesize_elevenlabs(
        CLONE_SAMPLE_TEXT_PT,
        api_key=api_key,
        voice_id=voice_id,
        model_id=model_id or "eleven_multilingual_v2",
    )
    if not mp3_bytes:
        raise RuntimeError("ElevenLabs retornou áudio vazio.")

    clean_name = sanitize_voice_name(voice_name)
    with tempfile.TemporaryDirectory(prefix="el_clone_") as tmpdir:
        tmp_mp3 = os.path.join(tmpdir, "sample.mp3")
        with open(tmp_mp3, "wb") as f:
            f.write(mp3_bytes)
        return await asyncio.to_thread(import_cloned_voice, tmp_mp3, clean_name, 25.0, CLONE_SAMPLE_TEXT_PT)


_PTBR_ACCENTS: Dict[str, str] = {
    "nao": "não",
    "voce": "você",
    "voces": "vocês",
    "tambem": "também",
    "entao": "então",
    "ja": "já",
    "so": "só",
    "ate": "até",
    "estao": "estão",
    "sao": "são",
    "vao": "vão",
    "dao": "dão",
    "faco": "faço",
    "faca": "faça",
    "alguem": "alguém",
    "ninguem": "ninguém",
    "porem": "porém",
    "alem": "além",
    "parabens": "parabéns",
    "cafe": "café",
    "facil": "fácil",
    "dificil": "difícil",
    "rapido": "rápido",
    "rapida": "rápida",
    "otimo": "ótimo",
    "otima": "ótima",
    "pessimo": "péssimo",
    "pessima": "péssima",
    "proximo": "próximo",
    "proxima": "próxima",
    "ultimo": "último",
    "ultima": "última",
    "unico": "único",
    "unica": "única",
    "musica": "música",
    "musicas": "músicas",
    "numero": "número",
    "numeros": "números",
    "duvida": "dúvida",
    "duvidas": "dúvidas",
    "video": "vídeo",
    "videos": "vídeos",
    "audio": "áudio",
    "audios": "áudios",
    "agua": "água",
    "saude": "saúde",
    "saida": "saída",
    "coracao": "coração",
    "atencao": "atenção",
    "situacao": "situação",
    "irmao": "irmão",
    "irmaos": "irmãos",
    "mao": "mão",
    "maos": "mãos",
    "pao": "pão",
    "chao": "chão",
    "abraco": "abraço",
    "abracos": "abraços",
    "espaco": "espaço",
    "cabeca": "cabeça",
    "crianca": "criança",
    "criancas": "crianças",
    "forca": "força",
    "preco": "preço",
    "precos": "preços",
    "servico": "serviço",
    "servicos": "serviços",
    "justica": "justiça",
    "licenca": "licença",
    "diferenca": "diferença",
    "opcao": "opção",
    "opcoes": "opções",
    "acao": "ação",
    "acoes": "ações",
    "informacao": "informação",
    "informacoes": "informações",
    "configuracao": "configuração",
    "configuracoes": "configurações",
    "versao": "versão",
    "versoes": "versões",
    "funcao": "função",
    "funcoes": "funções",
    "questao": "questão",
    "questoes": "questões",
    "razao": "razão",
    "razoes": "razões",
    "solucao": "solução",
    "solucoes": "soluções",
    "conexao": "conexão",
    "conexoes": "conexões",
    "decisao": "decisão",
    "decisoes": "decisões",
    "visao": "visão",
    "permissao": "permissão",
    "opiniao": "opinião",
    "reuniao": "reunião",
    "reunioes": "reuniões",
    "milhao": "milhão",
    "milhoes": "milhões",
    "mae": "mãe",
    "maes": "mães",
    "amanha": "amanhã",
    "sabado": "sábado",
    "terca": "terça",
    "atras": "atrás",
    "comeco": "começo",
    "comecar": "começar",
    "esqueca": "esqueça",
    "almoco": "almoço",
    "acucar": "açúcar",
    "tambem": "também",
    "sera": "será",
    "esta": "está",
    "estao": "estão",
    "tres": "três",
    "apos": "após",
    "voce": "você",
    "ola": "olá",
    "alguem": "alguém",
    "ninguem": "ninguém",
    "codigo": "código",
    "pagina": "página",
    "paginas": "páginas",
    "publico": "público",
    "silencio": "silêncio",
    "experiencia": "experiência",
    "paciencia": "paciência",
    "referencia": "referência",
    "frequencia": "frequência",
    "noticia": "notícia",
    "noticias": "notícias",
    "historia": "história",
    "memoria": "memória",
    "serio": "sério",
    "seria": "séria",
    "obvio": "óbvio",
    "inicio": "início",
    "horario": "horário",
    "usuario": "usuário",
    "necessario": "necessário",
    "comentario": "comentário",
    "familia": "família",
    "policia": "polícia",
    "pais": "país",
    "corajoso": "corajoso",
    "coracoes": "corações",
    "emocao": "emoção",
    "emocoes": "emoções",
    "excecao": "exceção",
    "protecao": "proteção",
    "direcao": "direção",
    "corrigicao": "corrigição",
    "traducao": "tradução",
    "gravacao": "gravação",
    "notificacao": "notificação",
    "atualizacao": "atualização",
    "instalacao": "instalação",
    "producao": "produção",
    "reproducao": "reprodução",
    "combinacao": "combinação",
    "explicacao": "explicação",
    "aplicacao": "aplicação",
    "operacao": "operação",
    "avaliacao": "avaliação",
    "edicao": "edição",
    "posicao": "posição",
    "condicao": "condição",
    "descricao": "descrição",
    "inscricao": "inscrição",
    "comunicacao": "comunicação",
    "organizacao": "organização",
    "confirmacao": "confirmação",
    "alteracao": "alteração",
    "criacao": "criação",
    "divisao": "divisão",
    "missao": "missão",
    "sessao": "sessão",
    "pressao": "pressão",
    "expressao": "expressão",
    "confusao": "confusão",
    "ilusao": "ilusão",
    "precisao": "precisão",
    "conclusao": "conclusão",
    "televisao": "televisão",
    "aviao": "avião",
    "coracao": "coração",
    "balao": "balão",
    "cancao": "canção",
    "nacao": "nação",
    "estacao": "estação",
    "praca": "praça",
    "graca": "graça",
    "raca": "raça",
    "caca": "caça",
    "taca": "taça",
    "peca": "peça",
    "poca": "poça",
    "boca": "boca",
    "moca": "moça",
    "louca": "louça",
    "danca": "dança",
    "mudanca": "mudança",
    "esperanca": "esperança",
    "lembranca": "lembrança",
    "seguranca": "segurança",
    "confianca": "confiança",
    "cobranca": "cobrança",
    "doenca": "doença",
    "presenca": "presença",
    "crenca": "crença",
    "sentenca": "sentença",
    "balanca": "balança",
    "alianca": "aliança",
}
# Remove any neutral words accidentally included
for _drop in ("corajoso", "boca", "corrigicao", "pais", "esta", "seria"):
    _PTBR_ACCENTS.pop(_drop, None)

_EN_STOPWORDS = frozenset(
    {
        "the", "and", "you", "are", "how", "what", "where", "when", "who", "why",
        "hello", "hi", "hey", "thanks", "thank", "please", "yes", "not", "is",
        "was", "were", "have", "has", "had", "will", "would", "could", "should",
        "this", "that", "with", "from", "for", "your", "my", "our", "their",
        "doing", "today", "good", "morning", "night", "sorry", "bro", "mate",
        "yeah", "nope", "okay",
    }
)
_PT_CUES = frozenset(
    {
        "que", "com", "para", "pra", "nao", "não", "voce", "você", "tambem",
        "também", "eu", "ele", "ela", "isso", "tudo", "bem", "mais", "muito",
        "agora", "aqui", "foi", "está", "tá", "tô", "bora", "valeu", "fala",
        "beleza", "oi", "ola", "olá", "sim", "sei", "quer", "entao", "então",
    }
)
_WORD_RE = re.compile(r"\b([A-Za-zÀ-ÿ]+)\b")


def _match_case(src: str, repl: str) -> str:
    if len(src) > 1 and src.isupper():
        return repl.upper()
    if src[0].isupper():
        return repl[0].upper() + repl[1:]
    return repl


def normalize_ptbr_accents(text: str, language: str = "auto") -> str:
    """Restore unambiguous PT-BR diacritics while leaving English/foreign text untouched."""
    if not text:
        return text
    lang = (language or "auto").strip().lower()
    if lang not in ("auto", "pt", ""):
        return text

    if lang in ("auto", ""):
        if re.search(r"[à-ÿÀ-Ÿ]", text):
            has_pt_chars = True
        else:
            has_pt_chars = False
        words_low = [m.group(1).lower() for m in _WORD_RE.finditer(text)]
        en_hits = sum(1 for w in words_low if w in _EN_STOPWORDS)
        pt_hits = sum(1 for w in words_low if w in _PT_CUES)
        if en_hits >= 2 and not has_pt_chars and pt_hits < en_hits:
            return text
        if en_hits >= 1 and pt_hits == 0 and not has_pt_chars:
            return text

    def _repl(match: re.Match) -> str:
        tok = match.group(1)
        target = _PTBR_ACCENTS.get(tok.lower())
        if target is None:
            return tok
        return _match_case(tok, target)

    return _WORD_RE.sub(_repl, text)


def _normalize_clone_text(text: str) -> str:
    """Clean whitespace, capitalize start, and ensure ending punctuation for stable OmniVoice onset."""
    s = re.sub(r"\s+", " ", (text or "").strip())
    if not s:
        return s
    if s[0].isalpha() and s[0].islower():
        s = s[0].upper() + s[1:]
    if s[-1] not in ".!?…":
        s = s + "."
    return s


def _has_meaningful_speech(wav_bytes: bytes, min_ms: int = 120) -> bool:
    """Return True if WAV contains at least min_ms of speech-level energy."""
    if not wav_bytes:
        return False
    try:
        arr, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32")
    except Exception:
        return False
    mono = np.mean(arr, axis=1) if arr.ndim > 1 else arr
    if len(mono) < int(sr * (min_ms / 1000.0)):
        return False
    hop = max(1, int(sr * 0.010))
    n_frames = len(mono) // hop
    if n_frames <= 0:
        return False
    framed = mono[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(framed * framed, axis=1))
    peak_rms = float(np.max(rms)) if len(rms) else 0.0
    if peak_rms < 0.015:
        return False
    thresh = max(0.012, peak_rms * 0.12)
    active_ms = int(np.sum(rms >= thresh)) * 10
    return active_ms >= min_ms


def _clean_cloned_wav(wav_bytes: bytes) -> bytes:
    """
    Remove isolated leading reference-bleed blips (<85ms burst followed by >=75ms pause
    with real speech following), apply a 12ms fade-in, and add 160ms pre-roll + 100ms tail silence
    so VB-Cable and Discord noise gates never clip the first syllable.
    """
    if not wav_bytes:
        return wav_bytes
    try:
        arr, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32")
    except Exception:
        return wav_bytes

    mono = np.mean(arr, axis=1) if arr.ndim > 1 else arr
    if len(mono) < int(sr * 0.08):
        return wav_bytes

    hop = max(1, int(sr * 0.010))
    n_frames = len(mono) // hop
    if n_frames >= 12:
        framed = mono[: n_frames * hop].reshape(n_frames, hop)
        rms = np.sqrt(np.mean(framed * framed, axis=1))
        peak_rms = float(np.max(rms)) if len(rms) else 0.0
        thresh = max(0.012, peak_rms * 0.09)
        active = rms >= thresh

        scan_limit = min(n_frames, 35)
        first_on = -1
        for i in range(scan_limit):
            if active[i]:
                first_on = i
                break

        if first_on >= 0:
            burst_end = first_on
            while burst_end < n_frames and active[burst_end]:
                burst_end += 1
            burst_ms = (burst_end - first_on) * 10

            gap_end = burst_end
            while gap_end < n_frames and not active[gap_end]:
                gap_end += 1
            gap_ms = (gap_end - burst_end) * 10
            remaining_ms = (n_frames - gap_end) * 10

            if burst_ms < 85 and gap_ms >= 75 and gap_end < n_frames and remaining_ms >= 120:
                trim_sample = max(0, (gap_end - 1) * hop)
                mono = mono[trim_sample:]
            elif first_on > 2:
                trim_sample = max(0, (first_on - 1) * hop)
                mono = mono[trim_sample:]

    mono = mono.copy()
    fi = min(len(mono), max(1, int(sr * 0.012)))
    if fi > 1:
        mono[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    fo = min(len(mono), max(1, int(sr * 0.018)))
    if fo > 1:
        mono[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)

    pre_roll = np.zeros(int(sr * 0.160), dtype=np.float32)
    tail_pad = np.zeros(int(sr * 0.100), dtype=np.float32)
    cleaned = np.clip(np.concatenate([pre_roll, mono, tail_pad]), -1.0, 1.0)

    out_buf = io.BytesIO()
    sf.write(out_buf, cleaned, int(sr), subtype="PCM_16", format="WAV")
    return out_buf.getvalue()


class VoiceStudioManager:
    """Thread-safe lifecycle & REST client for the local VoiceStudio FastAPI backend."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._log_fh = None
        self.loaded: bool = False
        self.device_name: str = "cuda"
        self._profiles_by_name: Dict[str, str] = {}
        # Never route loopback 127.0.0.1 traffic through system/VPN proxies
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _http(
        self,
        method: str,
        path: str,
        json_body: Optional[dict] = None,
        data_bytes: Optional[bytes] = None,
        headers: Optional[dict] = None,
        timeout: float = 15.0,
    ) -> Tuple[int, bytes]:
        hdrs = dict(headers or {})
        body = data_bytes
        if json_body is not None:
            body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(
            f"{VOICESTUDIO_BASE_URL}{path}",
            data=body,
            headers=hdrs,
            method=method,
        )
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                return int(resp.status), resp.read()
        except urllib.error.HTTPError as he:
            return int(he.code), he.read()

    def cached_profiles(self) -> List[Tuple[str, str]]:
        return sorted(self._profiles_by_name.items(), key=lambda kv: kv[0].lower())

    def is_healthy(self) -> bool:
        try:
            code, _ = self._http("GET", "/health", timeout=1.5)
            return code == 200
        except Exception:
            return False

    def _start_server_locked(self, timeout_s: float = 65.0) -> None:
        if self.is_healthy():
            return
        if not (os.path.isfile(VOICESTUDIO_PYTHON) and os.path.isfile(VOICESTUDIO_MAIN)):
            raise RuntimeError(
                "Backend VoiceStudio não encontrado em voicestudio_backend/. Execute a instalação primeiro."
            )

        os.makedirs(VOICESTUDIO_DATA_DIR, exist_ok=True)
        log_path = os.path.join(VOICESTUDIO_DATA_DIR, "voicestudio_server.log")
        try:
            if self._log_fh is not None:
                self._log_fh.close()
        except Exception:
            pass
        self._log_fh = open(log_path, "w", encoding="utf-8", errors="replace")

        env = os.environ.copy()
        env["OMNIVOICE_DATA_DIR"] = VOICESTUDIO_DATA_DIR
        env["OMNIVOICE_CACHE_DIR"] = VOICESTUDIO_DATA_DIR
        env["OMNIVOICE_PORT"] = str(VOICESTUDIO_PORT)
        env["OMNIVOICE_BIND_HOST"] = "127.0.0.1"
        env["PYTHONUTF8"] = "1"

        self._proc = subprocess.Popen(
            [
                VOICESTUDIO_PYTHON,
                "-m",
                "uvicorn",
                "backend.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(VOICESTUDIO_PORT),
            ],
            cwd=VOICESTUDIO_DIR,
            env=env,
            stdin=subprocess.PIPE,
            stdout=self._log_fh,
            stderr=subprocess.STDOUT,
            creationflags=_CREATION_FLAGS,
        )

        t0 = time.perf_counter()
        while time.perf_counter() - t0 < timeout_s:
            if self._proc.poll() is not None:
                tail = ""
                try:
                    self._log_fh.flush()
                    with open(log_path, "r", encoding="utf-8", errors="replace") as rf:
                        tail = rf.read()[-400:].strip()
                except Exception:
                    pass
                raise RuntimeError(f"VoiceStudio encerrou ({self._proc.returncode}): {tail}")
            if self.is_healthy():
                return
            time.sleep(0.35)

        raise RuntimeError("Timeout aguardando inicialização do servidor VoiceStudio.")

    def _refresh_profiles_locked(self) -> Dict[str, str]:
        code, raw = self._http("GET", "/profiles", timeout=15.0)
        if code != 200:
            raise RuntimeError(f"Erro ao listar perfis VoiceStudio ({code}): {raw.decode('utf-8', 'replace')[:120]}")
        rows = json.loads(raw.decode("utf-8"))
        mapping: Dict[str, str] = {}
        self._profiles_meta: Dict[str, dict] = {}
        if isinstance(rows, list):
            for rec in rows:
                name = str(rec.get("name", "") or "").strip()
                pid = str(rec.get("id", "") or "").strip()
                if name and pid and name not in mapping:
                    mapping[name] = pid
                    self._profiles_meta[name] = rec
        self._profiles_by_name = mapping
        return mapping

    def _create_profile_locked(self, name: str, audio_path: str, ref_text: str = "") -> str:
        transcript = _ensure_ref_transcript(audio_path, ref_text)
        ext = os.path.splitext(audio_path)[1].lower()
        mime = "audio/wav" if ext == ".wav" else "audio/mpeg"
        boundary = f"----VoiceStudioBoundary{int(time.time() * 1000)}"
        parts = []
        for k, v in (
            ("name", name),
            ("kind", "clone"),
            ("language", "pt"),
            ("ref_text", transcript),
        ):
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                    f"{v}\r\n"
                ).encode("utf-8")
            )
        with open(audio_path, "rb") as af:
            file_bytes = af.read()
        fname = os.path.basename(audio_path)
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="ref_audio"; filename="{fname}"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode("utf-8")
            + file_bytes
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)

        code, raw = self._http(
            "POST",
            "/profiles",
            data_bytes=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            timeout=90.0,
        )
        if code not in (200, 201):
            raise RuntimeError(f"Erro ao criar perfil VoiceStudio ({code}): {raw.decode('utf-8', 'replace')[:160]}")
        rec = json.loads(raw.decode("utf-8"))
        pid = str(rec.get("id", "") or "").strip()
        if pid:
            self._profiles_by_name[name] = pid
        return pid

    def _sync_local_voices_locked(self) -> None:
        mapping = self._refresh_profiles_locked()
        ensure_cloned_voices_dir()
        for fname in sorted(os.listdir(CLONED_VOICES_DIR), key=str.lower):
            if os.path.splitext(fname)[1].lower() not in (".wav", ".mp3", ".ogg", ".flac"):
                continue
            full = os.path.join(CLONED_VOICES_DIR, fname)
            if not os.path.isfile(full):
                continue
            vname = os.path.splitext(fname)[0]
            if vname not in mapping:
                try:
                    self._create_profile_locked(vname, full)
                except Exception:
                    pass
            else:
                rec = getattr(self, "_profiles_meta", {}).get(vname, {})
                if not str(rec.get("ref_text", "") or "").strip():
                    try:
                        transcript = _ensure_ref_transcript(full)
                        self._http("PUT", f"/profiles/{mapping[vname]}", json_body={"ref_text": transcript}, timeout=15.0)
                    except Exception:
                        pass

    def ensure_profile_for_audio(self, name: str, audio_path: str, ref_text: str = "") -> str:
        with self._lock:
            self._start_server_locked()
            mapping = self._refresh_profiles_locked()
            if name in mapping:
                return mapping[name]
            return self._create_profile_locked(name, audio_path, ref_text=ref_text)

    def refresh_profile_for_audio(self, name: str, audio_path: str, ref_text: str = "") -> str:
        """Delete existing profile (if any) and recreate it from the updated reference WAV/transcript."""
        with self._lock:
            self._start_server_locked()
            mapping = self._refresh_profiles_locked()
            old_pid = mapping.get(name)
            if old_pid:
                try:
                    self._http("DELETE", f"/profiles/{old_pid}", timeout=15.0)
                except Exception:
                    pass
                self._profiles_by_name.pop(name, None)
            return self._create_profile_locked(name, audio_path, ref_text=ref_text)

    def warmup(self, speaker_wav: Optional[str] = None) -> Dict:
        with self._lock:
            self._start_server_locked()
            self._sync_local_voices_locked()
            self.loaded = True
            return {"ok": True, "device": self.device_name, "profiles": len(self._profiles_by_name)}

    def _resolve_profile_id_locked(self, voice_ref: str) -> str:
        ref = (voice_ref or "").strip()
        mapping = self._refresh_profiles_locked()

        if ref in mapping.values():
            return ref
        if ref in mapping:
            return mapping[ref]

        # If voice_ref is a local audio file path, register it on demand
        if ref and os.path.isfile(ref):
            vname = os.path.splitext(os.path.basename(ref))[0]
            if vname in mapping:
                return mapping[vname]
            return self._create_profile_locked(vname, ref)

        # Try syncing local cloned_voices/ once
        self._sync_local_voices_locked()
        if ref in self._profiles_by_name:
            return self._profiles_by_name[ref]
        if self._profiles_by_name:
            return next(iter(self._profiles_by_name.values()))
        raise ValueError("Importe um áudio ou crie uma voz no VoiceStudio primeiro.")

    def synthesize(
        self,
        text: str,
        speaker_wav: str,
        rate: int = 0,
        stop_event: Optional[threading.Event] = None,
        language: str = "auto",
        num_step: int = 16,
        ptbr_accents: bool = True,
    ) -> bytes:
        if stop_event is not None and stop_event.is_set():
            return b""
        speed = max(0.50, min(2.00, 1.0 + (float(rate) / 100.0)))
        lang = (language or "auto").strip().lower()
        steps = max(8, min(64, int(num_step or 16)))

        with self._lock:
            if stop_event is not None and stop_event.is_set():
                return b""
            self._start_server_locked()
            profile_id = self._resolve_profile_id_locked(speaker_wav)
            if stop_event is not None and stop_event.is_set():
                return b""

            prepared = normalize_ptbr_accents(text, language=lang) if ptbr_accents else text
            clean_text = _normalize_clone_text(prepared)
            base_payload: Dict = {
                "model": "omnivoice",
                "input": clean_text,
                "voice": profile_id,
                "speed": round(speed, 3),
                "num_step": steps,
                "response_format": "wav",
            }
            if lang and lang != "auto":
                base_payload["language"] = lang

            def _request_speech(payload: Dict) -> Tuple[int, bytes]:
                last_code, last_raw = 500, b""
                for attempt in range(6):
                    if stop_event is not None and stop_event.is_set():
                        return 0, b""
                    last_code, last_raw = self._http("POST", "/v1/audio/speech", json_body=payload, timeout=600.0)
                    if last_code == 429 and attempt < 5:
                        time.sleep(1.5)
                        continue
                    break
                return last_code, last_raw

            code, raw = _request_speech(base_payload)
            if code == 0:
                return b""
            if code == 403 and b"model_licence_required" in raw:
                raise ModelLicenseRequiredError("Aceite os termos do modelo OmniVoice (VoiceStudio) para sintetizar.")
            if code != 200:
                raise RuntimeError(f"VoiceStudio ({code}): {raw.decode('utf-8', 'replace')[:160]}")

            # Single-word / very short phrase stability retry if output has insufficient speech energy
            stripped = clean_text.strip(" .!?…")
            is_short = len(stripped) <= 12 or len(stripped.split()) <= 1
            if is_short and not _has_meaningful_speech(raw, min_ms=120) and (stop_event is None or not stop_event.is_set()):
                retry_payload = dict(base_payload)
                retry_payload["num_step"] = max(20, steps)
                retry_payload["speed"] = 0.90
                r_code, r_raw = _request_speech(retry_payload)
                if r_code == 200 and _has_meaningful_speech(r_raw, min_ms=80):
                    raw = r_raw

            self.loaded = True
            return _clean_cloned_wav(raw)

    def get_license_status(self, repo_id: Optional[str] = None) -> Dict:
        repos = (repo_id,) if repo_id else OMNIVOICE_LICENSE_REPOS
        with self._lock:
            self._start_server_locked()
            last_st: Dict = {}
            for rid in repos:
                code, raw = self._http("GET", f"/models/licenses/acceptance/{rid}", timeout=15.0)
                if code != 200:
                    raise RuntimeError(f"Erro ao consultar licença ({code}): {raw.decode('utf-8', 'replace')[:120]}")
                st = json.loads(raw.decode("utf-8"))
                last_st = st
                if st.get("state") not in ("accepted", "not_required"):
                    return st
            return last_st

    def accept_license(self, repo_id: Optional[str] = None) -> Dict:
        repos = (repo_id,) if repo_id else OMNIVOICE_LICENSE_REPOS
        with self._lock:
            self._start_server_locked()
            last_st: Dict = {}
            for rid in repos:
                code, raw = self._http("GET", f"/models/licenses/acceptance/{rid}", timeout=15.0)
                if code != 200:
                    raise RuntimeError(f"Erro ao consultar licença ({code}): {raw.decode('utf-8', 'replace')[:120]}")
                st = json.loads(raw.decode("utf-8"))
                if st.get("state") in ("accepted", "not_required"):
                    last_st = st
                    continue
                fp = str(st.get("fingerprint", "") or "")
                p_code, p_raw = self._http(
                    "POST",
                    "/models/licenses/accept",
                    json_body={"repo_id": rid, "fingerprint": fp, "accepted": True},
                    timeout=15.0,
                )
                if p_code != 200:
                    raise RuntimeError(f"Erro ao aceitar licença ({p_code}): {p_raw.decode('utf-8', 'replace')[:140]}")
                last_st = json.loads(p_raw.decode("utf-8"))
            return last_st

    def delete_profile(self, name: str = "", profile_id: str = "") -> bool:
        """Delete a profile from local cache and (when running) from VoiceStudio server."""
        removed = False
        name_l = (name or "").strip().lower()
        pid_target = (profile_id or "").strip()

        with self._lock:
            target_names = []
            target_pids = []
            for k, v in list(self._profiles_by_name.items()):
                if (name_l and k.lower() == name_l) or (pid_target and v == pid_target):
                    target_names.append(k)
                    if v:
                        target_pids.append(v)

            if self.loaded or self.is_healthy():
                if not target_pids:
                    try:
                        refreshed = self._refresh_profiles_locked()
                        for k, v in refreshed.items():
                            if (name_l and k.lower() == name_l) or (pid_target and v == pid_target):
                                if k not in target_names:
                                    target_names.append(k)
                                if v and v not in target_pids:
                                    target_pids.append(v)
                    except Exception:
                        pass

                pids_to_delete = list(target_pids)
                if pid_target and not os.path.isfile(pid_target) and pid_target not in pids_to_delete:
                    pids_to_delete.append(pid_target)

                for pid in pids_to_delete:
                    try:
                        code, _ = self._http("DELETE", f"/profiles/{pid}", timeout=15.0)
                        if code in (200, 204):
                            removed = True
                    except Exception:
                        pass

            meta = getattr(self, "_profiles_meta", None)
            for k in target_names:
                if self._profiles_by_name.pop(k, None) is not None:
                    removed = True
                if isinstance(meta, dict):
                    meta.pop(k, None)

        return removed

    def shutdown(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self.loaded = False
            if proc is not None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.close()
                except Exception:
                    pass
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=3.0)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
            if self._log_fh is not None:
                try:
                    self._log_fh.close()
                except Exception:
                    pass
                self._log_fh = None


_CLIENT = VoiceStudioManager()


def is_voice_clone_loaded() -> bool:
    return _CLIENT.loaded


def warmup_voice_clone_worker(speaker_wav: Optional[str] = None) -> Dict:
    return _CLIENT.warmup(speaker_wav=speaker_wav)


def synthesize_cloned_voice(
    text: str,
    speaker_wav: str,
    rate: int = 0,
    stop_event: Optional[threading.Event] = None,
    language: str = "auto",
    num_step: int = 16,
    ptbr_accents: bool = True,
) -> bytes:
    return _CLIENT.synthesize(
        text=text,
        speaker_wav=speaker_wav,
        rate=rate,
        stop_event=stop_event,
        language=language,
        num_step=num_step,
        ptbr_accents=ptbr_accents,
    )


def shutdown_voice_clone_worker() -> None:
    _CLIENT.shutdown()


def get_voicestudio_license_status() -> Dict:
    return _CLIENT.get_license_status()


def accept_voicestudio_license() -> Dict:
    return _CLIENT.accept_license()


def delete_cloned_voice(name: str = "", path_or_id: str = "") -> bool:
    """Remove a cloned voice's local audio file (+ .txt sidecar) and VoiceStudio profile."""
    ensure_cloned_voices_dir()
    base_dir = os.path.abspath(CLONED_VOICES_DIR)
    removed_local = False
    clean_name = (name or "").strip()
    clean_ref = (path_or_id or "").strip()

    def _is_inside(candidate: str) -> bool:
        try:
            return os.path.commonpath([base_dir, os.path.abspath(candidate)]) == base_dir
        except ValueError:
            return False

    target_file: Optional[str] = None
    if clean_ref and os.path.isfile(clean_ref) and _is_inside(clean_ref):
        target_file = os.path.abspath(clean_ref)
    else:
        needles = {x.lower() for x in (clean_name, clean_ref) if x}
        for fname in os.listdir(base_dir):
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".wav", ".mp3", ".ogg", ".flac"):
                continue
            stem = os.path.splitext(fname)[0]
            if stem.lower() in needles or fname.lower() in needles:
                candidate = os.path.join(base_dir, fname)
                if os.path.isfile(candidate) and _is_inside(candidate):
                    target_file = candidate
                    if not clean_name:
                        clean_name = stem
                    break

    if target_file:
        if not clean_name:
            clean_name = os.path.splitext(os.path.basename(target_file))[0]
        try:
            os.remove(target_file)
            removed_local = True
        except OSError:
            pass
        sidecar = os.path.splitext(target_file)[0] + ".txt"
        if os.path.isfile(sidecar) and _is_inside(sidecar):
            try:
                os.remove(sidecar)
            except OSError:
                pass

    sample_dir = _sample_dir_for(clean_name) if clean_name else ""
    if sample_dir and os.path.isdir(sample_dir) and _is_inside(sample_dir):
        shutil.rmtree(sample_dir, ignore_errors=True)

    profile_id = clean_ref if (clean_ref and not os.path.isfile(clean_ref) and not os.sep in clean_ref) else ""
    removed_profile = _CLIENT.delete_profile(name=clean_name, profile_id=profile_id)
    return removed_local or removed_profile
