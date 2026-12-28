import asyncio
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

import aiohttp
import numpy as np
import soundfile as sf

from audio_engine import decode_audio_bytes, resample_audio
from config_store import BASE_DIR, CLONED_VOICES_DIR, SOUNDS_DIR, VOICESTUDIO_DIR


SONG_CACHE_DIR = os.path.join(BASE_DIR, ".song_cache")
STEMS_CACHE_DIR = os.path.join(BASE_DIR, "models", "stems_cache")
STEMS_CACHE_MAX_ENTRIES = 20
VOICESTUDIO_PYTHON = os.path.join(VOICESTUDIO_DIR, ".venv", "Scripts", "python.exe")
SEED_VC_DIR = os.path.join(BASE_DIR, "seed_vc_backend")
SEED_VC_INFERENCE = os.path.join(SEED_VC_DIR, "inference.py")

SUPPORTED_MEDIA_EXTS = (
    ".mp3",
    ".wav",
    ".ogg",
    ".flac",
    ".m4a",
    ".aac",
    ".mp4",
    ".mkv",
    ".webm",
    ".mov",
    ".avi",
)

SING_MODES = [
    ("Cover Neural Local (Seed-VC + Demucs — Grátis)", "seed_vc"),
    ("Cover Neural (ElevenLabs STS — API)", "elevenlabs_sts"),
]

_CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

_RUNTIME_CACHE_LOCK = threading.Lock()
_RUNTIME_CACHE: Optional[Tuple[float, Dict[str, bool]]] = None


