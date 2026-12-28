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


_REFRESH_LOCK = threading.Lock()


def refresh_audio_backend() -> None:
    with _REFRESH_LOCK:
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass


def transcribe_audio_chunk(audio_f32: np.ndarray, src_sr: int, language: str = "pt-BR") -> str:
    """Transcribe an in-memory float32 mono chunk using Google STT with in-process FLAC encoding."""
    try:
        import speech_recognition as sr_lib
    except ImportError as exc:
        raise RuntimeError("Instale 'SpeechRecognition' para usar o ditado por voz.") from exc

    audio = np.asarray(audio_f32, dtype=np.float32)
    if audio.ndim > 1:
        audio = np.mean(audio, axis=1)
    if len(audio) < int(src_sr * 0.25):
        return ""

    target_sr = 16000
    if src_sr != target_sr:
        duration = len(audio) / float(src_sr)
        new_len = max(1, int(round(duration * target_sr)))
        old_idx = np.linspace(0, len(audio) - 1, num=len(audio))
        new_idx = np.linspace(0, len(audio) - 1, num=new_len)
        audio = np.interp(new_idx, old_idx, audio).astype(np.float32)

    peak = float(np.max(np.abs(audio)))
    if peak < 0.004:
        return ""
    if peak < 0.35:
        audio = np.clip(audio * (0.65 / peak), -1.0, 1.0)

    wav_buf = io.BytesIO()
    sf.write(wav_buf, audio, target_sr, subtype="PCM_16", format="WAV")
    wav_buf.seek(0)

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


