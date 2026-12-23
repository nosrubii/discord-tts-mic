import io
import os
import threading
import time
from typing import Callable, List, Optional, Tuple

import numpy as np
import sounddevice as sd
import soundfile as sf


VIRTUAL_KEYWORDS = (
    "cable input",
    "cable output",
    "vb-audio",
    "voicemeeter",
    "virtual",
    "vbcable",
)

SUPPORTED_AUDIO_EXTS = (".wav", ".mp3", ".ogg", ".flac")


def refresh_audio_backend() -> None:
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def get_output_devices() -> List[dict]:
    """Return clean, deduplicated Windows output devices preferring WASAPI."""
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()

    ignored_substrings = (
        "microsoft sound mapper",
        "mapeador de som da microsoft",
        "primary sound driver",
        "driver de som primário",
        "driver de som primario",
    )

    preferred_apis = []
    for target in ("wasapi", "mme", "directsound"):
        for idx, api in enumerate(hostapis):
            if target in api["name"].lower():
                preferred_apis.append(idx)

    for api_idx in preferred_apis:
        found = []
        seen = set()
        for idx, dev in enumerate(devices):
            if dev["hostapi"] != api_idx or dev["max_output_channels"] <= 0:
                continue
            name = dev["name"].strip()
            low = name.lower()
            if not name or any(ign in low for ign in ignored_substrings) or low in seen:
                continue
            seen.add(low)
            found.append(
                {
                    "id": idx,
                    "name": name,
                    "samplerate": int(dev["default_samplerate"] or 48000),
                    "channels": min(2, int(dev["max_output_channels"])),
                }
            )
        if found:
            found.sort(key=lambda d: d["name"].lower())
            return found

    return []


def get_input_devices() -> List[dict]:
    """Return clean, deduplicated Windows input microphones preferring WASAPI."""
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()

    ignored_substrings = (
        "microsoft sound mapper",
        "mapeador de som da microsoft",
        "primary sound capture",
        "driver de captura de som",
    )

    preferred_apis = []
    for target in ("wasapi", "directsound", "mme"):
        for idx, api in enumerate(hostapis):
            if target in api["name"].lower():
                preferred_apis.append(idx)

    for api_idx in preferred_apis:
        found = []
        seen = set()
        for idx, dev in enumerate(devices):
            if dev["hostapi"] != api_idx or dev["max_input_channels"] <= 0:
                continue
            name = dev["name"].strip()
            low = name.lower()
            if not name or any(ign in low for ign in ignored_substrings) or low in seen:
                continue
            seen.add(low)
            found.append(
                {
                    "id": idx,
                    "name": name,
                    "samplerate": int(dev["default_samplerate"] or 48000),
                    "channels": min(2, int(dev["max_input_channels"])),
                    "is_virtual": any(k in low for k in VIRTUAL_KEYWORDS),
                }
            )
        if found:
            # Put real physical microphones first, virtual cables last
            found.sort(key=lambda d: (1 if d["is_virtual"] else 0, d["name"].lower()))
            return found

    return []


