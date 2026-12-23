import json
import os
import re

import numpy as np
import soundfile as sf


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
    "engine": "edge",
    "voice": "pt-BR-AntonioNeural",
    "kokoro_voice": "pm_alex",
    "clone_voice": "",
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
    "quick_overlay_hotkey": "Alt+T",
    "quick_overlay_auto_hide": True,
    "starter_sounds_seeded": False,
    "dictate_hotkey": "Ctrl+M",
    "stop_hotkey": "Esc",
    "quick_phrases": list(DEFAULT_QUICK_PHRASES),
    "sound_order": [],
    "slang_dict": dict(DEFAULT_SLANG),
}


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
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

    if not isinstance(cfg.get("dictate_hotkey"), str) or not cfg["dictate_hotkey"].strip():
        cfg["dictate_hotkey"] = "Ctrl+M"
    if not isinstance(cfg.get("stop_hotkey"), str) or not cfg["stop_hotkey"].strip():
        cfg["stop_hotkey"] = "Esc"
    if not isinstance(cfg.get("quick_overlay_hotkey"), str) or not cfg["quick_overlay_hotkey"].strip():
        cfg["quick_overlay_hotkey"] = "Alt+T"
    if "quick_overlay_auto_hide" not in cfg:
        cfg["quick_overlay_auto_hide"] = True
    if "starter_sounds_seeded" not in cfg:
        cfg["starter_sounds_seeded"] = False

    if not isinstance(cfg.get("sound_order"), list):
        cfg["sound_order"] = []
    else:
        cfg["sound_order"] = [str(x) for x in cfg["sound_order"] if str(x).strip()]
    if not isinstance(cfg.get("slang_dict"), dict):
        cfg["slang_dict"] = dict(DEFAULT_SLANG)
    return cfg


def save_config(data: dict) -> None:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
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
