import ctypes
from ctypes import wintypes
import queue
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, Dict, Optional, Set, Tuple

from hotkey_manager import MOD_ALT, MOD_CONTROL, MOD_SHIFT, parse_hotkey_string
from icons import get_icon
from themes import (
    FONTS,
    OVERLAY_CHROMA_KEY,
    apply_overlay_backdrop,
    force_overlay_topmost_noactivate,
    get_cursor_pos,
    get_overlay_monitor_rect,
    get_window_rect,
)
from ui_widgets import RoundedButton, RoundedCard


PLACEHOLDER_TEXT = "Digite o que deseja falar..."

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x00000010

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_SNAPSHOT = 0x2C
VK_DELETE = 0x2E
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_NUMLOCK = 0x90
VK_SCROLL = 0x91
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5

_MODIFIER_VKS = {
    VK_SHIFT,
    VK_CONTROL,
    VK_MENU,
    VK_LSHIFT,
    VK_RSHIFT,
    VK_LCONTROL,
    VK_RCONTROL,
    VK_LMENU,
    VK_RMENU,
    VK_LWIN,
    VK_RWIN,
    VK_CAPITAL,
    VK_NUMLOCK,
    VK_SCROLL,
}


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


_HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

_u32 = ctypes.windll.user32
_k32 = ctypes.windll.kernel32

_u32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
_u32.SetWindowsHookExW.restype = ctypes.c_void_p

_u32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
_u32.CallNextHookEx.restype = ctypes.c_ssize_t

_u32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
_u32.UnhookWindowsHookEx.restype = wintypes.BOOL

_u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_u32.GetMessageW.restype = wintypes.BOOL

_u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.PostThreadMessageW.restype = wintypes.BOOL

_u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_u32.GetAsyncKeyState.restype = ctypes.c_short

_u32.GetKeyState.argtypes = [ctypes.c_int]
_u32.GetKeyState.restype = ctypes.c_short

_u32.GetForegroundWindow.argtypes = []
_u32.GetForegroundWindow.restype = wintypes.HWND

_u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_u32.GetWindowThreadProcessId.restype = wintypes.DWORD

_u32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
_u32.GetKeyboardLayout.restype = ctypes.c_void_p

_u32.ToUnicodeEx.argtypes = [
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_ubyte),
    ctypes.c_wchar_p,
    ctypes.c_int,
    wintypes.UINT,
    ctypes.c_void_p,
]
_u32.ToUnicodeEx.restype = ctypes.c_int

_k32.GetCurrentThreadId.argtypes = []
_k32.GetCurrentThreadId.restype = wintypes.DWORD


