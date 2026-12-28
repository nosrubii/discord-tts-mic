import json
import os
import re
import threading

import numpy as np
import soundfile as sf


_CONFIG_LOCK = threading.RLock()


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
CACHE_DIR = os.path.join(BASE_DIR, ".tts_cache")
SOUNDS_DIR = os.path.join(BASE_DIR, "sounds")
KOKORO_DIR = os.path.join(BASE_DIR, "models", "kokoro")
CLONED_VOICES_DIR = os.path.join(BASE_DIR, "cloned_voices")
XTTS_DIR = os.path.join(BASE_DIR, "models", "xtts")
VOICESTUDIO_DIR = os.path.join(BASE_DIR, "voicestudio_backend")
VOICESTUDIO_DATA_DIR = os.path.join(BASE_DIR, "models", "voicestudio")

DEFAULT_QUICK_PHRASES = [
    "Sim",
    "Não",
    "Bora!",
    "Já volto",
    "Espera um segundo",
    "Valeu!",
    "Hahaha",
    "Não consigo falar agora, tô digitando",
    "Calma aí",
    "Mandou bem!",
]

DEFAULT_QUICK_HOTKEYS = [
    "Ctrl+Alt+1",
    "Ctrl+Alt+2",
    "Ctrl+Alt+3",
    "Ctrl+Alt+4",
    "Ctrl+Alt+5",
    "Ctrl+Alt+6",
    "Ctrl+Alt+7",
    "Ctrl+Alt+8",
    "Ctrl+Alt+9",
    "Ctrl+Alt+0",
]

DEFAULT_SLANG = {
    "vc": "você",
    "vcs": "vocês",
    "tb": "também",
    "tbm": "também",
    "pq": "porque",
    "blz": "beleza",
    "vlw": "valeu",
    "flw": "falou",
    "tmj": "tamo junto",
    "obg": "obrigado",
    "obgd": "obrigado",
    "pfv": "por favor",
    "pfvr": "por favor",
    "fds": "fim de semana",
    "slc": "cê é louco",
    "pdp": "pode pá",
    "pprt": "papo reto",
    "dps": "depois",
    "hj": "hoje",
    "qnd": "quando",
    "cmg": "comigo",
    "ctg": "contigo",
    "glr": "galera",
    "msm": "mesmo",
    "vdd": "verdade",
    "tlg": "tá ligado",
    "mds": "meu Deus",
    "nd": "nada",
    "td": "tudo",
    "oq": "o que",
    "kd": "cadê",
    "msg": "mensagem",
    "mlk": "moleque",
    "sdd": "saudade",
    "sdds": "saudades",
    "ss": "sim",
    "nn": "não",
    "n": "não",
    "q": "que",
    "eh": "é",
    "ta": "tá",
    "to": "tô",
    "ne": "né",
    "gg": "gê gê",
}

DEFAULT_CONFIG = {
    "output_device": "",
    "monitor_device": "",
    "input_device": "",
    "monitor_enabled": True,
    "stt_auto_silence": True,
    "stt_realtime": False,
    "engine": "edge",
    "voice": "pt-BR-AntonioNeural",
    "kokoro_voice": "pm_alex",
    "clone_voice": "",
    "clone_language": "auto",
    "clone_num_steps": 16,
    "clone_ptbr_accents": True,
    "openai_voice": "coral",
    "openai_model": "gpt-4o-mini-tts",
    "openai_api_key": "",
    "elevenlabs_api_key": "",
    "elevenlabs_voice_id": "",
    "elevenlabs_voice_name": "",
    "elevenlabs_model": "eleven_multilingual_v2",
    "elevenlabs_voices_cache": [],
    "rate": 5,
    "pitch": 0,
    "volume": 100,
    "link_rate_pitch": False,
    "soundboard_volume": 85,
    "interrupt_mode": True,
    "slang_enabled": True,
    "offline_fallback": True,
    "always_on_top": False,
    "theme": "dark",
    "transparent_blur": 45,
    "transparent_opacity": 82,
    "global_hotkey": "Ctrl+Shift+Espaço",
    "quick_hotkey_mode": "Ctrl+Alt+1..0",
    "quick_hotkeys": list(DEFAULT_QUICK_HOTKEYS),
    "radial_hotkey": "Alt+R",
    "radial_confirm_button": "left",
    "radial_selection_mode": "cursor",
    "radial_auto_game_mode": True,
    "radial_items": [],
    "quick_overlay_hotkey": "Alt+T",
    "quick_overlay_auto_hide": True,
    "starter_sounds_seeded": False,
    "dictate_hotkey": "Ctrl+M",
    "stop_hotkey": "Esc",
    "quick_phrases": list(DEFAULT_QUICK_PHRASES),
    "sound_order": [],
    "sound_categories": {},
    "minimize_to_tray": True,
    "autostart_enabled": False,
    "voice_effect": "none",
    "auto_normalize_lufs": False,
    "stt_push_to_talk": False,
    "clone_prewarm": False,
    "onboarding_done": False,
    "voice_presets": [],
    "sound_hotkeys": {},
    "sound_favorites": [],
    "sound_tags": {},
    "slang_dict": dict(DEFAULT_SLANG),
}


