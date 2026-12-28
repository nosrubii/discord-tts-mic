import asyncio
import hashlib
import io
import os
import subprocess
import tempfile
import threading
from collections import OrderedDict
from typing import Dict, List, Optional, Tuple

import aiohttp
import edge_tts
import numpy as np
import soundfile as sf

from audio_engine import decode_audio_bytes
from config_store import CACHE_DIR, KOKORO_DIR
from voice_clone_engine import list_cloned_voices, synthesize_cloned_voice


ENGINES = [
    ("Edge TTS (Grátis)", "edge"),
    ("Kokoro TTS (Local IA)", "kokoro"),
    ("VoiceStudio (Local GPU)", "clone"),
    ("Windows Offline (Local)", "offline"),
    ("OpenAI TTS (API)", "openai"),
    ("ElevenLabs (API)", "elevenlabs"),
]

KOKORO_VOICES = [
    ("Alex (Masculina BR)", "pm_alex"),
    ("Dora (Feminina BR)", "pf_dora"),
    ("Santa (Masculina Grave BR)", "pm_santa"),
    ("Alex + Santa (Mix Masculina BR)", "blend:pm_alex:0.65+pm_santa:0.35"),
    ("Dora + Heart (Mix Feminina BR)", "blend:pf_dora:0.75+af_heart:0.25"),
]

KOKORO_MODEL_PATH = os.path.join(KOKORO_DIR, "kokoro-v1.0.onnx")
KOKORO_VOICES_PATH = os.path.join(KOKORO_DIR, "voices-v1.0.bin")

_KOKORO_LOCK = threading.Lock()
_KOKORO_INSTANCE = None

EDGE_VOICES = [
    ("Francisca (Feminina BR)", "pt-BR-FranciscaNeural"),
    ("Antonio (Masculina BR)", "pt-BR-AntonioNeural"),
    ("Emma (Feminina Multilíngue)", "en-US-EmmaMultilingualNeural"),
    ("Ava (Feminina Multilíngue)", "en-US-AvaMultilingualNeural"),
    ("Andrew (Masculina Multilíngue)", "en-US-AndrewMultilingualNeural"),
    ("Brian (Masculina Multilíngue)", "en-US-BrianMultilingualNeural"),
    ("Raquel (Feminina PT)", "pt-PT-RaquelNeural"),
    ("Duarte (Masculina PT)", "pt-PT-DuarteNeural"),
]

OPENAI_VOICES = [
    ("Coral (Natural)", "coral"),
    ("Nova (Feminina)", "nova"),
    ("Shimmer (Feminina)", "shimmer"),
    ("Alloy (Neutra)", "alloy"),
    ("Ash (Masculina)", "ash"),
    ("Echo (Masculina)", "echo"),
    ("Onyx (Grave)", "onyx"),
    ("Sage (Calma)", "sage"),
    ("Fable (Expressiva)", "fable"),
]

OPENAI_MODELS = [
    "gpt-4o-mini-tts",
    "tts-1",
    "tts-1-hd",
]


class TTSCache:
    """Two-tier (RAM + Disk) cache for instant 0ms playback of quick and repeated phrases."""

    def __init__(self, cache_dir: str = CACHE_DIR, max_ram_items: int = 40):
        self.cache_dir = cache_dir
        self.max_ram_items = max_ram_items
        self._ram: OrderedDict[str, Tuple[np.ndarray, int]] = OrderedDict()
        os.makedirs(self.cache_dir, exist_ok=True)

    @staticmethod
    def make_key(engine: str, voice: str, rate: int, pitch: int, text: str) -> str:
        raw = f"{engine}|{voice}|{rate}|{pitch}|{text}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:24]

    def get(self, key: str) -> Optional[Tuple[np.ndarray, int]]:
        if key in self._ram:
            self._ram.move_to_end(key)
            return self._ram[key]

        for ext in (".mp3", ".wav"):
            path = os.path.join(self.cache_dir, key + ext)
            if os.path.exists(path):
                try:
                    with open(path, "rb") as f:
                        audio = decode_audio_bytes(f.read())
                    self._put_ram(key, audio)
                    return audio
                except Exception:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
        return None

    def put(self, key: str, raw_bytes: bytes, ext: str = ".mp3") -> Tuple[np.ndarray, int]:
        audio = decode_audio_bytes(raw_bytes)
        self._put_ram(key, audio)
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            path = os.path.join(self.cache_dir, key + ext)
            with open(path, "wb") as f:
                f.write(raw_bytes)
        except Exception:
            pass
        return audio

    def _put_ram(self, key: str, audio: Tuple[np.ndarray, int]) -> None:
        self._ram[key] = audio
        self._ram.move_to_end(key)
        while len(self._ram) > self.max_ram_items:
            self._ram.popitem(last=False)

    def clear(self) -> int:
        self._ram.clear()
        removed = 0
        if os.path.isdir(self.cache_dir):
            for fname in os.listdir(self.cache_dir):
                fpath = os.path.join(self.cache_dir, fname)
                if os.path.isfile(fpath):
                    try:
                        os.remove(fpath)
                        removed += 1
                    except OSError:
                        pass
        return removed

    def stats(self) -> Tuple[int, float]:
        count = 0
        size = 0
        if os.path.isdir(self.cache_dir):
            for fname in os.listdir(self.cache_dir):
                fpath = os.path.join(self.cache_dir, fname)
                if os.path.isfile(fpath):
                    count += 1
                    size += os.path.getsize(fpath)
        return count, size / (1024 * 1024)


