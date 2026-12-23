import ctypes
from ctypes import wintypes
import math
import queue
import threading
import time
import tkinter as tk
from typing import Callable, Dict, List, Optional, Tuple

try:
    from PIL import Image, ImageDraw, ImageTk

    _HAS_PIL = True
except Exception:
    _HAS_PIL = False

from hotkey_manager import parse_hotkey_string
from icons import get_icon
from themes import (
    FONTS,
    OVERLAY_CHROMA_KEY,
    OVERLAY_CHROMA_RGB,
    apply_overlay_backdrop,
    force_overlay_topmost_noactivate,
    get_cursor_pos,
    get_overlay_monitor_rect,
)
from ui_widgets import ease_out_cubic, lerp_color


CHROMA_KEY = OVERLAY_CHROMA_KEY
CHROMA_RGB = OVERLAY_CHROMA_RGB

MODES = [
    ("all", "Tudo"),
    ("phrases", "Frases"),
    ("sounds", "Sons"),
]

WM_INPUT = 0x00FF
WM_QUIT = 0x0012
RID_INPUT = 0x10000003
RIM_TYPEMOUSE = 0
RIDEV_REMOVE = 0x00000001
RIDEV_INPUTSINK = 0x00000100
MOUSE_MOVE_ABSOLUTE = 0x0001
RI_MOUSE_LEFT_BUTTON_DOWN = 0x0001
RI_MOUSE_RIGHT_BUTTON_DOWN = 0x0004
RI_MOUSE_WHEEL = 0x0400


class _RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class _RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class _RAWMOUSE_BUTTONS(ctypes.Structure):
    _fields_ = [
        ("usButtonFlags", wintypes.USHORT),
        ("usButtonData", ctypes.c_short),
    ]


class _RAWMOUSE_UNION(ctypes.Union):
    _fields_ = [
        ("ulButtons", wintypes.ULONG),
        ("buttons", _RAWMOUSE_BUTTONS),
    ]


class _RAWMOUSE(ctypes.Structure):
    _anonymous_ = ("_btn",)
    _fields_ = [
        ("usFlags", wintypes.USHORT),
        ("_btn", _RAWMOUSE_UNION),
        ("ulRawButtons", wintypes.ULONG),
        ("lLastX", wintypes.LONG),
        ("lLastY", wintypes.LONG),
        ("ulExtraInformation", wintypes.ULONG),
    ]


class _RAWINPUT_DATA(ctypes.Union):
    _fields_ = [("mouse", _RAWMOUSE)]


class _RAWINPUT(ctypes.Structure):
    _fields_ = [
        ("header", _RAWINPUTHEADER),
        ("data", _RAWINPUT_DATA),
    ]


_WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HANDLE),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HANDLE),
    ]


_u32 = ctypes.windll.user32
_k32 = ctypes.windll.kernel32

_u32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
_u32.RegisterClassExW.restype = wintypes.ATOM

_u32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
_u32.UnregisterClassW.restype = wintypes.BOOL

_u32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
_u32.CreateWindowExW.restype = wintypes.HWND

_u32.DestroyWindow.argtypes = [wintypes.HWND]
_u32.DestroyWindow.restype = wintypes.BOOL

_u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.DefWindowProcW.restype = ctypes.c_ssize_t

_u32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(_RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT]
_u32.RegisterRawInputDevices.restype = wintypes.BOOL

_u32.GetRawInputData.argtypes = [
    ctypes.c_void_p,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.POINTER(wintypes.UINT),
    wintypes.UINT,
]
_u32.GetRawInputData.restype = wintypes.UINT

_u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_u32.GetMessageW.restype = wintypes.BOOL

_u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_u32.TranslateMessage.restype = wintypes.BOOL

_u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_u32.DispatchMessageW.restype = ctypes.c_ssize_t

_u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.PostThreadMessageW.restype = wintypes.BOOL

_u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_u32.GetAsyncKeyState.restype = ctypes.c_short

_k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_k32.GetModuleHandleW.restype = wintypes.HINSTANCE

_k32.GetCurrentThreadId.argtypes = []
_k32.GetCurrentThreadId.restype = wintypes.DWORD