def open_safe_input_stream(
    dev_info: Optional[dict],
    callback: Callable,
    prefer_mono: bool = False,
) -> Tuple[sd.InputStream, int, int, str]:
    """
    Open and start a sounddevice InputStream avoiding problematic Windows WDM-KS drivers.
    Falls back across WASAPI -> DirectSound -> MME -> PortAudio default with blocksize=0.
    """
    dev_name_target = str((dev_info or {}).get("name") or "").strip().lower()

    def _hostapi_name(api_idx: int) -> str:
        try:
            return str(sd.query_hostapis(api_idx).get("name", "")).lower()
        except Exception:
            return ""

    candidates: List[Tuple[Optional[int], int, int, str]] = []
    seen_keys = set()

    def _add_candidate(dev_id: Optional[int], sr_val: int, ch_val: int, label_val: str) -> None:
        key = (dev_id, int(sr_val), int(ch_val))
        if key not in seen_keys:
            seen_keys.add(key)
            candidates.append((dev_id, int(sr_val), int(ch_val), label_val))

    # 1. Resolved input_device (skip WDM-KS)
    if dev_info is not None and dev_info.get("id") is not None:
        try:
            raw_dev = sd.query_devices(dev_info["id"])
            raw_api = _hostapi_name(int(raw_dev.get("hostapi", -1)))
            if "wdm-ks" not in raw_api:
                d_sr = int(round(float(dev_info.get("samplerate") or raw_dev.get("default_samplerate") or 48000)))
                d_ch = min(2, max(1, int(dev_info.get("channels") or raw_dev.get("max_input_channels") or 1)))
                lbl = str(dev_info.get("name") or raw_dev.get("name") or "Microfone")
                if prefer_mono:
                    _add_candidate(int(dev_info["id"]), d_sr, 1, lbl)
                    if d_ch > 1:
                        _add_candidate(int(dev_info["id"]), d_sr, d_ch, lbl)
                else:
                    _add_candidate(int(dev_info["id"]), d_sr, d_ch, lbl)
                    if d_ch > 1:
                        _add_candidate(int(dev_info["id"]), d_sr, 1, lbl)
        except Exception:
            pass

    # 2. Matching device name across safe Windows host APIs (wasapi -> directsound -> mme)
    try:
        all_devs = sd.query_devices()
        all_apis = sd.query_hostapis()
        for api_target in ("wasapi", "directsound", "mme"):
            for api_idx, api_info in enumerate(all_apis):
                api_name = str(api_info.get("name", "")).lower()
                if "wdm-ks" in api_name or api_target not in api_name:
                    continue
                for d_idx, d_info in enumerate(all_devs):
                    if int(d_info.get("hostapi", -1)) != api_idx or int(d_info.get("max_input_channels", 0)) <= 0:
                        continue
                    d_name = str(d_info.get("name", "")).strip()
                    d_low = d_name.lower()
                    if dev_name_target and (dev_name_target == d_low or dev_name_target in d_low or d_low in dev_name_target):
                        d_sr = int(round(float(d_info.get("default_samplerate") or 48000)))
                        max_ch = min(2, max(1, int(d_info.get("max_input_channels", 1))))
                        _add_candidate(d_idx, d_sr, 1, d_name)
                        if max_ch >= 2:
                            _add_candidate(d_idx, d_sr, 2, d_name)
    except Exception:
        pass

    # 3. PortAudio default input fallback (MME safe)
    _add_candidate(None, 44100, 1, str((dev_info or {}).get("name") or "Microfone padrão"))

    last_err: Optional[Exception] = None
    for dev_id, sr_c, ch_c, lbl_c in candidates:
        trial = None
        try:
            trial = sd.InputStream(
                samplerate=sr_c,
                device=dev_id,
                channels=ch_c,
                dtype="float32",
                blocksize=0,
                callback=callback,
            )
            trial.start()
            return trial, sr_c, ch_c, lbl_c
        except Exception as exc:
            last_err = exc
            if trial is not None:
                try:
                    trial.close()
                except Exception:
                    pass

    raise RuntimeError(f"Não foi possível abrir o microfone: {last_err}")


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

    stream = None
    try:
        stream, src_sr, _ch, _lbl = open_safe_input_stream(dev_info, _callback, prefer_mono=True)
        try:
            while not stop_event.is_set():
                now = time.perf_counter()
                if now - start_time >= max_record_sec:
                    break
                if auto_silence and speech_started and (now - last_voice_time) >= silence_limit_sec:
                    break
                time.sleep(0.03)
        finally:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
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
        speed = max(0.35, min(2.20, float(t_spd)))
        pitch = max(0.50, min(2.00, float(t_pit)))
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
    on_progress: Optional[Callable[[float], None]] = None,
) -> None:
    """
    Stream numpy audio to one output device, reporting live VU level, real-time mute,
    hardware-adjusted playback progress, and optional real-time speed/pitch/volume DSP adjustments.
    """
    dst_sr = dev_info["samplerate"]
    channels = dev_info["channels"]
    samples = pre_resampled if pre_resampled is not None else resample_audio(audio_data, src_sr, dst_sr, channels)

    blocksize = max(512, int(dst_sr * 0.020))
    was_muted = False
    samples_written = 0

    try:
        with sd.OutputStream(
            samplerate=dst_sr,
            device=dev_info["id"],
            channels=channels,
            dtype="float32",
            blocksize=blocksize,
        ) as stream:
            out_latency = float(getattr(stream, "latency", 0.0) or 0.0)
            # Short silent pre-roll wakes up WASAPI / VB-Cable / Discord gate before first syllable
            preroll = np.zeros((max(blocksize, int(dst_sr * 0.090)), channels), dtype=np.float32)
            stream.write(preroll)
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
                samples_written += len(out_chunk)
                if on_progress is not None:
                    audible = max(0.0, (samples_written / float(dst_sr)) - out_latency)
                    on_progress(audible)
            if not stop_event.is_set():
                tail = np.zeros((max(blocksize, int(dst_sr * 0.040)), channels), dtype=np.float32)
                stream.write(tail)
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
    on_progress: Optional[Callable[[float], None]] = None,
) -> List[str]:
    """Play audio simultaneously to multiple devices (sharing resampled buffers) and return errors."""
    if not devices:
        return ["Nenhum dispositivo de saída selecionado."]

    resampled_cache = {}
    for dev in devices:
        key = (int(dev["samplerate"]), int(dev["channels"]))
        if key not in resampled_cache:
            resampled_cache[key] = resample_audio(audio_data, src_sr, key[0], key[1])

    progress_idx = len(devices) - 1  # Monitor device is appended last when enabled
    threads = []
    errors: List[str] = []
    for idx, dev in enumerate(devices):
        cb = on_level if idx == 0 else None
        prog_cb = on_progress if idx == progress_idx else None
        key = (int(dev["samplerate"]), int(dev["channels"]))
        t = threading.Thread(
            target=play_to_device,
            args=(audio_data, src_sr, dev, volume, stop_event, errors, cb, mute_event, get_live_params, resampled_cache[key], prog_cb),
            daemon=True,
        )
        t.start()
        threads.append(t)

    for t in threads:
        t.join()

    if on_level is not None:
        on_level(0.0)
    return errors


