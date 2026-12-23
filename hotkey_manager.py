import ctypes
from ctypes import wintypes
import threading
from typing import Callable, Dict, List, Optional, Tuple


MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

FOCUS_HOTKEY_ID = 1
RADIAL_HOTKEY_ID = 2
DICTATE_HOTKEY_ID = 3
STOP_HOTKEY_ID = 4
QUICK_OVERLAY_HOTKEY_ID = 5
QUICK_HOTKEY_COUNT = 10
QUICK_HOTKEY_BASE_ID = 101  # 101..110 -> phrases 0..9

# Bulk prefix presets for quick-phrase slots 1..10 (users can also customize any slot freely!)
QUICK_PREFIX_PRESETS: List[str] = [
    "Ctrl+Alt+1..0",
    "Alt+1..0",
    "Ctrl+Shift+1..0",
    "Ctrl+1..0 (Global)",
    "Alt+Num1..0",
    "Desativar todos",
]

_NAMED_VKS: Dict[str, int] = {
    "ESPAÇO": 0x20,
    "ESPACO": 0x20,
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "INSERT": 0x2D,
    "INS": 0x2D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PGUP": 0x21,
    "PRIOR": 0x21,
    "PAGEDOWN": 0x22,
    "PGDN": 0x22,
    "NEXT": 0x22,
    "UP": 0x26,
    "↑": 0x26,
    "DOWN": 0x28,
    "↓": 0x28,
    "LEFT": 0x25,
    "←": 0x25,
    "RIGHT": 0x27,
    "→": 0x27,
    "PAUSE": 0x13,
    "NUM*": 0x6A,
    "NUM+": 0x6B,
    "NUM-": 0x6D,
    "NUM.": 0x6E,
    "NUM/": 0x6F,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "\\": 0xDC,
    "`": 0xC0,
}


def build_quick_hotkeys_from_prefix(prefix_name: str) -> List[str]:
    digits = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"]
    p = (prefix_name or "").strip()
    if p in ("Alt+1..0", "Alt+1..8"):
        return [f"Alt+{d}" for d in digits]
    if p in ("Ctrl+Shift+1..0", "Ctrl+Shift+1..8"):
        return [f"Ctrl+Shift+{d}" for d in digits]
    if p in ("Ctrl+1..0 (Global)", "Ctrl+1..8 (Global)"):
        return [f"Ctrl+{d}" for d in digits]
    if p in ("Alt+Num1..0", "Alt+Num1..8"):
        return [f"Alt+Num{d}" for d in digits]
    if p in ("Desativar todos", "Somente na janela", "Desativado"):
        return ["Desativado"] * QUICK_HOTKEY_COUNT
    return [f"Ctrl+Alt+{d}" for d in digits]


def parse_hotkey_string(combo: str) -> Optional[Tuple[int, int]]:
    """
    Parse any free-form hotkey string (e.g. 'Ctrl+Shift+K', 'F8', 'Alt+Num1', 'Ctrl+Alt+Espaço')
    into Win32 (modifiers, vk), or None if disabled/invalid.
    Bare 'Esc' returns None for global registration so it never hijacks games' Escape key.
    """
    raw = (combo or "").strip()
    if not raw or raw.lower() in ("desativado", "somente na janela", "desativar todos", "nenhum", "none"):
        return None

    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if not parts:
        return None

    mods = 0
    key_token = None
    for idx, part in enumerate(parts):
        low = part.lower()
        if idx < len(parts) - 1:
            if low in ("ctrl", "control"):
                mods |= MOD_CONTROL
                continue
            if low == "alt":
                mods |= MOD_ALT
                continue
            if low == "shift":
                mods |= MOD_SHIFT
                continue
        key_token = part

    if not key_token:
        return None

    up = key_token.upper()
    if up in ("ESC", "ESCAPE") and mods == 0:
        return None

    if len(up) == 1 and "A" <= up <= "Z":
        return mods, ord(up)
    if len(up) == 1 and "0" <= up <= "9":
        return mods, ord(up)
    if up.startswith("F") and up[1:].isdigit():
        fn = int(up[1:])
        if 1 <= fn <= 12:
            return mods, 0x70 + (fn - 1)
    if up.startswith("NUM") and len(up) == 4 and "0" <= up[3] <= "9":
        return mods, 0x60 + int(up[3])
    if up in _NAMED_VKS:
        return mods, _NAMED_VKS[up]

    return None