class RawMouseInputListener:
    """
    Lightweight Win32 Raw Mouse Input listener (WM_INPUT + RIDEV_INPUTSINK) active ONLY
    while RadialWheelOverlay is open. Captures relative hardware mouse deltas even when
    3D games lock/clip the OS cursor for camera movement.
    """

    def __init__(self, on_event: Callable[[Tuple[str, object]], None]):
        self.on_event = on_event
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hwnd: Optional[int] = None
        self._wndproc_ref = None
        self._ready = threading.Event()
        self.registered: bool = False

    def start(self) -> bool:
        self.stop()
        self._ready.clear()
        self.registered = False
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=1.0)
        return self.registered

    def stop(self) -> None:
        if self._thread is not None and self._thread.is_alive() and self._thread_id:
            try:
                _u32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
            self._thread.join(timeout=0.6)
        self._thread = None
        self._thread_id = None
        self._hwnd = None
        self._wndproc_ref = None
        self.registered = False

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run_loop(self) -> None:
        self._thread_id = int(_k32.GetCurrentThreadId())
        hinst = _k32.GetModuleHandleW(None)
        cls_name = f"DiscordAIMicRawMouse_{self._thread_id}_{int(time.perf_counter() * 1000)}"

        def _wnd_proc(hwnd, msg, w_param, l_param):
            if msg == WM_INPUT:
                sz = wintypes.UINT(0)
                hdr_sz = ctypes.sizeof(_RAWINPUTHEADER)
                _u32.GetRawInputData(ctypes.c_void_p(l_param), RID_INPUT, None, ctypes.byref(sz), hdr_sz)
                if 0 < sz.value <= 256:
                    buf = (ctypes.c_ubyte * sz.value)()
                    if _u32.GetRawInputData(ctypes.c_void_p(l_param), RID_INPUT, buf, ctypes.byref(sz), hdr_sz) == sz.value:
                        raw = ctypes.cast(buf, ctypes.POINTER(_RAWINPUT)).contents
                        if raw.header.dwType == RIM_TYPEMOUSE:
                            m = raw.data.mouse
                            if not (m.usFlags & MOUSE_MOVE_ABSOLUTE):
                                dx = int(m.lLastX)
                                dy = int(m.lLastY)
                                if dx != 0 or dy != 0:
                                    self.on_event(("move", (dx, dy)))
                            bf = int(m.usButtonFlags)
                            if bf & RI_MOUSE_WHEEL:
                                self.on_event(("wheel", int(m.usButtonData)))
                            if bf & RI_MOUSE_LEFT_BUTTON_DOWN:
                                self.on_event(("lbtn", None))
                            if bf & RI_MOUSE_RIGHT_BUTTON_DOWN:
                                self.on_event(("rbtn", None))
                return 0
            return _u32.DefWindowProcW(hwnd, msg, w_param, l_param)

        self._wndproc_ref = _WNDPROC(_wnd_proc)
        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name

        atom = _u32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready.set()
            return

        HWND_MESSAGE = wintypes.HWND(-3)
        hwnd = _u32.CreateWindowExW(0, cls_name, "RawMouseSink", 0, 0, 0, 0, 0, HWND_MESSAGE, None, hinst, None)
        if not hwnd:
            _u32.UnregisterClassW(cls_name, hinst)
            self._ready.set()
            return

        self._hwnd = int(hwnd)
        rid = _RAWINPUTDEVICE(0x01, 0x02, RIDEV_INPUTSINK, hwnd)
        self.registered = bool(_u32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(_RAWINPUTDEVICE)))
        self._ready.set()

        if not self.registered:
            _u32.DestroyWindow(hwnd)
            _u32.UnregisterClassW(cls_name, hinst)
            self._hwnd = None
            return

        msg = wintypes.MSG()
        try:
            while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _u32.TranslateMessage(ctypes.byref(msg))
                _u32.DispatchMessageW(ctypes.byref(msg))
        finally:
            try:
                rm = _RAWINPUTDEVICE(0x01, 0x02, RIDEV_REMOVE, None)
                _u32.RegisterRawInputDevices(ctypes.byref(rm), 1, ctypes.sizeof(_RAWINPUTDEVICE))
            except Exception:
                pass
            try:
                _u32.DestroyWindow(hwnd)
            except Exception:
                pass
            try:
                _u32.UnregisterClassW(cls_name, hinst)
            except Exception:
                pass
            self._hwnd = None
            self.registered = False