class NoActivateKeyboardHook:
    """
    Temporary low-level Win32 keyboard hook active ONLY while QuickSpeakOverlay is open.
    Captures typing (including PT-BR ABNT2 dead keys and AltGr) without stealing foreground
    focus from the active game or application.
    """

    def __init__(
        self,
        on_action: Callable[[str, Optional[str]], None],
        get_toggle_spec: Callable[[], Optional[Tuple[int, int]]],
    ):
        self.on_action = on_action
        self.get_toggle_spec = get_toggle_spec
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hook_handle: Optional[int] = None
        self._hook_proc = None
        self._ready = threading.Event()
        self._swallowed_vks: Set[int] = set()
        self.installed: bool = False

    @staticmethod
    def _is_down(vk: int) -> bool:
        return bool(_u32.GetAsyncKeyState(int(vk)) & 0x8000)

    def _build_key_state(self, shift: bool, l_ctrl: bool, r_ctrl: bool, l_alt: bool, r_alt: bool):
        state = (ctypes.c_ubyte * 256)()
        if shift:
            state[VK_SHIFT] = 0x80
        if l_ctrl or r_ctrl:
            state[VK_CONTROL] = 0x80
        if l_ctrl:
            state[VK_LCONTROL] = 0x80
        if r_ctrl:
            state[VK_RCONTROL] = 0x80
        if l_alt or r_alt:
            state[VK_MENU] = 0x80
        if l_alt:
            state[VK_LMENU] = 0x80
        if r_alt:
            state[VK_RMENU] = 0x80
        if _u32.GetKeyState(VK_CAPITAL) & 0x0001:
            state[VK_CAPITAL] = 0x01
        return state

    def start(self) -> bool:
        self.stop()
        self._swallowed_vks.clear()
        self._ready.clear()
        self.installed = False
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=1.0)
        return self.installed

    def stop(self) -> None:
        if self._thread is not None and self._thread.is_alive() and self._thread_id:
            try:
                _u32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
            self._thread.join(timeout=0.6)
        self._thread = None
        self._thread_id = None
        self._hook_handle = None
        self._hook_proc = None
        self._swallowed_vks.clear()
        self.installed = False

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run_loop(self) -> None:
        self._thread_id = int(_k32.GetCurrentThreadId())

        def _callback(n_code: int, w_param: int, l_param: int) -> int:
            if n_code < 0:
                return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

            info = ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
            vk = int(info.vkCode)
            scan = int(info.scanCode)
            flags = int(info.flags)

            if flags & LLKHF_INJECTED:
                return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

            if vk in _MODIFIER_VKS:
                return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

            msg_id = int(w_param)
            if msg_id in (WM_KEYUP, WM_SYSKEYUP):
                if vk in self._swallowed_vks:
                    self._swallowed_vks.discard(vk)
                    return 1
                return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

            if msg_id not in (WM_KEYDOWN, WM_SYSKEYDOWN):
                return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

            l_ctrl = self._is_down(VK_LCONTROL)
            r_ctrl = self._is_down(VK_RCONTROL)
            l_alt = self._is_down(VK_LMENU)
            r_alt = self._is_down(VK_RMENU)
            shift = self._is_down(VK_SHIFT)
            ctrl = l_ctrl or r_ctrl
            alt = l_alt or r_alt
            win_down = self._is_down(VK_LWIN) or self._is_down(VK_RWIN)

            # Never swallow system / window-management combos
            if win_down or (alt and vk in (VK_TAB, 0x73)) or (ctrl and alt and vk == VK_DELETE):
                return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

            # Toggle hotkey closes the box cleanly without passing through
            toggle_spec = self.get_toggle_spec()
            if toggle_spec is not None:
                mods = (MOD_CONTROL if ctrl else 0) | (MOD_ALT if alt else 0) | (MOD_SHIFT if shift else 0)
                if (mods, vk) == toggle_spec:
                    self._swallowed_vks.add(vk)
                    self.on_action("close", None)
                    return 1

            # Core editing & navigation keys
            if vk == VK_ESCAPE:
                self._swallowed_vks.add(vk)
                self.on_action("close", None)
                return 1
            if vk == VK_RETURN:
                self._swallowed_vks.add(vk)
                self.on_action("submit", None)
                return 1
            if vk == VK_BACK:
                self._swallowed_vks.add(vk)
                self.on_action("ctrl_backspace" if ctrl else "backspace", None)
                return 1
            if vk == VK_DELETE:
                self._swallowed_vks.add(vk)
                self.on_action("delete", None)
                return 1
            if vk in (VK_LEFT, VK_RIGHT, VK_HOME, VK_END):
                self._swallowed_vks.add(vk)
                key_name = {VK_LEFT: "left", VK_RIGHT: "right", VK_HOME: "home", VK_END: "end"}[vk]
                self.on_action(f"nav:{key_name}:{1 if shift else 0}:{1 if ctrl else 0}", None)
                return 1

            # Editing Ctrl shortcuts (not AltGr)
            if ctrl and not alt and not r_alt:
                if vk == ord("A"):
                    self._swallowed_vks.add(vk)
                    self.on_action("select_all", None)
                    return 1
                if vk == ord("C"):
                    self._swallowed_vks.add(vk)
                    self.on_action("copy", None)
                    return 1
                if vk == ord("X"):
                    self._swallowed_vks.add(vk)
                    self.on_action("cut", None)
                    return 1
                if vk == ord("V"):
                    self._swallowed_vks.add(vk)
                    self.on_action("paste", None)
                    return 1

            # Let non-editing global hotkeys (Radial Alt+R, Quick Phrases Ctrl+Alt+1..0, etc.) pass through
            # Note: on ABNT2, AltGr triggers RAlt (often paired with LCtrl), so allow RAlt through to ToUnicodeEx!
            if (l_alt and not r_alt) or (ctrl and not r_alt):
                return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

            # Function / media / PrintScreen keys pass through
            if (0x70 <= vk <= 0x87) or (0xA6 <= vk <= 0xB7) or vk == VK_SNAPSHOT:
                return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

            # Translate using foreground thread's keyboard layout (supports PT-BR ABNT2 dead keys + AltGr)
            fg_hwnd = _u32.GetForegroundWindow()
            fg_tid = _u32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
            hkl = _u32.GetKeyboardLayout(fg_tid)
            key_state = self._build_key_state(shift, l_ctrl, r_ctrl, l_alt, r_alt)
            buf = ctypes.create_unicode_buffer(8)
            rc = _u32.ToUnicodeEx(vk, scan, key_state, buf, 8, 0, hkl)

            if rc == -1:
                # Dead key buffered (e.g., ´, ~, ^, `) -> swallow and wait for next character
                self._swallowed_vks.add(vk)
                return 1
            if rc > 0:
                chars = "".join(ch for ch in buf.value[:rc] if ord(ch) >= 32)
                if chars:
                    self._swallowed_vks.add(vk)
                    self.on_action("char", chars)
                    return 1

            return _u32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

        self._hook_proc = _HOOKPROC(_callback)
        self._hook_handle = _u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        self.installed = bool(self._hook_handle)
        self._ready.set()

        if not self._hook_handle:
            return

        msg = wintypes.MSG()
        try:
            while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            try:
                if self._hook_handle:
                    _u32.UnhookWindowsHookEx(self._hook_handle)
            except Exception:
                pass
            self._hook_handle = None
            self.installed = False


