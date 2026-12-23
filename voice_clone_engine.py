"""
Managed headless VoiceStudio (voicestudio.sh / OmniVoice) client & voice-profile manager.
Automatically starts/stops the local VoiceStudio FastAPI backend in `voicestudio_backend/`
and syncs `cloned_voices/` into VoiceStudio voice profiles.
"""

import asyncio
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
    ) -> bytes:
        if stop_event is not None and stop_event.is_set():
            return b""
        speed = max(0.50, min(2.00, 1.0 + (float(rate) / 100.0)))

        with self._lock:
            if stop_event is not None and stop_event.is_set():
                return b""
            self._start_server_locked()
            profile_id = self._resolve_profile_id_locked(speaker_wav)
            if stop_event is not None and stop_event.is_set():
                return b""

            payload = {
                "model": "omnivoice",
                "input": text,
                "voice": profile_id,
                "language": "pt",
                "speed": round(speed, 3),
                "response_format": "wav",
            }
            for attempt in range(6):
                if stop_event is not None and stop_event.is_set():
                    return b""
                code, raw = self._http("POST", "/v1/audio/speech", json_body=payload, timeout=600.0)
                if code == 429 and attempt < 5:
                    time.sleep(1.5)
                    continue
                break
            if code == 403 and b"model_licence_required" in raw:
                raise ModelLicenseRequiredError("Aceite os termos do modelo OmniVoice (VoiceStudio) para sintetizar.")
            if code != 200:
                raise RuntimeError(f"VoiceStudio ({code}): {raw.decode('utf-8', 'replace')[:160]}")
            self.loaded = True
            return raw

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
) -> bytes:
    return _CLIENT.synthesize(text=text, speaker_wav=speaker_wav, rate=rate, stop_event=stop_event)


def shutdown_voice_clone_worker() -> None:
    _CLIENT.shutdown()


def get_voicestudio_license_status() -> Dict:
    return _CLIENT.get_license_status()


def accept_voicestudio_license() -> Dict:
    return _CLIENT.accept_license()