def record_and_transcribe_mic(
    dev_info: dict,
    stop_event: threading.Event,
    auto_silence: bool = True,
    on_level: Optional[Callable[[float], None]] = None,
    on_transcribing: Optional[Callable[[], None]] = None,
    language: str = "pt-BR",
) -> str:
    """
    Record speech from a physical microphone using sounddevice, with optional auto-silence stop,
    and transcribe it to text in Portuguese (pt-BR) via SpeechRecognition.
    """
    import speech_recognition as sr_lib

    src_sr = int(dev_info.get("samplerate", 48000))
    channels = int(dev_info.get("channels", 1))
    chunks: List[np.ndarray] = []

    speech_started = False
    last_voice_time = time.perf_counter()
    start_time = last_voice_time
    silence_limit_sec = 1.25
    max_record_sec = 25.0
    voice_threshold = 0.010

    def _callback(indata, frames, _time_info, _status):
        nonlocal speech_started, last_voice_time
        mono = indata[:, 0] if indata.ndim > 1 else indata
        chunks.append(mono.copy())
        rms = float(np.sqrt(np.mean(mono * mono)))
        peak = float(np.max(np.abs(mono)))
        lvl = min(1.0, max(peak * 0.85, rms * 3.2))
        if on_level is not None:
            on_level(lvl)
        if rms >= voice_threshold:
            speech_started = True
            last_voice_time = time.perf_counter()

    try:
        try:
            stream_ctx = sd.InputStream(
                samplerate=src_sr,
                device=dev_info["id"],
                channels=channels,
                dtype="float32",
                blocksize=int(src_sr * 0.04),
                callback=_callback,
            )
            stream_ctx.__enter__()
        except Exception:
            if channels <= 1:
                raise
            stream_ctx = sd.InputStream(
                samplerate=src_sr,
                device=dev_info["id"],
                channels=1,
                dtype="float32",
                blocksize=int(src_sr * 0.04),
                callback=_callback,
            )
            stream_ctx.__enter__()
        try:
            while not stop_event.is_set():
                now = time.perf_counter()
                if now - start_time >= max_record_sec:
                    break
                if auto_silence and speech_started and (now - last_voice_time) >= silence_limit_sec:
                    break
                time.sleep(0.03)
        finally:
            stream_ctx.__exit__(None, None, None)
    finally:
        if on_level is not None:
            on_level(0.0)

    if not chunks:
        return ""

    audio = np.concatenate(chunks).astype(np.float32)
    if len(audio) < int(src_sr * 0.2):
        return ""

    # Downsample to 16 kHz PCM16 WAV for fast, clean speech recognition
    target_sr = 16000
    if src_sr != target_sr:
        duration = len(audio) / float(src_sr)
        new_len = max(1, int(round(duration * target_sr)))
        old_idx = np.linspace(0, len(audio) - 1, num=len(audio))
        new_idx = np.linspace(0, len(audio) - 1, num=new_len)
        audio = np.interp(new_idx, old_idx, audio).astype(np.float32)

    # Normalize gently if quiet so recognition works cleanly
    peak = float(np.max(np.abs(audio)))
    if peak < 0.002:
        return ""
    if peak < 0.35:
        audio = np.clip(audio * (0.65 / peak), -1.0, 1.0)

    if on_transcribing is not None:
        on_transcribing()

    wav_buf = io.BytesIO()
    sf.write(wav_buf, audio, target_sr, subtype="PCM_16", format="WAV")
    wav_buf.seek(0)

    # Encode FLAC in-process via soundfile so SpeechRecognition never spawns 32-bit flac-win32.exe
    # (which crashes with WinError 623 DLL relocation on Windows 11 / restricted environments).
    flac_buf = io.BytesIO()
    sf.write(flac_buf, audio, target_sr, subtype="PCM_16", format="FLAC")
    flac_bytes = flac_buf.getvalue()

    recognizer = sr_lib.Recognizer()
    with sr_lib.AudioFile(wav_buf) as source:
        audio_data = recognizer.record(source)
    audio_data.get_flac_data = lambda convert_rate=None, convert_width=None: flac_bytes

    try:
        text = recognizer.recognize_google(audio_data, language=language)
        return (text or "").strip()
    except sr_lib.UnknownValueError:
        return ""
    except sr_lib.RequestError as exc:
        raise RuntimeError(f"Erro STT: {exc}") from exc


