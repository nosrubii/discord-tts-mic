import ctypes
from ctypes import wintypes
from tkinter import font as tkfont
from typing import Dict, Optional, Tuple


# Sentinel color converted into live Windows 11 Acrylic Blur in the Glass theme
GLASS_KEY = "#010101"
OVERLAY_CHROMA_KEY = "#010203"
OVERLAY_CHROMA_RGB = (1, 2, 3)


def enable_high_dpi_antialiasing() -> None:
    """Enable Windows Per-Monitor DPI Awareness V2 for native ClearType subpixel text rendering."""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def set_app_user_model_id(app_id: str = "DiscordAIMic.App.1") -> None:
    """Set explicit Windows AppUserModelID so the taskbar groups and shows this app's icon."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


FONTS: Dict[str, Tuple[str, int]] = {
    "title": ("Segoe UI Variable Display Semib", 11),
    "heading": ("Segoe UI Variable Display Semib", 12),
    "semibold": ("Segoe UI Variable Text Semibold", 9),
    "semibold_sm": ("Segoe UI Variable Text Semibold", 8),
    "regular": ("Segoe UI Variable Text", 9),
    "regular_md": ("Segoe UI Variable Text", 10),
    "input": ("Segoe UI Variable Text", 11),
    "small": ("Segoe UI Variable Text", 8),
    "section": ("Segoe UI Variable Small Semibol", 8),
}


def resolve_app_fonts(root) -> Dict[str, Tuple[str, int]]:
    """Select the sharpest modern rounded Windows 11 font family available on this PC."""
    try:
        available = set(tkfont.families(root))
    except Exception:
        available = set()

    if "Segoe UI Variable Text" in available:
        reg = "Segoe UI Variable Text"
        semi = "Segoe UI Variable Text Semibold" if "Segoe UI Variable Text Semibold" in available else reg
        disp = "Segoe UI Variable Display Semib" if "Segoe UI Variable Display Semib" in available else semi
        sec = "Segoe UI Variable Small Semibol" if "Segoe UI Variable Small Semibol" in available else semi
    elif "Bahnschrift" in available:
        reg = "Bahnschrift"
        semi = "Bahnschrift SemiBold" if "Bahnschrift SemiBold" in available else reg
        disp = semi
        sec = semi
    else:
        reg = "Segoe UI"
        semi = "Segoe UI Semibold"
        disp = semi
        sec = semi

    FONTS.update(
        {
            "title": (disp, 11),
            "heading": (disp, 12),
            "semibold": (semi, 9),
            "semibold_sm": (semi, 8),
            "regular": (reg, 9),
            "regular_md": (reg, 10),
            "input": (reg, 11),
            "small": (reg, 8),
            "section": (sec, 8),
        }
    )
    return FONTS


THEMES: Dict[str, Dict[str, str]] = {
    "dark": {
        "id": "dark",
        "label": "Escuro",
        "icon": "🌙",
        "is_dark": "1",
        "is_glass": "0",
        "bg": "#141519",
        "titlebar": "#141519",
        "surface": "#1C1E24",
        "surface_alt": "#242731",
        "hover": "#2D313E",
        "border": "#2B2F3B",
        "accent": "#5B5BE6",
        "accent_hover": "#4C4CD4",
        "accent_soft": "#242642",
        "accent_fg": "#FFFFFF",
        "accent_text": "#939BFF",
        "danger": "#F87171",
        "danger_hover": "#EF4444",
        "danger_soft": "#341B20",
        "success": "#22C55E",
        "success_soft": "#172E22",
        "warning": "#F59E0B",
        "warning_bg": "#2B2212",
        "text": "#F3F4F6",
        "muted": "#9BA3B8",
        "close_hover": "#E81123",
    },
    "light": {
        "id": "light",
        "label": "Claro",
        "icon": "☀️",
        "is_dark": "0",
        "is_glass": "0",
        "bg": "#F4F6FA",
        "titlebar": "#F4F6FA",
        "surface": "#FFFFFF",
        "surface_alt": "#EDF0F7",
        "hover": "#E2E6F2",
        "border": "#DCE1EE",
        "accent": "#4F46E5",
        "accent_hover": "#4338CA",
        "accent_soft": "#E8EAFF",
        "accent_fg": "#FFFFFF",
        "accent_text": "#4338CA",
        "danger": "#C81E45",
        "danger_hover": "#BE123C",
        "danger_soft": "#FDE8EE",
        "success": "#157A3D",
        "success_soft": "#E3F8EA",
        "warning": "#A14D05",
        "warning_bg": "#FEF3C7",
        "text": "#111827",
        "muted": "#475569",
        "close_hover": "#E81123",
    },
    "midnight": {
        "id": "midnight",
        "label": "Midnight",
        "icon": "🌌",
        "is_dark": "1",
        "is_glass": "0",
        "bg": "#06080F",
        "titlebar": "#06080F",
        "surface": "#0D111E",
        "surface_alt": "#141A2E",
        "hover": "#1C2540",
        "border": "#1E2946",
        "accent": "#6F4EF5",
        "accent_hover": "#5D3CE0",
        "accent_soft": "#1E1940",
        "accent_fg": "#FFFFFF",
        "accent_text": "#A491FF",
        "danger": "#F43F5E",
        "danger_hover": "#E11D48",
        "danger_soft": "#2F1320",
        "success": "#34D399",
        "success_soft": "#0F2B24",
        "warning": "#FBBF24",
        "warning_bg": "#241C0A",
        "text": "#EAF0FF",
        "muted": "#8C9BC4",
        "close_hover": "#E81123",
    },
    "glass": {
        "id": "glass",
        "label": "Transparent",
        "icon": "✨",
        "is_dark": "1",
        "is_glass": "1",
        "bg": GLASS_KEY,
        "titlebar": GLASS_KEY,
        "surface": "#151923",
        "surface_alt": "#1E2331",
        "hover": "#282F42",
        "border": "#363E54",
        "accent": "#5B5BE6",
        "accent_hover": "#4C4CD4",
        "accent_soft": "#22274A",
        "accent_fg": "#FFFFFF",
        "accent_text": "#939BFF",
        "danger": "#FB7185",
        "danger_hover": "#E11D48",
        "danger_soft": "#341922",
        "success": "#34D399",
        "success_soft": "#142E26",
        "warning": "#FBBF24",
        "warning_bg": "#2C2312",
        "text": "#F8FAFC",
        "muted": "#B4C0D4",
        "close_hover": "#E81123",
    },
}

THEME_ORDER = ["dark", "light", "midnight", "glass"]

# Fixed smoked-black tint for the Transparent (Acrylic Blur) theme
TRANSPARENT_BLACK_TINT = "#0A0D12"
TRANSPARENT_BLACK_ALPHA = 0x58


def get_theme(theme_id: str, _glass_tint: str = "") -> Dict[str, str]:
    return dict(THEMES.get(theme_id, THEMES["dark"]))


def hex_to_colorref(hex_color: str) -> int:
    """Convert #RRGGBB hex string to Windows COLORREF (0x00BBGGRR)."""
    h = hex_color.lstrip("#")
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def hex_to_abgr(hex_color: str, alpha: int) -> int:
    """Convert #RRGGBB + alpha (0..255) to Windows Acrylic GradientColor (0xAABBGGRR)."""
    if not hex_color or not hex_color.startswith("#") or len(hex_color) != 7:
        # Pure colorless frosted glass blur (alpha=0x01 required by Win11 Acrylic to enable blur without color)
        return 0x01000000
    h = hex_color.lstrip("#")
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    a = max(1, min(255, int(alpha)))
    return (a << 24) | (b << 16) | (g << 8) | r