async def synthesize_edge(
    text: str,
    voice: str,
    rate: int,
    pitch: int,
    stop_event: threading.Event,
) -> bytes:
    rate_str = f"{rate:+d}%"
    pitch_str = f"{pitch:+d}Hz"
    last_err = None
    for _ in range(2):
        try:
            communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate_str, pitch=pitch_str)
            buf = bytearray()
            async for chunk in communicate.stream():
                if stop_event.is_set():
                    return b""
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])
            if buf:
                return bytes(buf)
        except Exception as exc:
            last_err = exc
            if stop_event.is_set():
                return b""
            await asyncio.sleep(0.25)
    if last_err:
        raise last_err
    raise RuntimeError("Edge TTS não retornou áudio.")


async def synthesize_openai(
    text: str,
    api_key: str,
    voice: str,
    model: str,
    rate: int,
) -> bytes:
    if not api_key.strip():
        raise ValueError("Configure sua chave API da OpenAI em ⚙️ APIs.")
    speed = max(0.5, min(2.0, 1.0 + (rate / 100.0)))
    url = "https://api.openai.com/v1/audio/speech"
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model or "gpt-4o-mini-tts",
        "voice": voice or "coral",
        "input": text,
        "speed": round(speed, 2),
        "response_format": "mp3",
    }
    timeout = aiohttp.ClientTimeout(total=25)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, headers=headers, json=payload) as resp:
            if resp.status != 200:
                detail = (await resp.text())[:160]
                raise RuntimeError(f"OpenAI ({resp.status}): {detail}")
            return await resp.read()


async def synthesize_elevenlabs(
    text: str,
    api_key: str,
    voice_id: str,
    model_id: str,
) -> bytes:
    if not api_key.strip():
        raise ValueError("Configure sua chave API do ElevenLabs em ⚙️ APIs.")
    if not voice_id.strip():
        raise ValueError("Configure um Voice ID do ElevenLabs em ⚙️ APIs.")
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id.strip()}"
    headers = {
        "xi-api-key": api_key.strip(),
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    payload = {
        "text": text,
        "model_id": model_id or "eleven_multilingual_v2",
    }
    timeout = aiohttp.ClientTimeout(total=25)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, headers=headers, json=payload) as resp:
            if resp.status != 200:
                detail = (await resp.text())[:160]
                raise RuntimeError(f"ElevenLabs ({resp.status}): {detail}")
            return await resp.read()


async def fetch_elevenlabs_voices(api_key: str) -> List[Tuple[str, str]]:
    """Return list of (display_name, voice_id) from the user's ElevenLabs account."""
    if not api_key.strip():
        raise ValueError("Informe a chave API do ElevenLabs primeiro.")
    url = "https://api.elevenlabs.io/v1/voices"
    headers = {"xi-api-key": api_key.strip()}
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers) as resp:
            if resp.status != 200:
                detail = (await resp.text())[:140]
                raise RuntimeError(f"Erro ElevenLabs ({resp.status}): {detail}")
            data = await resp.json()
            voices = []
            for v in data.get("voices", []):
                name = v.get("name", "Sem nome")
                vid = v.get("voice_id", "")
                cat = v.get("category", "")
                label = f"{name} ({cat})" if cat else name
                if vid:
                    voices.append((label, vid))
            return voices


