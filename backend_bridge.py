"""
Zero-extra-dependency multithreaded local HTTP REST bridge for Discord AI Mic.
Runs inside the project's existing .venv and exposes the Python audio/AI backend
over http://127.0.0.1:<port> with strict CORS support for Tauri v2 & Vite dev.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import signal
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

# Ensure local modules resolve regardless of working directory
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from audio_engine import (  # noqa: E402
    SUPPORTED_AUDIO_EXTS,
    VIRTUAL_KEYWORDS,
    AudioRecorder,
    PushToTalkRecorder,
    apply_voice_effect,
    compute_waveform_peaks,
    get_input_devices,
    get_output_devices,
    load_audio_file,
    normalize_audio_lufs,
    open_safe_input_stream,
    play_audio_to_devices,
    process_audio_edit,
    record_and_transcribe_mic,
    refresh_audio_backend,
    transcribe_audio_chunk,
)
from config_store import (  # noqa: E402
    CLONED_VOICES_DIR,
    SOUNDS_DIR,
    ensure_cloned_voices_dir,
    ensure_starter_sounds,
    expand_slang,
    load_config,
    save_config,
)
from song_engine import (  # noqa: E402
    acquire_song_audio,
    convert_vocal_elevenlabs_sts,
    convert_vocal_seed_vc,
    get_song_runtime_status,
    mix_vocal_and_instrumental,
    probe_song_media,
    resolve_song_inputs,
    resolve_target_voice_path,
    save_song_to_soundboard,
    separate_vocals_demucs,
)
from tts_engines import (  # noqa: E402
    EDGE_VOICES,
    ENGINES,
    KOKORO_VOICES,
    OPENAI_MODELS,
    OPENAI_VOICES,
    TTSCache,
    fetch_elevenlabs_voices,
    kokoro_is_available,
    synthesize_speech,
)
from voice_clone_engine import (  # noqa: E402
    accept_voicestudio_license,
    clone_from_elevenlabs_voice,
    clone_runtime_available,
    delete_cloned_voice,
    delete_voice_sample,
    enhance_cloned_voice,
    get_voice_samples,
    get_voicestudio_license_status,
    import_cloned_voice,
    is_voice_clone_loaded,
    list_cloned_voices,
    prewarm_clone_engine,
    shutdown_voice_clone_worker,
    warmup_voice_clone_worker,
)

BRIDGE_VERSION = "2.0.0"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18765

ALLOWED_ORIGINS = {
    "http://localhost:1420",
    "tauri://localhost",
    "http://tauri.localhost",
    "null",
}

PROVIDER_ALIAS_MAP = {
    "edge": "edge",
    "kokoro": "kokoro",
    "windows": "offline",
    "offline": "offline",
    "sapi": "offline",
    "openai": "openai",
    "elevenlabs": "elevenlabs",
    "cloned": "clone",
    "clone": "clone",
    "voicestudio": "clone",
}


class BridgeState:
    """Thread-safe shared runtime state for playback, STT, cache, and song jobs."""

    def __init__(self) -> None:
        ensure_cloned_voices_dir()
        cfg = load_config()
        if not cfg.get("starter_sounds_seeded", False):
            ensure_starter_sounds()
            cfg["starter_sounds_seeded"] = True
            save_config(cfg)

        self.cache = TTSCache()
        self.tts_lock = threading.Lock()
        self.tts_cond = threading.Condition(self.tts_lock)
        self.tts_queue: deque[Dict[str, Any]] = deque()
        self.tts_worker_started = False
        self.tts_shutdown = False
        self.tts_playing = False
        self.tts_stop_event = threading.Event()
        self.tts_thread: Optional[threading.Thread] = None
        self.tts_active_id: Optional[str] = None
        self.tts_active_item: Optional[Dict[str, Any]] = None
        self.queue_history_lock = threading.Lock()
        self.queue_history: deque[Dict[str, Any]] = deque(maxlen=12)
        self._output_level_lock = threading.Lock()
        self._output_level: float = 0.0
        self._output_level_ts: float = 0.0

        self.sfx_lock = threading.Lock()
        self.active_sfx_stops: List[threading.Event] = []
        self.sfx_state_lock = threading.Lock()
        self.sfx_live_volume: float = max(0.0, min(200.0, float(cfg.get("soundboard_volume", 85))))
        self.sfx_active: Dict[str, Any] = {
            "playing": False,
            "id": "",
            "name": "",
            "path": "",
            "audio_data": None,
            "sr": 0,
            "devices": [],
            "duration_sec": 0.0,
            "start_offset_sec": 0.0,
            "started_at": 0.0,
            "audible_sec": 0.0,
            "audible_updated_at": 0.0,
            "stop_event": None,
            "session_id": "",
        }

        self.mic_lock = threading.Lock()
        self.mic_stop_event = threading.Event()

        self.song_lock = threading.Lock()
        self.song_jobs: Dict[str, Dict[str, Any]] = {}
        self.latest_song_job_id: Optional[str] = None
        self.config_lock = threading.Lock()
        self.live_lock = threading.Lock()
        _init_cfg = load_config()
        self.live_volume: float = float(_init_cfg.get("volume", 100))
        self.live_rate: float = float(_init_cfg.get("rate", 0))
        self.live_pitch: float = float(_init_cfg.get("pitch", 0))

    def set_live_params(
        self,
        volume: Optional[float] = None,
        rate: Optional[float] = None,
        pitch: Optional[float] = None,
    ) -> None:
        with self.live_lock:
            if volume is not None:
                self.live_volume = max(0.0, min(250.0, float(volume)))
            if rate is not None:
                self.live_rate = max(-70.0, min(120.0, float(rate)))
            if pitch is not None:
                self.live_pitch = max(-100.0, min(100.0, float(pitch)))

    def get_live_params(self) -> Tuple[float, float, float]:
        with self.live_lock:
            vol = max(0.0, min(2.5, self.live_volume / 100.0))
            spd = max(0.35, min(2.20, 1.0 + (self.live_rate / 100.0)))
            pit = max(0.50, min(2.00, 2.0 ** (self.live_pitch / 100.0)))
            return vol, spd, pit

    def record_queue_history(self, entry: Dict[str, Any]) -> None:
        snap = dict(entry)
        snap["timestamp"] = time.time()
        with self.queue_history_lock:
            self.queue_history.appendleft(snap)

    def set_output_level(self, level: float) -> None:
        val = max(0.0, min(1.0, float(level or 0.0)))
        with self._output_level_lock:
            self._output_level = val
            self._output_level_ts = time.monotonic()

    def get_output_level(self) -> float:
        with self._output_level_lock:
            age = time.monotonic() - self._output_level_ts
            if age > 0.15:
                return 0.0
            return round(self._output_level, 3)

    def _tts_item_public(self, item: Dict[str, Any], override_status: Optional[str] = None) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "id": str(item.get("job_id") or ""),
            "kind": "tts",
            "label": str(item.get("label") or item.get("text") or ""),
            "provider": str(item.get("provider") or ""),
            "voice": str(item.get("voice") or ""),
            "status": str(override_status or item.get("status") or "queued"),
            "timestamp": float(item.get("timestamp") or time.time()),
        }
        err = item.get("result_box", {}).get("error") if isinstance(item.get("result_box"), dict) else None
        if err:
            out["error"] = str(err)
        return out

    def get_queue_status(self) -> Dict[str, Any]:
        with self.tts_cond:
            active_tts = (
                self._tts_item_public(self.tts_active_item)
                if self.tts_active_item is not None
                else None
            )
            queued_tts = [self._tts_item_public(it, "queued") for it in self.tts_queue]

        sfx = self.get_sfx_status()
        active_sound: Optional[Dict[str, Any]] = None
        if sfx.get("playing"):
            with self.sfx_state_lock:
                sess_id = str(self.sfx_active.get("session_id") or sfx.get("id") or "")
            active_sound = {
                "id": sess_id,
                "kind": "sound",
                "label": str(sfx.get("name") or sfx.get("id") or "Som"),
                "status": "playing",
                "position_sec": float(sfx.get("position_sec") or 0.0),
                "duration_sec": float(sfx.get("duration_sec") or 0.0),
                "timestamp": time.time(),
            }

        with self.queue_history_lock:
            recent = [dict(x) for x in self.queue_history]

        pending_count = (1 if active_tts else 0) + (1 if active_sound else 0) + len(queued_tts)
        return {
            "ok": True,
            "active_tts": active_tts,
            "queued_tts": queued_tts,
            "active_sound": active_sound,
            "recent": recent,
            "pending_count": pending_count,
            "output_level": self.get_output_level(),
        }

    def remove_queue_item(self, item_id: str) -> bool:
        target = (item_id or "").strip()
        if not target:
            return False

        # 1. Check pending / active TTS
        dropped_entry: Optional[Dict[str, Any]] = None
        with self.tts_cond:
            if self.tts_active_item is not None and str(self.tts_active_item.get("job_id")) == target:
                self.tts_active_item["stop_ev"].set()
                self.tts_stop_event.set()
                self.tts_cond.notify_all()
                return True
            kept: deque[Dict[str, Any]] = deque()
            for it in self.tts_queue:
                if dropped_entry is None and str(it.get("job_id")) == target:
                    it["stop_ev"].set()
                    it["result_box"].update({"ok": True, "stopped": True})
                    it["done_ev"].set()
                    dropped_entry = self._tts_item_public(it, "cancelled")
                else:
                    kept.append(it)
            if dropped_entry is not None:
                self.tts_queue = kept
                self.tts_cond.notify_all()
        if dropped_entry is not None:
            self.record_queue_history(dropped_entry)
            return True

        # 2. Check active soundboard sound
        stop_ev_sfx: Optional[threading.Event] = None
        with self.sfx_state_lock:
            if self.sfx_active.get("playing"):
                sess = str(self.sfx_active.get("session_id") or "")
                sid = str(self.sfx_active.get("id") or "")
                if target in (sess, sid):
                    stop_ev_sfx = self.sfx_active.get("stop_event")
        if stop_ev_sfx is not None:
            stop_ev_sfx.set()
            return True
        return False

    def clear_queue(self, *, stop_active: bool = False, clear_recent: bool = False) -> None:
        dropped_entries: List[Dict[str, Any]] = []
        with self.tts_cond:
            while self.tts_queue:
                dropped = self.tts_queue.popleft()
                dropped["stop_ev"].set()
                dropped["result_box"].update({"ok": True, "stopped": True})
                dropped["done_ev"].set()
                dropped_entries.append(self._tts_item_public(dropped, "cancelled"))
            if stop_active:
                self.tts_stop_event.set()
                if self.tts_active_item is not None:
                    self.tts_active_item["stop_ev"].set()
            self.tts_cond.notify_all()
        for entry in dropped_entries:
            self.record_queue_history(entry)
        if stop_active:
            self.stop_all_sfx()
        if clear_recent:
            with self.queue_history_lock:
                self.queue_history.clear()

    def _ensure_tts_worker_locked(self) -> None:
        if self.tts_worker_started:
            return
        self.tts_worker_started = True
        t = threading.Thread(target=self._tts_worker_loop, daemon=True)
        self.tts_thread = t
        t.start()

    def _tts_worker_loop(self) -> None:
        while True:
            with self.tts_cond:
                while not self.tts_queue and not self.tts_shutdown:
                    self.tts_cond.wait()
                if self.tts_shutdown and not self.tts_queue:
                    return
                item = self.tts_queue.popleft()
                if item["stop_ev"].is_set():
                    item["result_box"].update({"ok": True, "stopped": True})
                    item["done_ev"].set()
                    continue
                item["status"] = "synthesizing"
                self.tts_playing = True
                self.tts_stop_event = item["stop_ev"]
                self.tts_active_id = item["job_id"]
                self.tts_active_item = item

            stop_ev: threading.Event = item["stop_ev"]
            result_box: Dict[str, Any] = item["result_box"]
            try:
                audio_data, sr, used_engine, from_cache = asyncio.run(
                    synthesize_speech(
                        item["text"],
                        item["tts_cfg"],
                        self.cache,
                        stop_ev,
                        use_cache=item["use_cache"],
                    )
                )
                if stop_ev.is_set() or len(audio_data) == 0:
                    result_box.update({"ok": True, "stopped": True, "engine": used_engine})
                else:
                    with self.tts_cond:
                        if self.tts_active_item is item:
                            item["status"] = "playing"
                    cur_cfg = load_config()
                    if cur_cfg.get("auto_normalize_lufs", False):
                        audio_data = normalize_audio_lufs(audio_data)
                    ve = str(cur_cfg.get("voice_effect") or "none").strip().lower()
                    if ve and ve != "none":
                        audio_data = apply_voice_effect(audio_data, sr, ve)
                    errs = play_audio_to_devices(
                        audio_data,
                        sr,
                        item["devices"],
                        item["volume"],
                        stop_ev,
                        on_level=self.set_output_level,
                        get_live_params=self.get_live_params,
                    )
                    result_box.update(
                        {
                            "ok": len(errs) == 0,
                            "engine": used_engine,
                            "from_cache": from_cache,
                            "errors": errs,
                        }
                    )
            except Exception as exc:
                result_box.update({"ok": False, "error": str(exc)})
                sys.stderr.write(f"[bridge:tts] {exc}\n")
            finally:
                final_status = (
                    "cancelled"
                    if stop_ev.is_set()
                    else ("error" if result_box.get("error") else "done")
                )
                self.record_queue_history(self._tts_item_public(item, final_status))
                item["done_ev"].set()
                with self.tts_cond:
                    self.tts_playing = False
                    if self.tts_active_item is item:
                        self.tts_active_item = None

    def enqueue_tts(self, item: Dict[str, Any], interrupt: bool = True) -> Tuple[str, int]:
        dropped_entries: List[Dict[str, Any]] = []
        with self.tts_cond:
            self._ensure_tts_worker_locked()
            if interrupt:
                while self.tts_queue:
                    dropped = self.tts_queue.popleft()
                    dropped["stop_ev"].set()
                    dropped["result_box"].update({"ok": True, "stopped": True})
                    dropped["done_ev"].set()
                    dropped_entries.append(self._tts_item_public(dropped, "cancelled"))
                self.tts_stop_event.set()
                self.tts_stop_event = item["stop_ev"]
                self.tts_active_id = item["job_id"]
                item["status"] = "synthesizing"
                self.tts_queue.appendleft(item)
                status = "playing"
            else:
                was_busy = self.tts_playing or len(self.tts_queue) > 0
                item["status"] = "queued" if was_busy else "synthesizing"
                self.tts_queue.append(item)
                status = "queued" if was_busy else "playing"
            queue_len = len(self.tts_queue)
            self.tts_cond.notify_all()
        for entry in dropped_entries:
            self.record_queue_history(entry)
        return status, queue_len

    def stop_tts(self) -> None:
        dropped_entries: List[Dict[str, Any]] = []
        with self.tts_cond:
            while self.tts_queue:
                dropped = self.tts_queue.popleft()
                dropped["stop_ev"].set()
                dropped["result_box"].update({"ok": True, "stopped": True})
                dropped["done_ev"].set()
                dropped_entries.append(self._tts_item_public(dropped, "cancelled"))
            self.tts_stop_event.set()
            self.tts_cond.notify_all()
        for entry in dropped_entries:
            self.record_queue_history(entry)

    def shutdown_tts(self) -> None:
        with self.tts_cond:
            self.tts_shutdown = True
            while self.tts_queue:
                dropped = self.tts_queue.popleft()
                dropped["stop_ev"].set()
                dropped["result_box"].update({"ok": True, "stopped": True})
                dropped["done_ev"].set()
            self.tts_stop_event.set()
            self.tts_cond.notify_all()

    def set_sfx_live_volume(self, volume_pct: float) -> float:
        clamped = max(0.0, min(200.0, float(volume_pct)))
        with self.sfx_state_lock:
            self.sfx_live_volume = clamped
        return clamped

    def get_sfx_live_params(self) -> Tuple[float, float, float]:
        with self.sfx_state_lock:
            vol = max(0.0, min(2.0, self.sfx_live_volume / 100.0))
            return vol, 1.0, 1.0

    def get_sfx_status(self) -> Dict[str, Any]:
        with self.sfx_state_lock:
            a = self.sfx_active
            playing = bool(a["playing"])
            dur = float(a["duration_sec"])
            pos = 0.0
            if playing:
                aud_updated = float(a.get("audible_updated_at") or 0.0)
                if aud_updated > 0.0:
                    elapsed = float(a.get("audible_sec") or 0.0) + min(
                        0.08, max(0.0, time.monotonic() - aud_updated)
                    )
                    pos = min(dur, float(a["start_offset_sec"]) + elapsed)
                else:
                    pos = float(a["start_offset_sec"])
            return {
                "ok": True,
                "playing": playing,
                "id": str(a["id"]),
                "name": str(a["name"]),
                "path": str(a["path"]),
                "position_sec": round(pos, 3),
                "duration_sec": round(dur, 3),
                "volume": round(float(self.sfx_live_volume), 1),
            }

    def start_sfx_playback(
        self,
        *,
        sound_id: str,
        name: str,
        path: str,
        audio_data: Any,
        sr: int,
        devices: List[dict],
        start_offset_sec: float = 0.0,
        volume_pct: Optional[float] = None,
    ) -> Dict[str, Any]:
        if volume_pct is not None:
            self.set_sfx_live_volume(volume_pct)

        duration_sec = round(len(audio_data) / float(sr), 3) if sr > 0 else 0.0
        offset = max(0.0, min(duration_sec, float(start_offset_sec)))
        start_sample = int(round(offset * sr)) if sr > 0 else 0
        audio_slice = audio_data[start_sample:] if start_sample > 0 else audio_data

        stop_ev = threading.Event()
        session_id = uuid.uuid4().hex[:10]
        with self.sfx_state_lock:
            prev_ev = self.sfx_active.get("stop_event")
            if prev_ev is not None:
                prev_ev.set()
            vol = max(0.0, min(2.0, self.sfx_live_volume / 100.0))
            self.sfx_active = {
                "playing": True,
                "id": sound_id,
                "name": name,
                "path": path,
                "audio_data": audio_data,
                "sr": int(sr),
                "devices": devices,
                "duration_sec": duration_sec,
                "start_offset_sec": offset,
                "started_at": time.monotonic(),
                "audible_sec": 0.0,
                "audible_updated_at": 0.0,
                "stop_event": stop_ev,
                "session_id": session_id,
            }

        self.register_sfx_stop(stop_ev)

        def _on_progress(sec: float) -> None:
            now = time.monotonic()
            with self.sfx_state_lock:
                if self.sfx_active.get("session_id") == session_id:
                    self.sfx_active["audible_sec"] = float(sec)
                    self.sfx_active["audible_updated_at"] = now

        def _play_sfx() -> None:
            try:
                if len(audio_slice) > 0:
                    cur_cfg = load_config()
                    play_slice = audio_slice
                    if cur_cfg.get("auto_normalize_lufs", False):
                        play_slice = normalize_audio_lufs(play_slice)
                    ve = str(cur_cfg.get("voice_effect") or "none").strip().lower()
                    if ve and ve != "none":
                        play_slice = apply_voice_effect(play_slice, int(sr), ve)
                    play_audio_to_devices(
                        play_slice,
                        int(sr),
                        devices,
                        vol,
                        stop_ev,
                        on_level=self.set_output_level,
                        get_live_params=self.get_sfx_live_params,
                        on_progress=_on_progress,
                    )
            finally:
                self.unregister_sfx_stop(stop_ev)
                self.record_queue_history(
                    {
                        "id": session_id,
                        "kind": "sound",
                        "label": name,
                        "status": "cancelled" if stop_ev.is_set() else "done",
                        "duration_sec": duration_sec,
                    }
                )
                with self.sfx_state_lock:
                    if self.sfx_active.get("session_id") == session_id:
                        self.sfx_active["playing"] = False
                        self.sfx_active["stop_event"] = None

        threading.Thread(target=_play_sfx, daemon=True).start()
        return {
            "playing": True,
            "position_sec": round(offset, 3),
            "duration_sec": duration_sec,
        }

    def seek_sfx(self, position_sec: float) -> Optional[Dict[str, Any]]:
        with self.sfx_state_lock:
            a = self.sfx_active
            if a.get("audio_data") is None or int(a.get("sr") or 0) <= 0 or not a.get("devices"):
                return None
            snapshot = {
                "sound_id": str(a["id"]),
                "name": str(a["name"]),
                "path": str(a["path"]),
                "audio_data": a["audio_data"],
                "sr": int(a["sr"]),
                "devices": list(a["devices"]),
                "duration_sec": float(a["duration_sec"]),
            }
        clamped_pos = max(0.0, min(snapshot["duration_sec"], float(position_sec)))
        return self.start_sfx_playback(
            sound_id=snapshot["sound_id"],
            name=snapshot["name"],
            path=snapshot["path"],
            audio_data=snapshot["audio_data"],
            sr=snapshot["sr"],
            devices=snapshot["devices"],
            start_offset_sec=clamped_pos,
        )

    def stop_all_sfx(self) -> int:
        with self.sfx_lock:
            count = len(self.active_sfx_stops)
            for ev in self.active_sfx_stops:
                ev.set()
            self.active_sfx_stops.clear()
        with self.sfx_state_lock:
            prev_ev = self.sfx_active.get("stop_event")
            if prev_ev is not None:
                prev_ev.set()
            self.sfx_active["playing"] = False
            self.sfx_active["stop_event"] = None
        return count

    def stop_mic(self) -> None:
        with self.mic_lock:
            self.mic_stop_event.set()

    def register_sfx_stop(self, ev: threading.Event) -> None:
        with self.sfx_lock:
            self.active_sfx_stops.append(ev)

    def unregister_sfx_stop(self, ev: threading.Event) -> None:
        with self.sfx_lock:
            try:
                self.active_sfx_stops.remove(ev)
            except ValueError:
                pass

    def create_song_job(self) -> Tuple[str, Dict[str, Any]]:
        job_id = uuid.uuid4().hex[:12]
        job: Dict[str, Any] = {
            "job_id": job_id,
            "progress": 0,
            "step": "Iniciando...",
            "done": False,
            "error": None,
            "result": None,
            "created_at": time.time(),
            "stop_event": threading.Event(),
        }
        with self.song_lock:
            self.song_jobs[job_id] = job
            self.latest_song_job_id = job_id
        return job_id, job

    def update_song_job(
        self,
        job_id: str,
        *,
        progress: Optional[int] = None,
        step: Optional[str] = None,
        done: Optional[bool] = None,
        error: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self.song_lock:
            job = self.song_jobs.get(job_id)
            if not job:
                return
            if progress is not None:
                job["progress"] = max(0, min(100, int(progress)))
            if step is not None:
                job["step"] = str(step)
            if done is not None:
                job["done"] = bool(done)
            if error is not None:
                job["error"] = error
            if result is not None:
                job["result"] = result

    def cancel_song_job(self, job_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self.song_lock:
            target_id = job_id or self.latest_song_job_id
            if not target_id or target_id not in self.song_jobs:
                return None
            j = self.song_jobs[target_id]
            j["stop_event"].set()
            if not j["done"]:
                j["step"] = "Geração cancelada."
                j["done"] = True
                j["error"] = "Cancelado pelo usuário."
            return {
                "job_id": j["job_id"],
                "cancelled": True,
                "done": j["done"],
            }

    def get_song_job_public(self, job_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self.song_lock:
            target_id = job_id or self.latest_song_job_id
            if not target_id or target_id not in self.song_jobs:
                return None
            j = self.song_jobs[target_id]
            return {
                "job_id": j["job_id"],
                "progress": j["progress"],
                "step": j["step"],
                "done": j["done"],
                "error": j["error"],
                "result": j["result"],
            }


STATE = BridgeState()
_SOUND_RECORDER = AudioRecorder()
_PTT_RECORDER = PushToTalkRecorder()


def _infer_sound_category(fname: str, cfg: dict) -> str:
    cats = cfg.get("sound_categories")
    if isinstance(cats, dict):
        saved = cats.get(fname.lower())
        if saved in ("imported", "ai_cover", "recording"):
            return str(saved)
    stem_low = os.path.splitext(fname)[0].lower()
    if "cover" in stem_low:
        return "ai_cover"
    if stem_low.startswith(("gravação", "gravacao", "rec_")):
        return "recording"
    return "imported"


def _set_sound_category(fname: str, category: str) -> None:
    if category not in ("imported", "ai_cover", "recording"):
        return
    with STATE.config_lock:
        cfg = load_config()
        cats = dict(cfg.get("sound_categories") or {})
        cats[fname.lower()] = category
        cfg["sound_categories"] = cats
        save_config(cfg)


def _remove_sound_category(fname: str) -> None:
    with STATE.config_lock:
        cfg = load_config()
        cats = dict(cfg.get("sound_categories") or {})
        if cats.pop(fname.lower(), None) is not None:
            cfg["sound_categories"] = cats
            save_config(cfg)


class _RealtimeDictationManager:
    """Continuously listens to mic and queues short phrases to TTS almost in real time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._active = False
        self._last_text = ""
        self._last_error = ""
        self._thread: Optional[threading.Thread] = None

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "active": self._active,
                "last_text": self._last_text,
                "error": self._last_error,
            }

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            self._active = False

    def start(self, dev_info: dict, language: str = "pt-BR") -> None:
        self.stop()
        with self._lock:
            prev_thread = self._thread
        if prev_thread and prev_thread.is_alive():
            prev_thread.join(timeout=0.5)
        stop_ev = threading.Event()
        t = threading.Thread(target=self._run, args=(dev_info, language, stop_ev), daemon=True)
        with self._lock:
            self._stop = stop_ev
            self._active = True
            self._last_error = ""
            self._thread = t
        t.start()

    def _speak_chunk_text(self, raw_text: str) -> None:
        text = (raw_text or "").strip()
        if not text:
            return
        with self._lock:
            self._last_text = text
        cfg = load_config()
        use_slang = bool(cfg.get("slang_enabled", True))
        spoken = expand_slang(text, cfg.get("slang_dict", {})) if use_slang else text
        tts_cfg, _eng, _v = _build_tts_config(cfg, {})
        devices = _resolve_playback_devices(cfg)
        if not devices:
            return
        volume = max(0.0, min(2.0, float(cfg.get("volume", 100)) / 100.0))
        ev = threading.Event()
        try:
            audio_data, sr, _used, _cached = asyncio.run(
                synthesize_speech(spoken, tts_cfg, STATE.cache, ev, use_cache=True)
            )
            if not ev.is_set() and len(audio_data) > 0:
                if cfg.get("auto_normalize_lufs", False):
                    audio_data = normalize_audio_lufs(audio_data)
                ve = str(cfg.get("voice_effect") or "none").strip().lower()
                if ve and ve != "none":
                    audio_data = apply_voice_effect(audio_data, sr, ve)
                play_audio_to_devices(
                    audio_data,
                    sr,
                    devices,
                    volume,
                    ev,
                    on_level=STATE.set_output_level,
                    get_live_params=STATE.get_live_params,
                )
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)

    def _run(self, dev_info: dict, language: str, stop_ev: threading.Event) -> None:
        import numpy as np

        src_sr = int(dev_info.get("samplerate") or 48000)
        buf: List[np.ndarray] = []
        buf_lock = threading.Lock()
        speaking_flag = {"active": False, "last_voice": 0.0, "seg_start": 0.0}
        voice_thresh = 0.012
        silence_flush_sec = 0.55
        max_seg_sec = 3.8

        def _cb(indata, _frames, _time_info, _status):
            mono = indata[:, 0] if indata.ndim > 1 else indata
            rms = float(np.sqrt(np.mean(mono * mono)))
            now = time.perf_counter()
            with buf_lock:
                if rms >= voice_thresh:
                    if not speaking_flag["active"]:
                        speaking_flag["active"] = True
                        speaking_flag["seg_start"] = now
                    speaking_flag["last_voice"] = now
                    buf.append(mono.copy())
                elif speaking_flag["active"]:
                    buf.append(mono.copy())

        stream = None
        try:
            stream, src_sr, _ch, _lbl = open_safe_input_stream(dev_info, _cb, prefer_mono=True)
            while not stop_ev.is_set():
                time.sleep(0.08)
                flush_audio = None
                now = time.perf_counter()
                with buf_lock:
                    if speaking_flag["active"] and buf:
                        sil_dur = now - speaking_flag["last_voice"]
                        seg_dur = now - speaking_flag["seg_start"]
                        if sil_dur >= silence_flush_sec or seg_dur >= max_seg_sec:
                            flush_audio = np.concatenate(buf).astype(np.float32)
                            buf.clear()
                            speaking_flag["active"] = False
                if flush_audio is not None and not stop_ev.is_set():
                    def _process(chunk=flush_audio, sr_local=src_sr):
                        try:
                            txt = transcribe_audio_chunk(chunk, sr_local, language=language)
                            if txt and not stop_ev.is_set():
                                self._speak_chunk_text(txt)
                        except Exception as exc:
                            with self._lock:
                                self._last_error = str(exc)

                    threading.Thread(target=_process, daemon=True).start()
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
        finally:
            if stream is not None:
                try:
                    stream.stop()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
            with self._lock:
                self._active = False