# =========================================================================
# 64-BIT WIN32 CTYPES PROTOTYPES
# =========================================================================
class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class _WINCOMPATTRDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


_u32 = ctypes.windll.user32
_gdi = ctypes.windll.gdi32
_dwm = ctypes.windll.dwmapi
_k32 = ctypes.windll.kernel32

_u32.GetParent.argtypes = [wintypes.HWND]
_u32.GetParent.restype = wintypes.HWND

_u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.GetWindowLongW.restype = ctypes.c_long

_u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
_u32.SetWindowLongW.restype = ctypes.c_long

_u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.ShowWindow.restype = wintypes.BOOL

_u32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.ShowWindowAsync.restype = wintypes.BOOL

_u32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
_u32.SetWindowPos.restype = wintypes.BOOL

_u32.BeginDeferWindowPos.argtypes = [ctypes.c_int]
_u32.BeginDeferWindowPos.restype = ctypes.c_void_p

_u32.DeferWindowPos.argtypes = [
    ctypes.c_void_p,
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
_u32.DeferWindowPos.restype = ctypes.c_void_p

_u32.EndDeferWindowPos.argtypes = [ctypes.c_void_p]
_u32.EndDeferWindowPos.restype = wintypes.BOOL

_u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_u32.GetWindowRect.restype = wintypes.BOOL

_u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_u32.GetCursorPos.restype = wintypes.BOOL

_u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
_u32.MonitorFromWindow.restype = wintypes.HMONITOR

_u32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
_u32.MonitorFromPoint.restype = wintypes.HMONITOR

_u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
_u32.GetMonitorInfoW.restype = wintypes.BOOL

_u32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, ctypes.c_ubyte, wintypes.DWORD]
_u32.SetLayeredWindowAttributes.restype = wintypes.BOOL

_u32.SetWindowCompositionAttribute.argtypes = [wintypes.HWND, ctypes.POINTER(_WINCOMPATTRDATA)]
_u32.SetWindowCompositionAttribute.restype = wintypes.BOOL