async def fetch_elevenlabs_subscription(api_key: str) -> Dict[str, object]:
    """Return ElevenLabs subscription quota info for the given API key."""
    if not api_key.strip():
        raise ValueError("Informe a chave API do ElevenLabs primeiro.")
    url = "https://api.elevenlabs.io/v1/user/subscription"
    headers = {"xi-api-key": api_key.strip()}
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers) as resp:
            if resp.status != 200:
                detail = (await resp.text())[:140]
                raise RuntimeError(f"Erro ElevenLabs ({resp.status}): {detail}")
            data = await resp.json()
            used = int(data.get("character_count", 0) or 0)
            limit = int(data.get("character_limit", 0) or 0)
            return {
                "used": used,
                "limit": limit,
                "remaining": max(0, limit - used),
                "tier": str(data.get("tier", "") or ""),
                "next_reset_unix": int(data.get("next_character_count_reset_unix", 0) or 0),
            }


def kokoro_is_available() -> bool:
    return os.path.isfile(KOKORO_MODEL_PATH) and os.path.isfile(KOKORO_VOICES_PATH)


def _get_kokoro_instance():
    global _KOKORO_INSTANCE
    with _KOKORO_LOCK:
        if _KOKORO_INSTANCE is None:
            if not kokoro_is_available():
                raise RuntimeError(
                    "Modelos do Kokoro não encontrados em models/kokoro/ (kokoro-v1.0.onnx e voices-v1.0.bin)."
                )
            from kokoro_onnx import Kokoro

            _KOKORO_INSTANCE = Kokoro(KOKORO_MODEL_PATH, KOKORO_VOICES_PATH)
        return _KOKORO_INSTANCE


def synthesize_kokoro(text: str, voice_spec: str, rate: int) -> bytes:
    """Synthesize Brazilian Portuguese speech locally via Kokoro ONNX and return WAV bytes."""
    kokoro = _get_kokoro_instance()
    speed = max(0.5, min(2.0, 1.0 + (rate / 100.0)))

    if voice_spec.startswith("blend:"):
        parts = voice_spec[6:].split("+")
        blended = None
        for part in parts:
            vname, weight_s = part.split(":")
            w = float(weight_s)
            style = kokoro.get_voice_style(vname)
            blended = style * w if blended is None else blended + (style * w)
        voice_arg = blended.astype(np.float32)
    else:
        voice_arg = voice_spec or "pm_alex"

    samples, sr = kokoro.create(text, voice=voice_arg, speed=speed, lang="pt-br")
    buf = io.BytesIO()
    sf.write(buf, np.asarray(samples, dtype=np.float32), int(sr), format="WAV")
    return buf.getvalue()


def synthesize_windows_offline(text: str, rate: int) -> bytes:
    """Offline fallback using built-in Windows SAPI (System.Speech) -> WAV bytes."""
    sapi_rate = max(-10, min(10, int(round(rate / 10.0))))
    with tempfile.TemporaryDirectory(prefix="discord_tts_") as tmpdir:
        txt_path = os.path.join(tmpdir, "input.txt")
        wav_path = os.path.join(tmpdir, "output.wav")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(text)

        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$pt = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'pt*' } | Select-Object -First 1; "
            "if ($pt) { $s.SelectVoice($pt.VoiceInfo.Name) }; "
            f"$s.Rate = {sapi_rate}; "
            f"$t = [System.IO.File]::ReadAllText('{txt_path}', [System.Text.Encoding]::UTF8); "
            f"$s.SetOutputToWaveFile('{wav_path}'); "
            "$s.Speak($t); "
            "$s.Dispose();"
        )

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=creation_flags,
        )
        if proc.returncode != 0 or not os.path.exists(wav_path):
            err = (proc.stderr or proc.stdout or "Falha no Windows SAPI").strip()
            raise RuntimeError(f"Offline TTS: {err[:120]}")

        with open(wav_path, "rb") as f:
            data = f.read()
        if not data:
            raise RuntimeError("Windows SAPI gerou arquivo vazio.")
        return data


def resolve_cloned_voice_path(voice_ref: str) -> str:
    """Resolve a cloned voice display name or file path inside cloned_voices/."""
    ref = (voice_ref or "").strip()
    if ref and os.path.isfile(ref):
        return ref
    voices = list_cloned_voices()
    for name, path in voices:
        if name == ref or os.path.basename(path) == ref:
            return path
    return voices[0][1] if voices else ""