def load_config() -> dict:
    with _CONFIG_LOCK:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        saved_keys = set()
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    saved_keys = set(saved.keys())
                    for k, v in saved.items():
                        cfg[k] = v
            except Exception:
                pass
    if not isinstance(cfg.get("quick_phrases"), list) or not cfg["quick_phrases"]:
        cfg["quick_phrases"] = list(DEFAULT_QUICK_PHRASES)

    if not isinstance(cfg.get("quick_hotkeys"), list):
        legacy = str(cfg.get("quick_hotkey_mode", "")).strip()
        digits = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"]
        if legacy in ("Alt+1..8", "Alt+1..0"):
            cfg["quick_hotkeys"] = [f"Alt+{d}" for d in digits]
        elif legacy in ("Ctrl+Shift+1..8", "Ctrl+Shift+1..0"):
            cfg["quick_hotkeys"] = [f"Ctrl+Shift+{d}" for d in digits]
        elif legacy in ("Ctrl+1..8 (Global)", "Ctrl+1..0 (Global)"):
            cfg["quick_hotkeys"] = [f"Ctrl+{d}" for d in digits]
        elif legacy in ("Alt+Num1..8", "Alt+Num1..0"):
            cfg["quick_hotkeys"] = [f"Alt+Num{d}" for d in digits]
        elif legacy in ("Somente na janela", "Desativar todos", "Desativado"):
            cfg["quick_hotkeys"] = ["Desativado"] * 10
        else:
            cfg["quick_hotkeys"] = list(DEFAULT_QUICK_HOTKEYS)

    qhk = [str(x).strip() or "Desativado" for x in cfg["quick_hotkeys"][:10]]
    while len(qhk) < 10:
        qhk.append("Desativado")
    cfg["quick_hotkeys"] = qhk

    if "dictate_hotkey" not in saved_keys or not isinstance(cfg.get("dictate_hotkey"), str):
        cfg["dictate_hotkey"] = "Ctrl+M"
    if "stop_hotkey" not in saved_keys or not isinstance(cfg.get("stop_hotkey"), str):
        cfg["stop_hotkey"] = "Esc"
    if "quick_overlay_hotkey" not in saved_keys or not isinstance(cfg.get("quick_overlay_hotkey"), str):
        cfg["quick_overlay_hotkey"] = "Alt+T"
    if "radial_hotkey" not in saved_keys or not isinstance(cfg.get("radial_hotkey"), str):
        cfg["radial_hotkey"] = "Alt+R"
    mode = str(cfg.get("radial_selection_mode", "cursor")).strip().lower()
    cfg["radial_selection_mode"] = mode if mode in ("cursor", "analog") else "cursor"
    if "radial_auto_game_mode" not in cfg:
        cfg["radial_auto_game_mode"] = True
    else:
        cfg["radial_auto_game_mode"] = bool(cfg.get("radial_auto_game_mode", True))
    raw_radial_items = cfg.get("radial_items")
    if not isinstance(raw_radial_items, list):
        cfg["radial_items"] = []
    else:
        clean_radial: list = []
        for entry in raw_radial_items:
            if not isinstance(entry, dict):
                continue
            kind = str(entry.get("kind", "empty")).strip().lower()
            if kind not in ("sound", "phrase", "empty"):
                kind = "empty"
            item: dict = {"kind": kind}
            if entry.get("sound_name") is not None:
                item["sound_name"] = str(entry["sound_name"])
            if entry.get("phrase") is not None:
                item["phrase"] = str(entry["phrase"])
            if entry.get("label") is not None:
                item["label"] = str(entry["label"])
            clean_radial.append(item)
            if len(clean_radial) >= 8:
                break
        cfg["radial_items"] = clean_radial
    if "global_hotkey" not in saved_keys or not isinstance(cfg.get("global_hotkey"), str):
        cfg["global_hotkey"] = "Ctrl+Shift+Espaço"
    if "link_rate_pitch" not in cfg:
        cfg["link_rate_pitch"] = False
    if "quick_overlay_auto_hide" not in cfg:
        cfg["quick_overlay_auto_hide"] = True
    if "stt_realtime" not in cfg:
        cfg["stt_realtime"] = False
    if not isinstance(cfg.get("clone_language"), str) or not cfg["clone_language"].strip():
        cfg["clone_language"] = "auto"
    try:
        cfg["clone_num_steps"] = max(8, min(64, int(cfg.get("clone_num_steps", 16))))
    except Exception:
        cfg["clone_num_steps"] = 16
    if "clone_ptbr_accents" not in cfg:
        cfg["clone_ptbr_accents"] = True
    else:
        cfg["clone_ptbr_accents"] = bool(cfg["clone_ptbr_accents"])
    if "starter_sounds_seeded" not in cfg:
        cfg["starter_sounds_seeded"] = False

    if not isinstance(cfg.get("sound_order"), list):
        cfg["sound_order"] = []
    else:
        cfg["sound_order"] = [str(x) for x in cfg["sound_order"] if str(x).strip()]
    raw_cats = cfg.get("sound_categories")
    if not isinstance(raw_cats, dict):
        cfg["sound_categories"] = {}
    else:
        clean_cats: dict = {}
        for k, v in raw_cats.items():
            key_s = str(k).strip().lower()
            val_s = str(v).strip().lower()
            if key_s and val_s in ("imported", "ai_cover", "recording"):
                clean_cats[key_s] = val_s
        cfg["sound_categories"] = clean_cats
    cfg["minimize_to_tray"] = True if "minimize_to_tray" not in cfg else bool(cfg.get("minimize_to_tray", True))
    cfg["autostart_enabled"] = bool(cfg.get("autostart_enabled", False))
    ve = str(cfg.get("voice_effect", "none") or "none").strip().lower()
    cfg["voice_effect"] = ve if ve in ("none", "radio", "reverb", "robot", "megaphone", "phone") else "none"
    cfg["auto_normalize_lufs"] = bool(cfg.get("auto_normalize_lufs", False))
    cfg["stt_push_to_talk"] = bool(cfg.get("stt_push_to_talk", False))
    cfg["clone_prewarm"] = bool(cfg.get("clone_prewarm", False))
    cfg["onboarding_done"] = bool(cfg.get("onboarding_done", False))
    if not isinstance(cfg.get("voice_presets"), list):
        cfg["voice_presets"] = []
    else:
        cfg["voice_presets"] = [p for p in cfg["voice_presets"] if isinstance(p, dict)]
    if not isinstance(cfg.get("sound_hotkeys"), dict):
        cfg["sound_hotkeys"] = {}
    else:
        cfg["sound_hotkeys"] = {str(k): str(v) for k, v in cfg["sound_hotkeys"].items() if str(k).strip()}
    if not isinstance(cfg.get("sound_favorites"), list):
        cfg["sound_favorites"] = []
    else:
        cfg["sound_favorites"] = [str(x) for x in cfg["sound_favorites"] if str(x).strip()]
    if not isinstance(cfg.get("sound_tags"), dict):
        cfg["sound_tags"] = {}
    else:
        clean_tags: dict = {}
        for k, v in cfg["sound_tags"].items():
            ks = str(k).strip()
            if ks and isinstance(v, list):
                clean_tags[ks] = [str(t).strip() for t in v if str(t).strip()]
        cfg["sound_tags"] = clean_tags
    if "slang_dict" not in saved_keys or not isinstance(cfg.get("slang_dict"), dict):
        cfg["slang_dict"] = dict(DEFAULT_SLANG)
    return cfg