def format_tk_key_event(event) -> Optional[str]:
    """Convert a Tkinter <KeyPress> event into a canonical free-form hotkey string."""
    ks = (getattr(event, "keysym", "") or "").strip()
    kc = int(getattr(event, "keycode", 0) or 0)
    state = int(getattr(event, "state", 0) or 0)

    ignored_syms = {
        "Control_L",
        "Control_R",
        "Shift_L",
        "Shift_R",
        "Alt_L",
        "Alt_R",
        "Win_L",
        "Win_R",
        "Super_L",
        "Super_R",
        "Caps_Lock",
        "Num_Lock",
        "Scroll_Lock",
    }
    if ks in ignored_syms:
        return None

    mods: List[str] = []
    if state & 0x0004:
        mods.append("Ctrl")
    if state & 0x20000 or state & 0x0008:
        mods.append("Alt")
    if state & 0x0001:
        mods.append("Shift")

    key_name: Optional[str] = None
    if 65 <= kc <= 90:
        key_name = chr(kc)
    elif 48 <= kc <= 57:
        key_name = chr(kc)
    elif 112 <= kc <= 123:
        key_name = f"F{kc - 111}"
    elif 96 <= kc <= 105:
        key_name = f"Num{kc - 96}"
    else:
        kp_map = {
            "KP_0": "Num0",
            "KP_1": "Num1",
            "KP_2": "Num2",
            "KP_3": "Num3",
            "KP_4": "Num4",
            "KP_5": "Num5",
            "KP_6": "Num6",
            "KP_7": "Num7",
            "KP_8": "Num8",
            "KP_9": "Num9",
            "KP_Multiply": "Num*",
            "KP_Add": "Num+",
            "KP_Subtract": "Num-",
            "KP_Decimal": "Num.",
            "KP_Divide": "Num/",
            "space": "Espaço",
            "Tab": "Tab",
            "ISO_Left_Tab": "Tab",
            "Return": "Enter",
            "Escape": "Esc",
            "BackSpace": "Backspace",
            "Insert": "Insert",
            "Delete": "Delete",
            "Home": "Home",
            "End": "End",
            "Prior": "PageUp",
            "Next": "PageDown",
            "Up": "↑",
            "Down": "↓",
            "Left": "←",
            "Right": "→",
            "Pause": "Pause",
            "minus": "-",
            "equal": "=",
            "bracketleft": "[",
            "bracketright": "]",
            "semicolon": ";",
            "apostrophe": "'",
            "comma": ",",
            "period": ".",
            "slash": "/",
            "backslash": "\\",
            "grave": "`",
        }
        if ks in kp_map:
            key_name = kp_map[ks]
        elif len(ks) == 1 and ks.isalpha():
            key_name = ks.upper()
        elif len(ks) == 1 and ks.isdigit():
            key_name = ks

    if not key_name:
        return None
    if parse_hotkey_string("+".join(mods + [key_name])) is None and key_name != "Esc":
        return None
    return "+".join(mods + [key_name])


def hotkey_to_tk_bind(combo: str) -> Optional[str]:
    """Convert a hotkey string like 'Ctrl+M' or 'Esc' into a Tk bind sequence like '<Control-Key-m>'."""
    raw = (combo or "").strip()
    if not raw or raw.lower() in ("desativado", "nenhum", "none"):
        return None

    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if not parts:
        return None

    tk_mods: List[str] = []
    key_token = parts[-1]
    for part in parts[:-1]:
        low = part.lower()
        if low in ("ctrl", "control"):
            tk_mods.append("Control")
        elif low == "alt":
            tk_mods.append("Alt")
        elif low == "shift":
            tk_mods.append("Shift")

    up = key_token.upper()
    tk_key_map = {
        "ESPAÇO": "space",
        "ESPACO": "space",
        "SPACE": "space",
        "TAB": "Tab",
        "ENTER": "Return",
        "ESC": "Escape",
        "ESCAPE": "Escape",
        "BACKSPACE": "BackSpace",
        "INSERT": "Insert",
        "DELETE": "Delete",
        "HOME": "Home",
        "END": "End",
        "PAGEUP": "Prior",
        "PAGEDOWN": "Next",
        "↑": "Up",
        "DOWN": "Down",
        "↓": "Down",
        "LEFT": "Left",
        "←": "Left",
        "RIGHT": "Right",
        "→": "Right",
        "UP": "Up",
        "PAUSE": "Pause",
    }
    if up in tk_key_map:
        ksym = tk_key_map[up]
    elif up.startswith("F") and up[1:].isdigit():
        ksym = up
    elif up.startswith("NUM") and len(up) == 4 and up[3].isdigit():
        ksym = f"KP_{up[3]}"
    elif len(key_token) == 1 and key_token.isalnum():
        ksym = key_token.lower()
    else:
        return None

    prefix = "-".join(tk_mods)
    return f"<{prefix}-{ksym}>" if prefix else f"<{ksym}>"