class AudioRecorder:
    """Record audio from a microphone (sounddevice) or Windows system loopback (PyAudioWPatch)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._recording = False
        self._source = ""
        self._device_label = ""
        self._samplerate = 48000
        self._channels = 2
        self._started_at = 0.0
        self._level = 0.0
        self._chunks: List[np.ndarray] = []
        self._sd_stream = None
        self._pa = None
        self._pa_stream = None

    def _downmix_to_stereo(self, arr: np.ndarray) -> np.ndarray:
        if arr.ndim == 1:
            return arr[:, np.newaxis]
        ch = arr.shape[1]
        if ch <= 2:
            return arr
        # Clean stereo fold-down for multi-channel headsets (e.g. 8ch MCHOSE V9 Pro)
        left = arr[:, 0].copy()
        right = arr[:, 1].copy()
        for idx in range(2, ch):
            if idx % 2 == 0:
                left += arr[:, idx] * 0.5
            else:
                right += arr[:, idx] * 0.5
        stacked = np.stack([left, right], axis=1)
        peak = float(np.max(np.abs(stacked))) if len(stacked) else 0.0
        if peak > 1.0:
            stacked /= peak
        return stacked.astype(np.float32)

    def start(
        self,
        source: str,
        input_device: Optional[dict] = None,
        monitor_device_name: str = "",
    ) -> dict:
        src = (source or "").strip().lower()
        if src not in ("mic", "system"):
            raise ValueError("Fonte de gravação inválida. Use 'mic' ou 'system'.")

        with self._lock:
            if self._recording:
                raise RuntimeError("Já existe uma gravação em andamento.")
            self._chunks = []
            self._level = 0.0
            self._source = src

            if src == "mic":
                if input_device is None:
                    raise RuntimeError("Nenhum microfone de entrada disponível.")

                def _sd_cb(indata, _frames, _time_info, _status):
                    data = np.asarray(indata, dtype=np.float32).copy()
                    peak = float(np.max(np.abs(data))) if len(data) else 0.0
                    with self._lock:
                        if not self._recording:
                            return
                        self._chunks.append(data)
                        self._level = min(1.0, peak)

                opened_stream, chosen_sr, chosen_ch, chosen_label = open_safe_input_stream(
                    input_device, _sd_cb, prefer_mono=False
                )

                self._sd_stream = opened_stream
                self._samplerate = chosen_sr
                self._channels = chosen_ch
                self._device_label = chosen_label
                self._started_at = time.monotonic()
                self._recording = True
                return {
                    "ok": True,
                    "recording": True,
                    "source": "mic",
                    "device": chosen_label,
                }

            # System loopback via PyAudioWPatch
            import pyaudiowpatch as pyaudio

            pa = pyaudio.PyAudio()
            try:
                target_dev = None
                needle = (monitor_device_name or "").strip().lower()
                if needle:
                    for dev in pa.get_loopback_device_info_generator():
                        if needle in str(dev.get("name", "")).lower():
                            target_dev = dev
                            break
                if target_dev is None:
                    target_dev = pa.get_default_wasapi_loopback()
                if target_dev is None:
                    raise RuntimeError("Nenhum dispositivo de loopback WASAPI encontrado.")

                sr = int(round(float(target_dev.get("defaultSampleRate") or 48000)))
                raw_ch = max(1, int(target_dev.get("maxInputChannels") or 2))
                out_ch = 2 if raw_ch >= 2 else 1
                dev_label = str(target_dev.get("name") or "Áudio do Sistema")

                def _pa_cb(in_data, frame_count, _time_info, _status):
                    if in_data:
                        buf = np.frombuffer(in_data, dtype=np.float32)
                        expected = frame_count * raw_ch
                        if len(buf) >= expected:
                            arr = buf[:expected].reshape(frame_count, raw_ch)
                            folded = self._downmix_to_stereo(arr).copy()
                            peak = float(np.max(np.abs(folded))) if len(folded) else 0.0
                            with self._lock:
                                if self._recording:
                                    self._chunks.append(folded)
                                    self._level = min(1.0, peak)
                    return (None, pyaudio.paContinue)

                stream = pa.open(
                    format=pyaudio.paFloat32,
                    channels=raw_ch,
                    rate=sr,
                    frames_per_buffer=max(512, int(sr * 0.04)),
                    input=True,
                    input_device_index=int(target_dev["index"]),
                    stream_callback=_pa_cb,
                )
                stream.start_stream()
            except Exception:
                try:
                    pa.terminate()
                except Exception:
                    pass
                raise

            self._pa = pa
            self._pa_stream = stream
            self._samplerate = sr
            self._channels = out_ch
            self._device_label = dev_label
            self._started_at = time.monotonic()
            self._recording = True
            return {
                "ok": True,
                "recording": True,
                "source": "system",
                "device": dev_label,
            }

    def status(self) -> dict:
        with self._lock:
            elapsed = max(0.0, time.monotonic() - self._started_at) if self._recording else 0.0
            return {
                "ok": True,
                "recording": self._recording,
                "source": self._source,
                "device": self._device_label,
                "elapsed_sec": round(elapsed, 2),
                "level": round(float(self._level if self._recording else 0.0), 3),
            }

    def stop(self, save_dir: str, name: str = "", cancel: bool = False) -> dict:
        with self._lock:
            was_recording = self._recording
            self._recording = False
            sd_stream = self._sd_stream
            pa_stream = self._pa_stream
            pa = self._pa
            self._sd_stream = None
            self._pa_stream = None
            self._pa = None
            chunks = self._chunks
            self._chunks = []
            sr = int(self._samplerate or 48000)
            src = self._source
            self._level = 0.0

        if sd_stream is not None:
            try:
                sd_stream.stop()
            except Exception:
                pass
            try:
                sd_stream.close()
            except Exception:
                pass

        if pa_stream is not None:
            try:
                pa_stream.stop_stream()
            except Exception:
                pass
            try:
                pa_stream.close()
            except Exception:
                pass

        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                pass

        if cancel:
            return {"ok": True, "cancelled": True}

        if not was_recording or not chunks:
            raise RuntimeError("Nenhum áudio capturado. Verifique se o microfone ou o áudio do sistema está ativo.")

        audio = np.concatenate(chunks, axis=0).astype(np.float32)
        if len(audio) == 0:
            raise RuntimeError("Nenhum áudio capturado. Verifique se o microfone ou o áudio do sistema está ativo.")
        audio = np.clip(audio, -1.0, 1.0)
        if audio.ndim == 2 and audio.shape[1] == 1:
            audio = audio[:, 0]

        os.makedirs(save_dir, exist_ok=True)
        raw_name = (name or "").strip()
        if raw_name.lower().endswith(".wav") and len(raw_name) > 4:
            raw_name = raw_name[:-4]
        clean_stem = "".join(c for c in raw_name if c not in '\\/:*?"<>|').strip(" .")
        if not clean_stem:
            stamp = time.strftime("%H-%M-%S")
            prefix = "Gravação Mic" if src == "mic" else "Gravação Áudio"
            clean_stem = f"{prefix} {stamp}"

        dst = os.path.join(save_dir, f"{clean_stem}.wav")
        idx = 2
        while os.path.exists(dst):
            dst = os.path.join(save_dir, f"{clean_stem} ({idx}).wav")
            idx += 1

        sf.write(dst, audio, sr, subtype="PCM_16", format="WAV")
        fname = os.path.basename(dst)
        stem = os.path.splitext(fname)[0]
        duration = round(len(audio) / float(sr), 2) if sr > 0 else 0.0
        return {
            "path": dst,
            "filename": fname,
            "name": stem,
            "size": int(os.path.getsize(dst)),
            "ext": ".wav",
            "duration": duration,
        }


def compute_waveform_peaks(audio_data: np.ndarray, bins: int = 120) -> List[float]:
    """Compute normalized peak amplitude buckets (0.0..1.0) for waveform display."""
    arr = np.asarray(audio_data, dtype=np.float32)
    if arr.ndim > 1:
        mono = np.mean(arr, axis=1)
    else:
        mono = arr
    n_bins = max(1, min(1000, int(bins or 120)))
    n = len(mono)
    if n == 0:
        return [0.0] * n_bins

    abs_m = np.abs(mono)
    peaks: List[float] = []
    for i in range(n_bins):
        s = int(i * n / n_bins)
        e = int((i + 1) * n / n_bins)
        if e <= s:
            e = min(n, s + 1)
        peaks.append(float(np.max(abs_m[s:e])) if s < n else 0.0)

    max_p = max(peaks) if peaks else 0.0
    if max_p > 1e-6:
        return [round(min(1.0, p / max_p), 3) for p in peaks]
    return [0.0] * n_bins


def process_audio_edit(
    audio_data: np.ndarray,
    sr: int,
    start_sec: float = 0.0,
    end_sec: Optional[float] = None,
    gain_db: float = 0.0,
    fade_in_sec: float = 0.0,
    fade_out_sec: float = 0.0,
    normalize: bool = False,
) -> np.ndarray:
    """Trim, apply gain/normalization, and smooth fade-in/out to audio array."""
    arr = np.asarray(audio_data, dtype=np.float32)
    n = arr.shape[0]
    if n == 0 or sr <= 0:
        raise ValueError("Áudio vazio ou taxa de amostragem inválida.")

    dur = n / float(sr)
    s_sec = max(0.0, min(dur, float(start_sec or 0.0)))
    e_sec = dur if end_sec is None else max(0.0, min(dur, float(end_sec)))

    s_idx = int(round(s_sec * sr))
    e_idx = int(round(e_sec * sr))
    if e_idx - s_idx < int(round(sr * 0.05)):
        raise ValueError("O trecho selecionado precisa ter pelo menos 0,05 segundos.")

    out = arr[s_idx:e_idx].copy()

    gdb = max(-24.0, min(24.0, float(gain_db or 0.0)))
    if abs(gdb) > 1e-4:
        gain = 10.0 ** (gdb / 20.0)
        out = out * float(gain)

    if normalize:
        peak = float(np.max(np.abs(out))) if len(out) else 0.0
        if peak > 1e-5:
            out = out * (0.95 / peak)

    out_len = out.shape[0]
    fi = max(0, int(round(max(0.0, float(fade_in_sec or 0.0)) * sr)))
    fo = max(0, int(round(max(0.0, float(fade_out_sec or 0.0)) * sr)))
    if fi + fo > out_len:
        scale = out_len / float(fi + fo)
        fi = int(round(fi * scale))
        fo = out_len - fi

    if fi > 1:
        ramp_in = np.linspace(0.0, 1.0, fi, dtype=np.float32)
        if out.ndim > 1:
            out[:fi] *= ramp_in[:, np.newaxis]
        else:
            out[:fi] *= ramp_in

    if fo > 1:
        ramp_out = np.linspace(1.0, 0.0, fo, dtype=np.float32)
        if out.ndim > 1:
            out[-fo:] *= ramp_out[:, np.newaxis]
        else:
            out[-fo:] *= ramp_out

    return np.ascontiguousarray(np.clip(out, -1.0, 1.0), dtype=np.float32)


def _fft_bandpass(audio: np.ndarray, sr: int, low_hz: float, high_hz: float) -> np.ndarray:
    """Apply a smooth cosine-tapered FFT band-pass filter to 1D or 2D float32 audio."""
    arr = np.asarray(audio, dtype=np.float32)
    is_1d = arr.ndim == 1
    if is_1d:
        arr = arr[:, np.newaxis]
    n, ch = arr.shape
    if n < 16 or sr <= 0:
        return arr[:, 0] if is_1d else arr

    freqs = np.fft.rfftfreq(n, d=1.0 / float(sr))
    mask = np.ones_like(freqs, dtype=np.float32)
    lo_taper = max(40.0, low_hz * 0.25)
    hi_taper = max(120.0, high_hz * 0.20)
    mask[freqs < (low_hz - lo_taper)] = 0.0
    lo_idx = (freqs >= (low_hz - lo_taper)) & (freqs < low_hz)
    if np.any(lo_idx):
        mask[lo_idx] = 0.5 * (1.0 - np.cos(np.pi * (freqs[lo_idx] - (low_hz - lo_taper)) / lo_taper))
    hi_idx = (freqs > high_hz) & (freqs <= (high_hz + hi_taper))
    if np.any(hi_idx):
        mask[hi_idx] = 0.5 * (1.0 + np.cos(np.pi * (freqs[hi_idx] - high_hz) / hi_taper))
    mask[freqs > (high_hz + hi_taper)] = 0.0

    out = np.zeros_like(arr, dtype=np.float32)
    for c in range(ch):
        spec = np.fft.rfft(arr[:, c])
        out[:, c] = np.fft.irfft(spec * mask, n=n).astype(np.float32)
    return out[:, 0] if is_1d else out


def apply_voice_effect(audio: np.ndarray, sr: int, effect: str) -> np.ndarray:
    """Apply pure-NumPy real-time voice effect DSP."""
    eff = str(effect or "none").strip().lower()
    arr = np.asarray(audio, dtype=np.float32)
    if eff in ("", "none") or arr.size == 0 or sr <= 0:
        return arr

    if eff == "radio":
        bp = _fft_bandpass(arr, sr, 300.0, 3000.0)
        return np.ascontiguousarray(np.clip(np.tanh(bp * 2.2) / np.tanh(2.2) * 1.15, -1.0, 1.0), dtype=np.float32)

    if eff == "reverb":
        is_1d = arr.ndim == 1
        x = arr[:, np.newaxis] if is_1d else arr
        n, ch = x.shape
        out = x.copy()
        for ms, gain in ((55.0, 0.30), (110.0, 0.20), (175.0, 0.13)):
            delay = int(round(sr * (ms / 1000.0)))
            if 0 < delay < n:
                out[delay:] += x[:-delay] * gain
        res = np.clip(out * 0.85, -1.0, 1.0).astype(np.float32)
        return np.ascontiguousarray(res[:, 0] if is_1d else res, dtype=np.float32)

    if eff == "robot":
        n = arr.shape[0]
        t = np.arange(n, dtype=np.float32) / float(sr)
        carrier = np.sin(2.0 * np.pi * 95.0 * t).astype(np.float32)
        if arr.ndim > 1:
            carrier = carrier[:, np.newaxis]
        ring = arr * carrier
        mixed = arr * 0.42 + ring * 0.72
        return np.ascontiguousarray(np.clip(mixed, -1.0, 1.0), dtype=np.float32)

    if eff == "megaphone":
        bp = _fft_bandpass(arr, sr, 500.0, 2800.0)
        driven = np.tanh(bp * 3.8) / np.tanh(3.8)
        return np.ascontiguousarray(np.clip(driven * 1.1, -1.0, 1.0), dtype=np.float32)

    if eff == "phone":
        bp = _fft_bandpass(arr, sr, 350.0, 2600.0)
        comp = np.tanh(bp * 1.8) / np.tanh(1.8)
        return np.ascontiguousarray(np.clip(comp * 1.1, -1.0, 1.0), dtype=np.float32)

    return arr


def normalize_audio_lufs(audio: np.ndarray, target_rms: float = 0.14, max_peak: float = 0.92) -> np.ndarray:
    """Pure-NumPy RMS loudness leveling with peak ceiling, skipping near-silence."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.size == 0:
        return arr
    rms = float(np.sqrt(np.mean(arr * arr)))
    if rms < 0.005:
        return arr
    gain = float(target_rms) / rms
    peak = float(np.max(np.abs(arr)))
    if peak * gain > float(max_peak) and peak > 1e-6:
        gain = float(max_peak) / peak
    return np.ascontiguousarray(np.clip(arr * gain, -1.0, 1.0), dtype=np.float32)