def save_config(data: dict) -> None:
    with _CONFIG_LOCK:
        tmp_path = f"{CONFIG_PATH}.tmp.{threading.get_ident()}"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
            os.replace(tmp_path, CONFIG_PATH)
        except Exception:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass


_LAUGH_RE = re.compile(r"(?<!\w)(?:k{3,}|(?:rs){2,}|(?:hue){2,}|(?:hua){2,})(?!\w)", re.IGNORECASE)


def expand_slang(text: str, slang_dict: dict) -> str:
    """Expand common PT-BR chat abbreviations and laughs so TTS sounds natural."""
    if not text:
        return text

    result = _LAUGH_RE.sub("hahaha", text)

    if not slang_dict:
        return result

    normalized = {k.strip().lower(): v.strip() for k, v in slang_dict.items() if k.strip() and v.strip()}
    if not normalized:
        return result

    # Sort longest first so multi-char tokens match cleanly
    keys = sorted(normalized.keys(), key=len, reverse=True)
    pattern = re.compile(r"(?<!\w)(" + "|".join(re.escape(k) for k in keys) + r")(?!\w)", re.IGNORECASE)

    def _replace(match: re.Match) -> str:
        token = match.group(1)
        return normalized.get(token.lower(), token)

    return pattern.sub(_replace, result)