async def synthesize_speech(
    text: str,
    config: Dict,
    cache: TTSCache,
    stop_event: threading.Event,
    use_cache: bool = True,
) -> Tuple[np.ndarray, int, str, bool]:
    """
    Synthesize text using the selected engine (with optional cache and offline fallback).
    Returns: (audio_ndarray, sample_rate, engine_used, from_cache)
    """
    engine = config.get("engine", "edge")
    rate = int(config.get("rate", 5))
    pitch = int(config.get("pitch", 0))

    if engine == "edge":
        voice_id = config.get("voice", EDGE_VOICES[0][1])
    elif engine == "kokoro":
        voice_id = config.get("kokoro_voice", KOKORO_VOICES[0][1])
    elif engine == "clone":
        speaker_ref = resolve_cloned_voice_path(config.get("clone_voice", ""))
        if not speaker_ref:
            raise ValueError("Importe um áudio ou clique em 'Clonar p/ VoiceStudio' primeiro.")
        mtime = int(os.path.getmtime(speaker_ref)) if os.path.isfile(speaker_ref) else 0
        c_lang = str(config.get("clone_language") or "auto").strip().lower()
        c_steps = max(8, min(64, int(config.get("clone_num_steps") or 16)))
        c_acc = int(bool(config.get("clone_ptbr_accents", True)))
        voice_id = f"vs1:{os.path.basename(speaker_ref)}:{mtime}:{c_lang}:{c_steps}:{c_acc}"
    elif engine == "openai":
        voice_id = f"{config.get('openai_model', 'gpt-4o-mini-tts')}:{config.get('openai_voice', 'coral')}"
    elif engine == "elevenlabs":
        voice_id = f"{config.get('elevenlabs_model', 'eleven_multilingual_v2')}:{config.get('elevenlabs_voice_id', '')}"
    else:
        voice_id = "windows-sapi"

    cache_key = cache.make_key(engine, voice_id, rate, pitch, text)
    if use_cache:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached[0], cached[1], engine, True

    async def _run_engine(eng: str) -> Tuple[bytes, str]:
        if eng == "edge":
            raw = await synthesize_edge(text, config.get("voice", EDGE_VOICES[0][1]), rate, pitch, stop_event)
            return raw, ".mp3"
        elif eng == "kokoro":
            raw = await asyncio.to_thread(
                synthesize_kokoro, text, config.get("kokoro_voice", KOKORO_VOICES[0][1]), rate
            )
            return raw, ".wav"
        elif eng == "clone":
            speaker_ref = resolve_cloned_voice_path(config.get("clone_voice", ""))
            if not speaker_ref:
                raise ValueError("Importe um áudio ou clique em 'Clonar p/ VoiceStudio' primeiro.")
            c_lang = str(config.get("clone_language") or "auto").strip().lower()
            c_steps = max(8, min(64, int(config.get("clone_num_steps") or 16)))
            c_acc = bool(config.get("clone_ptbr_accents", True))
            raw = await asyncio.to_thread(
                synthesize_cloned_voice,
                text,
                speaker_ref,
                rate,
                stop_event,
                c_lang,
                c_steps,
                c_acc,
            )
            return raw, ".wav"
        elif eng == "openai":
            raw = await synthesize_openai(
                text,
                config.get("openai_api_key", ""),
                config.get("openai_voice", "coral"),
                config.get("openai_model", "gpt-4o-mini-tts"),
                rate,
            )
            return raw, ".mp3"
        elif eng == "elevenlabs":
            raw = await synthesize_elevenlabs(
                text,
                config.get("elevenlabs_api_key", ""),
                config.get("elevenlabs_voice_id", ""),
                config.get("elevenlabs_model", "eleven_multilingual_v2"),
            )
            return raw, ".mp3"
        else:
            raw = await asyncio.to_thread(synthesize_windows_offline, text, rate)
            return raw, ".wav"

    try:
        raw_bytes, ext = await _run_engine(engine)
        if stop_event.is_set() or not raw_bytes:
            return np.zeros(0, dtype=np.float32), 24000, engine, False
        if use_cache:
            data, sr = cache.put(cache_key, raw_bytes, ext=ext)
        else:
            data, sr = decode_audio_bytes(raw_bytes)
        return data, sr, engine, False
    except Exception as primary_err:
        if engine not in ("offline", "kokoro", "clone") and config.get("offline_fallback", True) and not stop_event.is_set():
            if kokoro_is_available():
                try:
                    raw_bytes = await asyncio.to_thread(
                        synthesize_kokoro, text, config.get("kokoro_voice", KOKORO_VOICES[0][1]), rate
                    )
                    data, sr = decode_audio_bytes(raw_bytes)
                    return data, sr, "kokoro-fallback", False
                except Exception:
                    pass
            try:
                raw_bytes = await asyncio.to_thread(synthesize_windows_offline, text, rate)
                data, sr = decode_audio_bytes(raw_bytes)
                return data, sr, "offline-fallback", False
            except Exception:
                pass
        raise primary_err