_u32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
_u32.SetWindowRgn.restype = ctypes.c_int

_u32.GetForegroundWindow.argtypes = []
_u32.GetForegroundWindow.restype = wintypes.HWND

_u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_u32.GetWindowThreadProcessId.restype = wintypes.DWORD

_u32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
_u32.AttachThreadInput.restype = wintypes.BOOL

_u32.SetForegroundWindow.argtypes = [wintypes.HWND]
_u32.SetForegroundWindow.restype = wintypes.BOOL

_u32.BringWindowToTop.argtypes = [wintypes.HWND]
_u32.BringWindowToTop.restype = wintypes.BOOL

_u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
_u32.SetWindowLongPtrW.restype = ctypes.c_void_p

_u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.SendMessageW.restype = ctypes.c_ssize_t

_u32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
_u32.RedrawWindow.restype = wintypes.BOOL

_u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
_u32.LoadImageW.restype = wintypes.HANDLE

_u32.DestroyIcon.argtypes = [wintypes.HANDLE]
_u32.DestroyIcon.restype = wintypes.BOOL

_u32.GetSystemMetrics.argtypes = [ctypes.c_int]
_u32.GetSystemMetrics.restype = ctypes.c_int

_k32.GetCurrentThreadId.argtypes = []
_k32.GetCurrentThreadId.restype = wintypes.DWORD

_gdi.CreateEllipticRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
_gdi.CreateEllipticRgn.restype = wintypes.HRGN

_dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
_dwm.DwmSetWindowAttribute.restype = ctypes.c_long

_dwm.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(_MARGINS)]
_dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long


def get_top_hwnd(win) -> int:
    hwnd = int(win.winfo_id())
    parent = _u32.GetParent(hwnd)
    return int(parent) if parent else hwnd


def attach_modal_above_parent(modal_win, parent_win, topmost: bool = False) -> None:
    """
    Attach a frameless overrideredirect modal to its parent via native Win32 GWLP_HWNDPARENT
    so it keeps WS_POPUP (not WS_CHILD), never hides behind the parent, and stays strictly on top.
    """
    try:
        modal_win.update_idletasks()
        d_hwnd = get_top_hwnd(modal_win)
        r_hwnd = get_top_hwnd(parent_win)

        GWL_STYLE = -16
        WS_BORDER = 0x00800000
        st = _u32.GetWindowLongW(d_hwnd, GWL_STYLE)
        if not (st & WS_BORDER):
            _u32.SetWindowLongW(d_hwnd, GWL_STYLE, st | WS_BORDER)

        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_APPWINDOW = 0x00040000
        ex = _u32.GetWindowLongW(d_hwnd, GWL_EXSTYLE)
        new_ex = (ex & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
        if new_ex != ex:
            _u32.SetWindowLongW(d_hwnd, GWL_EXSTYLE, new_ex)

        # GWLP_HWNDPARENT = -8 sets native owner without corrupting WS_POPUP into WS_CHILD
        _u32.SetWindowLongPtrW(d_hwnd, -8, ctypes.c_void_p(r_hwnd))
        modal_win.lift()
        insert_after = wintypes.HWND(-1 if topmost else 0)
        _u32.SetWindowPos(d_hwnd, insert_after, 0, 0, 0, 0, 0x0043)  # SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
    except Exception:
        pass


def lock_window_redraw(win) -> None:
    """Temporarily freeze GDI painting during layout so child containers never tear mid-resize."""
    try:
        hwnd = get_top_hwnd(win)
        _u32.SendMessageW(hwnd, 0x000B, 0, 0)  # WM_SETREDRAW = FALSE
    except Exception:
        pass


def unlock_window_redraw(win) -> None:
    """Unfreeze GDI painting and atomically repaint the entire window + all children in one pass."""
    try:
        hwnd = get_top_hwnd(win)
        _u32.SendMessageW(hwnd, 0x000B, 1, 0)  # WM_SETREDRAW = TRUE
        # RDW_INVALIDATE (0x1) | RDW_ERASE (0x4) | RDW_ALLCHILDREN (0x80) | RDW_UPDATENOW (0x100)
        _u32.RedrawWindow(hwnd, None, None, 0x0185)
    except Exception:
        pass


def get_cursor_pos() -> Tuple[int, int]:
    pt = wintypes.POINT()
    if _u32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def get_window_rect(win) -> Tuple[int, int, int, int]:
    """Return (x, y, width, height) directly from Win32 GetWindowRect."""
    rect = wintypes.RECT()
    hwnd = get_top_hwnd(win)
    if _u32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top)
    return win.winfo_x(), win.winfo_y(), win.winfo_width(), win.winfo_height()