def resample_audio(data: np.ndarray, src_sr: int, dst_sr: int, target_channels: int) -> np.ndarray:
    """Convert audio array to float32, target sample rate (bandlimited FFT), and target channel count."""
    audio = np.asarray(data, dtype=np.float32)
    if audio.ndim == 1:
        audio = audio[:, np.newaxis]

    if src_sr != dst_sr and len(audio) > 8:
        n_in = len(audio)
        duration = n_in / float(src_sr)
        n_out = max(1, int(round(duration * dst_sr)))
        n_ch = audio.shape[1]
        resampled = np.zeros((n_out, n_ch), dtype=np.float32)

        n_rfft_in = n_in // 2 + 1
        n_rfft_out = n_out // 2 + 1
        k_copy = min(n_rfft_in, n_rfft_out)

        # Gentle cosine roll-off on top 4% of shared Nyquist bins to prevent Gibbs ringing
        taper_len = max(4, min(64, k_copy // 24))
        taper = np.ones(k_copy, dtype=np.float32)
        if k_copy > taper_len + 2:
            taper[-taper_len:] = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, taper_len, dtype=np.float32)))

        scale = float(n_out) / float(n_in)
        for ch in range(n_ch):
            spec = np.fft.rfft(audio[:, ch])
            out_spec = np.zeros(n_rfft_out, dtype=np.complex64)
            out_spec[:k_copy] = spec[:k_copy] * taper
            # Preserve real Nyquist bin scaling when sizes are even
            if n_out < n_in and n_out % 2 == 0 and k_copy == n_rfft_out:
                out_spec[-1] = out_spec[-1].real
            resampled[:, ch] = np.fft.irfft(out_spec, n=n_out).astype(np.float32) * scale

        audio = resampled
    elif src_sr != dst_sr and len(audio) > 1:
        duration = len(audio) / float(src_sr)
        new_len = max(1, int(round(duration * dst_sr)))
        old_idx = np.linspace(0, len(audio) - 1, num=len(audio))
        new_idx = np.linspace(0, len(audio) - 1, num=new_len)
        resampled = np.zeros((new_len, audio.shape[1]), dtype=np.float32)
        for ch in range(audio.shape[1]):
            resampled[:, ch] = np.interp(new_idx, old_idx, audio[:, ch])
        audio = resampled

    cur_ch = audio.shape[1]
    if cur_ch == 1 and target_channels == 2:
        audio = np.repeat(audio, 2, axis=1)
    elif cur_ch > target_channels:
        audio = audio[:, :target_channels]

    return np.ascontiguousarray(audio, dtype=np.float32)


def decode_audio_bytes(raw_bytes: bytes) -> Tuple[np.ndarray, int]:
    """Decode MP3/WAV/OGG/FLAC bytes into (float32 ndarray, sample_rate)."""
    data, sr = sf.read(io.BytesIO(raw_bytes), dtype="float32")
    return np.asarray(data, dtype=np.float32), int(sr)