def _hex_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    r, g, b = _hex_rgb(hex_color)
    return r, g, b, max(0, min(255, int(alpha)))


class RadialWheelOverlay:
    """
    Game-ready floating radial wheel overlay.
    - Uses Win32 Raw Mouse Input driving a clamped virtual analog stick so directional selection
      works seamlessly even inside 3D games where the cursor is locked for camera movement.
    - Shares exact WS_EX_NOACTIVATE, monitor centering, chroma-key, and Transparent properties
      with QuickSpeakOverlay.
    """

    STICK_MAX_R = 90.0
    STICK_GAIN = 0.55
    STICK_DEADZONE = 16.0
    STICK_NEUTRAL_R = 10.5

    def __init__(
        self,
        root: tk.Tk,
        get_theme_fn: Callable[[], Dict[str, str]],
        get_transparent_settings_fn: Callable[[], tuple],
        get_items_fn: Callable[[str], List[dict]],
        on_trigger_item: Callable[[dict], None],
        get_hotkey_label_fn: Optional[Callable[[], str]] = None,
    ):
        self.root = root
        self.get_theme = get_theme_fn
        self.get_transparent_settings = get_transparent_settings_fn
        self.get_items = get_items_fn
        self.on_trigger_item = on_trigger_item
        self.get_hotkey_label = get_hotkey_label_fn

        self.win: Optional[tk.Toplevel] = None
        self.canvas: Optional[tk.Canvas] = None
        self.mode_idx = 0
        self.items: List[dict] = []
        self.hovered_idx: int = -1
        self.hovered_center: bool = False
        self._stick_x: float = 0.0
        self._stick_y: float = 0.0
        self._scale = 1.0
        self._anim_id = None
        self._poll_id = None
        self._opened_at = 0.0
        self._icon_refs = []
        self._prev_esc = False
        self._prev_tab = False
        self._prev_enter = False
        self._hotkey_vk: int = 0
        self._hotkey_was_down: bool = False

        self._raw_queue: queue.Queue = queue.Queue()
        self._raw_mouse = RawMouseInputListener(on_event=self._raw_queue.put)

        self.w = 460
        self.h = 496
        self.cx = self.w / 2.0
        self.cy = 224.0
        self.outer_r = 186.0
        self.inner_r = 68.0
        self.pill_y = 456.0
        self.pill_w = 234.0
        self.pill_h = 32.0

        self._frame_cache: Dict[tuple, Tuple[object, Image.Image]] = {}
        self._active_photo = None
        self._win_pos = (0, 0)

    def is_open(self) -> bool:
        return self.win is not None and self.win.winfo_exists()

    def toggle(self) -> None:
        if self.is_open():
            self.close()
        else:
            self.open()

    def refresh_style(self) -> None:
        if not self.is_open():
            return
        self.items = self._load_mode_items()
        self._frame_cache.clear()
        self._apply_backdrop()
        self._draw()

    @staticmethod
    def _key_down(vk: int) -> bool:
        try:
            return bool(_u32.GetAsyncKeyState(int(vk)) & 0x8000)
        except Exception:
            return False

    def open(self) -> None:
        self.close()
        while not self._raw_queue.empty():
            try:
                self._raw_queue.get_nowait()
            except queue.Empty:
                break

        self._frame_cache.clear()
        self.items = self._load_mode_items()
        self.hovered_idx = -1
        self.hovered_center = False
        self._stick_x = 0.0
        self._stick_y = 0.0
        self._opened_at = time.perf_counter()

        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-transparentcolor", CHROMA_KEY)
        except Exception:
            pass
        win.configure(bg=CHROMA_KEY)
        self.win = win

        mon_x, mon_y, mon_w, mon_h = get_overlay_monitor_rect(self.root)
        x = mon_x + max(10, (mon_w - self.w) // 2)
        y = mon_y + max(10, (mon_h - self.h) // 2)
        self._win_pos = (x, y)
        win.geometry(f"{self.w}x{self.h}+{x}+{y}")

        canvas = tk.Canvas(
            win,
            width=self.w,
            height=self.h,
            bg=CHROMA_KEY,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        canvas.pack(fill="both", expand=True)
        self.canvas = canvas

        self._apply_backdrop()
        force_overlay_topmost_noactivate(win, x, y, self.w, self.h)

        self._prev_esc = self._key_down(0x1B)
        self._prev_tab = self._key_down(0x09)
        self._prev_enter = self._key_down(0x0D)

        self._hotkey_vk = 0
        self._hotkey_was_down = False
        if self.get_hotkey_label is not None:
            spec = parse_hotkey_string(self.get_hotkey_label())
            if spec is not None:
                self._hotkey_vk = int(spec[1])
                self._hotkey_was_down = self._key_down(self._hotkey_vk)

        self._raw_mouse.start()
        self._animate_open()
        self._poll_input()

    def _apply_backdrop(self) -> None:
        if not self.is_open() or self.win is None:
            return
        apply_overlay_backdrop(self.win, self.get_theme(), self.get_transparent_settings(), CHROMA_KEY)

    def apply_mouse_delta(self, dx: float, dy: float) -> None:
        """Update the clamped virtual analog stick from relative mouse movement and select slice."""
        self._stick_x += float(dx) * self.STICK_GAIN
        self._stick_y += float(dy) * self.STICK_GAIN

        r = math.hypot(self._stick_x, self._stick_y)
        if r > self.STICK_MAX_R and r > 1e-6:
            scale = self.STICK_MAX_R / r
            self._stick_x *= scale
            self._stick_y *= scale
            r = self.STICK_MAX_R

        new_idx = self.hovered_idx
        new_center = False
        if r >= self.STICK_DEADZONE and self.items:
            ang = (math.degrees(math.atan2(self._stick_y, self._stick_x)) + 90.0) % 360.0
            n = len(self.items)
            slice_deg = 360.0 / n
            shifted = (ang + slice_deg / 2.0) % 360.0
            new_idx = int(shifted // slice_deg) % n
        elif r < self.STICK_NEUTRAL_R:
            new_idx = -1

        changed = (new_idx != self.hovered_idx) or (new_center != self.hovered_center) or (abs(dx) > 0.5 or abs(dy) > 0.5)
        self.hovered_idx = new_idx
        self.hovered_center = new_center
        if changed and self.is_open():
            self._draw()

    def _confirm_selected(self, keep_open: bool = False) -> None:
        if not (0 <= self.hovered_idx < len(self.items)):
            return
        chosen = self.items[self.hovered_idx]
        self.on_trigger_item(chosen)
        if not keep_open:
            self.close()

    def _poll_input(self) -> None:
        if not self.is_open() or self.win is None:
            self._poll_id = None
            return

        now = time.perf_counter()
        elapsed = now - self._opened_at

        # Coalesce Raw Mouse events from this frame
        sum_dx = 0.0
        sum_dy = 0.0
        wheel_delta = 0
        got_lbtn = False
        got_rbtn = False

        for _ in range(128):
            try:
                kind, val = self._raw_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "move":
                sum_dx += float(val[0])
                sum_dy += float(val[1])
            elif kind == "wheel":
                wheel_delta += int(val)
            elif kind == "lbtn":
                got_lbtn = True
            elif kind == "rbtn":
                got_rbtn = True

        if sum_dx != 0.0 or sum_dy != 0.0:
            self.apply_mouse_delta(sum_dx, sum_dy)

        if wheel_delta != 0:
            self._cycle_mode(1 if wheel_delta < 0 else -1)

        if elapsed >= 0.16 and got_rbtn:
            self.close()
            return

        if elapsed >= 0.18 and got_lbtn:
            mx, my = get_cursor_pos()
            wx, wy = self._win_pos
            seg = self._pill_segment_at(mx - wx, my - wy)
            if seg >= 0:
                self._set_mode(seg)
            elif 0 <= self.hovered_idx < len(self.items):
                self._confirm_selected(keep_open=self._key_down(0x10))
                if not self.is_open():
                    return
            else:
                self.close()
                return

        esc = self._key_down(0x1B)
        tab = self._key_down(0x09)
        enter = self._key_down(0x0D)

        if elapsed >= 0.15 and esc and not self._prev_esc:
            self.close()
            return
        if elapsed >= 0.15 and tab and not self._prev_tab:
            self._cycle_mode(1)
        if elapsed >= 0.15 and enter and not self._prev_enter:
            if 0 <= self.hovered_idx < len(self.items):
                self._confirm_selected(keep_open=False)
                return

        # Hold-and-Release support: hold radial hotkey -> flick mouse -> release hotkey to fire!
        if self._hotkey_was_down and self._hotkey_vk:
            if not self._key_down(self._hotkey_vk):
                self._hotkey_was_down = False
                if elapsed >= 0.28 and 0 <= self.hovered_idx < len(self.items):
                    self._confirm_selected(keep_open=False)
                    return

        self._prev_esc = esc
        self._prev_tab = tab
        self._prev_enter = enter

        if self.is_open() and self.win is not None:
            self._poll_id = self.win.after(16, self._poll_input)

    def close(self) -> None:
        self._raw_mouse.stop()
        self._stick_x = 0.0
        self._stick_y = 0.0
        if self._poll_id and self.win is not None:
            try:
                self.win.after_cancel(self._poll_id)
            except Exception:
                pass
        self._poll_id = None
        if self._anim_id and self.win is not None:
            try:
                self.win.after_cancel(self._anim_id)
            except Exception:
                pass
        self._anim_id = None
        if self.win is not None:
            try:
                if self.win.winfo_exists():
                    self.win.destroy()
            except Exception:
                pass
        self.win = None
        self.canvas = None
        self._icon_refs.clear()
        self._active_photo = None

    def _load_mode_items(self) -> List[dict]:
        mode_id = MODES[self.mode_idx][0]
        return self.get_items(mode_id)[:12]

    def _set_mode(self, new_idx: int) -> None:
        new_idx = new_idx % len(MODES)
        if new_idx == self.mode_idx:
            return
        self.mode_idx = new_idx
        self.items = self._load_mode_items()
        if self.hovered_idx >= len(self.items):
            self.hovered_idx = -1
        self._frame_cache.clear()
        self._draw()

    def _cycle_mode(self, delta: int) -> None:
        self._set_mode(self.mode_idx + delta)

    def _animate_open(self) -> None:
        t0 = time.perf_counter()
        dur = 0.12

        def _step():
            if not self.is_open():
                return
            p = min(1.0, (time.perf_counter() - t0) / dur)
            self._scale = 0.72 + 0.28 * ease_out_cubic(p)
            self._draw()
            if p < 1.0:
                self._anim_id = self.win.after(16, _step)
            else:
                self._scale = 1.0
                self._anim_id = None
                self._draw()

        _step()

    def _pill_segment_at(self, x: float, y: float) -> int:
        px0 = self.cx - self.pill_w / 2.0
        px1 = self.cx + self.pill_w / 2.0
        py0 = self.pill_y - self.pill_h / 2.0
        py1 = self.pill_y + self.pill_h / 2.0
        if px0 <= x <= px1 and py0 <= y <= py1:
            seg_w = self.pill_w / len(MODES)
            return max(0, min(len(MODES) - 1, int((x - px0) // seg_w)))
        return -1

    @staticmethod
    def _short(text: str, limit: int) -> str:
        text = text.strip()
        return text if len(text) <= limit else text[: limit - 1] + "…"

    @staticmethod
    def _finalize_chroma_image(rgba_img: Image.Image, rim_rgb: Tuple[int, int, int]) -> Image.Image:
        """Composite antialiased RGBA artwork cleanly onto CHROMA_RGB without black/white edge halos."""
        bg = Image.new("RGB", rgba_img.size, CHROMA_RGB)
        rim = Image.new("RGB", rgba_img.size, rim_rgb)
        blended = Image.composite(rgba_img.convert("RGB"), rim, rgba_img.getchannel("A"))
        mask = rgba_img.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
        return Image.composite(blended, bg, mask)

    def _render_wheel_artwork(self, t: dict, hov_idx: int, hov_center: bool) -> Tuple[object, Image.Image]:
        key = (t["id"], self.mode_idx, len(self.items), hov_idx, hov_center)
        cached = self._frame_cache.get(key)
        if cached is not None:
            return cached

        S = 2  # 2x supersampling
        W, H = self.w * S, self.h * S
        cx, cy = self.cx * S, self.cy * S
        out_r = self.outer_r * S
        in_r = self.inner_r * S

        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        is_dark = t.get("is_dark") == "1"
        base_rim = t["bg"] if t.get("is_glass") != "1" else "#090B12"
        bezel_fill = lerp_color(t["surface"], "#000000" if is_dark else "#CBD5E1", 0.35)
        bezel_stroke = lerp_color(t["border"], "#FFFFFF" if is_dark else "#64748B", 0.16)

        # Outer precision bezel ring
        bezel_r = out_r + 5 * S
        d.ellipse([cx - bezel_r, cy - bezel_r, cx + bezel_r, cy + bezel_r], fill=_rgba(bezel_fill, 245), outline=_rgba(bezel_stroke, 255), width=2 * S)
        inner_bezel_r = out_r + 1.5 * S
        d.ellipse([cx - inner_bezel_r, cy - inner_bezel_r, cx + inner_bezel_r, cy + inner_bezel_r], outline=_rgba(t["border"], 180), width=1 * S)

        n = len(self.items)
        if n == 0:
            d.ellipse([cx - out_r, cy - out_r, cx + out_r, cy + out_r], fill=_rgba(t["surface"], 248), outline=_rgba(t["border"], 220), width=2 * S)
        else:
            slice_deg = 360.0 / n
            gap_deg = 2.6 if n <= 8 else 2.0
            draw_order = [i for i in range(n) if i != hov_idx]
            if 0 <= hov_idx < n:
                draw_order.append(hov_idx)

            for i in draw_order:
                item = self.items[i]
                is_hov = i == hov_idx
                is_sound = item["kind"] == "sound"
                hl_color = t["success"] if is_sound else t["accent"]

                center_pil_deg = -90.0 + i * slice_deg
                start_pil = center_pil_deg - slice_deg / 2.0 + gap_deg / 2.0
                end_pil = center_pil_deg + slice_deg / 2.0 - gap_deg / 2.0

                r = (out_r + 9.0 * S) if is_hov else (out_r - 2.0 * S)
                if is_hov:
                    fill_col = lerp_color(t["surface_alt"], hl_color, 0.34 if is_dark else 0.22)
                    stroke_col = lerp_color(hl_color, "#FFFFFF", 0.25)
                else:
                    fill_col = t["surface_alt"] if i % 2 == 0 else lerp_color(t["surface"], t["surface_alt"], 0.45)
                    stroke_col = lerp_color(t["border"], "#FFFFFF" if is_dark else "#94A3B8", 0.08)

                d.pieslice(
                    [cx - r, cy - r, cx + r, cy + r],
                    start=start_pil,
                    end=end_pil,
                    fill=_rgba(fill_col, 252),
                    outline=_rgba(stroke_col, 255),
                    width=2 * S if is_hov else 1 * S,
                )

                if is_hov:
                    arc_r = r - 1 * S
                    d.arc(
                        [cx - arc_r, cy - arc_r, cx + arc_r, cy + arc_r],
                        start=start_pil + 1.2,
                        end=end_pil - 1.2,
                        fill=_rgba(hl_color, 255),
                        width=5 * S,
                    )

        # Center hub moat + compass ring
        moat_r = in_r + 6 * S
        d.ellipse([cx - moat_r, cy - moat_r, cx + moat_r, cy + moat_r], fill=_rgba(bezel_fill, 252))

        if 0 <= hov_idx < n and n > 0:
            slice_deg = 360.0 / n
            hl_color = t["success"] if self.items[hov_idx]["kind"] == "sound" else t["accent"]
            c_deg = -90.0 + hov_idx * slice_deg
            comp_r = in_r + 3.5 * S
            d.arc(
                [cx - comp_r, cy - comp_r, cx + comp_r, cy + comp_r],
                start=c_deg - slice_deg * 0.42,
                end=c_deg + slice_deg * 0.42,
                fill=_rgba(hl_color, 255),
                width=4 * S,
            )

        if hov_center:
            hub_bg = lerp_color(t["surface"], t["danger"], 0.18)
            hub_ring = t["danger"]
        elif 0 <= hov_idx < n:
            hl_color = t["success"] if self.items[hov_idx]["kind"] == "sound" else t["accent"]
            hub_bg = t["surface"]
            hub_ring = hl_color
        else:
            hub_bg = t["surface"]
            hub_ring = lerp_color(t["border"], t["accent"], 0.25)

        d.ellipse(
            [cx - in_r, cy - in_r, cx + in_r, cy + in_r],
            fill=_rgba(hub_bg, 255),
            outline=_rgba(hub_ring, 255),
            width=2 * S,
        )

        # Floating 3-segment mode pill below wheel
        px0 = cx - (self.pill_w * S) / 2.0
        px1 = cx + (self.pill_w * S) / 2.0
        py0 = self.pill_y * S - (self.pill_h * S) / 2.0
        py1 = self.pill_y * S + (self.pill_h * S) / 2.0
        d.rounded_rectangle(
            [px0, py0, px1, py1],
            radius=int(self.pill_h * S / 2),
            fill=_rgba(t["surface"], 252),
            outline=_rgba(bezel_stroke, 255),
            width=1 * S,
        )

        seg_w = (px1 - px0 - 6 * S) / len(MODES)
        sx0 = px0 + 3 * S + self.mode_idx * seg_w
        sx1 = sx0 + seg_w
        d.rounded_rectangle(
            [sx0, py0 + 3 * S, sx1, py1 - 3 * S],
            radius=int((self.pill_h * S - 6 * S) / 2),
            fill=_rgba(t["accent"], 255),
        )

        down_rgba = img.resize((self.w, self.h), Image.Resampling.LANCZOS)
        rim_rgb = _hex_rgb(base_rim if base_rim != "#010101" else "#090B12")
        final_rgb = self._finalize_chroma_image(down_rgba, rim_rgb)
        photo = ImageTk.PhotoImage(final_rgb)

        self._frame_cache[key] = (photo, down_rgba)
        return photo, down_rgba

    def _draw(self) -> None:
        if not self.is_open() or self.canvas is None:
            return
        c = self.canvas
        t = self.get_theme()
        c.delete("all")
        self._icon_refs.clear()

        s = self._scale
        cx, cy = self.cx, self.cy
        n = len(self.items)

        if _HAS_PIL:
            photo, down_rgba = self._render_wheel_artwork(t, self.hovered_idx, self.hovered_center)
            if s < 0.99:
                sw = max(40, int(round(self.w * s)))
                sh = max(40, int(round(self.h * s)))
                scaled_rgba = down_rgba.resize((sw, sh), Image.Resampling.BILINEAR)
                rim_rgb = _hex_rgb(t["surface"])
                scaled_rgb = self._finalize_chroma_image(scaled_rgba, rim_rgb)
                photo = ImageTk.PhotoImage(scaled_rgb)
                self._active_photo = photo
                c.create_image(cx - sw / 2.0, cy - (self.cy / self.h) * sh, image=photo, anchor="nw")
            else:
                self._active_photo = photo
                c.create_image(0, 0, image=photo, anchor="nw")
        else:
            out_r = self.outer_r * s
            in_r = self.inner_r * s
            c.create_oval(cx - out_r, cy - out_r, cx + out_r, cy + out_r, fill=t["surface"], outline=t["border"], width=2)
            c.create_oval(cx - in_r, cy - in_r, cx + in_r, cy + in_r, fill=t["surface_alt"], outline=t["border"], width=2)

        if s < 0.88:
            return

        # Crisp icons & labels over slices
        if n == 0:
            c.create_text(cx, cy - 115, text="Nenhum item salvo", fill=t["muted"], font=FONTS["semibold"])
        else:
            slice_deg = 360.0 / n
            is_dark = t.get("is_dark") == "1"
            for i, item in enumerate(self.items):
                is_hov = i == self.hovered_idx
                is_sound = item["kind"] == "sound"
                hl_color = t["success"] if is_sound else t["accent"]

                center_tk_deg = 90.0 - i * slice_deg
                mid_r = (self.inner_r + self.outer_r) * (0.56 if is_hov else 0.54)
                rad = math.radians(center_tk_deg)
                lx = cx + mid_r * math.cos(rad)
                ly = cy - mid_r * math.sin(rad)

                if is_hov:
                    slice_bg = lerp_color(t["surface_alt"], hl_color, 0.34 if is_dark else 0.22)
                else:
                    slice_bg = t["surface_alt"] if i % 2 == 0 else lerp_color(t["surface"], t["surface_alt"], 0.45)

                icon_name = "speak" if is_sound else "phrases"
                icon_acc = hl_color if not is_hov else "#FFFFFF"
                icon_fg = "#FFFFFF" if (is_hov and is_dark) else t["text"]
                ic = get_icon(icon_name, size=14, accent=icon_acc, fg=icon_fg, cutout=slice_bg)
                self._icon_refs.append(ic)
                c.create_image(lx, ly - 10, image=ic, anchor="center")

                lbl = self._short(item["label"], 12 if n <= 8 else 10)
                c.create_text(
                    lx,
                    ly + 9,
                    text=lbl,
                    fill=("#FFFFFF" if is_dark else t["text"]) if is_hov else t["text"],
                    font=FONTS["semibold_sm"] if is_hov else FONTS["small"],
                    anchor="center",
                )

        # Virtual analog-stick directional pip along inner hub ring
        stick_r = math.hypot(self._stick_x, self._stick_y)
        if stick_r >= 4.0:
            nx = self._stick_x / stick_r
            ny = self._stick_y / stick_r
            pip_dist = min(self.inner_r - 8.0, (stick_r / self.STICK_MAX_R) * (self.inner_r - 8.0))
            px = cx + nx * pip_dist
            py = cy + ny * pip_dist
            pip_col = (
                (t["success"] if self.items[self.hovered_idx]["kind"] == "sound" else t["accent"])
                if 0 <= self.hovered_idx < n
                else t["muted"]
            )
            c.create_oval(px - 3.5, py - 3.5, px + 3.5, py + 3.5, fill=pip_col, outline="")

        # Center hub text & icon
        if 0 <= self.hovered_idx < n:
            it = self.items[self.hovered_idx]
            is_snd = it["kind"] == "sound"
            tag_col = t["success"] if is_snd else t["accent"]
            c.create_text(cx, cy - 26, text="SOM" if is_snd else "FRASE", fill=tag_col, font=FONTS["section"])
            c.create_text(
                cx,
                cy + 1,
                text=self._short(it["label"], 26),
                fill=t["text"],
                font=FONTS["semibold_sm"],
                width=int(self.inner_r * 1.65),
                justify="center",
            )
            c.create_text(cx, cy + 32, text="Clique / Enter", fill=t["muted"], font=FONTS["small"])
        else:
            mode_lbl = MODES[self.mode_idx][1]
            ic_mic = get_icon("mic", size=18, accent=t["accent"], fg=t["text"], cutout=t["surface"])
            self._icon_refs.append(ic_mic)
            c.create_image(cx, cy - 15, image=ic_mic, anchor="center")
            c.create_text(cx, cy + 10, text=mode_lbl, fill=t["text"], font=FONTS["semibold"])
            c.create_text(cx, cy + 27, text="Mova o mouse", fill=t["muted"], font=FONTS["small"])

        # Mode pill labels
        px0 = cx - self.pill_w / 2.0 + 3.0
        seg_w = (self.pill_w - 6.0) / len(MODES)
        for idx, (_, lbl) in enumerate(MODES):
            tx = px0 + (idx + 0.5) * seg_w
            is_act = idx == self.mode_idx
            c.create_text(
                tx,
                self.pill_y,
                text=lbl,
                fill=t["accent_fg"] if is_act else t["muted"],
                font=FONTS["semibold_sm"] if is_act else FONTS["small"],
                anchor="center",
            )