def move_window_native(win, x: int, y: int) -> None:
    """Move a window smoothly via Win32 SetWindowPos."""
    try:
        hwnd = get_top_hwnd(win)
        _u32.SetWindowPos(hwnd, 0, int(x), int(y), 0, 0, 0x0015)
    except Exception:
        pass


def set_window_rect_native(win, x: int, y: int, w: int, h: int) -> None:
    """Resize/reposition a window smoothly from any edge or corner via 64-bit Win32 SetWindowPos."""
    try:
        hwnd = get_top_hwnd(win)
        _u32.SetWindowPos(hwnd, 0, int(x), int(y), int(w), int(h), 0x0014)
    except Exception:
        pass


def sync_backdrop_stack(backdrop_wins, root_win, x: int, y: int, w: int, h: int) -> None:
    """Atomically place & resize all active glass backdrop layers directly behind root_win in one DWM frame."""
    if not backdrop_wins:
        return
    try:
        r_hwnd = get_top_hwnd(root_win)
        hdwp = _u32.BeginDeferWindowPos(len(backdrop_wins))
        prev_hwnd = r_hwnd
        # SWP_NOACTIVATE (0x0010) | SWP_SHOWWINDOW (0x0040)
        flags = 0x0050
        for bwin in backdrop_wins:
            b_hwnd = get_top_hwnd(bwin)
            if hdwp:
                hdwp = _u32.DeferWindowPos(hdwp, b_hwnd, prev_hwnd, int(x), int(y), int(w), int(h), flags)
            else:
                _u32.SetWindowPos(b_hwnd, prev_hwnd, int(x), int(y), int(w), int(h), flags)
            prev_hwnd = b_hwnd
        if hdwp:
            _u32.EndDeferWindowPos(hdwp)
    except Exception:
        pass


def _configure_backdrop_layer(
    win,
    mode: str,
    tint_alpha: int = 0x18,
    border_hex: Optional[str] = None,
    click_through: bool = False,
) -> None:
    """
    Configure one glass backdrop window in the DWM stack.
    Modes:
      - 'alpha':      Pure crisp unblurred LWA_ALPHA tint (0px blur, 0% click-through when click_through=False)
      - 'blurbehind': Hardware DWM ACCENT_ENABLE_BLURBEHIND (3) via LWA_COLORKEY (NO LWA_ALPHA!)
      - 'acrylic':    Hardware DWM ACCENT_ENABLE_ACRYLICBLURBEHIND (4) via LWA_COLORKEY (NO LWA_ALPHA!)
    """
    try:
        win.update_idletasks()
        hwnd = get_top_hwnd(win)

        GWL_STYLE = -16
        WS_BORDER = 0x00800000
        st = _u32.GetWindowLongW(hwnd, GWL_STYLE)
        if not (st & WS_BORDER):
            _u32.SetWindowLongW(hwnd, GWL_STYLE, st | WS_BORDER)

        GWL_EXSTYLE = -20
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_LAYERED = 0x00080000
        WS_EX_NOACTIVATE = 0x08000000
        LWA_COLORKEY = 0x00000001
        LWA_ALPHA = 0x00000002

        # Rounded corners + dark mode + border (or DWMWA_COLOR_NONE for hidden helper blur passes)
        dark_val = ctypes.c_int(1)
        _dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        corner_pref = ctypes.c_int(2)
        _dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref))
        bcol = ctypes.c_uint32(hex_to_colorref(border_hex) if border_hex else 0xFFFFFFFE)
        _dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(bcol), ctypes.sizeof(bcol))

        base_ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        base_ex = (base_ex & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if click_through:
            base_ex |= WS_EX_TRANSPARENT
        else:
            base_ex &= ~WS_EX_TRANSPARENT

        if mode == "alpha":
            acc = _ACCENT_POLICY(0, 0, 0, 0)
            data = _WINCOMPATTRDATA(19, ctypes.cast(ctypes.byref(acc), ctypes.c_void_p), ctypes.sizeof(acc))
            _u32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))

            win.configure(bg=TRANSPARENT_BLACK_TINT)
            _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, base_ex | WS_EX_LAYERED)
            # Keep alpha >= 12 so Win32 hit-testing NEVER clicks through the glass background!
            safe_alpha = max(12, min(245, int(tint_alpha)))
            _u32.SetLayeredWindowAttributes(hwnd, 0, safe_alpha, LWA_ALPHA)
            return

        # Hardware DWM blur modes on Tk/Win11: MUST use LWA_COLORKEY ONLY (NO LWA_ALPHA!)
        # and must NOT force DWMWA_SYSTEMBACKDROP_TYPE=DWMSBT_NONE or DwmExtendFrameIntoClientArea(-1).
        win.configure(bg=GLASS_KEY)
        _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, base_ex | WS_EX_LAYERED)
        _u32.SetLayeredWindowAttributes(hwnd, hex_to_colorref(GLASS_KEY), 255, LWA_COLORKEY)

        if mode == "blurbehind":
            acc = _ACCENT_POLICY(3, 0, 0, 0)
        else:
            safe_a = max(0x12, min(0xE0, int(tint_alpha)))
            acc = _ACCENT_POLICY(4, 2, hex_to_abgr(TRANSPARENT_BLACK_TINT, safe_a), 0)

        data = _WINCOMPATTRDATA(19, ctypes.cast(ctypes.byref(acc), ctypes.c_void_p), ctypes.sizeof(acc))
        _u32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
    except Exception:
        pass