def open_safe_input_stream(
    input_device: Optional[dict],
    callback: Callable,
    blocksize: int = 0,
):
    """Open a sounddevice InputStream safely, skipping Windows WDM-KS drivers."""
    candidates: List[Tuple[Optional[int], int, int, str]] = []
    seen = set()

    def _add(dev_id: Optional[int], sr_v: int, ch_v: int, lbl: str) -> None:
        key = (dev_id, int(sr_v), int(ch_v))
        if key not in seen:
            seen.add(key)
            candidates.append((dev_id, int(sr_v), int(ch_v), lbl))

    dev_name_target = str((input_device or {}).get("name") or "").strip().lower()
    if input_device is not None and input_device.get("id") is not None:
        try:
            raw_dev = sd.query_devices(input_device["id"])
            api_name = str(sd.query_hostapis(int(raw_dev.get("hostapi", -1))).get("name", "")).lower()
            if "wdm-ks" not in api_name:
                sr0 = int(round(float(input_device.get("samplerate") or raw_dev.get("default_samplerate") or 48000)))
                ch0 = min(2, max(1, int(input_device.get("channels") or raw_dev.get("max_input_channels") or 1)))
                lbl0 = str(input_device.get("name") or raw_dev.get("name") or "Microfone")
                _add(int(input_device["id"]), sr0, 1, lbl0)
                if ch0 > 1:
                    _add(int(input_device["id"]), sr0, ch0, lbl0)
        except Exception:
            pass

    try:
        all_devs = sd.query_devices()
        all_apis = sd.query_hostapis()
        for api_target in ("wasapi", "directsound", "mme"):
            for api_idx, api_info in enumerate(all_apis):
                aname = str(api_info.get("name", "")).lower()
                if "wdm-ks" in aname or api_target not in aname:
                    continue
                for d_idx, d_info in enumerate(all_devs):
                    if int(d_info.get("hostapi", -1)) != api_idx or int(d_info.get("max_input_channels", 0)) <= 0:
                        continue
                    dn = str(d_info.get("name", "")).strip()
                    dl = dn.lower()
                    if dev_name_target and (dev_name_target == dl or dev_name_target in dl or dl in dev_name_target):
                        sr_d = int(round(float(d_info.get("default_samplerate") or 48000)))
                        _add(d_idx, sr_d, 1, dn)
    except Exception:
        pass

    _add(None, 44100, 1, str((input_device or {}).get("name") or "Microfone padrão"))

    last_err: Optional[Exception] = None
    for dev_id, sr_c, ch_c, lbl_c in candidates:
        trial = None
        try:
            trial = sd.InputStream(
                samplerate=sr_c,
                device=dev_id,
                channels=ch_c,
                dtype="float32",
                blocksize=blocksize,
                callback=callback,
            )
            trial.start()
            return trial, sr_c, ch_c, lbl_c
        except Exception as exc:
            last_err = exc
            if trial is not None:
                try:
                    trial.close()
                except Exception:
                    pass
    raise RuntimeError(f"Não foi possível abrir o microfone: {last_err}")


class PushToTalkRecorder:
    """Record speech while push-to-talk key is held down, then transcribe on release."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = False
        self._stream = None
        self._sr = 48000
        self._chunks: List[np.ndarray] = []

    def start(self, dev_info: Optional[dict]) -> None:
        with self._lock:
            if self._active:
                return
            self._chunks = []

            def _cb(indata, _frames, _time_info, _status):
                mono = indata[:, 0] if indata.ndim > 1 else indata
                with self._lock:
                    if self._active:
                        self._chunks.append(np.asarray(mono, dtype=np.float32).copy())

            stream, sr_c, _ch_c, _lbl = open_safe_input_stream(dev_info, _cb, blocksize=0)
            self._stream = stream
            self._sr = int(sr_c)
            self._active = True

    def stop(self, language: str = "pt-BR") -> str:
        with self._lock:
            was_active = self._active
            self._active = False
            stream = self._stream
            self._stream = None
            chunks = self._chunks
            self._chunks = []
            sr = int(self._sr or 48000)

        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

        if not was_active or not chunks:
            return ""
        audio = np.concatenate(chunks).astype(np.float32)
        if len(audio) < int(sr * 0.15):
            return ""
        return transcribe_audio_chunk(audio, sr, language=language)