_REALTIME_MIC = _RealtimeDictationManager()


def _is_virtual_name(name: str) -> bool:
    low = (name or "").lower()
    return any(k in low for k in VIRTUAL_KEYWORDS)


def _list_devices_payload() -> Dict[str, Any]:
    try:
        outs = get_output_devices()
    except Exception as exc:
        sys.stderr.write(f"[bridge:devices] output query failed: {exc}\n")
        outs = []
    try:
        ins = get_input_devices()
    except Exception as exc:
        sys.stderr.write(f"[bridge:devices] input query failed: {exc}\n")
        ins = []
    has_vb = any(_is_virtual_name(d.get("name", "")) for d in outs)
    return {
        "ok": True,
        "output_devices": outs,
        "input_devices": ins,
        "has_virtual_cable": has_vb,
    }


def _find_device(devices: List[dict], ref: Any) -> Optional[dict]:
    if not devices:
        return None
    if ref is None or ref == "":
        return None
    if isinstance(ref, int) or (isinstance(ref, str) and ref.strip().isdigit()):
        target_id = int(str(ref).strip())
        for d in devices:
            if int(d.get("id", -1)) == target_id:
                return d
    ref_s = str(ref).strip().lower()
    for d in devices:
        if d.get("name", "").strip().lower() == ref_s:
            return d
    for d in devices:
        if ref_s in d.get("name", "").strip().lower():
            return d
    return None