def apply_backdrop_stack(
    backdrop_win,
    blur_layers,
    blur_pct: int = 45,
    opacity_pct: int = 45,
    border_hex: str = "#363E54",
):
    """
    Configure real hardware-accelerated multi-pass Windows 11 DWM blur behind root_win.
    Returns the ordered list [front -> back] of active backdrop windows that should be shown & synced.
    5 visibly distinct hardware DWM blur tiers (0% click-through on all tiers!):
      - 0%       (Off):    0px crisp transparency (backdrop_win LWA_ALPHA only)
      - 1%..25%  (Leve):   backdrop_win + 1x BlurBehind (~12px light Gaussian blur)
      - 26%..55% (Médio):  backdrop_win + 1x Acrylic (~30px frosted blur)
      - 56%..80% (Forte):  backdrop_win + 2x stacked Acrylic
      - 81%..100%(Máximo): backdrop_win + 3x stacked Acrylic
    """
    blur_val = max(0, min(100, int(blur_pct)))
    op_val = max(5, min(95, int(opacity_pct)))
    tint_alpha = max(12, int(round((op_val / 100.0) * 238)))

    layer1 = blur_layers[0] if len(blur_layers) >= 1 else None
    layer2 = blur_layers[1] if len(blur_layers) >= 2 else None
    layer3 = blur_layers[2] if len(blur_layers) >= 3 else None

    # Frontmost backdrop layer ALWAYS uses LWA_ALPHA to catch 100% of clicks and apply Opacidade fundo cleanly
    _configure_backdrop_layer(backdrop_win, "alpha", tint_alpha=tint_alpha, border_hex=border_hex, click_through=False)
    active = [backdrop_win]

    if blur_val <= 0:
        pass
    elif blur_val <= 25:
        if layer1 is not None:
            _configure_backdrop_layer(layer1, "blurbehind", tint_alpha=0x18, border_hex=None, click_through=True)
            active.append(layer1)
    elif blur_val <= 55:
        if layer1 is not None:
            _configure_backdrop_layer(layer1, "acrylic", tint_alpha=0x18, border_hex=None, click_through=True)
            active.append(layer1)
    elif blur_val <= 80:
        if layer1 is not None:
            _configure_backdrop_layer(layer1, "acrylic", tint_alpha=0x14, border_hex=None, click_through=True)
            active.append(layer1)
        if layer2 is not None:
            _configure_backdrop_layer(layer2, "acrylic", tint_alpha=0x14, border_hex=None, click_through=True)
            active.append(layer2)
    else:
        if layer1 is not None:
            _configure_backdrop_layer(layer1, "acrylic", tint_alpha=0x12, border_hex=None, click_through=True)
            active.append(layer1)
        if layer2 is not None:
            _configure_backdrop_layer(layer2, "acrylic", tint_alpha=0x12, border_hex=None, click_through=True)
            active.append(layer2)
        if layer3 is not None:
            _configure_backdrop_layer(layer3, "acrylic", tint_alpha=0x12, border_hex=None, click_through=True)
            active.append(layer3)

    for extra in blur_layers:
        if extra not in active:
            try:
                extra.withdraw()
            except Exception:
                pass

    return active