def ensure_cloned_voices_dir() -> None:
    """Create the cloned_voices/ directory for zero-shot reference audio clips."""
    os.makedirs(CLONED_VOICES_DIR, exist_ok=True)


def ensure_starter_sounds() -> None:
    """Create the sounds/ directory and populate a few clean built-in SFX if empty."""
    os.makedirs(SOUNDS_DIR, exist_ok=True)
    existing = [
        f
        for f in os.listdir(SOUNDS_DIR)
        if os.path.splitext(f)[1].lower() in (".wav", ".mp3", ".ogg", ".flac")
    ]
    if existing:
        return

    sr = 44100

    # 1. Bip Censura (1000 Hz clean beep)
    t = np.linspace(0, 0.55, int(sr * 0.55), dtype=np.float32)
    env = np.minimum(1.0, np.minimum(t * 80.0, (0.55 - t) * 80.0))
    beep = 0.45 * np.sin(2 * np.pi * 1000 * t) * env
    sf.write(os.path.join(SOUNDS_DIR, "Bip Censura.wav"), beep, sr)

    # 2. Ding! (pleasant bell chime)
    t = np.linspace(0, 0.9, int(sr * 0.9), dtype=np.float32)
    ding = (
        0.5 * np.sin(2 * np.pi * 1046.5 * t) * np.exp(-4.5 * t)
        + 0.25 * np.sin(2 * np.pi * 2093.0 * t) * np.exp(-6.5 * t)
        + 0.12 * np.sin(2 * np.pi * 3136.0 * t) * np.exp(-9.0 * t)
    )
    sf.write(os.path.join(SOUNDS_DIR, "Ding!.wav"), ding.astype(np.float32), sr)

    # 3. Erro / Buzina (descending buzz)
    t1 = np.linspace(0, 0.22, int(sr * 0.22), dtype=np.float32)
    t2 = np.linspace(0, 0.42, int(sr * 0.42), dtype=np.float32)
    n1 = 0.35 * np.tanh(2.5 * np.sin(2 * np.pi * 220 * t1)) * np.exp(-2.0 * t1)
    gap = np.zeros(int(sr * 0.04), dtype=np.float32)
    n2 = 0.35 * np.tanh(2.5 * np.sin(2 * np.pi * 155 * t2)) * np.exp(-2.5 * t2)
    buzzer = np.concatenate([n1, gap, n2])
    sf.write(os.path.join(SOUNDS_DIR, "Erro.wav"), buzzer.astype(np.float32), sr)

    # 4. Level Up (ascending 3-note arpeggio)
    parts = []
    for freq, dur in ((523.25, 0.11), (659.25, 0.11), (783.99, 0.11), (1046.5, 0.32)):
        tt = np.linspace(0, dur, int(sr * dur), dtype=np.float32)
        tone = 0.4 * np.sin(2 * np.pi * freq * tt) * np.exp(-4.0 * tt)
        parts.append(tone)
    sf.write(os.path.join(SOUNDS_DIR, "Level Up.wav"), np.concatenate(parts).astype(np.float32), sr)