class GlobalHotkeyManager:
    """Anti-cheat-friendly Win32 RegisterHotKey listener for free-form global hotkeys & 10 quick phrases."""

    def __init__(
        self,
        on_focus: Callable[[], None],
        on_quick_phrase: Optional[Callable[[int], None]] = None,
        on_radial: Optional[Callable[[], None]] = None,
        on_dictate: Optional[Callable[[], None]] = None,
        on_stop: Optional[Callable[[], None]] = None,
        on_quick_overlay: Optional[Callable[[], None]] = None,
    ):
        self.on_focus = on_focus
        self.on_quick_phrase = on_quick_phrase
        self.on_radial = on_radial
        self.on_dictate = on_dictate
        self.on_stop = on_stop
        self.on_quick_overlay = on_quick_overlay
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._ready = threading.Event()
        self._result: Dict[str, object] = {
            "focus_ok": True,
            "radial_ok": True,
            "dictate_ok": True,
            "stop_ok": True,
            "quick_overlay_ok": True,
            "quick_ok": 0,
            "quick_total": 0,
        }

    def configure(
        self,
        focus_hotkey: str,
        quick_hotkeys,
        radial_hotkey: str = "Desativado",
        dictate_hotkey: str = "Desativado",
        stop_hotkey: str = "Desativado",
        quick_overlay_hotkey: str = "Desativado",
    ) -> Dict[str, object]:
        self.stop()

        if isinstance(quick_hotkeys, str):
            quick_list = build_quick_hotkeys_from_prefix(quick_hotkeys)
        else:
            quick_list = list(quick_hotkeys or [])[:QUICK_HOTKEY_COUNT]

        registrations: List[Tuple[int, int, int]] = []
        seen_combos = set()

        def _add_reg(hk_id: int, spec: Optional[Tuple[int, int]]) -> bool:
            if spec is None:
                return False
            if spec in seen_combos:
                return False
            seen_combos.add(spec)
            registrations.append((hk_id, spec[0], spec[1]))
            return True

        focus_spec = parse_hotkey_string(focus_hotkey)
        radial_spec = parse_hotkey_string(radial_hotkey)
        dictate_spec = parse_hotkey_string(dictate_hotkey)
        stop_spec = parse_hotkey_string(stop_hotkey)
        quick_overlay_spec = parse_hotkey_string(quick_overlay_hotkey)

        has_focus = _add_reg(FOCUS_HOTKEY_ID, focus_spec)
        has_radial = _add_reg(RADIAL_HOTKEY_ID, radial_spec) if self.on_radial is not None else False
        has_dictate = _add_reg(DICTATE_HOTKEY_ID, dictate_spec) if self.on_dictate is not None else False
        has_stop = _add_reg(STOP_HOTKEY_ID, stop_spec) if self.on_stop is not None else False
        has_quick_overlay = _add_reg(QUICK_OVERLAY_HOTKEY_ID, quick_overlay_spec) if self.on_quick_overlay is not None else False

        quick_total = 0
        if self.on_quick_phrase is not None:
            for idx, combo in enumerate(quick_list):
                q_spec = parse_hotkey_string(combo)
                if _add_reg(QUICK_HOTKEY_BASE_ID + idx, q_spec):
                    quick_total += 1

        if not registrations:
            self._result = {
                "focus_ok": True,
                "radial_ok": True,
                "dictate_ok": True,
                "stop_ok": True,
                "quick_overlay_ok": True,
                "quick_ok": 0,
                "quick_total": 0,
            }
            return dict(self._result)

        self._ready.clear()
        self._result = {
            "focus_ok": not has_focus,
            "radial_ok": not has_radial,
            "dictate_ok": not has_dictate,
            "stop_ok": not has_stop,
            "quick_overlay_ok": not has_quick_overlay,
            "quick_ok": 0,
            "quick_total": quick_total,
        }
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(registrations, has_focus, has_radial, has_dictate, has_stop, has_quick_overlay, quick_total),
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=1.5)
        return dict(self._result)

    def _run_loop(
        self,
        registrations: List[Tuple[int, int, int]],
        has_focus: bool,
        has_radial: bool,
        has_dictate: bool,
        has_stop: bool,
        has_quick_overlay: bool,
        quick_total: int,
    ) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        registered_ids: List[int] = []
        focus_ok = not has_focus
        radial_ok = not has_radial
        dictate_ok = not has_dictate
        stop_ok = not has_stop
        quick_overlay_ok = not has_quick_overlay
        quick_ok = 0

        for hk_id, mods, vk in registrations:
            ok = bool(user32.RegisterHotKey(None, hk_id, mods | MOD_NOREPEAT, vk))
            if ok:
                registered_ids.append(hk_id)
                if hk_id == FOCUS_HOTKEY_ID:
                    focus_ok = True
                elif hk_id == RADIAL_HOTKEY_ID:
                    radial_ok = True
                elif hk_id == DICTATE_HOTKEY_ID:
                    dictate_ok = True
                elif hk_id == STOP_HOTKEY_ID:
                    stop_ok = True
                elif hk_id == QUICK_OVERLAY_HOTKEY_ID:
                    quick_overlay_ok = True
                elif QUICK_HOTKEY_BASE_ID <= hk_id < QUICK_HOTKEY_BASE_ID + QUICK_HOTKEY_COUNT:
                    quick_ok += 1

        self._result = {
            "focus_ok": focus_ok,
            "radial_ok": radial_ok,
            "dictate_ok": dictate_ok,
            "stop_ok": stop_ok,
            "quick_overlay_ok": quick_overlay_ok,
            "quick_ok": quick_ok,
            "quick_total": quick_total,
        }
        self._ready.set()

        if not registered_ids:
            return

        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    hk_id = int(msg.wParam)
                    try:
                        if hk_id == FOCUS_HOTKEY_ID:
                            self.on_focus()
                        elif hk_id == RADIAL_HOTKEY_ID and self.on_radial is not None:
                            self.on_radial()
                        elif hk_id == DICTATE_HOTKEY_ID and self.on_dictate is not None:
                            self.on_dictate()
                        elif hk_id == STOP_HOTKEY_ID and self.on_stop is not None:
                            self.on_stop()
                        elif hk_id == QUICK_OVERLAY_HOTKEY_ID and self.on_quick_overlay is not None:
                            self.on_quick_overlay()
                        elif (
                            QUICK_HOTKEY_BASE_ID <= hk_id < QUICK_HOTKEY_BASE_ID + QUICK_HOTKEY_COUNT
                            and self.on_quick_phrase is not None
                        ):
                            self.on_quick_phrase(hk_id - QUICK_HOTKEY_BASE_ID)
                    except Exception:
                        pass
        finally:
            for hk_id in registered_ids:
                user32.UnregisterHotKey(None, hk_id)

    def stop(self) -> None:
        if self._thread is not None and self._thread.is_alive() and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
            self._thread.join(timeout=1.0)
        self._thread = None
        self._thread_id = None


def bring_tk_window_to_front(root) -> None:
    """Reliably restore and focus a Tkinter window on Windows even from another app."""
    try:
        root.deiconify()
        was_topmost = bool(root.attributes("-topmost"))
        root.attributes("-topmost", True)
        root.lift()
        root.update_idletasks()

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE (also un-minimizes frameless windows)
        fg_hwnd = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0

        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(fg_tid, cur_tid, True)
            user32.SetForegroundWindow(hwnd)
            user32.AttachThreadInput(fg_tid, cur_tid, False)
        else:
            user32.SetForegroundWindow(hwnd)

        root.focus_force()
        if not was_topmost:
            root.after(150, lambda: root.attributes("-topmost", False))
    except Exception:
        try:
            root.deiconify()
            root.lift()
            root.focus_force()
        except Exception:
            pass