def _resolve_playback_devices(
    cfg: dict,
    output_ref: Any = None,
    monitor_ref: Any = None,
    play_monitor: Optional[bool] = None,
) -> List[dict]:
    outs = get_output_devices()
    if not outs:
        return []

    primary = _find_device(outs, output_ref) or _find_device(outs, cfg.get("output_device"))
    if primary is None:
        primary = next((d for d in outs if _is_virtual_name(d.get("name", ""))), outs[0])

    selected: List[dict] = [primary]

    want_monitor = bool(cfg.get("monitor_enabled", True)) if play_monitor is None else bool(play_monitor)
    if want_monitor:
        mon = _find_device(outs, monitor_ref) or _find_device(outs, cfg.get("monitor_device"))
        if mon is not None and int(mon["id"]) != int(primary["id"]):
            selected.append(mon)

    return selected


def _resolve_input_device(cfg: dict, input_ref: Any = None) -> Optional[dict]:
    ins = get_input_devices()
    if not ins:
        return None
    chosen = _find_device(ins, input_ref) or _find_device(ins, cfg.get("input_device"))
    if chosen is not None:
        return chosen
    non_virtual = next((d for d in ins if not d.get("is_virtual")), None)
    return non_virtual or ins[0]


def _list_sounds_payload(cfg: Optional[dict] = None) -> List[Dict[str, Any]]:
    os.makedirs(SOUNDS_DIR, exist_ok=True)
    if cfg is None:
        cfg = load_config()
    order = [str(x) for x in cfg.get("sound_order", []) if str(x).strip()]
    order_map = {name.lower(): idx for idx, name in enumerate(order)}

    items: List[Dict[str, Any]] = []
    for fname in os.listdir(SOUNDS_DIR):
        ext = os.path.splitext(fname)[1].lower()
        if ext not in SUPPORTED_AUDIO_EXTS:
            continue
        full = os.path.join(SOUNDS_DIR, fname)
        if not os.path.isfile(full):
            continue
        try:
            size = int(os.path.getsize(full))
        except OSError:
            size = 0
        stem = os.path.splitext(fname)[0]
        favs = {str(x).lower() for x in (cfg.get("sound_favorites") or [])}
        tags_map = cfg.get("sound_tags") if isinstance(cfg.get("sound_tags"), dict) else {}
        hotkeys_map = cfg.get("sound_hotkeys") if isinstance(cfg.get("sound_hotkeys"), dict) else {}
        item_tags = tags_map.get(stem) or tags_map.get(fname) or []
        item_hotkey = hotkeys_map.get(stem) or hotkeys_map.get(fname) or ""
        items.append(
            {
                "id": fname,
                "name": stem,
                "filename": fname,
                "path": full,
                "size": size,
                "ext": ext,
                "category": _infer_sound_category(fname, cfg),
                "favorite": (stem.lower() in favs or fname.lower() in favs),
                "tags": [str(t) for t in item_tags] if isinstance(item_tags, list) else [],
                "hotkey": str(item_hotkey),
            }
        )

    items.sort(
        key=lambda x: (
            order_map.get(x["filename"].lower(), order_map.get(x["name"].lower(), 10_000)),
            x["name"].lower(),
        )
    )
    return items