def apply_glass_blur(
    win,
    enabled: bool,
    blur_pct: int = 55,
    opacity_pct: int = 45,
    use_colorkey: bool = True,
    colorkey_hex: str = GLASS_KEY,
    circular_region: Optional[Tuple[int, int, int, int]] = None,
) -> None:
    """
    Apply Transparent colorkey/blur on overlays (Radial Wheel) or root colorkey cutout.
    When used on the main root window with a dedicated backdrop_win, ONLY LWA_COLORKEY is set
    (NO LWA_ALPHA!) so containers stay 100% SOLID OPAQUE while background pixels reveal backdrop_win!
    """
    try:
        win.update_idletasks()
        hwnd = get_top_hwnd(win)
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        LWA_COLORKEY = 0x00000001
        LWA_ALPHA = 0x00000002

        if enabled:
            blur_val = max(0, min(100, int(blur_pct)))
            op_val = max(10, min(95, int(opacity_pct)))
            ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if not (ex & WS_EX_LAYERED):
                _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)

            if circular_region is not None:
                # Radial wheel overlay: keep LWA_COLORKEY for outside circle, NO LWA_ALPHA when blurring!
                if blur_val <= 0:
                    win_alpha = max(60, int(round((op_val / 100.0) * 245)))
                    _u32.SetLayeredWindowAttributes(hwnd, hex_to_colorref(colorkey_hex), win_alpha, LWA_COLORKEY | LWA_ALPHA)
                    acc = _ACCENT_POLICY(0, 0, 0, 0)
                else:
                    _u32.SetLayeredWindowAttributes(hwnd, hex_to_colorref(colorkey_hex), 255, LWA_COLORKEY)
                    tint_alpha = int(round(0x18 + ((op_val - 10) / 85.0) * (0xD0 - 0x18)))
                    grad = hex_to_abgr(TRANSPARENT_BLACK_TINT, tint_alpha)
                    acc = _ACCENT_POLICY(3 if blur_val <= 35 else 4, 2, grad, 0)
                data = _WINCOMPATTRDATA(19, ctypes.cast(ctypes.byref(acc), ctypes.c_void_p), ctypes.sizeof(acc))
                _u32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
                x1, y1, x2, y2 = circular_region
                rgn = _gdi.CreateEllipticRgn(int(x1), int(y1), int(x2), int(y2))
                if rgn:
                    _u32.SetWindowRgn(hwnd, rgn, True)
            elif use_colorkey:
                # Foreground root cutout: ONLY LWA_COLORKEY -> containers are 100% solid opaque!
                _u32.SetLayeredWindowAttributes(hwnd, hex_to_colorref(colorkey_hex), 255, LWA_COLORKEY)
                acc = _ACCENT_POLICY(0, 0, 0, 0)
                data = _WINCOMPATTRDATA(19, ctypes.cast(ctypes.byref(acc), ctypes.c_void_p), ctypes.sizeof(acc))
                _u32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
        else:
            acc = _ACCENT_POLICY(0, 0, 0, 0)
            data = _WINCOMPATTRDATA(19, ctypes.cast(ctypes.byref(acc), ctypes.c_void_p), ctypes.sizeof(acc))
            _u32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
            if circular_region is not None:
                _u32.SetWindowRgn(hwnd, None, True)
            if use_colorkey:
                ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if not (ex & WS_EX_LAYERED):
                    _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
                _u32.SetLayeredWindowAttributes(hwnd, hex_to_colorref(colorkey_hex), 255, LWA_COLORKEY)
            else:
                clear_layered_style(win)
    except Exception:
        pass


def apply_win32_window_icon(win, ico_path: str) -> None:
    """Apply a multi-resolution .ico directly to the top-level HWND for taskbar and Alt+Tab."""
    if not ico_path:
        return
    try:
        win.iconbitmap(default=ico_path)
    except Exception:
        pass
    try:
        hwnd = get_top_hwnd(win)
        if not hwnd:
            return
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        SM_CXICON, SM_CYICON = 11, 12
        SM_CXSMICON, SM_CYSMICON = 49, 50

        big_w = _u32.GetSystemMetrics(SM_CXICON) or 32
        big_h = _u32.GetSystemMetrics(SM_CYICON) or 32
        sm_w = _u32.GetSystemMetrics(SM_CXSMICON) or 16
        sm_h = _u32.GetSystemMetrics(SM_CYSMICON) or 16

        hicon_big = _u32.LoadImageW(None, ico_path, IMAGE_ICON, big_w, big_h, LR_LOADFROMFILE)
        hicon_sm = _u32.LoadImageW(None, ico_path, IMAGE_ICON, sm_w, sm_h, LR_LOADFROMFILE)

        prev = getattr(win, "_win32_hicons", ())
        if hicon_big:
            _u32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, ctypes.c_ssize_t(hicon_big))
        if hicon_sm:
            _u32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, ctypes.c_ssize_t(hicon_sm))

        for old in prev:
            if old and old != hicon_big and old != hicon_sm:
                _u32.DestroyIcon(old)
        win._win32_hicons = (hicon_big, hicon_sm)
    except Exception:
        pass