class QuickSpeakOverlay:
    """
    Modern Spotlight-style floating text-input overlay centered on the foreground app's monitor.
    Shares the exact same WS_EX_NOACTIVATE, chroma-key, and Transparent properties as RadialWheelOverlay:
    never steals focus from games or apps, while capturing PT-BR typing via a temporary keyboard hook.
    """

    def __init__(
        self,
        root: tk.Tk,
        get_theme_fn: Callable[[], Dict[str, str]],
        get_transparent_settings_fn: Callable[[], tuple],
        get_auto_hide_fn: Callable[[], bool],
        set_auto_hide_fn: Callable[[bool], None],
        get_hotkey_label_fn: Callable[[], str],
        on_speak_fn: Callable[[str], None],
        get_voice_label_fn: Optional[Callable[[], str]] = None,
    ):
        self.root = root
        self.get_theme = get_theme_fn
        self.get_transparent_settings = get_transparent_settings_fn
        self.get_auto_hide = get_auto_hide_fn
        self.set_auto_hide = set_auto_hide_fn
        self.get_hotkey_label = get_hotkey_label_fn
        self.on_speak = on_speak_fn
        self.get_voice_label = get_voice_label_fn

        self.win: Optional[tk.Toplevel] = None
        self.w = 600
        self.h = 114

        self._text: str = ""
        self._cursor: int = 0
        self._sel_anchor: Optional[int] = None
        self._scroll_x: int = 0
        self._caret_visible: bool = True
        self._caret_id = None
        self._sent_flash_id = None
        self._poll_id = None
        self._opened_at = 0.0
        self._prev_lbtn = False
        self._prev_rbtn = False

        self._action_queue: queue.Queue = queue.Queue()
        self._kbd_hook = NoActivateKeyboardHook(
            on_action=lambda act, val: self._action_queue.put((act, val)),
            get_toggle_spec=lambda: parse_hotkey_string(self.get_hotkey_label()),
        )

        self.card: Optional[RoundedCard] = None
        self.top_row: Optional[tk.Frame] = None
        self.input_card: Optional[RoundedCard] = None
        self.input_canvas: Optional[tk.Canvas] = None
        self.bottom_row: Optional[tk.Frame] = None
        self.icon_lbl: Optional[tk.Label] = None
        self.send_btn: Optional[RoundedButton] = None
        self.close_btn: Optional[RoundedButton] = None
        self.mode_btn: Optional[RoundedButton] = None
        self.voice_lbl: Optional[tk.Label] = None
        self.hint_lbl: Optional[tk.Label] = None
        self._icon_ref = None
        self._tk_font = tkfont.Font(root=self.root, font=FONTS["input"])

    @staticmethod
    def _key_down(vk: int) -> bool:
        try:
            return bool(_u32.GetAsyncKeyState(int(vk)) & 0x8000)
        except Exception:
            return False

    def is_open(self) -> bool:
        return self.win is not None and self.win.winfo_exists()

    def toggle(self) -> None:
        if self.is_open():
            self.close(restore_focus=False)
        else:
            self.open()

    def open(self) -> None:
        self.close(restore_focus=False)

        while not self._action_queue.empty():
            try:
                self._action_queue.get_nowait()
            except queue.Empty:
                break

        self._text = ""
        self._cursor = 0
        self._sel_anchor = None
        self._scroll_x = 0
        self._caret_visible = True
        self._opened_at = time.perf_counter()

        mon_x, mon_y, mon_w, mon_h = get_overlay_monitor_rect(self.root)
        x = mon_x + max(12, (mon_w - self.w) // 2)
        y = mon_y + max(12, (mon_h - self.h) // 2)

        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", OVERLAY_CHROMA_KEY)
        except Exception:
            pass
        win.configure(bg=OVERLAY_CHROMA_KEY)
        win.geometry(f"{self.w}x{self.h}+{x}+{y}")
        self.win = win

        self.card = RoundedCard(win, radius=16, padx=14, pady=10)
        self.card.pack(fill="both", expand=True)
        inner = self.card.inner

        self.top_row = tk.Frame(inner)
        self.top_row.pack(fill="x", pady=(0, 8))

        self.input_card = RoundedCard(self.top_row, radius=11, padx=10, pady=4)
        self.input_card.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ic_inner = self.input_card.inner

        self.icon_lbl = tk.Label(ic_inner, bd=0)
        self.icon_lbl.pack(side="left", padx=(0, 8))

        self.input_canvas = tk.Canvas(
            ic_inner,
            height=28,
            bd=0,
            highlightthickness=0,
            takefocus=0,
            cursor="xterm",
        )
        self.input_canvas.pack(side="left", fill="x", expand=True)
        self.input_canvas.bind("<Configure>", lambda _e: self._draw_input())
        self.input_canvas.bind("<Button-1>", self._on_canvas_press)
        self.input_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.input_canvas.bind("<Double-Button-1>", lambda _e: self._apply_action("select_all", None))

        self.send_btn = RoundedButton(
            self.top_row,
            text="Falar ↵",
            command=self._submit,
            radius=10,
            padx=13,
            pady=6,
            font=FONTS["semibold_sm"],
        )
        self.send_btn.pack(side="left", padx=(0, 6))

        self.close_btn = RoundedButton(
            self.top_row,
            text="",
            command=lambda: self.close(restore_focus=False),
            radius=9,
            padx=6,
            pady=6,
            min_width=30,
            height=30,
        )
        self.close_btn.pack(side="right")

        self.bottom_row = tk.Frame(inner)
        self.bottom_row.pack(fill="x")

        self.mode_btn = RoundedButton(
            self.bottom_row,
            text="",
            command=self._toggle_auto_hide,
            radius=7,
            padx=8,
            pady=2,
            font=FONTS["small"],
        )
        self.mode_btn.pack(side="left")

        self.voice_lbl = tk.Label(self.bottom_row, text="", font=FONTS["small"], anchor="w")
        self.voice_lbl.pack(side="left", padx=(10, 0))

        self.hint_lbl = tk.Label(self.bottom_row, text="", font=FONTS["small"], anchor="e")
        self.hint_lbl.pack(side="right")

        self.refresh_style()
        force_overlay_topmost_noactivate(win, x, y, self.w, self.h)

        self._prev_lbtn = self._key_down(0x01)
        self._prev_rbtn = self._key_down(0x02)
        self._kbd_hook.start()
        self._blink_caret()
        self._poll_loop()

    def _poll_loop(self) -> None:
        if not self.is_open() or self.win is None:
            self._poll_id = None
            return

        # Process any captured keyboard actions from NoActivateKeyboardHook
        for _ in range(32):
            try:
                act, val = self._action_queue.get_nowait()
            except queue.Empty:
                break
            self._apply_action(act, val)
            if not self.is_open():
                return

        # Close on outside click without stealing focus from clicked window
        lbtn = self._key_down(0x01)
        rbtn = self._key_down(0x02)
        elapsed = time.perf_counter() - self._opened_at
        if elapsed >= 0.22 and ((lbtn and not self._prev_lbtn) or (rbtn and not self._prev_rbtn)):
            mx, my = get_cursor_pos()
            wx, wy, ww, wh = get_window_rect(self.win)
            if not (wx <= mx <= wx + ww and wy <= my <= wy + wh):
                self.close(restore_focus=False)
                return

        self._prev_lbtn = lbtn
        self._prev_rbtn = rbtn
        if self.is_open() and self.win is not None:
            self._poll_id = self.win.after(16, self._poll_loop)

    def _blink_caret(self) -> None:
        if not self.is_open() or self.win is None:
            self._caret_id = None
            return
        self._caret_visible = not self._caret_visible
        self._draw_input()
        self._caret_id = self.win.after(530, self._blink_caret)

    # =========================================================================
    # TEXT EDITING & ZERO-FOCUS CANVAS RENDERING
    # =========================================================================
    def _sel_range(self) -> Optional[Tuple[int, int]]:
        if self._sel_anchor is None or self._sel_anchor == self._cursor:
            return None
        return (min(self._sel_anchor, self._cursor), max(self._sel_anchor, self._cursor))

    def _delete_selection(self) -> bool:
        rng = self._sel_range()
        if rng is None:
            return False
        a, b = rng
        self._text = self._text[:a] + self._text[b:]
        self._cursor = a
        self._sel_anchor = None
        return True

    def _word_left(self, pos: int) -> int:
        i = max(0, pos)
        while i > 0 and self._text[i - 1].isspace():
            i -= 1
        while i > 0 and not self._text[i - 1].isspace():
            i -= 1
        return i

    def _word_right(self, pos: int) -> int:
        n = len(self._text)
        i = min(n, pos)
        while i < n and not self._text[i].isspace():
            i += 1
        while i < n and self._text[i].isspace():
            i += 1
        return i

    def _apply_action(self, act: str, val: Optional[str]) -> None:
        if not self.is_open():
            return

        if act == "close":
            self.close(restore_focus=False)
            return
        if act == "submit":
            self._submit()
            return

        if act == "char" and val:
            self._delete_selection()
            self._text = self._text[: self._cursor] + val + self._text[self._cursor :]
            self._cursor += len(val)
            self._sel_anchor = None
        elif act == "backspace":
            if not self._delete_selection() and self._cursor > 0:
                self._text = self._text[: self._cursor - 1] + self._text[self._cursor :]
                self._cursor -= 1
        elif act == "ctrl_backspace":
            if not self._delete_selection() and self._cursor > 0:
                new_pos = self._word_left(self._cursor)
                self._text = self._text[:new_pos] + self._text[self._cursor :]
                self._cursor = new_pos
        elif act == "delete":
            if not self._delete_selection() and self._cursor < len(self._text):
                self._text = self._text[: self._cursor] + self._text[self._cursor + 1 :]
        elif act == "select_all":
            if self._text:
                self._sel_anchor = 0
                self._cursor = len(self._text)
        elif act == "copy":
            rng = self._sel_range()
            if rng is not None:
                try:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(self._text[rng[0] : rng[1]])
                except Exception:
                    pass
        elif act == "cut":
            rng = self._sel_range()
            if rng is not None:
                try:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(self._text[rng[0] : rng[1]])
                except Exception:
                    pass
                self._delete_selection()
        elif act == "paste":
            try:
                clip = str(self.root.clipboard_get() or "").replace("\r\n", " ").replace("\n", " ")
            except Exception:
                clip = ""
            if clip:
                self._delete_selection()
                self._text = self._text[: self._cursor] + clip + self._text[self._cursor :]
                self._cursor += len(clip)
                self._sel_anchor = None
        elif act.startswith("nav:"):
            _, key_name, shift_s, ctrl_s = act.split(":")
            shift = shift_s == "1"
            ctrl = ctrl_s == "1"
            old_cursor = self._cursor

            if key_name == "left":
                new_pos = self._word_left(old_cursor) if ctrl else max(0, old_cursor - 1)
            elif key_name == "right":
                new_pos = self._word_right(old_cursor) if ctrl else min(len(self._text), old_cursor + 1)
            elif key_name == "home":
                new_pos = 0
            else:
                new_pos = len(self._text)

            if shift:
                if self._sel_anchor is None:
                    self._sel_anchor = old_cursor
            else:
                self._sel_anchor = None
            self._cursor = new_pos

        self._caret_visible = True
        self._draw_input()

    def _index_at_x(self, click_x: float) -> int:
        if not self._text:
            return 0
        target_x = max(0.0, float(click_x) - 2.0 + self._scroll_x)
        best_idx = 0
        best_dist = abs(target_x)
        for i in range(1, len(self._text) + 1):
            w = float(self._tk_font.measure(self._text[:i]))
            d = abs(w - target_x)
            if d < best_dist:
                best_dist = d
                best_idx = i
            if w > target_x + 12:
                break
        return best_idx

    def _on_canvas_press(self, event) -> None:
        idx = self._index_at_x(event.x)
        self._cursor = idx
        self._sel_anchor = idx
        self._caret_visible = True
        self._draw_input()

    def _on_canvas_drag(self, event) -> None:
        self._cursor = self._index_at_x(event.x)
        self._caret_visible = True
        self._draw_input()

    def _draw_input(self) -> None:
        c = self.input_canvas
        if c is None or not self.is_open():
            return
        t = self.get_theme()
        c.delete("all")
        w = max(40, c.winfo_width())
        h = max(24, c.winfo_height())
        cy = h / 2.0
        pad_x = 2

        if not self._text:
            self._scroll_x = 0
            c.create_text(
                pad_x,
                cy,
                text=PLACEHOLDER_TEXT,
                fill=t["muted"],
                font=FONTS["input"],
                anchor="w",
            )
            if self._caret_visible:
                c.create_line(pad_x + 1, 5, pad_x + 1, h - 5, fill=t["accent"], width=2)
            return

        # Keep caret horizontally scrolled within visible canvas width
        caret_px = int(self._tk_font.measure(self._text[: self._cursor]))
        vis_w = max(20, w - pad_x * 2 - 4)
        if caret_px - self._scroll_x > vis_w:
            self._scroll_x = caret_px - vis_w
        elif caret_px - self._scroll_x < 0:
            self._scroll_x = max(0, caret_px)

        rng = self._sel_range()
        if rng is not None:
            sx0 = pad_x + self._tk_font.measure(self._text[: rng[0]]) - self._scroll_x
            sx1 = pad_x + self._tk_font.measure(self._text[: rng[1]]) - self._scroll_x
            c.create_rectangle(sx0, 4, sx1, h - 4, fill=t["accent_soft"], outline="")

        c.create_text(
            pad_x - self._scroll_x,
            cy,
            text=self._text,
            fill=t["text"],
            font=FONTS["input"],
            anchor="w",
        )

        if self._caret_visible:
            cx_pos = pad_x + caret_px - self._scroll_x
            c.create_line(cx_pos, 5, cx_pos, h - 5, fill=t["accent"], width=2)

    def _toggle_auto_hide(self) -> None:
        self.set_auto_hide(not bool(self.get_auto_hide()))
        self.refresh_style()

    def _default_hint_text(self) -> str:
        hk = (self.get_hotkey_label() or "").strip()
        if hk and hk.lower() != "desativado":
            return f"Enter enviar · Esc / {hk} / fora fecha"
        return "Enter enviar · Esc / fora fecha"

    def _submit(self) -> None:
        if not self.is_open():
            return
        raw = self._text.strip()
        if not raw:
            if self.get_auto_hide():
                self.close(restore_focus=False)
            return

        self._text = ""
        self._cursor = 0
        self._sel_anchor = None
        self._scroll_x = 0
        self.on_speak(raw)

        if self.get_auto_hide():
            self.close(restore_focus=False)
        else:
            t = self.get_theme()
            self._draw_input()
            if self._sent_flash_id and self.win is not None:
                try:
                    self.win.after_cancel(self._sent_flash_id)
                except Exception:
                    pass
            if self.hint_lbl is not None:
                self.hint_lbl.config(text="✓ Enviado", fg=t["success"])
            if self.win is not None:
                self._sent_flash_id = self.win.after(900, self._restore_hint_label)

    def _restore_hint_label(self) -> None:
        self._sent_flash_id = None
        if not self.is_open() or self.hint_lbl is None:
            return
        t = self.get_theme()
        self.hint_lbl.config(text=self._default_hint_text(), fg=t["muted"])

    def refresh_style(self) -> None:
        if not self.is_open() or self.win is None or self.card is None:
            return
        t = self.get_theme()

        self.win.configure(bg=OVERLAY_CHROMA_KEY)
        self.card.set_theme_colors(OVERLAY_CHROMA_KEY, t["surface"], t["border"])
        if self.top_row is not None:
            self.top_row.config(bg=t["surface"])
        if self.bottom_row is not None:
            self.bottom_row.config(bg=t["surface"])
        if self.input_card is not None:
            self.input_card.set_theme_colors(t["surface"], t["surface_alt"], t["accent"])

        if self.icon_lbl is not None:
            self._icon_ref = get_icon("speak", size=17, accent=t["accent"], fg=t["text"], cutout=t["surface_alt"])
            self.icon_lbl.config(bg=t["surface_alt"], image=self._icon_ref)

        if self.input_canvas is not None:
            self.input_canvas.config(bg=t["surface_alt"])
            self._draw_input()

        if self.send_btn is not None:
            self.send_btn.set_icon(
                get_icon("speak", size=13, accent=t["accent_fg"], fg=t["accent_fg"], cutout=t["accent"]),
                resize=True,
            )
            self.send_btn.config_colors(t["surface"], t["accent"], t["accent_hover"], t["accent_fg"])

        if self.close_btn is not None:
            self.close_btn.set_icon(
                get_icon("close", size=12, fg=t["muted"], cutout=t["surface_alt"]),
                get_icon("close", size=12, fg=t["text"], cutout=t["hover"]),
            )
            self.close_btn.config_colors(t["surface"], t["surface_alt"], t["hover"], t["muted"], t["text"])

        if self.mode_btn is not None:
            auto_hide = bool(self.get_auto_hide())
            if auto_hide:
                self.mode_btn.set_text("Fechar ao enviar", resize=True)
                self.mode_btn.config_colors(
                    t["surface"], t["accent_soft"], t["accent"], t["accent"], t["accent_fg"]
                )
            else:
                self.mode_btn.set_text("Manter aberta", resize=True)
                self.mode_btn.config_colors(
                    t["surface"], t["accent"], t["accent_hover"], t["accent_fg"]
                )

        if self.voice_lbl is not None:
            v_txt = (self.get_voice_label() or "").strip() if self.get_voice_label else ""
            self.voice_lbl.config(bg=t["surface"], fg=t["muted"], text=v_txt[:28])

        if self.hint_lbl is not None and self._sent_flash_id is None:
            self.hint_lbl.config(bg=t["surface"], fg=t["muted"], text=self._default_hint_text())

        apply_overlay_backdrop(self.win, t, self.get_transparent_settings(), OVERLAY_CHROMA_KEY)

    def close(self, restore_focus: bool = False) -> None:
        self._kbd_hook.stop()
        if self._poll_id and self.win is not None:
            try:
                self.win.after_cancel(self._poll_id)
            except Exception:
                pass
        self._poll_id = None
        if self._caret_id and self.win is not None:
            try:
                self.win.after_cancel(self._caret_id)
            except Exception:
                pass
        self._caret_id = None
        if self._sent_flash_id and self.win is not None:
            try:
                self.win.after_cancel(self._sent_flash_id)
            except Exception:
                pass
        self._sent_flash_id = None
        if self.win is not None:
            try:
                if self.win.winfo_exists():
                    self.win.destroy()
            except Exception:
                pass
        self.win = None
        self.card = None
        self.input_card = None
        self.input_canvas = None