def _resolve_sound_file(ref_id: str = "", ref_name: str = "", ref_path: str = "") -> Optional[str]:
    if ref_path:
        p = str(ref_path).strip()
        if os.path.isfile(p):
            return p
    target = (ref_id or ref_name or "").strip()
    if not target:
        return None
    direct = os.path.join(SOUNDS_DIR, target)
    if os.path.isfile(direct):
        return direct
    target_low = target.lower()
    for fname in os.listdir(SOUNDS_DIR):
        ext = os.path.splitext(fname)[1].lower()
        if ext not in SUPPORTED_AUDIO_EXTS:
            continue
        full = os.path.join(SOUNDS_DIR, fname)
        if not os.path.isfile(full):
            continue
        stem = os.path.splitext(fname)[0]
        if fname.lower() == target_low or stem.lower() == target_low:
            return full
    return None


def _is_within_dir(path: str, directory: str) -> bool:
    try:
        real_path = os.path.realpath(path)
        real_dir = os.path.realpath(directory)
        return os.path.commonpath([real_path, real_dir]) == real_dir and real_path != real_dir
    except Exception:
        return False


def _build_tts_config(cfg: dict, body: dict) -> Tuple[dict, str, str]:
    merged = dict(cfg)
    raw_provider = body.get("provider") or body.get("engine") or cfg.get("engine", "edge")
    engine = PROVIDER_ALIAS_MAP.get(str(raw_provider).strip().lower(), "edge")
    merged["engine"] = engine

    voice = body.get("voice")
    if voice is not None and str(voice).strip():
        v = str(voice).strip()
        if engine == "edge":
            merged["voice"] = v
        elif engine == "kokoro":
            merged["kokoro_voice"] = v
        elif engine == "openai":
            merged["openai_voice"] = v
        elif engine == "elevenlabs":
            merged["elevenlabs_voice_id"] = v
        elif engine == "clone":
            merged["clone_voice"] = v
    else:
        if engine == "edge":
            v = str(merged.get("voice", EDGE_VOICES[0][1]))
        elif engine == "kokoro":
            v = str(merged.get("kokoro_voice", KOKORO_VOICES[0][1]))
        elif engine == "openai":
            v = str(merged.get("openai_voice", OPENAI_VOICES[0][1]))
        elif engine == "elevenlabs":
            v = str(merged.get("elevenlabs_voice_id", ""))
        elif engine == "clone":
            v = str(merged.get("clone_voice", ""))
        else:
            v = "windows-sapi"

    if body.get("rate") is not None:
        merged["rate"] = int(body["rate"])
    if body.get("pitch") is not None:
        merged["pitch"] = int(body["pitch"])
    if body.get("openai_api_key"):
        merged["openai_api_key"] = str(body["openai_api_key"])
    if body.get("openai_model"):
        merged["openai_model"] = str(body["openai_model"])
    if body.get("elevenlabs_api_key"):
        merged["elevenlabs_api_key"] = str(body["elevenlabs_api_key"])
    if body.get("elevenlabs_model"):
        merged["elevenlabs_model"] = str(body["elevenlabs_model"])

    # Synthesize neutral rate/pitch so our unified real-time WSOLA DSP applies
    # volume, speed, and pitch identically and live to ALL engines (including cloned voices).
    merged["rate"] = 0
    merged["pitch"] = 0
    return merged, engine, v


def _run_song_job(job_id: str, params: dict) -> None:
    cfg = load_config()
    with STATE.song_lock:
        job = STATE.song_jobs.get(job_id)
        if not job:
            return
        stop_event: threading.Event = job["stop_event"]

    try:
        source = str(params.get("source") or "").strip()
        if not source:
            source = resolve_song_inputs(
                str(params.get("file_path") or ""),
                str(params.get("dir_path") or ""),
                str(params.get("link_url") or ""),
                str(params.get("last_edited") or ""),
            )
        if not source:
            raise ValueError("Informe um arquivo, diretório ou link de música.")

        start_sec = float(params.get("start_sec") or 0.0)
        duration_sec = float(params.get("duration_sec") if params.get("duration_sec") is not None else 30.0)
        mode = str(params.get("mode") or "seed_vc").strip().lower()
        if mode not in ("seed_vc", "elevenlabs_sts"):
            mode = "seed_vc"
        vocal_vol = float(params.get("vocal_vol") if params.get("vocal_vol") is not None else 1.05)
        inst_vol = float(params.get("inst_vol") if params.get("inst_vol") is not None else 0.80)
        diffusion_steps = int(params.get("diffusion_steps") if params.get("diffusion_steps") is not None else 25)
        auto_f0_adjust = True if params.get("auto_f0_adjust") is None else bool(params["auto_f0_adjust"])
        pitch_semitones = int(round(float(params.get("pitch_semitones") or 0)))

        STATE.update_song_job(job_id, progress=8, step="Resolvendo e baixando áudio...")
        stereo, sr, title = acquire_song_audio(
            source,
            start_sec=start_sec,
            duration_sec=duration_sec,
            stop_event=stop_event,
            on_status=lambda msg: STATE.update_song_job(job_id, step=msg),
        )
        if stop_event.is_set():
            raise RuntimeError("Geração cancelada.")

        custom_title = str(params.get("title") or "").strip()
        if custom_title:
            title = custom_title

        import hashlib

        demucs_cache_key = hashlib.sha256(
            f"{source}|{start_sec:.2f}|{duration_sec:.2f}".encode("utf-8")
        ).hexdigest()[:16]

        STATE.update_song_job(job_id, progress=28, step="Separando vocal e instrumental (Demucs)...")
        vocal_mono, inst_stereo = separate_vocals_demucs(
            stereo,
            sr,
            cache_key=demucs_cache_key,
            stop_event=stop_event,
            on_status=lambda msg: STATE.update_song_job(job_id, step=msg),
        )
        if stop_event.is_set():
            raise RuntimeError("Geração cancelada.")

        if mode == "elevenlabs_sts":
            STATE.update_song_job(job_id, progress=55, step="Convertendo voz (ElevenLabs STS)...")
            api_key = str(params.get("elevenlabs_api_key") or cfg.get("elevenlabs_api_key") or "")
            voice_id = str(params.get("elevenlabs_voice_id") or cfg.get("elevenlabs_voice_id") or "")
            ai_vocal, v_sr = convert_vocal_elevenlabs_sts(
                vocal_mono,
                sr,
                api_key=api_key,
                voice_id=voice_id,
                stop_event=stop_event,
                on_status=lambda msg: STATE.update_song_job(job_id, step=msg),
            )
        else:
            target_ref = str(params.get("target_voice") or params.get("voice") or cfg.get("clone_voice") or "")
            target_wav = resolve_target_voice_path(target_ref)
            if not target_wav:
                raise ValueError("Selecione ou importe uma voz clonada antes de gerar o cover.")
            STATE.update_song_job(job_id, progress=55, step=f"Convertendo vocal com Seed-VC ({diffusion_steps} passos)...")
            ai_vocal, v_sr = convert_vocal_seed_vc(
                vocal_mono,
                sr,
                target_voice_wav=target_wav,
                diffusion_steps=diffusion_steps,
                auto_f0_adjust=auto_f0_adjust,
                pitch_semitones=pitch_semitones,
                stop_event=stop_event,
                on_status=lambda msg: STATE.update_song_job(job_id, step=msg),
            )

        if stop_event.is_set() or len(ai_vocal) == 0:
            raise RuntimeError("Geração cancelada ou áudio vazio.")

        STATE.update_song_job(job_id, progress=84, step="Mixando vocal e instrumental...")
        mixed = mix_vocal_and_instrumental(
            ai_vocal,
            inst_stereo,
            v_sr,
            vocal_vol=vocal_vol,
            inst_vol=inst_vol,
        )

        STATE.update_song_job(job_id, progress=94, step="Salvando na soundboard...")
        out_path = save_song_to_soundboard(mixed, v_sr, title, sounds_dir=SOUNDS_DIR)
        fname = os.path.basename(out_path)
        _set_sound_category(fname, "ai_cover")
        result = {
            "id": fname,
            "name": os.path.splitext(fname)[0],
            "filename": fname,
            "path": out_path,
            "title": title,
            "samplerate": int(v_sr),
            "duration_sec": round(len(mixed) / float(v_sr), 2) if v_sr else 0.0,
        }
        STATE.update_song_job(job_id, progress=100, step="Concluído!", done=True, result=result)
    except Exception as exc:
        if stop_event.is_set():
            STATE.update_song_job(job_id, step="Geração cancelada.", done=True, error="Cancelado pelo usuário.")
        else:
            STATE.update_song_job(job_id, step="Erro na geração", done=True, error=str(exc))


class BridgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep stdout clean for Tauri sidecar logs; print only brief request lines on stderr
        sys.stderr.write(f"[bridge] {self.address_string()} - {fmt % args}\n")

    def _apply_cors(self) -> None:
        origin = self.headers.get("Origin", "")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        else:
            # Allow localhost dev tools cleanly while keeping explicit allowlist semantics
            self.send_header("Access-Control-Allow-Origin", "http://localhost:1420")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
        self.send_header("Access-Control-Max-Age", "86400")

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._apply_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length_str = self.headers.get("Content-Length", "0").strip()
        try:
            length = int(length_str) if length_str else 0
        except ValueError:
            raise ValueError("Cabeçalho Content-Length inválido.")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ValueError(f"JSON inválido: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("O corpo JSON deve ser um objeto.")
        return data

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._apply_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)
        try:
            if path == "/api/health":
                self._send_json(200, {"ok": True, "version": BRIDGE_VERSION})
                return

            if path == "/api/config":
                self._send_json(200, load_config())
                return

            if path == "/api/devices":
                self._send_json(200, _list_devices_payload())
                return

            if path == "/api/tts/voices":
                cfg = load_config()
                el_cached = [
                    {"label": str(item[0]), "id": str(item[1])}
                    for item in cfg.get("elevenlabs_voices_cache", [])
                    if isinstance(item, (list, tuple)) and len(item) == 2
                ]
                cloned = [
                    {"label": name, "id": name, "path": ref}
                    for name, ref in list_cloned_voices()
                ]
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "engines": [{"label": lbl, "id": eid} for lbl, eid in ENGINES],
                        "kokoro_available": kokoro_is_available(),
                        "clone_runtime_available": clone_runtime_available(),
                        "openai_models": list(OPENAI_MODELS),
                        "providers": {
                            "edge": [{"label": lbl, "id": vid} for lbl, vid in EDGE_VOICES],
                            "kokoro": [{"label": lbl, "id": vid} for lbl, vid in KOKORO_VOICES],
                            "windows": [{"label": "Windows Offline (Local)", "id": "windows-sapi"}],
                            "openai": [{"label": lbl, "id": vid} for lbl, vid in OPENAI_VOICES],
                            "elevenlabs": el_cached,
                            "cloned": cloned,
                        },
                    },
                )
                return

            if path == "/api/sounds":
                sounds = _list_sounds_payload()
                self._send_json(200, {"ok": True, "sounds": sounds})
                return

            if path == "/api/sounds/status":
                self._send_json(200, STATE.get_sfx_status())
                return

            if path == "/api/sounds/record/status":
                self._send_json(200, _SOUND_RECORDER.status())
                return

            if path == "/api/queue/status":
                self._send_json(200, STATE.get_queue_status())
                return

            if path == "/api/audio/level":
                self._send_json(200, {"ok": True, "level": STATE.get_output_level()})
                return

            if path == "/api/system/check_update":
                import urllib.request

                latest = BRIDGE_VERSION
                release_url = ""
                update_available = False
                message = "Você está usando a versão mais recente."
                try:
                    req = urllib.request.Request(
                        "https://api.github.com/repos/nosrubii/discord-tts-mic/releases/latest",
                        headers={"User-Agent": f"DiscordAIMic/{BRIDGE_VERSION}"},
                    )
                    with urllib.request.urlopen(req, timeout=4.0) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                        tag = str(data.get("tag_name") or "").lstrip("vV").strip()
                        if tag:
                            latest = tag
                            release_url = str(data.get("html_url") or "")
                            if tag != BRIDGE_VERSION:
                                update_available = True
                                message = f"Nova versão disponível: v{tag}"
                except Exception:
                    message = f"Versão atual: v{BRIDGE_VERSION} (verificação offline)."
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "current_version": BRIDGE_VERSION,
                        "latest_version": latest,
                        "update_available": update_available,
                        "release_url": release_url,
                        "message": message,
                    },
                )
                return

            if path == "/api/voices/cloned":
                voices = []
                for name, ref in list_cloned_voices():
                    samples = get_voice_samples(name)
                    total_dur = round(sum(float(s.get("duration") or 0.0) for s in samples), 2)
                    voices.append(
                        {
                            "id": name,
                            "name": name,
                            "path": ref,
                            "is_file": os.path.isfile(ref),
                            "sample_count": len(samples),
                            "duration": total_dur,
                        }
                    )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "voices": voices,
                        "runtime_available": clone_runtime_available(),
                        "loaded": is_voice_clone_loaded(),
                    },
                )
                return

            if path == "/api/voices/cloned/samples":
                vname = str((qs.get("name") or [""])[0]).strip()
                if not vname:
                    self._send_json(400, {"ok": False, "error": "Parâmetro 'name' é obrigatório."})
                    return
                samples = get_voice_samples(vname)
                total_dur = round(sum(float(s.get("duration") or 0.0) for s in samples), 2)
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "voice_name": vname,
                        "sample_count": len(samples),
                        "total_duration": total_dur,
                        "samples": samples,
                    },
                )
                return

            if path == "/api/voices/cloned/license":
                status = get_voicestudio_license_status()
                self._send_json(200, {"ok": True, "license": status})
                return

            if path == "/api/mic/realtime/status":
                self._send_json(200, {"ok": True, **_REALTIME_MIC.status()})
                return

            if path == "/api/song/runtime":
                rt = get_song_runtime_status()
                self._send_json(200, {"ok": True, **rt})
                return

            if path == "/api/song/status":
                job_id = (qs.get("job_id") or qs.get("id") or [None])[0]
                job = STATE.get_song_job_public(job_id)
                if job is None:
                    self._send_json(404, {"ok": False, "error": "Nenhum job de música encontrado."})
                    return
                self._send_json(200, {"ok": True, **job})
                return

            self._send_json(404, {"ok": False, "error": f"Endpoint não encontrado: GET {path}"})
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            self._send_json(500, {"ok": False, "error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            body = self._read_json_body()

            if path == "/api/config":
                with STATE.config_lock:
                    cfg = load_config()
                    for k, v in body.items():
                        cfg[k] = v
                    save_config(cfg)
                    saved = load_config()
                STATE.set_live_params(
                    volume=body.get("volume"),
                    rate=body.get("rate"),
                    pitch=body.get("pitch"),
                )
                if body.get("soundboard_volume") is not None:
                    STATE.set_sfx_live_volume(float(body["soundboard_volume"]))
                self._send_json(200, {"ok": True, "config": saved})
                return

            if path == "/api/audio/live_params":
                STATE.set_live_params(
                    volume=body.get("volume"),
                    rate=body.get("rate"),
                    pitch=body.get("pitch"),
                )
                vol, spd, pit = STATE.get_live_params()
                self._send_json(200, {"ok": True, "volume": vol, "speed": spd, "pitch": pit})
                return

            if path == "/api/devices/refresh":
                refresh_audio_backend()
                self._send_json(200, _list_devices_payload())
                return

            if path == "/api/tts/speak":
                raw_text = str(body.get("text") or "").strip()
                if not raw_text:
                    self._send_json(400, {"ok": False, "error": "Campo 'text' é obrigatório."})
                    return

                cfg = load_config()
                use_slang = bool(cfg.get("slang_enabled", True)) if body.get("expand_slang") is None else bool(body["expand_slang"])
                spoken_text = expand_slang(raw_text, cfg.get("slang_dict", {})) if use_slang else raw_text

                tts_cfg, engine, voice = _build_tts_config(cfg, body)
                use_cache = True if body.get("use_cache") is None else bool(body["use_cache"])
                vol_pct = float(body["volume"]) if body.get("volume") is not None else float(cfg.get("volume", 100))
                volume = max(0.0, min(2.5, vol_pct / 100.0))
                if body.get("volume") is not None or body.get("rate") is not None or body.get("pitch") is not None:
                    STATE.set_live_params(
                        volume=body.get("volume"),
                        rate=body.get("rate"),
                        pitch=body.get("pitch"),
                    )

                devices = _resolve_playback_devices(
                    cfg,
                    output_ref=body.get("output_device"),
                    monitor_ref=body.get("monitor_device"),
                    play_monitor=body.get("play_monitor"),
                )
                if not devices:
                    self._send_json(400, {"ok": False, "error": "Nenhum dispositivo de saída de áudio encontrado."})
                    return

                interrupt = bool(cfg.get("interrupt_mode", True)) if body.get("interrupt") is None else bool(body["interrupt"])
                job_id = uuid.uuid4().hex[:10]
                stop_ev = threading.Event()
                done_ev = threading.Event()
                result_box: Dict[str, Any] = {}
                item = {
                    "job_id": job_id,
                    "text": spoken_text,
                    "label": raw_text,
                    "provider": engine,
                    "voice": voice,
                    "status": "queued",
                    "timestamp": time.time(),
                    "tts_cfg": tts_cfg,
                    "devices": devices,
                    "volume": volume,
                    "use_cache": use_cache,
                    "stop_ev": stop_ev,
                    "done_ev": done_ev,
                    "result_box": result_box,
                }
                status, queue_len = STATE.enqueue_tts(item, interrupt=interrupt)

                if body.get("wait"):
                    done_ev.wait(timeout=60.0)
                    self._send_json(
                        200 if result_box.get("ok") else 500,
                        {"job_id": job_id, "text": spoken_text, "provider": engine, "voice": voice, "queue_len": queue_len, **result_box},
                    )
                    return

                self._send_json(
                    200,
                    {
                        "ok": True,
                        "status": status,
                        "queue_len": queue_len,
                        "job_id": job_id,
                        "provider": engine,
                        "voice": voice,
                        "text": spoken_text,
                        "devices": [d["name"] for d in devices],
                    },
                )
                return

            if path == "/api/tts/stop":
                _REALTIME_MIC.stop()
                STATE.stop_tts()
                self._send_json(200, {"ok": True, "stopped": True})
                return

            if path == "/api/queue/remove":
                item_id = str(body.get("id") or "").strip()
                if not item_id:
                    self._send_json(400, {"ok": False, "error": "Campo 'id' é obrigatório."})
                    return
                removed = STATE.remove_queue_item(item_id)
                self._send_json(200, {"ok": True, "removed": removed})
                return

            if path == "/api/queue/clear":
                stop_active = bool(body.get("stop_active", False))
                clear_recent = bool(body.get("clear_recent", False))
                STATE.clear_queue(stop_active=stop_active, clear_recent=clear_recent)
                self._send_json(200, {"ok": True})
                return

            if path == "/api/mic/transcribe":
                cfg = load_config()
                dev = _resolve_input_device(cfg, body.get("input_device"))
                if dev is None:
                    self._send_json(400, {"ok": False, "text": "", "error": "Nenhum microfone de entrada encontrado."})
                    return
                auto_silence = bool(cfg.get("stt_auto_silence", True)) if body.get("auto_silence") is None else bool(body["auto_silence"])
                language = str(body.get("language") or "pt-BR")
                stop_ev = threading.Event()
                with STATE.mic_lock:
                    STATE.mic_stop_event.set()
                    STATE.mic_stop_event = stop_ev
                try:
                    text = record_and_transcribe_mic(dev, stop_ev, auto_silence=auto_silence, language=language)
                    self._send_json(200, {"ok": True, "text": text, "device": dev["name"]})
                except Exception as exc:
                    self._send_json(500, {"ok": False, "text": "", "error": str(exc)})
                return

            if path == "/api/mic/stop":
                _REALTIME_MIC.stop()
                STATE.stop_mic()
                self._send_json(200, {"ok": True, "stopped": True})
                return

            if path == "/api/mic/realtime/start":
                cfg = load_config()
                dev = _resolve_input_device(cfg, body.get("input_device"))
                if dev is None:
                    self._send_json(400, {"ok": False, "error": "Nenhum microfone de entrada encontrado."})
                    return
                language = str(body.get("language") or "pt-BR")
                _REALTIME_MIC.start(dev, language=language)
                self._send_json(200, {"ok": True, "active": True, "device": dev["name"]})
                return

            if path == "/api/mic/realtime/stop":
                _REALTIME_MIC.stop()
                self._send_json(200, {"ok": True, "active": False})
                return

            if path == "/api/sounds/play":
                sound_path = _resolve_sound_file(
                    str(body.get("id") or ""),
                    str(body.get("name") or ""),
                    str(body.get("path") or ""),
                )
                if not sound_path:
                    self._send_json(404, {"ok": False, "error": "Som não encontrado na soundboard."})
                    return
                cfg = load_config()
                vol_pct = float(body["volume"]) if body.get("volume") is not None else None
                devices = _resolve_playback_devices(
                    cfg,
                    output_ref=body.get("output_device"),
                    monitor_ref=body.get("monitor_device"),
                    play_monitor=body.get("play_monitor"),
                )
                if not devices:
                    self._send_json(400, {"ok": False, "error": "Nenhum dispositivo de saída de áudio encontrado."})
                    return
                audio_data, sr = load_audio_file(sound_path)
                fname = os.path.basename(sound_path)
                stem = os.path.splitext(fname)[0]
                STATE.start_sfx_playback(
                    sound_id=fname,
                    name=stem,
                    path=sound_path,
                    audio_data=audio_data,
                    sr=sr,
                    devices=devices,
                    start_offset_sec=0.0,
                    volume_pct=vol_pct,
                )
                self._send_json(200, {"ok": True, "id": fname, "name": stem, "path": sound_path})
                return

            if path == "/api/sounds/seek":
                if body.get("position_sec") is None:
                    self._send_json(400, {"ok": False, "error": "Campo 'position_sec' é obrigatório."})
                    return
                pos_sec = float(body["position_sec"])
                res = STATE.seek_sfx(pos_sec)
                if res is None:
                    self._send_json(404, {"ok": False, "error": "Nenhum som ativo para avançar/voltar."})
                    return
                self._send_json(200, {"ok": True, **res})
                return

            if path == "/api/sounds/volume":
                if body.get("volume") is None:
                    self._send_json(400, {"ok": False, "error": "Campo 'volume' é obrigatório."})
                    return
                clamped = STATE.set_sfx_live_volume(float(body["volume"]))
                self._send_json(200, {"ok": True, "volume": round(clamped, 1)})
                return

            if path == "/api/sounds/stop":
                count = STATE.stop_all_sfx()
                self._send_json(200, {"ok": True, "stopped": True, "count": count})
                return

            if path == "/api/sounds/record/start":
                source = str(body.get("source") or "mic").strip().lower()
                cfg = load_config()
                input_dev = _resolve_input_device(cfg, body.get("input_device")) if source == "mic" else None
                mon_name = str(body.get("monitor_device") or cfg.get("monitor_device") or "").strip()
                res = _SOUND_RECORDER.start(source=source, input_device=input_dev, monitor_device_name=mon_name)
                self._send_json(200, res)
                return

            if path == "/api/sounds/record/stop":
                cancel = bool(body.get("cancel", False))
                rec_name = str(body.get("name") or "").strip()
                res = _SOUND_RECORDER.stop(SOUNDS_DIR, name=rec_name, cancel=cancel)
                if cancel:
                    self._send_json(200, res)
                    return
                fname = res["filename"]
                _set_sound_category(fname, "recording")
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "sound": {
                            "id": fname,
                            "name": res["name"],
                            "filename": fname,
                            "path": res["path"],
                            "size": res["size"],
                            "ext": res["ext"],
                            "category": "recording",
                            "duration": res["duration"],
                        },
                    },
                )
                return

            if path == "/api/sounds/waveform":
                src = _resolve_sound_file(
                    str(body.get("id") or ""),
                    str(body.get("name") or ""),
                    str(body.get("path") or ""),
                )
                if not src or not _is_within_dir(src, SOUNDS_DIR):
                    self._send_json(404, {"ok": False, "error": "Som não encontrado na pasta sounds/."})
                    return
                audio_data, sr = load_audio_file(src)
                bins = int(body.get("bins") or 120)
                peaks = compute_waveform_peaks(audio_data, bins=bins)
                fname = os.path.basename(src)
                ch = int(audio_data.shape[1]) if audio_data.ndim > 1 else 1
                dur = round(len(audio_data) / float(sr), 3) if sr > 0 else 0.0
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "name": os.path.splitext(fname)[0],
                        "filename": fname,
                        "path": src,
                        "duration_sec": dur,
                        "samplerate": int(sr),
                        "channels": ch,
                        "peaks": peaks,
                    },
                )
                return

            if path == "/api/sounds/preview_edit":
                src = _resolve_sound_file(
                    str(body.get("id") or ""),
                    str(body.get("name") or ""),
                    str(body.get("path") or ""),
                )
                if not src or not _is_within_dir(src, SOUNDS_DIR):
                    self._send_json(404, {"ok": False, "error": "Som não encontrado na pasta sounds/."})
                    return
                audio_data, sr = load_audio_file(src)
                edited = process_audio_edit(
                    audio_data,
                    sr,
                    start_sec=float(body.get("start_sec") or 0.0),
                    end_sec=float(body["end_sec"]) if body.get("end_sec") is not None else None,
                    gain_db=float(body.get("gain_db") or 0.0),
                    fade_in_sec=float(body.get("fade_in_sec") or 0.0),
                    fade_out_sec=float(body.get("fade_out_sec") or 0.0),
                    normalize=bool(body.get("normalize", False)),
                )
                cfg = load_config()
                vol_pct = float(body["volume"]) if body.get("volume") is not None else None
                devices = _resolve_playback_devices(
                    cfg,
                    output_ref=body.get("output_device"),
                    monitor_ref=body.get("monitor_device"),
                    play_monitor=body.get("play_monitor"),
                )
                if not devices:
                    self._send_json(400, {"ok": False, "error": "Nenhum dispositivo de saída de áudio encontrado."})
                    return
                fname = os.path.basename(src)
                STATE.start_sfx_playback(
                    sound_id=fname,
                    name=f"Prévia · {os.path.splitext(fname)[0]}",
                    path=src,
                    audio_data=edited,
                    sr=sr,
                    devices=devices,
                    start_offset_sec=0.0,
                    volume_pct=vol_pct,
                )
                self._send_json(200, {"ok": True})
                return

            if path == "/api/sounds/edit":
                import soundfile as sf

                src = _resolve_sound_file(
                    str(body.get("id") or ""),
                    str(body.get("name") or ""),
                    str(body.get("path") or ""),
                )
                if not src or not _is_within_dir(src, SOUNDS_DIR):
                    self._send_json(404, {"ok": False, "error": "Som não encontrado na pasta sounds/."})
                    return
                audio_data, sr = load_audio_file(src)
                edited = process_audio_edit(
                    audio_data,
                    sr,
                    start_sec=float(body.get("start_sec") or 0.0),
                    end_sec=float(body["end_sec"]) if body.get("end_sec") is not None else None,
                    gain_db=float(body.get("gain_db") or 0.0),
                    fade_in_sec=float(body.get("fade_in_sec") or 0.0),
                    fade_out_sec=float(body.get("fade_out_sec") or 0.0),
                    normalize=bool(body.get("normalize", False)),
                )

                old_fname = os.path.basename(src)
                old_stem, _old_ext = os.path.splitext(old_fname)
                cfg_now = load_config()
                orig_cat = _infer_sound_category(old_fname, cfg_now)
                save_as_copy = bool(body.get("save_as_copy", False))
                raw_new = str(body.get("new_name") or "").strip()
                if raw_new.lower().endswith(".wav") and len(raw_new) > 4:
                    raw_new = raw_new[:-4]
                clean_new = "".join(c for c in raw_new if c not in '\\/:*?"<>|').strip(" .")

                if save_as_copy:
                    base_stem = clean_new or f"{old_stem} (Editado)"
                    dst = os.path.join(SOUNDS_DIR, f"{base_stem}.wav")
                    idx = 2
                    while os.path.exists(dst):
                        dst = os.path.join(SOUNDS_DIR, f"{base_stem} ({idx}).wav")
                        idx += 1
                    sf.write(dst, edited, int(sr), subtype="PCM_16", format="WAV")
                    new_fname = os.path.basename(dst)
                    new_stem = os.path.splitext(new_fname)[0]
                    _set_sound_category(new_fname, orig_cat)
                else:
                    # Stop active playback if editing the currently playing file
                    st_now = STATE.get_sfx_status()
                    if st_now.get("playing") and os.path.normcase(st_now.get("path", "")) == os.path.normcase(src):
                        STATE.stop_all_sfx()
                    new_stem = old_stem
                    new_fname = f"{new_stem}.wav"
                    dst = os.path.join(SOUNDS_DIR, new_fname)
                    tmp_dst = os.path.join(SOUNDS_DIR, f".__edit_{uuid.uuid4().hex[:8]}.wav")
                    sf.write(tmp_dst, edited, int(sr), subtype="PCM_16", format="WAV")
                    os.replace(tmp_dst, dst)
                    if os.path.normcase(os.path.abspath(src)) != os.path.normcase(os.path.abspath(dst)):
                        try:
                            os.remove(src)
                        except OSError:
                            pass
                        with STATE.config_lock:
                            cfg = load_config()
                            cats = dict(cfg.get("sound_categories") or {})
                            cats.pop(old_fname.lower(), None)
                            cats[new_fname.lower()] = orig_cat
                            cfg["sound_categories"] = cats
                            order = cfg.get("sound_order", [])
                            if isinstance(order, list) and order:
                                cfg["sound_order"] = [
                                    new_fname if str(e).lower() == old_fname.lower() else str(e)
                                    for e in order
                                ]
                            save_config(cfg)
                    else:
                        _set_sound_category(new_fname, orig_cat)

                dur = round(len(edited) / float(sr), 3) if sr > 0 else 0.0
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "sound": {
                            "id": new_fname,
                            "name": new_stem,
                            "filename": new_fname,
                            "path": dst,
                            "size": int(os.path.getsize(dst)),
                            "ext": ".wav",
                            "category": orig_cat,
                            "duration": dur,
                        },
                    },
                )
                return

            if path == "/api/sounds/import":
                src = str(body.get("path") or "").strip().strip('"')
                if not src or not os.path.isfile(src):
                    self._send_json(400, {"ok": False, "error": "Arquivo de áudio inválido ou não encontrado."})
                    return
                ext = os.path.splitext(src)[1].lower()
                if ext not in SUPPORTED_AUDIO_EXTS:
                    self._send_json(400, {"ok": False, "error": f"Formato não suportado: {ext}"})
                    return
                os.makedirs(SOUNDS_DIR, exist_ok=True)
                raw_name = str(body.get("name") or os.path.splitext(os.path.basename(src))[0]).strip()
                clean_name = "".join(c for c in raw_name if c not in '\\/:*?"<>|').strip() or "Som"
                dst = os.path.join(SOUNDS_DIR, f"{clean_name}{ext}")
                idx = 2
                while os.path.exists(dst) and os.path.realpath(dst) != os.path.realpath(src):
                    dst = os.path.join(SOUNDS_DIR, f"{clean_name} ({idx}){ext}")
                    idx += 1
                if os.path.realpath(dst) != os.path.realpath(src):
                    shutil.copy2(src, dst)
                fname = os.path.basename(dst)
                _set_sound_category(fname, "imported")
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "sound": {
                            "id": fname,
                            "name": os.path.splitext(fname)[0],
                            "filename": fname,
                            "path": dst,
                            "size": int(os.path.getsize(dst)),
                            "ext": ext,
                            "category": "imported",
                        },
                    },
                )
                return

            if path == "/api/sounds/rename":
                src = _resolve_sound_file(
                    str(body.get("id") or ""),
                    str(body.get("name") or ""),
                    str(body.get("path") or ""),
                )
                if not src or not _is_within_dir(src, SOUNDS_DIR):
                    self._send_json(404, {"ok": False, "error": "Som não encontrado na pasta sounds/."})
                    return

                old_fname = os.path.basename(src)
                old_stem, ext = os.path.splitext(old_fname)

                raw_new = str(body.get("new_name") or "").strip()
                # Strip duplicate extension if user included it
                if raw_new.lower().endswith(ext.lower()) and len(raw_new) > len(ext):
                    raw_new = raw_new[: -len(ext)]
                clean_stem = "".join(c for c in raw_new if c not in '\\/:*?"<>|').strip(" .")
                if not clean_stem:
                    self._send_json(400, {"ok": False, "error": "Informe um novo nome válido para o som."})
                    return

                new_fname = f"{clean_stem}{ext}"
                dst = os.path.join(SOUNDS_DIR, new_fname)

                same_file = os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(dst))
                if os.path.exists(dst) and not same_file:
                    self._send_json(409, {"ok": False, "error": "Já existe um som com esse nome."})
                    return

                if old_fname != new_fname:
                    if same_file:
                        # Case-only rename on Windows requires hopping through a temporary filename
                        tmp_dst = os.path.join(SOUNDS_DIR, f".__rename_{uuid.uuid4().hex[:8]}{ext}")
                        os.rename(src, tmp_dst)
                        os.rename(tmp_dst, dst)
                    else:
                        os.rename(src, dst)

                with STATE.config_lock:
                    cfg = load_config()
                    order = cfg.get("sound_order", [])
                    cats = dict(cfg.get("sound_categories") or {})
                    cats_changed = False
                    old_cat = cats.pop(old_fname.lower(), None)
                    if old_cat in ("imported", "ai_cover", "recording"):
                        cats[new_fname.lower()] = old_cat
                        cats_changed = True
                    order_changed = False
                    if isinstance(order, list) and order:
                        updated_order = []
                        for entry in order:
                            entry_s = str(entry)
                            if entry_s.lower() == old_fname.lower():
                                updated_order.append(new_fname)
                                order_changed = True
                            elif entry_s.lower() == old_stem.lower():
                                updated_order.append(clean_stem)
                                order_changed = True
                            else:
                                updated_order.append(entry_s)
                        if order_changed:
                            cfg["sound_order"] = updated_order
                    if cats_changed:
                        cfg["sound_categories"] = cats
                    if order_changed or cats_changed:
                        save_config(cfg)
                    new_cat = _infer_sound_category(new_fname, cfg)

                self._send_json(
                    200,
                    {
                        "ok": True,
                        "sound": {
                            "id": new_fname,
                            "name": clean_stem,
                            "filename": new_fname,
                            "path": dst,
                            "size": int(os.path.getsize(dst)),
                            "ext": ext.lower(),
                            "category": new_cat,
                        },
                    },
                )
                return

            if path == "/api/voices/cloned/import":
                if str(body.get("source") or "").strip().lower() == "elevenlabs":
                    cfg = load_config()
                    api_key = str(body.get("api_key") or cfg.get("elevenlabs_api_key") or "")
                    voice_id = str(body.get("voice_id") or cfg.get("elevenlabs_voice_id") or "")
                    voice_name = str(body.get("voice_name") or body.get("name") or cfg.get("elevenlabs_voice_name") or "ElevenLabs Voice")
                    model_id = str(body.get("model_id") or cfg.get("elevenlabs_model") or "eleven_multilingual_v2")
                    name, dst_path = asyncio.run(clone_from_elevenlabs_voice(api_key, voice_id, voice_name, model_id))
                    self._send_json(200, {"ok": True, "voice": {"id": name, "name": name, "path": dst_path}})
                    return

                src = str(body.get("path") or "").strip().strip('"')
                if not src or not os.path.isfile(src):
                    self._send_json(400, {"ok": False, "error": "Informe 'path' de um arquivo de áudio/vídeo válido."})
                    return
                desired_name = body.get("name")
                max_seconds = float(body.get("max_seconds") if body.get("max_seconds") is not None else 18.0)
                ref_text = str(body.get("ref_text") or "")
                name, dst_path = import_cloned_voice(src, desired_name=desired_name, max_seconds=max_seconds, ref_text=ref_text)
                self._send_json(200, {"ok": True, "voice": {"id": name, "name": name, "path": dst_path}})
                return

            if path == "/api/voices/cloned/warmup":
                speaker_wav = body.get("speaker_wav") or body.get("path")
                res = warmup_voice_clone_worker(speaker_wav=str(speaker_wav) if speaker_wav else None)
                self._send_json(200, {"ok": True, "result": res})
                return

            if path == "/api/voices/cloned/prewarm":
                self._send_json(200, prewarm_clone_engine())
                return

            if path == "/api/sounds/meta":
                sname = str(body.get("name") or body.get("id") or "").strip()
                if not sname:
                    self._send_json(400, {"ok": False, "error": "Campo 'name' é obrigatório."})
                    return
                with STATE.config_lock:
                    cfg = load_config()
                    favs = list(cfg.get("sound_favorites") or [])
                    tags_map = dict(cfg.get("sound_tags") or {})
                    hotkeys_map = dict(cfg.get("sound_hotkeys") or {})

                    if body.get("favorite") is not None:
                        want_fav = bool(body["favorite"])
                        favs = [x for x in favs if str(x).lower() != sname.lower()]
                        if want_fav:
                            favs.append(sname)
                    if body.get("tags") is not None and isinstance(body["tags"], list):
                        clean_t = [str(t).strip() for t in body["tags"] if str(t).strip()]
                        if clean_t:
                            tags_map[sname] = clean_t
                        else:
                            tags_map.pop(sname, None)
                    if body.get("hotkey") is not None:
                        hk = str(body["hotkey"]).strip()
                        if hk:
                            hotkeys_map[sname] = hk
                        else:
                            hotkeys_map.pop(sname, None)

                    cfg["sound_favorites"] = favs
                    cfg["sound_tags"] = tags_map
                    cfg["sound_hotkeys"] = hotkeys_map
                    save_config(cfg)
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "sound_favorites": favs,
                        "sound_tags": tags_map,
                        "sound_hotkeys": hotkeys_map,
                    },
                )
                return

            if path == "/api/stt/ptt/start":
                cfg = load_config()
                dev = _resolve_input_device(cfg, body.get("input_device"))
                _PTT_RECORDER.start(dev)
                self._send_json(200, {"ok": True})
                return

            if path == "/api/stt/ptt/stop":
                language = str(body.get("language") or "pt-BR")
                text = _PTT_RECORDER.stop(language=language)
                self._send_json(200, {"ok": True, "text": text})
                return

            if path == "/api/config/export":
                import zipfile

                out_path = str(body.get("path") or "").strip().strip('"')
                if not out_path:
                    self._send_json(400, {"ok": False, "error": "Campo 'path' é obrigatório."})
                    return
                if not out_path.lower().endswith(".zip"):
                    out_path = out_path + ".zip"
                os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
                cfg_data = load_config()
                meta = {
                    "version": BRIDGE_VERSION,
                    "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
                with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("config.json", json.dumps(cfg_data, ensure_ascii=False, indent=2))
                    zf.writestr("metadata.json", json.dumps(meta, ensure_ascii=False, indent=2))
                self._send_json(200, {"ok": True, "path": out_path})
                return

            if path == "/api/config/import":
                import zipfile

                in_path = str(body.get("path") or "").strip().strip('"')
                if not in_path or not os.path.isfile(in_path):
                    self._send_json(404, {"ok": False, "error": "Arquivo de backup .zip não encontrado."})
                    return
                with zipfile.ZipFile(in_path, "r") as zf:
                    if "config.json" not in zf.namelist():
                        self._send_json(400, {"ok": False, "error": "O .zip não contém config.json."})
                        return
                    imported = json.loads(zf.read("config.json").decode("utf-8"))
                    if not isinstance(imported, dict):
                        self._send_json(400, {"ok": False, "error": "config.json inválido no backup."})
                        return
                with STATE.config_lock:
                    cur = load_config()
                    for k, v in imported.items():
                        cur[k] = v
                    save_config(cur)
                    saved = load_config()
                self._send_json(200, {"ok": True, "config": saved})
                return

            if path == "/api/voices/cloned/enhance":
                vname = str(body.get("name") or "").strip()
                src_path = str(body.get("path") or "").strip().strip('"')
                if not vname or not src_path:
                    self._send_json(400, {"ok": False, "error": "Informe 'name' e 'path' da amostra."})
                    return
                res = enhance_cloned_voice(
                    voice_name=vname,
                    src_path=src_path,
                    sample_name=str(body.get("sample_name") or ""),
                    ref_text=str(body.get("ref_text") or ""),
                )
                STATE.cache.clear()
                self._send_json(200, {"ok": True, **res})
                return

            if path == "/api/voices/cloned/samples/delete":
                vname = str(body.get("name") or "").strip()
                sid = str(body.get("sample_id") or "").strip()
                if not vname or not sid:
                    self._send_json(400, {"ok": False, "error": "Informe 'name' e 'sample_id'."})
                    return
                res = delete_voice_sample(voice_name=vname, sample_id=sid)
                STATE.cache.clear()
                self._send_json(200, {"ok": True, **res})
                return

            if path == "/api/voices/cloned/license/accept":
                st = accept_voicestudio_license()
                self._send_json(200, {"ok": True, "license": st})
                return

            if path == "/api/elevenlabs/voices":
                cfg = load_config()
                api_key = str(body.get("api_key") or cfg.get("elevenlabs_api_key") or "").strip()
                if not api_key:
                    self._send_json(400, {"ok": False, "error": "Informe 'api_key' ou configure elevenlabs_api_key."})
                    return
                raw_voices = asyncio.run(fetch_elevenlabs_voices(api_key))
                cfg["elevenlabs_voices_cache"] = [[lbl, vid] for lbl, vid in raw_voices]
                save_config(cfg)
                self._send_json(
                    200,
                    {"ok": True, "voices": [{"label": lbl, "id": vid} for lbl, vid in raw_voices]},
                )
                return

            if path == "/api/song/probe":
                src = str(body.get("source") or body.get("link_url") or body.get("file_path") or "").strip()
                if not src:
                    self._send_json(400, {"ok": False, "error": "Informe uma URL ou arquivo de áudio."})
                    return
                info = probe_song_media(src)
                self._send_json(200, {"ok": True, **info})
                return

            if path == "/api/song/generate":
                job_id, _ = STATE.create_song_job()
                threading.Thread(target=_run_song_job, args=(job_id, body), daemon=True).start()
                self._send_json(200, {"ok": True, "job_id": job_id, "status": "running"})
                return

            if path == "/api/song/cancel":
                job_id = str(body.get("job_id") or body.get("id") or "").strip() or None
                cancelled = STATE.cancel_song_job(job_id)
                if cancelled is None:
                    self._send_json(404, {"ok": False, "error": "Nenhum job de música encontrado para cancelar."})
                    return
                self._send_json(200, {"ok": True, **cancelled})
                return

            self._send_json(404, {"ok": False, "error": f"Endpoint não encontrado: POST {path}"})
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except FileNotFoundError as exc:
            self._send_json(404, {"ok": False, "error": str(exc)})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            self._send_json(500, {"ok": False, "error": str(exc)})

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)
        try:
            body = self._read_json_body()
            ref_id = str((qs.get("id") or [body.get("id") or ""])[0]).strip()
            ref_name = str((qs.get("name") or [body.get("name") or ""])[0]).strip()
            ref_path = str((qs.get("path") or [body.get("path") or ""])[0]).strip()

            if path == "/api/sounds":
                target = _resolve_sound_file(ref_id, ref_name, ref_path)
                if not target or not _is_within_dir(target, SOUNDS_DIR):
                    self._send_json(404, {"ok": False, "error": "Som não encontrado na pasta sounds/."})
                    return
                os.remove(target)
                _remove_sound_category(os.path.basename(target))
                self._send_json(200, {"ok": True, "deleted": os.path.basename(target)})
                return

            if path == "/api/voices/cloned":
                deleted = delete_cloned_voice(
                    name=ref_name or ref_id,
                    path_or_id=ref_path or ref_id,
                )
                if not deleted:
                    self._send_json(404, {"ok": False, "error": "Voz clonada não encontrada."})
                    return

                cfg = load_config()
                cur_clone = str(cfg.get("clone_voice") or "").strip()
                match_keys = {x.lower() for x in (ref_id, ref_name, ref_path) if x}
                if cur_clone and cur_clone.lower() in match_keys:
                    remaining = list_cloned_voices()
                    cfg["clone_voice"] = remaining[0][0] if remaining else ""
                    save_config(cfg)

                self._send_json(200, {"ok": True, "deleted": ref_name or ref_id or os.path.basename(ref_path)})
                return

            self._send_json(404, {"ok": False, "error": f"Endpoint não encontrado: DELETE {path}"})
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            self._send_json(500, {"ok": False, "error": str(exc)})