def apply_win32_window_chrome(
    win,
    theme: Dict[str, str],
    is_frameless: bool = False,
    init_taskbar: bool = False,
    blur_pct: int = 45,
    opacity_pct: int = 82,
) -> None:
    """Apply Windows 11 DWM rounded corners, drop shadow, double-buffering (WS_EX_COMPOSITED), and Transparent blur."""
    try:
        win.update_idletasks()
        hwnd = get_top_hwnd(win)
        is_glass = theme.get("is_glass") == "1"

        GWL_EXSTYLE = -20
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_LAYERED = 0x00080000

        if is_frameless and init_taskbar:
            GWL_STYLE = -16
            WS_BORDER = 0x00800000
            cur_style = _u32.GetWindowLongW(hwnd, GWL_STYLE)
            if not (cur_style & WS_BORDER):
                _u32.SetWindowLongW(hwnd, GWL_STYLE, cur_style | WS_BORDER)

            ex_style = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_ex = (ex_style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
            if not is_glass:
                new_ex &= ~WS_EX_LAYERED
            if new_ex != ex_style:
                _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_ex)
                _u32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
        elif is_frameless and not is_glass:
            apply_glass_blur(win, enabled=False, use_colorkey=False)

        # DWMWA_USE_IMMERSIVE_DARK_MODE (20)
        dark_val = ctypes.c_int(1 if theme["is_dark"] == "1" else 0)
        _dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))

        # DWMWA_WINDOW_CORNER_PREFERENCE (33): DWMWCP_ROUND = 2
        corner_pref = ctypes.c_int(2)
        _dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref))

        # DWMWA_BORDER_COLOR (34)
        border_col = ctypes.c_uint32(hex_to_colorref(theme["border"]))
        _dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_col), ctypes.sizeof(border_col))

        if not is_frameless:
            cap_col = ctypes.c_uint32(hex_to_colorref(theme["surface"] if is_glass else theme["bg"]))
            txt_col = ctypes.c_uint32(hex_to_colorref(theme["text"]))
            _dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap_col), ctypes.sizeof(cap_col))
            _dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(txt_col), ctypes.sizeof(txt_col))

        if is_frameless and is_glass:
            # Root window uses LWA_COLORKEY ONLY (NO LWA_ALPHA) so containers stay 100% solid opaque
            # while the synchronized backdrop_win directly beneath catches 100% of clicks and renders DWM blur!
            apply_glass_blur(
                win,
                enabled=True,
                blur_pct=blur_pct,
                opacity_pct=opacity_pct,
                use_colorkey=True,
                colorkey_hex=GLASS_KEY,
            )
    except Exception:
        pass


def get_foreground_hwnd() -> int:
    """Return the HWND of the current Windows foreground window (0 if none)."""
    try:
        return int(_u32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def restore_foreground_hwnd(hwnd: int) -> None:
    """Gently return foreground focus to a previously active window."""
    if not hwnd:
        return
    try:
        if not _u32.IsWindow(int(hwnd)):
            return
        fg = int(_u32.GetForegroundWindow() or 0)
        if fg == int(hwnd):
            return
        cur_tid = _k32.GetCurrentThreadId()
        fg_tid = _u32.GetWindowThreadProcessId(fg, None) if fg else 0
        if fg_tid and fg_tid != cur_tid:
            _u32.AttachThreadInput(fg_tid, cur_tid, True)
            _u32.SetForegroundWindow(int(hwnd))
            _u32.AttachThreadInput(fg_tid, cur_tid, False)
        else:
            _u32.SetForegroundWindow(int(hwnd))
    except Exception:
        pass


def get_monitor_rect_for_hwnd(hwnd: int, full_monitor: bool = False) -> Tuple[int, int, int, int]:
    """Return (left, top, width, height) of the monitor containing hwnd."""
    try:
        if hwnd:
            monitor = _u32.MonitorFromWindow(int(hwnd), 2)
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if _u32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                r = info.rcMonitor if full_monitor else info.rcWork
                return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
    except Exception:
        pass
    mx, my = get_cursor_pos()
    return get_monitor_rect_at_point(mx, my, full_monitor=full_monitor)


def get_foreground_monitor_rect(full_monitor: bool = False) -> Tuple[int, int, int, int]:
    """Return (left, top, width, height) of the monitor hosting the foreground app."""
    return get_monitor_rect_for_hwnd(get_foreground_hwnd(), full_monitor=full_monitor)


def get_overlay_monitor_rect(root_win) -> Tuple[int, int, int, int]:
    """Return (left, top, width, height) of the foreground app's monitor (or cursor's monitor)."""
    fg_hwnd = get_foreground_hwnd()
    root_hwnd = get_top_hwnd(root_win)
    mx, my = get_cursor_pos()
    if fg_hwnd and fg_hwnd != root_hwnd:
        return get_monitor_rect_for_hwnd(fg_hwnd, full_monitor=True)
    return get_monitor_rect_at_point(mx, my, full_monitor=True)


def apply_overlay_backdrop(
    win,
    theme: Dict[str, str],
    transparent_settings: Tuple[int, int],
    colorkey_hex: str = OVERLAY_CHROMA_KEY,
) -> None:
    """Apply identical chroma-key / Transparent alpha overlay properties to Radial & Quick Speak overlays."""
    if theme.get("is_glass") == "1":
        _, opacity_pct = transparent_settings
        op = max(5, min(95, int(opacity_pct)))
        win_alpha = max(185, min(248, int(round(170 + (op / 100.0) * 78))))
        apply_overlay_colorkey(win, colorkey_hex, alpha=win_alpha)
    else:
        apply_overlay_colorkey(win, colorkey_hex, alpha=None)


def apply_overlay_colorkey(win, colorkey_hex: str, alpha: Optional[int] = None) -> None:
    """Configure an overlay window with pure LWA_COLORKEY (plus optional LWA_ALPHA) and zero DWM square backdrop."""
    try:
        win.update_idletasks()
        hwnd = get_top_hwnd(win)
        acc = _ACCENT_POLICY(0, 0, 0, 0)
        data = _WINCOMPATTRDATA(19, ctypes.cast(ctypes.byref(acc), ctypes.c_void_p), ctypes.sizeof(acc))
        _u32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
        _u32.SetWindowRgn(hwnd, None, True)

        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        LWA_COLORKEY = 0x00000001
        LWA_ALPHA = 0x00000002
        ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if not (ex & WS_EX_LAYERED):
            _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
        if alpha is None:
            _u32.SetLayeredWindowAttributes(hwnd, hex_to_colorref(colorkey_hex), 255, LWA_COLORKEY)
        else:
            safe_a = max(30, min(255, int(alpha)))
            _u32.SetLayeredWindowAttributes(hwnd, hex_to_colorref(colorkey_hex), safe_a, LWA_COLORKEY | LWA_ALPHA)
    except Exception:
        pass


def force_overlay_topmost_noactivate(win, x: int, y: int, w: int, h: int) -> None:
    """Show a floating overlay strictly topmost on the target monitor without stealing focus."""
    try:
        win.update_idletasks()
        hwnd = get_top_hwnd(win)

        GWL_EXSTYLE = -20
        WS_EX_TOPMOST = 0x00000008
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)

        # SW_SHOWNOACTIVATE = 4, HWND_TOPMOST = -1, SWP_NOACTIVATE | SWP_SHOWWINDOW = 0x0050
        _u32.ShowWindow(hwnd, 4)
        _u32.SetWindowPos(hwnd, wintypes.HWND(-1), int(x), int(y), int(w), int(h), 0x0050)
    except Exception:
        pass


