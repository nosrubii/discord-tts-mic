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
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

import aiohttp
import numpy as np
import soundfile as sf

from audio_engine import decode_audio_bytes, resample_audio
from config_store import BASE_DIR, SOUNDS_DIR
from tts_engines import synthesize_speech


SONG_CACHE_DIR = os.path.join(BASE_DIR, ".song_cache")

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
    ("Cover Neural (ElevenLabs — mesma voz)", "elevenlabs_sts"),
    ("Melodia + Letra (Grátis — qualquer voz)", "melody_tts"),
]

_CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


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


def _run_subprocess_hidden(cmd: List[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=_CREATION_FLAGS,
    )


def _is_url(source: str) -> bool:
    low = (source or "").strip().lower()
    return low.startswith("http://") or low.startswith("https://")


def _is_spotify_url(source: str) -> bool:
    low = (source or "").strip().lower()
    return "open.spotify.com/" in low or low.startswith("spotify:")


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


async def _fetch_spotify_metadata(url: str) -> Tuple[str, str]:
    """Fetch track title/artist via Spotify oEmbed (or page title) and return (ytsearch_query, clean_title)."""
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


# =============================================================================
# STAGE 1: ACQUIRE AUDIO FROM LOCAL FILE OR VIDEO/AUDIO URL
# =============================================================================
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


def acquire_song_audio(
    source: str,
    start_sec: float = 0.0,
    duration_sec: float = 30.0,
    stop_event: Optional[threading.Event] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[np.ndarray, int, str]:
    """
    Load audio from a local audio/video file or a web video/audio URL,
    trimmed to [start_sec, start_sec + duration_sec] at 44.1 kHz stereo float32.
    Caches extracted clips in .song_cache/ so switching voices is instant.
    """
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
                if not _is_spotify_url(src):
                    try:
                        t_proc = _run_subprocess_hidden([ytdlp, "--no-playlist", "--get-title", dl_target], timeout=20)
                        if t_proc.returncode == 0 and t_proc.stdout.strip():
                            title = t_proc.stdout.strip().splitlines()[0][:80]
                    except Exception:
                        title = "Música (Link)"

                if stop_event and stop_event.is_set():
                    return np.zeros((0, 2), dtype=np.float32), 44100, title

                dl_template = os.path.join(tmpdir, "dl.%(ext)s")
                dl_cmd = [
                    ytdlp,
                    "--no-playlist",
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
                if proc.returncode == 0 and dl_files:
                    raw_input_path = dl_files[0]
                elif not _is_spotify_url(src):
                    # Fallback to direct HTTP download for direct .mp3/.wav/.mp4 links
                    direct_path = os.path.join(tmpdir, "direct_media")
                    try:
                        asyncio.run(_download_direct_url(src, direct_path))
                        raw_input_path = direct_path
                    except Exception:
                        err_msg = (proc.stderr or proc.stdout or "Falha ao baixar áudio do link.").strip()
                        raise RuntimeError(f"Erro yt-dlp: {err_msg[:120]}")
                else:
                    err_msg = (proc.stderr or proc.stdout or "Falha ao baixar faixa do Spotify.").strip()
                    raise RuntimeError(f"Erro Spotify/yt-dlp: {err_msg[:120]}")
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
        ff_cmd = [ffmpeg, "-y"]
        if start_s > 0.0:
            ff_cmd.extend(["-ss", f"{start_s:.3f}"])
        ff_cmd.extend(["-i", raw_input_path])
        if dur_s > 0.0:
            ff_cmd.extend(["-t", f"{dur_s:.3f}"])
        ff_cmd.extend(["-vn", "-ac", "2", "-ar", "44100", "-acodec", "pcm_f32le", out_wav])

        ff_proc = _run_subprocess_hidden(ff_cmd, timeout=90)
        if ff_proc.returncode != 0 or not os.path.isfile(out_wav):
            err = (ff_proc.stderr or "Erro ao converter áudio com ffmpeg.").strip()
            raise RuntimeError(f"ffmpeg: {err[:120]}")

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
# STAGE 2: PURE-NUMPY STFT VOCAL / INSTRUMENTAL SEPARATION
# =============================================================================
def _stft_1d(x: np.ndarray, n_fft: int = 2048, hop: int = 512, win: np.ndarray = None) -> np.ndarray:
    if win is None:
        win = np.hanning(n_fft).astype(np.float32)
    pad = n_fft // 2
    xp = np.pad(x, (pad, pad), mode="reflect")
    n_frames = 1 + max(0, (len(xp) - n_fft) // hop)
    need_len = (n_frames - 1) * hop + n_fft
    if len(xp) < need_len:
        xp = np.pad(xp, (0, need_len - len(xp)))
    idx = np.arange(n_fft)[None, :] + (np.arange(n_frames) * hop)[:, None]
    frames = xp[idx] * win[None, :]
    return np.fft.rfft(frames, axis=1)


def _istft_1d(spec: np.ndarray, orig_len: int, n_fft: int = 2048, hop: int = 512, win: np.ndarray = None) -> np.ndarray:
    if win is None:
        win = np.hanning(n_fft).astype(np.float32)
    frames = np.fft.irfft(spec, n=n_fft, axis=1).astype(np.float32)
    n_frames = frames.shape[0]
    out_len = (n_frames - 1) * hop + n_fft
    out = np.zeros(out_len, dtype=np.float32)
    norm = np.zeros(out_len, dtype=np.float32)
    w2 = win * win
    for i in range(n_frames):
        pos = i * hop
        out[pos : pos + n_fft] += frames[i] * win
        norm[pos : pos + n_fft] += w2
    norm = np.maximum(norm, 1e-6)
    out /= norm
    pad = n_fft // 2
    return out[pad : pad + orig_len].astype(np.float32)


def separate_vocals_instrumental(stereo: np.ndarray, sr: int) -> Tuple[np.ndarray, np.ndarray]:
    """
    Separate center-panned lead vocals from stereo instrumental accompaniment
    using a smoothed Wiener Mid/Side STFT spectral mask + vocal frequency shaping.
    Returns: (vocal_mono (N,), inst_stereo (N, 2)).
    """
    arr = np.asarray(stereo, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    n = arr.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.float32), np.zeros((0, 2), dtype=np.float32)

    L = arr[:, 0]
    R = arr[:, 1]
    n_fft = 2048
    hop = 512
    win = np.hanning(n_fft).astype(np.float32)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr))

    # Smooth vocal passband envelope (suppresses sub-bass & extreme highs)
    freq_env = np.ones_like(freqs, dtype=np.float32)
    freq_env[freqs < 85.0] = 0.0
    lo_mask = (freqs >= 85.0) & (freqs < 150.0)
    freq_env[lo_mask] = (freqs[lo_mask] - 85.0) / 65.0
    hi_mask = (freqs > 6500.0) & (freqs <= 9500.0)
    freq_env[hi_mask] = 1.0 - 0.85 * ((freqs[hi_mask] - 6500.0) / 3000.0)
    freq_env[freqs > 9500.0] = 0.15

    # If mono or near-mono input, extract bandpass vocal & keep subtle residual instrumental
    if float(np.mean(np.abs(L - R))) < 1e-4:
        spec = _stft_1d(L, n_fft, hop, win)
        v_spec = spec * freq_env[None, :]
        vocal = _istft_1d(v_spec, n, n_fft, hop, win)
        residual = (L - vocal) * 0.25
        inst = np.stack([residual, residual], axis=1).astype(np.float32)
        return vocal, inst

    spec_l = _stft_1d(L, n_fft, hop, win)
    spec_r = _stft_1d(R, n_fft, hop, win)

    mid = 0.5 * (spec_l + spec_r)
    side = 0.5 * (spec_l - spec_r)

    p_mid = np.abs(mid) ** 2
    p_side = np.abs(side) ** 2
    mask = p_mid / (p_mid + 2.2 * p_side + 1e-10)
    mask = mask * freq_env[None, :]

    # Gentle 3-frame temporal smoothing to avoid musical-noise chirp
    if mask.shape[0] >= 3:
        smoothed = mask.copy()
        smoothed[1:-1] = 0.25 * mask[:-2] + 0.5 * mask[1:-1] + 0.25 * mask[2:]
        mask = smoothed

    v_spec = mid * mask
    inst_l_spec = spec_l - v_spec
    inst_r_spec = spec_r - v_spec

    vocal_mono = _istft_1d(v_spec, n, n_fft, hop, win)
    inst_l = _istft_1d(inst_l_spec, n, n_fft, hop, win)
    inst_r = _istft_1d(inst_r_spec, n, n_fft, hop, win)
    inst_stereo = np.stack([inst_l, inst_r], axis=1).astype(np.float32)
    return vocal_mono, inst_stereo


# =============================================================================
# STAGE 3A: NEURAL SINGING VOICE COVER (ELEVENLABS SPEECH-TO-SPEECH)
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
        dec_mono = resample_audio(dec, dec_sr, sr, 1)[:, 0]

        # Match chunk duration closely
        target_len = e_idx - s_idx
        if len(dec_mono) > target_len:
            dec_mono = dec_mono[:target_len]
        elif len(dec_mono) < target_len:
            dec_mono = np.pad(dec_mono, (0, target_len - len(dec_mono)))
        out_parts.append(dec_mono.astype(np.float32))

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

    if len(converted) > len(vocal_mono):
        converted = converted[: len(vocal_mono)]
    elif len(converted) < len(vocal_mono):
        converted = np.pad(converted, (0, len(vocal_mono) - len(converted)))

    # RMS-match converted vocal loudness to original vocal
    orig_rms = float(np.sqrt(np.mean(vocal_mono ** 2)))
    conv_rms = float(np.sqrt(np.mean(converted ** 2)))
    if conv_rms > 1e-5 and orig_rms > 1e-5:
        gain = max(0.4, min(3.5, orig_rms / conv_rms))
        converted = np.clip(converted * gain, -1.0, 1.0)

    return converted.astype(np.float32), sr


# =============================================================================
# STAGE 3B: FREE MELODY-MATCHED TTS SINGING (EDGE / KOKORO / OFFLINE / ETC.)
# =============================================================================
def extract_pitch_contour(audio_mono: np.ndarray, sr: int, hop_ms: float = 20.0) -> Tuple[np.ndarray, np.ndarray]:
    """
    Estimate fundamental frequency F0 (Hz) over time using autocorrelation.
    Returns: (f0_hz (n_frames,), voiced_mask (n_frames,)).
    """
    x = np.asarray(audio_mono, dtype=np.float32)
    win_len = max(256, int(round(sr * 0.040)))
    hop = max(64, int(round(sr * (hop_ms / 1000.0))))
    if len(x) < win_len:
        return np.zeros(1, dtype=np.float32), np.zeros(1, dtype=bool)

    min_lag = max(2, int(sr / 650.0))
    max_lag = min(win_len - 2, int(sr / 80.0))
    hann = np.hanning(win_len).astype(np.float32)

    n_frames = 1 + (len(x) - win_len) // hop
    f0 = np.zeros(n_frames, dtype=np.float32)
    voiced = np.zeros(n_frames, dtype=bool)

    rms_all = np.sqrt(np.mean(np.lib.stride_tricks.sliding_window_view(x, win_len)[::hop] ** 2, axis=1))
    energy_thresh = max(0.008, float(np.max(rms_all)) * 0.08)

    for i in range(n_frames):
        s = i * hop
        frame = x[s : s + win_len]
        rms = float(np.sqrt(np.mean(frame * frame)))
        if rms < energy_thresh:
            continue
        fw = (frame - np.mean(frame)) * hann
        ac = np.correlate(fw, fw, mode="full")[win_len - 1 :]
        if ac[0] <= 1e-8:
            continue
        ac_norm = ac / ac[0]
        seg = ac_norm[min_lag : max_lag + 1]
        if len(seg) == 0:
            continue
        best_rel = int(np.argmax(seg))
        if seg[best_rel] >= 0.32:
            lag = min_lag + best_rel
            f0[i] = float(sr) / float(lag)
            voiced[i] = True

    # 5-frame median filter on voiced frequencies to suppress octave jumps
    if np.any(voiced):
        smoothed = f0.copy()
        for i in range(n_frames):
            if not voiced[i]:
                continue
            lo = max(0, i - 2)
            hi = min(n_frames, i + 3)
            vals = f0[lo:hi][voiced[lo:hi]]
            if len(vals) > 0:
                smoothed[i] = float(np.median(vals))
        f0 = smoothed

    return f0, voiced


def _time_stretch_ola(audio: np.ndarray, target_len: int, sr: int) -> np.ndarray:
    if len(audio) == 0 or target_len <= 0:
        return np.zeros(max(0, target_len), dtype=np.float32)
    if abs(len(audio) - target_len) <= 64:
        return np.interp(np.linspace(0, len(audio) - 1, target_len), np.arange(len(audio)), audio).astype(np.float32)

    win_len = max(256, int(sr * 0.040))
    hop_out = win_len // 4
    ratio = len(audio) / float(target_len)
    hop_in = hop_out * ratio
    win = np.hanning(win_len).astype(np.float32)

    out = np.zeros(target_len + win_len, dtype=np.float32)
    norm = np.zeros(target_len + win_len, dtype=np.float32)
    in_pos = 0.0
    out_pos = 0
    while out_pos < target_len and int(in_pos) + win_len < len(audio):
        ip = int(round(in_pos))
        grain = audio[ip : ip + win_len] * win
        out[out_pos : out_pos + win_len] += grain
        norm[out_pos : out_pos + win_len] += win
        in_pos += hop_in
        out_pos += hop_out

    norm = np.maximum(norm, 1e-6)
    res = (out / norm)[:target_len].astype(np.float32)
    return res


def apply_melody_to_tts_vocal(
    tts_mono: np.ndarray,
    tts_sr: int,
    target_f0: np.ndarray,
    target_voiced: np.ndarray,
    target_len: int,
    sr: int,
    song_vocal_mono: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Stretch & pitch-contour-shift TTS speech onto the extracted singing melody."""
    tts = resample_audio(tts_mono, tts_sr, sr, 1)[:, 0]
    if len(tts) == 0 or target_len <= 0:
        return np.zeros(max(0, target_len), dtype=np.float32)

    # Trim leading/trailing silence from TTS
    nz = np.where(np.abs(tts) > 0.01)[0]
    if len(nz) > 16:
        tts = tts[nz[0] : nz[-1] + 1]

    # Estimate TTS base median pitch
    tts_f0, tts_v = extract_pitch_contour(tts, sr, hop_ms=20.0)
    f0_base = float(np.median(tts_f0[tts_v])) if np.any(tts_v) else 155.0

    # Align TTS span to the active singing region of the song
    hop_samples = max(64, int(round(sr * 0.020)))
    v_idx = np.where(target_voiced)[0]
    if len(v_idx) > 0:
        span_start = max(0, int(v_idx[0] * hop_samples))
        span_end = min(target_len, int((v_idx[-1] + 2) * hop_samples))
    else:
        span_start, span_end = 0, target_len
    span_len = max(int(sr * 0.3), span_end - span_start)

    stretched = _time_stretch_ola(tts, span_len, sr)
    aligned = np.zeros(target_len, dtype=np.float32)
    copy_len = min(span_len, target_len - span_start)
    aligned[span_start : span_start + copy_len] = stretched[:copy_len]

    # Frame-by-frame pitch shifting along the song's F0 contour
    win_len = max(256, int(round(sr * 0.032)))
    hop = win_len // 4
    win = np.hanning(win_len).astype(np.float32)
    out = np.zeros(target_len + win_len, dtype=np.float32)
    norm = np.zeros(target_len + win_len, dtype=np.float32)

    for pos in range(0, max(1, target_len - win_len), hop):
        f_idx = min(len(target_f0) - 1, pos // hop_samples)
        if target_voiced[f_idx] and target_f0[f_idx] > 0:
            ratio = float(np.clip(target_f0[f_idx] / f0_base, 0.55, 1.85))
        else:
            ratio = 1.0

        src_len = max(32, min(target_len - pos, int(round(win_len * ratio))))
        seg = aligned[pos : pos + src_len]
        if len(seg) < 8:
            continue
        shifted = np.interp(np.linspace(0, len(seg) - 1, win_len), np.arange(len(seg)), seg).astype(np.float32)
        out[pos : pos + win_len] += shifted * win
        norm[pos : pos + win_len] += win

    norm = np.maximum(norm, 1e-6)
    res = (out / norm)[:target_len].astype(np.float32)

    # Gently match song vocal pause/phrase envelope
    if song_vocal_mono is not None and len(song_vocal_mono) == target_len:
        env_win = max(64, int(sr * 0.04))
        kernel = np.ones(env_win, dtype=np.float32) / float(env_win)
        song_env = np.convolve(np.abs(song_vocal_mono), kernel, mode="same")
        gate = np.clip(song_env / (float(np.percentile(song_env, 75)) + 1e-5), 0.15, 1.25)
        res = np.clip(res * gate, -1.0, 1.0)

    return res.astype(np.float32)


def _auto_transcribe_vocal(vocal_mono: np.ndarray, sr: int) -> str:
    try:
        import speech_recognition as sr_lib

        v16 = resample_audio(vocal_mono, sr, 16000, 1)[:, 0]
        peak = float(np.max(np.abs(v16)))
        if peak < 0.01:
            return ""
        if peak < 0.5:
            v16 = np.clip(v16 * (0.65 / peak), -1.0, 1.0)

        wav_buf = io.BytesIO()
        sf.write(wav_buf, v16, 16000, subtype="PCM_16", format="WAV")
        wav_buf.seek(0)

        flac_buf = io.BytesIO()
        sf.write(flac_buf, v16, 16000, subtype="PCM_16", format="FLAC")
        flac_bytes = flac_buf.getvalue()

        rec = sr_lib.Recognizer()
        with sr_lib.AudioFile(wav_buf) as source:
            audio_data = rec.record(source)
        audio_data.get_flac_data = lambda convert_rate=None, convert_width=None: flac_bytes
        return (rec.recognize_google(audio_data, language="pt-BR") or "").strip()
    except Exception:
        return ""


def synthesize_melody_tts_cover(
    vocal_mono: np.ndarray,
    sr: int,
    lyrics: str,
    config: Dict,
    tts_cache,
    stop_event: Optional[threading.Event] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[np.ndarray, int]:
    """Synthesize lyrics with any TTS engine and warp them onto the song's vocal melody."""
    ev = stop_event or threading.Event()
    text = (lyrics or "").strip()
    if not text:
        if on_status:
            on_status("Transcrevendo letra...")
        text = _auto_transcribe_vocal(vocal_mono, sr)
        if not text:
            text = "la la la la la la la"
            if on_status:
                on_status("Sem letra detectada, cantando melodia...")

    if ev.is_set():
        return np.zeros(0, dtype=np.float32), sr

    if on_status:
        on_status("Sintetizando voz...")
    tts_data, tts_sr, _eng, _cached = asyncio.run(
        synthesize_speech(text, config, tts_cache, ev, use_cache=False)
    )
    if ev.is_set() or len(tts_data) == 0:
        return np.zeros(0, dtype=np.float32), sr

    if on_status:
        on_status("Aplicando melodia...")
    f0, voiced = extract_pitch_contour(vocal_mono, sr)
    tts_mono = tts_data[:, 0] if tts_data.ndim > 1 else tts_data
    sung = apply_melody_to_tts_vocal(tts_mono, tts_sr, f0, voiced, len(vocal_mono), sr, song_vocal_mono=vocal_mono)

    orig_rms = float(np.sqrt(np.mean(vocal_mono ** 2)))
    sung_rms = float(np.sqrt(np.mean(sung ** 2)))
    if sung_rms > 1e-5 and orig_rms > 1e-5:
        gain = max(0.4, min(3.2, orig_rms / sung_rms))
        sung = np.clip(sung * gain, -1.0, 1.0)

    return sung.astype(np.float32), sr


# =============================================================================
# STAGE 4: MIXING & SOUNDBOARD EXPORT
# =============================================================================
def mix_vocal_and_instrumental(
    ai_vocal: np.ndarray,
    inst_stereo: np.ndarray,
    sr: int,
    vocal_vol: float = 1.1,
    inst_vol: float = 0.75,
) -> np.ndarray:
    v = np.asarray(ai_vocal, dtype=np.float32)
    if v.ndim > 1:
        v = np.mean(v, axis=1)
    inst = np.asarray(inst_stereo, dtype=np.float32)
    if inst.ndim == 1:
        inst = np.stack([inst, inst], axis=1)

    n = max(len(v), len(inst))
    if len(v) < n:
        v = np.pad(v, (0, n - len(v)))
    if len(inst) < n:
        inst = np.pad(inst, ((0, n - len(inst)), (0, 0)))

    v_stereo = np.stack([v[:n], v[:n]], axis=1) * float(vocal_vol)
    mixed = v_stereo + inst[:n] * float(inst_vol)

    peak = float(np.max(np.abs(mixed))) if len(mixed) else 0.0
    if peak > 0.95:
        mixed = np.tanh(mixed * 1.1) / np.tanh(1.1)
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