def _find_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", f"{name}.exe"),
        os.path.join(os.environ.get("APPDATA", ""), "Python", "Python314", "Scripts", f"{name}.exe"),
        os.path.join(os.environ.get("APPDATA", ""), "Python", "Python313", "Scripts", f"{name}.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return ""


def _run_subprocess_hidden(
    cmd: List[str],
    timeout: int = 120,
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=cwd,
        env=env,
        creationflags=_CREATION_FLAGS,
    )


def _is_url(source: str) -> bool:
    low = (source or "").strip().lower()
    return low.startswith("http://") or low.startswith("https://")


def _is_spotify_url(source: str) -> bool:
    low = (source or "").strip().lower()
    return "open.spotify.com/" in low or low.startswith("spotify:")


_STREAMING_HOSTS = (
    "youtube.com",
    "youtu.be",
    "music.youtube.com",
    "spotify.com",
    "soundcloud.com",
    "tiktok.com",
    "instagram.com",
    "twitch.tv",
    "vimeo.com",
)


def _is_streaming_page_url(url: str) -> bool:
    u = (url or "").strip().lower()
    return any(h in u for h in _STREAMING_HOSTS)


def _extract_error_line(text: str, fallback: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    for ln in reversed(lines):
        if ln.startswith("ERROR:"):
            return ln[:180]
    return lines[-1][:180] if lines else fallback


def resolve_song_inputs(file_path: str, dir_path: str, link_url: str, last_edited: str = "") -> str:
    """Select the active song source across the dedicated File, Directory, and Link fields."""
    f_val = (file_path or "").strip().strip('"')
    d_val = (dir_path or "").strip().strip('"')
    l_val = (link_url or "").strip().strip('"')
    order_map = {
        "file": [f_val, d_val, l_val],
        "dir": [d_val, f_val, l_val],
        "link": [l_val, f_val, d_val],
    }
    for cand in order_map.get(last_edited, [f_val, d_val, l_val]):
        if cand:
            return cand
    return ""


def resolve_target_voice_path(voice_ref: str) -> str:
    """Resolve a cloned voice display name, filename, or absolute path inside cloned_voices/."""
    ref = (voice_ref or "").strip().strip('"')
    if ref and os.path.isfile(ref):
        return os.path.abspath(ref)
    if os.path.isdir(CLONED_VOICES_DIR):
        needle = ref.lower()
        files = sorted(
            fn
            for fn in os.listdir(CLONED_VOICES_DIR)
            if os.path.splitext(fn)[1].lower() in (".wav", ".mp3", ".ogg", ".flac")
        )
        if needle:
            for fn in files:
                full = os.path.join(CLONED_VOICES_DIR, fn)
                if os.path.isfile(full) and (
                    fn.lower() == needle or os.path.splitext(fn)[0].lower() == needle
                ):
                    return full
        if files:
            return os.path.join(CLONED_VOICES_DIR, files[0])
    return ""


def get_song_runtime_status(force_refresh: bool = False) -> Dict[str, bool]:
    """Return readiness flags for local Demucs + Seed-VC neural cover runtime."""
    global _RUNTIME_CACHE
    now = time.monotonic()
    with _RUNTIME_CACHE_LOCK:
        if not force_refresh and _RUNTIME_CACHE is not None and (now - _RUNTIME_CACHE[0]) < 30.0:
            return dict(_RUNTIME_CACHE[1])

    status = {
        "demucs_ready": False,
        "seed_vc_ready": False,
        "cuda_available": False,
    }
    if os.path.isfile(VOICESTUDIO_PYTHON):
        probe_code = (
            "import json, importlib.util as u; "
            "cuda=False\n"
            "try:\n import torch; cuda=bool(torch.cuda.is_available())\n"
            "except Exception: pass\n"
            "dem=bool(u.find_spec('demucs'))\n"
            "svc=bool(u.find_spec('librosa') and u.find_spec('munch') and u.find_spec('transformers') and u.find_spec('torchaudio'))\n"
            "print(json.dumps({'demucs': dem, 'svc_deps': svc, 'cuda': cuda}))"
        )
        try:
            proc = _run_subprocess_hidden([VOICESTUDIO_PYTHON, "-c", probe_code], timeout=15)
            if proc.returncode == 0 and proc.stdout.strip():
                info = json.loads(proc.stdout.strip().splitlines()[-1])
                status["demucs_ready"] = bool(info.get("demucs"))
                status["cuda_available"] = bool(info.get("cuda"))
                status["seed_vc_ready"] = bool(info.get("svc_deps")) and os.path.isfile(SEED_VC_INFERENCE)
        except Exception:
            pass

    with _RUNTIME_CACHE_LOCK:
        _RUNTIME_CACHE = (now, dict(status))
    return status


# =============================================================================
# STAGE 1: PROBE & ACQUIRE AUDIO
# =============================================================================
async def _fetch_spotify_metadata(url: str) -> Tuple[str, str]:
    oembed_url = f"https://open.spotify.com/oembed?url={quote(url.strip(), safe='')}"
    timeout = aiohttp.ClientTimeout(total=10)
    title = ""
    author = ""
    async with aiohttp.ClientSession(timeout=timeout) as session:
        try:
            async with session.get(oembed_url) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    title = str(data.get("title", "") or "").strip()
                    author = str(data.get("author_name", "") or "").strip()
        except Exception:
            pass
        if not title:
            try:
                async with session.get(url.strip(), headers={"User-Agent": "Mozilla/5.0"}) as resp:
                    if resp.status == 200:
                        html = await resp.text()
                        m = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
                        if m:
                            raw_t = re.sub(r"\s*\|\s*Spotify.*$", "", m.group(1), flags=re.IGNORECASE).strip()
                            raw_t = re.sub(r"\s*-\s*song and lyrics by\s*", " - ", raw_t, flags=re.IGNORECASE)
                            title = raw_t
            except Exception:
                pass
    if not title:
        raise RuntimeError("Não foi possível ler os dados dessa faixa do Spotify.")
    query = f"{title} {author}".strip()
    return f"ytsearch1:{query} audio", title[:80]


async def _download_direct_url(url: str, dst_path: str) -> None:
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Erro ao baixar link (HTTP {resp.status}).")
            with open(dst_path, "wb") as f:
                while True:
                    chunk = await resp.content.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)


def probe_song_media(source: str) -> Dict:
    """Return title, author, duration_sec, thumbnail and source_type for a URL or local file."""
    src = (source or "").strip().strip('"')
    if not src:
        raise ValueError("Informe uma URL ou caminho de arquivo.")

    if _is_url(src):
        ytdlp = _find_tool("yt-dlp")
        if not ytdlp:
            raise RuntimeError("yt-dlp não encontrado para reconhecer este link.")
        common = [ytdlp, "--ignore-config", "--no-playlist", "--no-warnings", "--dump-single-json", "--no-download"]
        proc = _run_subprocess_hidden([*common, src], timeout=25)
        if (proc.returncode != 0 or not proc.stdout.strip()) and _find_tool("node"):
            proc = _run_subprocess_hidden(
                [*common, "--js-runtimes", "node", "--remote-components", "ejs:github", src],
                timeout=30,
            )
        if proc.returncode != 0 or not proc.stdout.strip():
            err = _extract_error_line(proc.stderr or proc.stdout, "Não foi possível reconhecer o link.")
            raise RuntimeError(err)
        meta = json.loads(proc.stdout.strip().splitlines()[-1])
        return {
            "title": str(meta.get("title") or "Música").strip()[:120],
            "author": str(meta.get("uploader") or meta.get("channel") or meta.get("artist") or "Desconhecido").strip()[:80],
            "duration_sec": float(meta.get("duration") or 0.0),
            "thumbnail": str(meta.get("thumbnail") or ""),
            "source_type": "url",
        }

    if not os.path.isfile(src):
        raise FileNotFoundError(f"Arquivo não encontrado: {src}")

    title = os.path.splitext(os.path.basename(src))[0] or "Música"
    duration_sec = 0.0
    try:
        info = sf.info(src)
        duration_sec = float(info.duration or 0.0)
    except Exception:
        ffprobe = _find_tool("ffprobe")
        if ffprobe:
            proc = _run_subprocess_hidden(
                [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", src],
                timeout=15,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                try:
                    duration_sec = float(proc.stdout.strip())
                except ValueError:
                    duration_sec = 0.0

    return {
        "title": title[:120],
        "author": "Arquivo local",
        "duration_sec": round(duration_sec, 2),
        "thumbnail": "",
        "source_type": "file",
    }


def acquire_song_audio(
    source: str,
    start_sec: float = 0.0,
    duration_sec: float = 30.0,
    stop_event: Optional[threading.Event] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[np.ndarray, int, str]:
    """Load audio from a local file/dir or URL, trimmed to [start_sec, start_sec + duration_sec] at 44.1 kHz stereo."""
    src = (source or "").strip().strip('"')
    if not src:
        raise ValueError("Selecione um arquivo ou cole um link de vídeo/áudio.")

    start_s = max(0.0, float(start_sec or 0.0))
    dur_s = max(0.0, float(duration_sec or 0.0))

    os.makedirs(SONG_CACHE_DIR, exist_ok=True)
    cache_key = hashlib.sha256(f"{src}|{start_s:.2f}|{dur_s:.2f}".encode("utf-8")).hexdigest()[:20]
    cached_wav = os.path.join(SONG_CACHE_DIR, f"{cache_key}.wav")
    cached_title = os.path.join(SONG_CACHE_DIR, f"{cache_key}.title.txt")

    if os.path.isfile(cached_wav):
        title = "Música"
        if os.path.isfile(cached_title):
            try:
                title = open(cached_title, "r", encoding="utf-8").read().strip() or title
            except Exception:
                pass
        data, sr = sf.read(cached_wav, dtype="float32")
        arr = np.asarray(data, dtype=np.float32)
        if arr.ndim == 1:
            arr = np.stack([arr, arr], axis=1)
        return arr, int(sr), title

    ffmpeg = _find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg não encontrado no sistema para decodificar áudio/vídeo.")

    with tempfile.TemporaryDirectory(prefix="song_acq_") as tmpdir:
        raw_input_path = src
        title = os.path.splitext(os.path.basename(src))[0] or "Música"

        if _is_url(src):
            dl_target = src
            if _is_spotify_url(src):
                if on_status:
                    on_status("Buscando faixa do Spotify...")
                dl_target, title = asyncio.run(_fetch_spotify_metadata(src))
            elif on_status:
                on_status("Baixando link...")
            ytdlp = _find_tool("yt-dlp")
            if ytdlp:
                ffmpeg_dir = os.path.dirname(ffmpeg)
                common_ytdlp = [
                    ytdlp,
                    "--ignore-config",
                    "--no-playlist",
                    "--no-warnings",
                    "--ffmpeg-location",
                    ffmpeg_dir,
                ]
                if not _is_spotify_url(src):
                    try:
                        t_proc = _run_subprocess_hidden([*common_ytdlp, "--get-title", dl_target], timeout=20)
                        if t_proc.returncode == 0 and t_proc.stdout.strip():
                            title = t_proc.stdout.strip().splitlines()[0][:80]
                    except Exception:
                        title = "Música (Link)"

                if stop_event and stop_event.is_set():
                    return np.zeros((0, 2), dtype=np.float32), 44100, title

                dl_template = os.path.join(tmpdir, "dl.%(ext)s")
                dl_cmd = [
                    *common_ytdlp,
                    "-f",
                    "bestaudio/best",
                    "-x",
                    "--audio-format",
                    "wav",
                    "--audio-quality",
                    "0",
                    "-o",
                    dl_template,
                    dl_target,
                ]
                proc = _run_subprocess_hidden(dl_cmd, timeout=120)
                dl_files = [
                    os.path.join(tmpdir, fn)
                    for fn in os.listdir(tmpdir)
                    if fn.startswith("dl.") and os.path.isfile(os.path.join(tmpdir, fn))
                ]
                if (proc.returncode != 0 or not dl_files) and _find_tool("node"):
                    dl_cmd_js = [
                        *common_ytdlp,
                        "--js-runtimes",
                        "node",
                        "--remote-components",
                        "ejs:github",
                        "-f",
                        "bestaudio/best",
                        "-x",
                        "--audio-format",
                        "wav",
                        "--audio-quality",
                        "0",
                        "-o",
                        dl_template,
                        dl_target,
                    ]
                    proc = _run_subprocess_hidden(dl_cmd_js, timeout=120)
                    dl_files = [
                        os.path.join(tmpdir, fn)
                        for fn in os.listdir(tmpdir)
                        if fn.startswith("dl.") and os.path.isfile(os.path.join(tmpdir, fn))
                    ]
                if proc.returncode == 0 and dl_files:
                    raw_input_path = dl_files[0]
                elif not _is_spotify_url(src) and not _is_streaming_page_url(src):
                    direct_path = os.path.join(tmpdir, "direct_media")
                    try:
                        asyncio.run(_download_direct_url(src, direct_path))
                        raw_input_path = direct_path
                    except Exception:
                        err_msg = _extract_error_line(proc.stderr or proc.stdout, "Falha ao baixar áudio do link.")
                        raise RuntimeError(f"Erro yt-dlp: {err_msg}")
                else:
                    err_msg = _extract_error_line(proc.stderr or proc.stdout, "Falha ao baixar áudio do link.")
                    prefix = "Erro Spotify/yt-dlp" if _is_spotify_url(src) else "Erro yt-dlp"
                    raise RuntimeError(f"{prefix}: {err_msg}")
            else:
                if _is_spotify_url(src):
                    raise RuntimeError("yt-dlp é necessário para baixar links do Spotify.")
                direct_path = os.path.join(tmpdir, "direct_media")
                asyncio.run(_download_direct_url(src, direct_path))
                raw_input_path = direct_path
        elif os.path.isdir(src):
            media = sorted(
                fn for fn in os.listdir(src) if os.path.splitext(fn)[1].lower() in SUPPORTED_MEDIA_EXTS
            )
            if not media:
                raise FileNotFoundError("Nenhum arquivo de áudio/vídeo encontrado nesse diretório.")
            raw_input_path = os.path.join(src, media[0])
            title = os.path.splitext(media[0])[0] or "Música"
        elif not os.path.isfile(src):
            raise FileNotFoundError(f"Arquivo não encontrado: {src}")

        if stop_event and stop_event.is_set():
            return np.zeros((0, 2), dtype=np.float32), 44100, title

        if on_status:
            on_status("Extraindo áudio...")

        out_wav = os.path.join(tmpdir, "trimmed.wav")
        ff_cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        if start_s > 0.0:
            ff_cmd.extend(["-ss", f"{start_s:.3f}"])
        ff_cmd.extend(["-i", raw_input_path])
        if dur_s > 0.0:
            ff_cmd.extend(["-t", f"{dur_s:.3f}"])
        ff_cmd.extend(["-vn", "-ac", "2", "-ar", "44100", "-acodec", "pcm_f32le", out_wav])

        ff_proc = _run_subprocess_hidden(ff_cmd, timeout=90)
        if ff_proc.returncode != 0 or not os.path.isfile(out_wav):
            err = _extract_error_line(ff_proc.stderr or ff_proc.stdout, "Erro ao converter áudio com ffmpeg.")
            raise RuntimeError(f"ffmpeg: {err}")

        data, sr = sf.read(out_wav, dtype="float32")
        arr = np.asarray(data, dtype=np.float32)
        if arr.ndim == 1:
            arr = np.stack([arr, arr], axis=1)
        if len(arr) == 0:
            raise RuntimeError("O trecho selecionado não contém áudio.")

        try:
            shutil.copy2(out_wav, cached_wav)
            with open(cached_title, "w", encoding="utf-8") as tf:
                tf.write(title)
        except Exception:
            pass

        return arr, int(sr), title


# =============================================================================
# STAGE 2: DEMUCS NEURAL VOCAL / INSTRUMENTAL SEPARATION (htdemucs)
# =============================================================================
def _prune_stems_cache(max_entries: int = STEMS_CACHE_MAX_ENTRIES) -> None:
    try:
        if not os.path.isdir(STEMS_CACHE_DIR):
            return
        dirs = [
            os.path.join(STEMS_CACHE_DIR, d)
            for d in os.listdir(STEMS_CACHE_DIR)
            if os.path.isdir(os.path.join(STEMS_CACHE_DIR, d))
        ]
        if len(dirs) <= max_entries:
            return
        dirs.sort(key=lambda p: os.path.getmtime(p))
        for old_dir in dirs[: len(dirs) - max_entries]:
            shutil.rmtree(old_dir, ignore_errors=True)
    except Exception:
        pass


def separate_vocals_demucs(
    stereo: np.ndarray,
    sr: int,
    cache_key: str = "",
    stop_event: Optional[threading.Event] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Separate lead vocals and instrumental accompaniment using Demucs (htdemucs --two-stems=vocals).
    Caches separated stems in models/stems_cache/<sha256[:16]>/ (pruned to 20 entries).
    Returns: (vocal_mono (N,), inst_stereo (N, 2)).
    """
    arr = np.asarray(stereo, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    elif arr.ndim == 2 and arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    elif arr.ndim == 2 and arr.shape[1] > 2:
        arr = arr[:, :2]
    n = arr.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.float32), np.zeros((0, 2), dtype=np.float32)

    if not cache_key:
        h = hashlib.sha256()
        h.update(b"htdemucs|")
        h.update(str(int(sr)).encode("utf-8"))
        h.update(arr.tobytes())
        cache_key = h.hexdigest()[:16]
    else:
        cache_key = hashlib.sha256(f"htdemucs|{cache_key}".encode("utf-8")).hexdigest()[:16]

    os.makedirs(STEMS_CACHE_DIR, exist_ok=True)
    stem_dir = os.path.join(STEMS_CACHE_DIR, cache_key)
    cached_v = os.path.join(stem_dir, "vocals.wav")
    cached_i = os.path.join(stem_dir, "no_vocals.wav")

    if os.path.isfile(cached_v) and os.path.isfile(cached_i):
        if on_status:
            on_status("Usando separação Demucs em cache...")
        try:
            os.utime(stem_dir, None)
        except Exception:
            pass
        v_data, v_sr = sf.read(cached_v, dtype="float32")
        i_data, i_sr = sf.read(cached_i, dtype="float32")
        v_mono = resample_audio(v_data, int(v_sr), int(sr), 1)[:, 0]
        inst_st = resample_audio(i_data, int(i_sr), int(sr), 2)
        return _match_len_1d(v_mono, n), _match_len_2d(inst_st, n)

    if not os.path.isfile(VOICESTUDIO_PYTHON):
        raise RuntimeError("Python GPU (voicestudio_backend/.venv) não encontrado para executar Demucs.")

    if stop_event and stop_event.is_set():
        return np.zeros(0, dtype=np.float32), np.zeros((0, 2), dtype=np.float32)

    if on_status:
        on_status("Separando vocal e instrumental (Demucs GPU)...")

    with tempfile.TemporaryDirectory(prefix="song_demucs_") as tmpdir:
        in_wav = os.path.join(tmpdir, "input.wav")
        out_dir = os.path.join(tmpdir, "out")
        sf.write(in_wav, np.clip(arr, -1.0, 1.0), int(sr), subtype="PCM_16", format="WAV")

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        cmd = [
            VOICESTUDIO_PYTHON,
            "-m",
            "demucs",
            "-n",
            "htdemucs",
            "--two-stems=vocals",
            "-o",
            out_dir,
            in_wav,
        ]
        proc = _run_subprocess_hidden(cmd, timeout=300, env=env)
        if proc.returncode != 0:
            err = _extract_error_line(proc.stderr or proc.stdout, "Falha ao separar faixas com Demucs.")
            raise RuntimeError(f"Demucs: {err}")

        vocals_path = os.path.join(out_dir, "htdemucs", "input", "vocals.wav")
        inst_path = os.path.join(out_dir, "htdemucs", "input", "no_vocals.wav")
        if not (os.path.isfile(vocals_path) and os.path.isfile(inst_path)):
            raise RuntimeError("Demucs não gerou os arquivos vocals.wav / no_vocals.wav.")

        v_data, v_sr = sf.read(vocals_path, dtype="float32")
        i_data, i_sr = sf.read(inst_path, dtype="float32")
        v_mono = _match_len_1d(resample_audio(v_data, int(v_sr), int(sr), 1)[:, 0], n)
        inst_st = _match_len_2d(resample_audio(i_data, int(i_sr), int(sr), 2), n)

        try:
            os.makedirs(stem_dir, exist_ok=True)
            sf.write(cached_v, v_mono, int(sr), subtype="PCM_16", format="WAV")
            sf.write(cached_i, inst_st, int(sr), subtype="PCM_16", format="WAV")
            _prune_stems_cache(STEMS_CACHE_MAX_ENTRIES)
        except Exception:
            pass

        return v_mono, inst_st


def _match_len_1d(arr: np.ndarray, target_len: int) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim > 1:
        a = np.mean(a, axis=1)
    if len(a) > target_len:
        return a[:target_len].astype(np.float32)
    if len(a) < target_len:
        return np.pad(a, (0, target_len - len(a))).astype(np.float32)
    return a.astype(np.float32)


def _match_len_2d(arr: np.ndarray, target_len: int) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim == 1:
        a = np.stack([a, a], axis=1)
    elif a.ndim == 2 and a.shape[1] == 1:
        a = np.repeat(a, 2, axis=1)
    elif a.ndim == 2 and a.shape[1] > 2:
        a = a[:, :2]
    if len(a) > target_len:
        return a[:target_len].astype(np.float32)
    if len(a) < target_len:
        return np.pad(a, ((0, target_len - len(a)), (0, 0))).astype(np.float32)
    return a.astype(np.float32)


def _highpass_80(audio_mono: np.ndarray, sr: int) -> np.ndarray:
    """Gentle 1-pole DC/rumble high-pass (~80 Hz) without requiring ffmpeg."""
    a = np.asarray(audio_mono, dtype=np.float32)
    if len(a) < 8 or sr <= 0:
        return a
    a = a - float(np.mean(a))
    # Simple moving-average subtraction proxy for ultra-low rumble removal (~80 Hz)
    win = max(3, int(round(sr / 80.0)))
    kernel = np.ones(win, dtype=np.float32) / float(win)
    low = np.convolve(a, kernel, mode="same")
    return (a - low).astype(np.float32)


def _prepare_seedvc_reference(target_path: str, sr: int = 44100, max_sec: float = 12.0) -> np.ndarray:
    """
    Prepare reference voice audio for Seed-VC:
    mono 44.1 kHz, rumble removal, trim leading/trailing silence (<-38 dB),
    cap to the cleanest 12s window, and peak-normalize to 0.72 (-2.8 dB).
    """
    data, ref_sr = sf.read(target_path, dtype="float32")
    arr = np.asarray(data, dtype=np.float32)
    if arr.ndim > 1:
        arr = np.mean(arr, axis=1)
    if int(ref_sr) != int(sr) and len(arr) > 4:
        arr = resample_audio(arr, int(ref_sr), int(sr), 1)[:, 0]
    arr = _highpass_80(arr, sr)
    if len(arr) == 0:
        return arr

    # Trim leading/trailing silence below -38 dB (~0.0126)
    thresh = 0.0126
    active = np.where(np.abs(arr) >= thresh)[0]
    if len(active) > 0:
        pad = int(sr * 0.08)
        lo = max(0, int(active[0]) - pad)
        hi = min(len(arr), int(active[-1]) + pad)
        arr = arr[lo:hi]

    # Pick the highest-energy 12s window if longer than max_sec
    max_len = int(round(sr * max_sec))
    if len(arr) > max_len and max_len > 0:
        hop = max(1, int(sr * 0.5))
        best_start = 0
        best_energy = -1.0
        for s in range(0, len(arr) - max_len + 1, hop):
            seg = arr[s : s + max_len]
            e = float(np.mean(seg * seg))
            if e > best_energy:
                best_energy = e
                best_start = s
        arr = arr[best_start : best_start + max_len]

    peak = float(np.max(np.abs(arr))) if len(arr) else 0.0
    if peak > 1e-5:
        arr = arr * (0.72 / peak)
    return np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32)


def _prepare_seedvc_source(vocal_mono: np.ndarray, sr: int) -> np.ndarray:
    """High-pass 80 Hz and peak-normalize source vocal to 0.80 (-2 dB) before Seed-VC."""
    arr = _highpass_80(vocal_mono, sr)
    peak = float(np.max(np.abs(arr))) if len(arr) else 0.0
    if peak > 1e-5:
        arr = arr * (0.80 / peak)
    return np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32)


def _estimate_median_f0(audio_mono: np.ndarray, sr: int) -> float:
    """Lightweight autocorrelation median F0 estimator (75 Hz - 600 Hz) for octave matching."""
    a = np.asarray(audio_mono, dtype=np.float32)
    if len(a) < int(sr * 0.2):
        return 0.0
    # Downsample to ~16 kHz for speed
    target_sr = 16000
    if int(sr) != target_sr:
        a = resample_audio(a, int(sr), target_sr, 1)[:, 0]
    frame = int(target_sr * 0.04)  # 40 ms
    hop = int(target_sr * 0.02)    # 20 ms
    min_lag = max(2, int(target_sr / 600.0))
    max_lag = min(frame - 2, int(target_sr / 75.0))
    if max_lag <= min_lag:
        return 0.0

    f0s: List[float] = []
    # Cap scanned frames to keep CPU cost negligible
    step_frames = max(1, (len(a) // max(1, hop)) // 250)
    idx = 0
    while idx + frame <= len(a):
        seg = a[idx : idx + frame]
        idx += hop * step_frames
        rms = float(np.sqrt(np.mean(seg * seg)))
        if rms < 0.02:
            continue
        seg = seg - float(np.mean(seg))
        corr = np.correlate(seg, seg, mode="full")[frame - 1 :]
        if corr[0] <= 1e-6:
            continue
        window = corr[min_lag:max_lag]
        lag_rel = int(np.argmax(window))
        peak_val = float(window[lag_rel]) / float(corr[0])
        if peak_val >= 0.42:
            lag = min_lag + lag_rel
            f0s.append(float(target_sr) / float(lag))

    if len(f0s) < 5:
        return 0.0
    return float(np.median(np.asarray(f0s, dtype=np.float32)))


def _estimate_octave_shift(source_mono: np.ndarray, ref_mono: np.ndarray, sr: int) -> int:
    """Return exact musical octave shift (-12, 0, or +12 st) to keep cover in key."""
    f0_src = _estimate_median_f0(source_mono, sr)
    f0_ref = _estimate_median_f0(ref_mono, sr)
    if f0_src <= 0.0 or f0_ref <= 0.0:
        return 0
    diff_st = 12.0 * float(np.log2(f0_ref / f0_src))
    if diff_st >= 7.0:
        return 12
    if diff_st <= -7.0:
        return -12
    return 0


def _polish_vocal(audio_mono: np.ndarray, sr: int) -> np.ndarray:
    """Transparent studio vocal polish: high-pass 85 Hz, gentle compression, soft peak limiter."""
    ffmpeg = _find_tool("ffmpeg")
    if not ffmpeg or len(audio_mono) < int(sr * 0.2):
        return np.clip(audio_mono, -1.0, 1.0).astype(np.float32)

    with tempfile.TemporaryDirectory(prefix="song_pol_") as tmpdir:
        in_wav = os.path.join(tmpdir, "in.wav")
        out_wav = os.path.join(tmpdir, "out.wav")
        sf.write(in_wav, np.clip(audio_mono, -1.0, 1.0), int(sr), subtype="PCM_16", format="WAV")
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            in_wav,
            "-af",
            "highpass=f=85,acompressor=threshold=-20dB:ratio=2.2:attack=12:release=150,alimiter=limit=0.92:level=false",
            out_wav,
        ]
        proc = _run_subprocess_hidden(cmd, timeout=45)
        if proc.returncode == 0 and os.path.isfile(out_wav):
            data, out_sr = sf.read(out_wav, dtype="float32")
            out_arr = np.asarray(data, dtype=np.float32)
            if out_arr.ndim > 1:
                out_arr = np.mean(out_arr, axis=1)
            if int(out_sr) != int(sr):
                out_arr = resample_audio(out_arr, int(out_sr), int(sr), 1)[:, 0]
            return np.clip(out_arr, -1.0, 1.0).astype(np.float32)
    return np.clip(audio_mono, -1.0, 1.0).astype(np.float32)


# =============================================================================
# STAGE 3A: FREE LOCAL NEURAL SINGING VOICE COVER (SEED-VC GPU)
# =============================================================================
def convert_vocal_seed_vc(
    vocal_mono: np.ndarray,
    sr: int,
    target_voice_wav: str,
    diffusion_steps: int = 25,
    auto_f0_adjust: bool = True,
    pitch_semitones: int = 0,
    stop_event: Optional[threading.Event] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[np.ndarray, int]:
    """Convert separated lead vocals to target_voice_wav using Plachtaa/seed-vc in singing mode."""
    if not os.path.isfile(VOICESTUDIO_PYTHON):
        raise RuntimeError("Python GPU (voicestudio_backend/.venv) não encontrado para executar Seed-VC.")
    if not os.path.isfile(SEED_VC_INFERENCE):
        raise RuntimeError("Seed-VC não encontrado em seed_vc_backend/inference.py.")
    target_path = resolve_target_voice_path(target_voice_wav)
    if not target_path or not os.path.isfile(target_path):
        raise ValueError("Selecione uma voz clonada válida (importe um áudio na aba Vozes Clonadas).")

    v_arr = np.asarray(vocal_mono, dtype=np.float32)
    if v_arr.ndim > 1:
        v_arr = np.mean(v_arr, axis=1)
    target_len = len(v_arr)
    if target_len == 0:
        return np.zeros(0, dtype=np.float32), int(sr)

    if stop_event and stop_event.is_set():
        return np.zeros(0, dtype=np.float32), int(sr)

    steps = max(5, min(60, int(diffusion_steps or 25)))
    manual_semi = int(round(float(pitch_semitones or 0)))

    with tempfile.TemporaryDirectory(prefix="song_seedvc_") as tmpdir:
        src_clean = _prepare_seedvc_source(v_arr, int(sr))
        ref_clean = _prepare_seedvc_reference(target_path, sr=int(sr), max_sec=12.0)
        if len(ref_clean) < int(sr * 0.3):
            raise ValueError("A amostra de voz clonada está muito curta ou silenciosa.")

        octave_shift = _estimate_octave_shift(src_clean, ref_clean, int(sr)) if auto_f0_adjust else 0
        total_semi = max(-24, min(24, manual_semi + octave_shift))

        if on_status:
            oct_note = f", oitava {octave_shift:+d} st" if octave_shift != 0 else ""
            on_status(f"Convertendo vocal com Seed-VC ({steps} passos{oct_note})...")

        src_wav = os.path.join(tmpdir, "source_vocal.wav")
        ref_wav = os.path.join(tmpdir, "ref_clean.wav")
        out_dir = os.path.join(tmpdir, "out")
        os.makedirs(out_dir, exist_ok=True)
        sf.write(src_wav, src_clean, int(sr), subtype="PCM_16", format="WAV")
        sf.write(ref_wav, ref_clean, int(sr), subtype="PCM_16", format="WAV")

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        cmd = [
            VOICESTUDIO_PYTHON,
            SEED_VC_INFERENCE,
            "--source",
            src_wav,
            "--target",
            ref_wav,
            "--output",
            out_dir,
            "--diffusion-steps",
            str(steps),
            "--inference-cfg-rate",
            "0.6",
            "--f0-condition",
            "True",
            "--auto-f0-adjust",
            "False",
            "--semi-tone-shift",
            str(total_semi),
            "--fp16",
            "False",
        ]
        proc = _run_subprocess_hidden(cmd, timeout=900, cwd=SEED_VC_DIR, env=env)
        if proc.returncode != 0:
            err = _extract_error_line(proc.stderr or proc.stdout, "Falha ao executar Seed-VC.")
            raise RuntimeError(f"Seed-VC: {err}")

        out_files = sorted(
            os.path.join(out_dir, fn)
            for fn in os.listdir(out_dir)
            if fn.lower().endswith(".wav") and os.path.isfile(os.path.join(out_dir, fn))
        )
        if not out_files:
            raise RuntimeError("Seed-VC não gerou nenhum arquivo WAV de saída.")

        dec, dec_sr = sf.read(out_files[0], dtype="float32")
        dec_mono = _match_len_1d(resample_audio(dec, int(dec_sr), int(sr), 1)[:, 0], target_len)

    if on_status:
        on_status("Polindo vocal...")
    polished = _match_len_1d(_polish_vocal(dec_mono, int(sr)), target_len)

    # Headroom-safe RMS match (zero hard clipping)
    orig_rms = float(np.sqrt(np.mean(v_arr ** 2)))
    conv_rms = float(np.sqrt(np.mean(polished ** 2)))
    conv_peak = float(np.max(np.abs(polished))) if len(polished) else 0.0
    if conv_rms > 1e-5 and orig_rms > 1e-5 and conv_peak > 1e-5:
        desired_gain = max(0.4, min(3.0, orig_rms / conv_rms))
        safe_gain = min(desired_gain, 0.88 / conv_peak)
        polished = (polished * safe_gain).astype(np.float32)

    return polished.astype(np.float32), int(sr)


# =============================================================================
# STAGE 3B: NEURAL SINGING VOICE COVER (ELEVENLABS SPEECH-TO-SPEECH)
# =============================================================================
async def _post_elevenlabs_sts(
    wav_bytes: bytes,
    api_key: str,
    voice_id: str,
) -> bytes:
    url = f"https://api.elevenlabs.io/v1/speech-to-speech/{voice_id.strip()}"
    headers = {"xi-api-key": api_key.strip()}
    form = aiohttp.FormData()
    form.add_field("audio", wav_bytes, filename="vocal.wav", content_type="audio/wav")
    form.add_field("model_id", "eleven_multilingual_sts_v2")
    form.add_field("remove_background_noise", "true")
    form.add_field(
        "voice_settings",
        json.dumps({"stability": 0.35, "similarity_boost": 0.82, "style": 0.25, "use_speaker_boost": True}),
    )

    timeout = aiohttp.ClientTimeout(total=90)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, headers=headers, data=form) as resp:
            if resp.status != 200:
                detail = (await resp.text())[:180]
                raise RuntimeError(f"ElevenLabs Cover ({resp.status}): {detail}")
            return await resp.read()


def _find_low_energy_split(audio: np.ndarray, sr: int, target_idx: int) -> int:
    lo = max(0, target_idx - int(sr * 1.5))
    hi = min(len(audio), target_idx + int(sr * 0.5))
    win = max(64, int(sr * 0.08))
    if hi - lo <= win:
        return target_idx
    seg = audio[lo:hi]
    best_pos = target_idx
    best_rms = 1e9
    step = max(32, win // 2)
    for pos in range(0, len(seg) - win, step):
        rms = float(np.mean(seg[pos : pos + win] ** 2))
        if rms < best_rms:
            best_rms = rms
            best_pos = lo + pos + win // 2
    return best_pos


def convert_vocal_elevenlabs_sts(
    vocal_mono: np.ndarray,
    sr: int,
    api_key: str,
    voice_id: str,
    stop_event: Optional[threading.Event] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[np.ndarray, int]:
    """Convert separated lead vocals to the user's ElevenLabs voice preserving singing melody & rhythm."""
    if not api_key.strip():
        raise ValueError("Configure sua chave API do ElevenLabs em Ajustes → APIs.")
    if not voice_id.strip():
        raise ValueError("Selecione uma voz do ElevenLabs em Ajustes → APIs.")

    v_24k = resample_audio(vocal_mono, sr, 24000, 1)[:, 0]
    max_chunk = int(48 * sr)
    overlap = int(0.15 * sr)
    chunks: List[Tuple[int, int]] = []

    if len(vocal_mono) <= int(52 * sr):
        chunks.append((0, len(vocal_mono)))
    else:
        pos = 0
        while pos < len(vocal_mono):
            if pos + max_chunk >= len(vocal_mono):
                chunks.append((pos, len(vocal_mono)))
                break
            cut = _find_low_energy_split(vocal_mono, sr, pos + max_chunk)
            chunks.append((pos, min(len(vocal_mono), cut + overlap)))
            pos = max(pos + sr, cut)

    out_parts: List[np.ndarray] = []
    for idx, (s_idx, e_idx) in enumerate(chunks):
        if stop_event and stop_event.is_set():
            return np.zeros(0, dtype=np.float32), sr
        if on_status:
            if len(chunks) > 1:
                on_status(f"Convertendo voz ({idx + 1}/{len(chunks)})...")
            else:
                on_status("Convertendo voz (ElevenLabs)...")

        s_24 = int(round(s_idx * (24000.0 / sr)))
        e_24 = int(round(e_idx * (24000.0 / sr)))
        chunk_24 = np.clip(v_24k[s_24:e_24], -1.0, 1.0)
        buf = io.BytesIO()
        sf.write(buf, chunk_24, 24000, subtype="PCM_16", format="WAV")

        mp3_bytes = asyncio.run(_post_elevenlabs_sts(buf.getvalue(), api_key, voice_id))
        dec, dec_sr = decode_audio_bytes(mp3_bytes)
        dec_mono = _match_len_1d(resample_audio(dec, dec_sr, sr, 1)[:, 0], e_idx - s_idx)
        out_parts.append(dec_mono)

    if len(out_parts) == 1:
        converted = out_parts[0]
    else:
        converted = out_parts[0]
        for nxt in out_parts[1:]:
            xf = min(overlap, len(converted), len(nxt))
            if xf > 0:
                fade_out = np.linspace(1.0, 0.0, xf, dtype=np.float32)
                fade_in = 1.0 - fade_out
                converted[-xf:] = converted[-xf:] * fade_out + nxt[:xf] * fade_in
                converted = np.concatenate([converted, nxt[xf:]])
            else:
                converted = np.concatenate([converted, nxt])

    converted = _match_len_1d(converted, len(vocal_mono))

    orig_rms = float(np.sqrt(np.mean(vocal_mono ** 2)))
    conv_rms = float(np.sqrt(np.mean(converted ** 2)))
    if conv_rms > 1e-5 and orig_rms > 1e-5:
        gain = max(0.4, min(3.5, orig_rms / conv_rms))
        converted = np.clip(converted * gain, -1.0, 1.0)

    return converted.astype(np.float32), sr


# =============================================================================
# STAGE 4: MIXING & SOUNDBOARD EXPORT
# =============================================================================
def mix_vocal_and_instrumental(
    ai_vocal: np.ndarray,
    inst_stereo: np.ndarray,
    sr: int,
    vocal_vol: float = 1.05,
    inst_vol: float = 0.80,
) -> np.ndarray:
    v = np.asarray(ai_vocal, dtype=np.float32)
    if v.ndim > 1:
        v = np.mean(v, axis=1)
    inst = np.asarray(inst_stereo, dtype=np.float32)
    if inst.ndim == 1:
        inst = np.stack([inst, inst], axis=1)
    elif inst.ndim == 2 and inst.shape[1] == 1:
        inst = np.repeat(inst, 2, axis=1)
    elif inst.ndim == 2 and inst.shape[1] > 2:
        inst = inst[:, :2]

    n = max(len(v), len(inst))
    if n == 0:
        return np.zeros((0, 2), dtype=np.float32)
    if len(v) < n:
        v = np.pad(v, (0, n - len(v)))
    if len(inst) < n:
        inst = np.pad(inst, ((0, n - len(inst)), (0, 0)))

    v_stereo = np.stack([v[:n], v[:n]], axis=1) * float(vocal_vol)
    mixed = v_stereo + inst[:n] * float(inst_vol)

    peak = float(np.max(np.abs(mixed))) if len(mixed) else 0.0
    if peak > 0.94:
        mixed = mixed * (0.94 / peak)
    return np.ascontiguousarray(np.clip(mixed, -1.0, 1.0), dtype=np.float32)


def save_song_to_soundboard(
    mixed_stereo: np.ndarray,
    sr: int,
    title: str,
    sounds_dir: str = SOUNDS_DIR,
) -> str:
    os.makedirs(sounds_dir, exist_ok=True)
    clean_title = re.sub(r'[\\/:*?"<>|]+', "", (title or "Música").strip())[:48].strip() or "Música"
    fname = f"Cover - {clean_title}.wav"
    dst = os.path.join(sounds_dir, fname)
    idx = 2
    while os.path.exists(dst):
        dst = os.path.join(sounds_dir, f"Cover - {clean_title} ({idx}).wav")
        idx += 1
    sf.write(dst, np.asarray(mixed_stereo, dtype=np.float32), int(sr), subtype="PCM_16", format="WAV")
    return dst