def force_overlay_topmost(win, x: int, y: int, w: int, h: int) -> None:
    """Position a floating overlay on the cursor's monitor strictly above Borderless games."""
    try:
        win.update_idletasks()
        hwnd = get_top_hwnd(win)

        GWL_EXSTYLE = -20
        WS_EX_TOPMOST = 0x00000008
        WS_EX_TOOLWINDOW = 0x00000080
        ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_TOPMOST | WS_EX_TOOLWINDOW)

        # HWND_TOPMOST = -1, SWP_SHOWWINDOW = 0x0040
        _u32.SetWindowPos(hwnd, wintypes.HWND(-1), int(x), int(y), int(w), int(h), 0x0040)
        _u32.BringWindowToTop(hwnd)

        # Gently acquire foreground focus from Borderless game so wheel receives mouse/Esc cleanly
        fg = _u32.GetForegroundWindow()
        cur_tid = _k32.GetCurrentThreadId()
        fg_tid = _u32.GetWindowThreadProcessId(fg, None) if fg else 0
        if fg_tid and fg_tid != cur_tid:
            _u32.AttachThreadInput(fg_tid, cur_tid, True)
            _u32.SetForegroundWindow(hwnd)
            _u32.AttachThreadInput(fg_tid, cur_tid, False)
        else:
            _u32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def minimize_frameless_window(win) -> None:
    try:
        hwnd = get_top_hwnd(win)
        # Use ShowWindowAsync so Windows does not synchronously re-enter the Tk WndProc
        # while ctypes has released the GIL (which triggers PyEval_RestoreThread on Python 3.14).
        _u32.ShowWindowAsync(hwnd, 6)  # SW_MINIMIZE
    except Exception:
        pass


def clear_layered_style(win) -> None:
    """Remove WS_EX_LAYERED so Windows DWM never leaves ghost trails on solid themes."""
    try:
        hwnd = get_top_hwnd(win)
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex & WS_EX_LAYERED:
            _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
    except Exception:
        pass


def get_monitor_work_area(win) -> Tuple[int, int, int, int]:
    """Return (x, y, width, height) of the window's current monitor work area (excluding taskbar)."""
    try:
        hwnd = get_top_hwnd(win)
        monitor = _u32.MonitorFromWindow(hwnd, 2)
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if _u32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            r = info.rcWork
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception:
        pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight() - 48


def get_monitor_rect_at_point(x: int, y: int, full_monitor: bool = True) -> Tuple[int, int, int, int]:
    """Return (left, top, width, height) of the exact monitor containing screen point (x, y)."""
    try:
        pt = wintypes.POINT(int(x), int(y))
        monitor = _u32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if _u32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            r = info.rcMonitor if full_monitor else info.rcWork
            return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
    except Exception:
        pass
    return 0, 0, 1920, 1080