def load_audio_file(path: str) -> Tuple[np.ndarray, int]:
    """Load an audio file from disk into (float32 ndarray, sample_rate)."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Arquivo não encontrado: {path}")
    data, sr = sf.read(path, dtype="float32")
    return np.asarray(data, dtype=np.float32), int(sr)


def _resample_grain_linear(seg: np.ndarray, out_len: int) -> np.ndarray:
    """Vectorized linear resampling of a 2D audio segment (N, C) to out_len frames."""
    n_in = len(seg)
    if n_in == out_len:
        return seg
    if n_in <= 1:
        return np.repeat(seg[:1], out_len, axis=0) if n_in == 1 else np.zeros((out_len, seg.shape[1]), dtype=np.float32)
    pos = np.linspace(0.0, float(n_in - 1), num=out_len, dtype=np.float32)
    lo = np.floor(pos).astype(np.int32)
    hi = np.minimum(lo + 1, n_in - 1)
    frac = (pos - lo)[:, np.newaxis]
    return (seg[lo] * (1.0 - frac) + seg[hi] * frac).astype(np.float32)


def _iter_realtime_dsp_blocks(
    samples: np.ndarray,
    dst_sr: int,
    volume: float,
    get_live_params: Optional[Callable[[], Tuple[float, float, float]]] = None,
    stop_event: Optional[threading.Event] = None,
):
    """
    Yield real-time processed ~20ms float32 blocks supporting live volume, speed, and pitch changes.
    Uses zero-overhead slicing when speed/pitch are at 1.0x and seamless 50%-Hann OLA with
    phase-aligned WSOLA grain search when speed or pitch is adjusted mid-playback.
    """
    total, channels = samples.shape
    hop_out = max(512, int(dst_sr * 0.020))
    grain_len = hop_out * 2
    hann = (0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(grain_len, dtype=np.float32) / grain_len)).astype(np.float32)
    hann_col = hann[:, np.newaxis]

    in_pos = 0.0
    ola_active = False
    ola_tail = np.zeros((hop_out, channels), dtype=np.float32)
    prev_gain = max(0.0, min(2.5, float(volume)))

    while in_pos < total and (stop_event is None or not stop_event.is_set()):
        if get_live_params is not None:
            try:
                t_vol, t_spd, t_pit = get_live_params()
            except Exception:
                t_vol, t_spd, t_pit = prev_gain, 1.0, 1.0
        else:
            t_vol, t_spd, t_pit = volume, 1.0, 1.0

        target_vol = max(0.0, min(2.5, float(t_vol)))
        speed = max(0.5, min(2.0, float(t_spd)))
        pitch = max(0.55, min(1.85, float(t_pit)))
        need_ola = (abs(speed - 1.0) >= 0.015) or (abs(pitch - 1.0) >= 0.015)

        if not need_ola and not ola_active:
            ip = int(round(in_pos))
            if ip >= total:
                break
            raw = samples[ip : ip + hop_out]
            in_pos = float(ip + len(raw))
        else:
            if not ola_active:
                ip = int(round(in_pos))
                if ip >= total:
                    break
                seed = samples[ip : ip + hop_out]
                if len(seed) < hop_out:
                    seed = np.pad(seed, ((0, hop_out - len(seed)), (0, 0)))
                ola_tail = seed * hann_col[hop_out:]
                ola_active = True

            if not need_ola:
                ip = int(round(in_pos))
                nxt = samples[ip : ip + hop_out]
                if len(nxt) < hop_out:
                    nxt = np.pad(nxt, ((0, hop_out - len(nxt)), (0, 0)))
                raw = ola_tail + nxt * hann_col[:hop_out]
                in_pos = float(ip + hop_out)
                ola_active = False
            else:
                src_span = max(8, int(round(grain_len * pitch)))
                base_ip = max(0, min(total - 1, int(round(in_pos))))

                # Small 4x-decimated phase alignment search (+-48 samples) against ola_tail
                best_ip = base_ip
                if base_ip > 48 and base_ip + src_span + 48 < total and float(np.max(np.abs(ola_tail))) > 1e-4:
                    ref = ola_tail[::4, 0]
                    ref_len = len(ref)
                    best_corr = -1e9
                    for off in range(-48, 49, 12):
                        cand_s = base_ip + off
                        cand_e = cand_s + int(round(hop_out * pitch))
                        if cand_s < 0 or cand_e >= total:
                            continue
                        seg_c = samples[cand_s:cand_e, 0]
                        if len(seg_c) < 8:
                            continue
                        c_res = np.interp(
                            np.linspace(0.0, len(seg_c) - 1, num=ref_len, dtype=np.float32),
                            np.arange(len(seg_c), dtype=np.float32),
                            seg_c,
                        )
                        corr = float(np.dot(ref, c_res))
                        if corr > best_corr:
                            best_corr = corr
                            best_ip = cand_s

                seg = samples[best_ip : best_ip + src_span]
                if len(seg) < src_span:
                    seg = np.pad(seg, ((0, src_span - len(seg)), (0, 0)))
                grain = _resample_grain_linear(seg, grain_len) * hann_col
                raw = ola_tail + grain[:hop_out]
                ola_tail = grain[hop_out:]
                in_pos += hop_out * speed

        n_out = len(raw)
        if n_out == 0:
            break
        if abs(target_vol - prev_gain) > 1e-4:
            ramp = np.linspace(prev_gain, target_vol, n_out, dtype=np.float32)[:, np.newaxis]
            out = np.clip(raw * ramp, -1.0, 1.0)
        elif target_vol != 1.0:
            out = np.clip(raw * target_vol, -1.0, 1.0)
        else:
            out = raw
        prev_gain = target_vol
        yield out


def play_to_device(
    audio_data: np.ndarray,
    src_sr: int,
    dev_info: dict,
    volume: float,
    stop_event: threading.Event,
    errors: List[str],
    on_level: Optional[Callable[[float], None]] = None,
    mute_event: Optional[threading.Event] = None,
    get_live_params: Optional[Callable[[], Tuple[float, float, float]]] = None,
    pre_resampled: Optional[np.ndarray] = None,
) -> None:
    """
    Stream numpy audio to one output device, reporting live VU level, real-time mute,
    and optional real-time speed/pitch/volume DSP adjustments.
    """
    dst_sr = dev_info["samplerate"]
    channels = dev_info["channels"]
    samples = pre_resampled if pre_resampled is not None else resample_audio(audio_data, src_sr, dst_sr, channels)

    blocksize = max(512, int(dst_sr * 0.020))
    was_muted = False

    try:
        with sd.OutputStream(
            samplerate=dst_sr,
            device=dev_info["id"],
            channels=channels,
            dtype="float32",
            blocksize=blocksize,
        ) as stream:
            for chunk in _iter_realtime_dsp_blocks(samples, dst_sr, volume, get_live_params, stop_event):
                is_muted = mute_event is not None and mute_event.is_set()

                if is_muted:
                    out_chunk = np.zeros_like(chunk)
                    if not was_muted and len(chunk) >= 32:
                        ramp = np.linspace(1.0, 0.0, min(64, len(chunk)), dtype=np.float32)[:, np.newaxis]
                        out_chunk[: len(ramp)] = chunk[: len(ramp)] * ramp
                    if on_level is not None:
                        on_level(0.0)
                else:
                    if was_muted and len(chunk) >= 32:
                        out_chunk = chunk.copy()
                        ramp = np.linspace(0.0, 1.0, min(64, len(chunk)), dtype=np.float32)[:, np.newaxis]
                        out_chunk[: len(ramp)] *= ramp
                    else:
                        out_chunk = chunk
                    if on_level is not None and len(out_chunk) > 0:
                        rms = float(np.sqrt(np.mean(out_chunk * out_chunk)))
                        peak = float(np.max(np.abs(out_chunk)))
                        level = min(1.0, max(peak * 0.75, rms * 2.4))
                        on_level(level)

                was_muted = is_muted
                stream.write(out_chunk)
    except Exception as exc:
        errors.append(f"{dev_info['name']}: {exc}")
    finally:
        if on_level is not None:
            on_level(0.0)


def play_audio_to_devices(
    audio_data: np.ndarray,
    src_sr: int,
    devices: List[dict],
    volume: float,
    stop_event: threading.Event,
    on_level: Optional[Callable[[float], None]] = None,
    mute_event: Optional[threading.Event] = None,
    get_live_params: Optional[Callable[[], Tuple[float, float, float]]] = None,
) -> List[str]:
    """Play audio simultaneously to multiple devices (sharing resampled buffers) and return errors."""
    if not devices:
        return ["Nenhum dispositivo de saída selecionado."]

    resampled_cache = {}
    for dev in devices:
        key = (int(dev["samplerate"]), int(dev["channels"]))
        if key not in resampled_cache:
            resampled_cache[key] = resample_audio(audio_data, src_sr, key[0], key[1])

    threads = []
    errors: List[str] = []
    for idx, dev in enumerate(devices):
        cb = on_level if idx == 0 else None
        key = (int(dev["samplerate"]), int(dev["channels"]))
        t = threading.Thread(
            target=play_to_device,
            args=(audio_data, src_sr, dev, volume, stop_event, errors, cb, mute_event, get_live_params, resampled_cache[key]),
            daemon=True,
        )
        t.start()
        threads.append(t)

    for t in threads:
        t.join()

    if on_level is not None:
        on_level(0.0)
    return errors