def main() -> int:
    parser = argparse.ArgumentParser(description="Discord AI Mic Local REST Bridge")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"TCP port on 127.0.0.1 (default: {DEFAULT_PORT})")
    args = parser.parse_args()

    server = ThreadingHTTPServer((DEFAULT_HOST, args.port), BridgeHandler)
    server.daemon_threads = True

    shutdown_started = threading.Event()

    def _handle_signal(signum: int, _frame: Any) -> None:
        if shutdown_started.is_set():
            return
        shutdown_started.set()
        sys.stderr.write(f"[bridge] Received signal {signum}, shutting down...\n")
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    sys.stdout.write(f"[bridge] Listening on http://{DEFAULT_HOST}:{args.port} (v{BRIDGE_VERSION})\n")
    sys.stdout.flush()

    def _bg_warmup_voicestudio() -> None:
        try:
            cfg = load_config()
            if cfg.get("clone_prewarm", False):
                prewarm_clone_engine()
            elif clone_runtime_available() and (cfg.get("engine") == "clone" or len(list_cloned_voices()) > 0):
                warmup_voice_clone_worker()
        except Exception as exc:
            sys.stderr.write(f"[bridge:warmup] {exc}\n")

    threading.Thread(target=_bg_warmup_voicestudio, daemon=True).start()

    try:
        server.serve_forever()
    finally:
        try:
            _SOUND_RECORDER.stop(SOUNDS_DIR, cancel=True)
        except Exception:
            pass
        _REALTIME_MIC.stop()
        STATE.shutdown_tts()
        STATE.stop_all_sfx()
        STATE.stop_mic()
        try:
            shutdown_voice_clone_worker()
        except Exception:
            pass
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
