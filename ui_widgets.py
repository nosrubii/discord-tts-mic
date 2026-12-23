import math
import time
import tkinter as tk
from tkinter import font as tkfont, ttk
from typing import Callable, List, Optional

try:
    from PIL import Image, ImageDraw, ImageTk

    _HAS_PIL = True
except Exception:
    _HAS_PIL = False


_FONT_CACHE = {}


def _get_cached_font(font_spec) -> tkfont.Font:
    key = tuple(font_spec) if isinstance(font_spec, (list, tuple)) else str(font_spec)
    f = _FONT_CACHE.get(key)
    if f is None:
        f = tkfont.Font(font=font_spec)
        _FONT_CACHE[key] = f
    return f


def hex_to_rgb(hex_color: str):
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def lerp_color(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    return rgb_to_hex(
        int(round(r1 + (r2 - r1) * t)),
        int(round(g1 + (g2 - g1) * t)),
        int(round(b1 + (b2 - b1) * t)),
    )


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def rounded_rect_points(x1: float, y1: float, x2: float, y2: float, radius: float, steps: int = 7) -> List[float]:
    """Fallback polygon vertices for rounded rectangles when Pillow is unavailable."""
    w = max(0.0, x2 - x1)
    h = max(0.0, y2 - y1)
    r = max(0.0, min(radius, w / 2.0, h / 2.0))
    if r < 1.0:
        return [x1, y1, x2, y1, x2, y2, x1, y2]

    pts: List[float] = []
    corners = [
        (x2 - r, y1 + r, -math.pi / 2, 0.0),
        (x2 - r, y2 - r, 0.0, math.pi / 2),
        (x1 + r, y2 - r, math.pi / 2, math.pi),
        (x1 + r, y1 + r, math.pi, 3 * math.pi / 2),
    ]
    for cx, cy, start_a, end_a in corners:
        for i in range(steps + 1):
            a = start_a + (end_a - start_a) * (i / steps)
            pts.append(cx + r * math.cos(a))
            pts.append(cy + r * math.sin(a))
    return pts


def render_aa_rounded_rect(
    w: int,
    h: int,
    radius: float,
    parent_bg: str,
    fill: str,
    outline: Optional[str] = None,
    outline_width: int = 1,
    scale: int = 2,
):
    """Render a crisp supersampled anti-aliased rounded rectangle PhotoImage via Pillow."""
    if not _HAS_PIL or w < 4 or h < 4 or parent_bg.lower() in ("#010101", "#010203"):
        return None
    is_large = (w * h) > 180_000
    if is_large:
        scale = 2
    sw, sh = w * scale, h * scale
    sr = max(0, int(round(min(radius, w / 2.0, h / 2.0) * scale)))
    p_rgb = hex_to_rgb(parent_bg)
    f_rgb = hex_to_rgb(fill)

    img = Image.new("RGB", (sw, sh), p_rgb)
    draw = ImageDraw.Draw(img)

    inset = max(1, scale // 2)
    box = [inset, inset, sw - 1 - inset, sh - 1 - inset]
    if outline and outline.lower() != fill.lower():
        o_rgb = hex_to_rgb(outline)
        draw.rounded_rectangle(box, radius=sr, fill=f_rgb, outline=o_rgb, width=max(1, outline_width * scale))
    else:
        draw.rounded_rectangle(box, radius=sr, fill=f_rgb)

    resample = Image.Resampling.BILINEAR if is_large else Image.Resampling.LANCZOS
    img = img.resize((w, h), resample)
    return ImageTk.PhotoImage(img)


def animate_alpha(
    win,
    start: float = 0.0,
    end: float = 1.0,
    duration_ms: int = 160,
    on_done: Optional[Callable[[], None]] = None,
) -> None:
    """Smooth ease-out opacity fade for windows and popups."""
    try:
        win.attributes("-alpha", start)
    except Exception:
        if on_done:
            on_done()
        return

    t0 = time.perf_counter()
    dur = max(0.03, duration_ms / 1000.0)

    def _step():
        try:
            if not win.winfo_exists():
                return
            progress = min(1.0, (time.perf_counter() - t0) / dur)
            val = start + (end - start) * ease_out_cubic(progress)
            win.attributes("-alpha", round(val, 3))
            if progress < 1.0:
                win.after(14, _step)
            elif on_done:
                on_done()
        except Exception:
            if on_done:
                on_done()

    win.after(10, _step)


def _is_window_animating(widget) -> bool:
    try:
        return bool(getattr(widget.winfo_toplevel(), "_is_animating_rect", False))
    except Exception:
        return False


def animate_window_rect(
    win,
    target_x: int,
    target_y: int,
    target_w: int,
    target_h: int,
    duration_ms: int = 170,
    on_done: Optional[Callable[[], None]] = None,
    on_frame: Optional[Callable[[int, int, int, int], None]] = None,
) -> None:
    """
    Smooth glitch-free ease-out cubic animation for Maximize, Restore, Compact, and Expand.
    Locks WM_SETREDRAW around each geometry+layout pass so child containers repaint atomically
    without trailing or tearing, and syncs glass backdrop after layout on the exact same frame.
    """
    from themes import get_window_rect

    prev = getattr(win, "_rect_anim_id", None)
    if prev:
        try:
            win.after_cancel(prev)
        except Exception:
            pass
        win._rect_anim_id = None

    try:
        sx, sy, sw, sh = get_window_rect(win)
    except Exception:
        win.geometry(f"{target_w}x{target_h}+{target_x}+{target_y}")
        if on_frame:
            on_frame(target_x, target_y, target_w, target_h)
        if on_done:
            on_done()
        return

    setattr(win, "_is_animating_rect", True)
    t0 = time.perf_counter()
    dur = max(0.05, duration_ms / 1000.0)
    last_rect = [sx, sy, sw, sh]

    def _step():
        try:
            if not win.winfo_exists():
                return
            p = min(1.0, (time.perf_counter() - t0) / dur)
            e = ease_out_cubic(p)
            cx = int(round(sx + (target_x - sx) * e))
            cy = int(round(sy + (target_y - sy) * e))
            cw = max(200, int(round(sw + (target_w - sw) * e)))
            ch = max(120, int(round(sh + (target_h - sh) * e)))
            if [cx, cy, cw, ch] != last_rect:
                last_rect[:] = [cx, cy, cw, ch]
                win.geometry(f"{cw}x{ch}+{cx}+{cy}")
                win.update_idletasks()
                if on_frame:
                    on_frame(cx, cy, cw, ch)
            if p < 1.0:
                win._rect_anim_id = win.after(16, _step)
            else:
                win._rect_anim_id = None
                setattr(win, "_is_animating_rect", False)
                win.geometry(f"{target_w}x{target_h}+{target_x}+{target_y}")
                win.update_idletasks()
                if on_frame:
                    on_frame(target_x, target_y, target_w, target_h)
                if on_done:
                    on_done()
        except Exception:
            win._rect_anim_id = None
            setattr(win, "_is_animating_rect", False)
            if on_done:
                on_done()

    win._rect_anim_id = win.after(1, _step)


def animate_geometry(
    win,
    target_w: int,
    target_h: int,
    duration_ms: int = 180,
    on_done: Optional[Callable[[], None]] = None,
    on_frame: Optional[Callable[[int, int, int, int], None]] = None,
) -> None:
    """Smooth ease-out cubic resize animation preserving top-left position."""
    from themes import get_window_rect

    try:
        x, y, _, _ = get_window_rect(win)
    except Exception:
        x, y = win.winfo_x(), win.winfo_y()
    animate_window_rect(win, x, y, target_w, target_h, duration_ms=duration_ms, on_done=on_done, on_frame=on_frame)


class RoundedCard(tk.Canvas):
    """Elevated container with instant lag-free resize polygon + debounced supersampled AA polish."""

    def __init__(
        self,
        parent,
        radius: int = 12,
        padx: int = 12,
        pady: int = 10,
        parent_bg: str = "#141519",
        surface_bg: str = "#1C1E24",
        border_color: str = "#2B2F3B",
    ):
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)
        self.radius = radius
        self._parent_bg = parent_bg
        self._surface_bg = surface_bg
        self._border_color = border_color
        self._cur_border = border_color
        self._border_anim_id = None
        self._aa_after_id = None

        self.inner = tk.Frame(self, bg=surface_bg)
        self.inner.pack(fill="both", expand=True, padx=padx, pady=pady)

        self._poly_id = None
        self._img_id = None
        self._bg_photo = None
        self._last_size = (0, 0)
        self._last_aa_key = None
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, _event=None):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 6 or h < 6:
            return
        size_changed = (w, h) != self._last_size
        self._last_size = (w, h)
        # Always draw crisp instant polygon immediately so resize/maximize is 100% 60fps lag-free
        self._draw_fast_poly(w, h)
        if size_changed:
            self._schedule_aa_polish(delay_ms=55)
        else:
            self._schedule_aa_polish(delay_ms=10)

    def _draw_fast_poly(self, w: int, h: int):
        if self._img_id is not None:
            self.delete(self._img_id)
            self._img_id = None
        pts = rounded_rect_points(1, 1, w - 1, h - 1, self.radius)
        if self._poly_id is None:
            self._poly_id = self.create_polygon(pts, fill=self._surface_bg, outline=self._cur_border, width=1)
            self.tag_lower(self._poly_id)
        else:
            self.coords(self._poly_id, *pts)
            self.itemconfig(self._poly_id, fill=self._surface_bg, outline=self._cur_border)

    def _schedule_aa_polish(self, delay_ms: int = 55):
        if self._aa_after_id:
            try:
                self.after_cancel(self._aa_after_id)
            except Exception:
                pass
            self._aa_after_id = None
        if not _HAS_PIL or self._parent_bg.lower() == "#010101":
            return
        self._aa_after_id = self.after(delay_ms, self._apply_aa_polish)

    def _apply_aa_polish(self):
        self._aa_after_id = None
        if not self.winfo_exists():
            return
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 6 or h < 6:
            return
        key = (w, h, self._parent_bg, self._surface_bg, self._cur_border)
        if key == self._last_aa_key and self._img_id is not None:
            return
        photo = render_aa_rounded_rect(w, h, self.radius, self._parent_bg, self._surface_bg, self._cur_border, 1, scale=3)
        if photo is not None:
            self._last_aa_key = key
            self._bg_photo = photo
            if self._poly_id is not None:
                self.delete(self._poly_id)
                self._poly_id = None
            if self._img_id is None:
                self._img_id = self.create_image(0, 0, image=photo, anchor="nw")
                self.tag_lower(self._img_id)
            else:
                self.itemconfig(self._img_id, image=photo)

    def _redraw(self, _event=None):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 6 or h < 6:
            return
        self._draw_fast_poly(w, h)
        self._schedule_aa_polish(delay_ms=20)

    def set_theme_colors(self, parent_bg: str, surface_bg: str, border_color: str) -> None:
        self._cancel_border_anim()
        self._parent_bg = parent_bg
        self._surface_bg = surface_bg
        self._border_color = border_color
        self._cur_border = border_color
        self._last_aa_key = None
        self.configure(bg=parent_bg)
        self.inner.configure(bg=surface_bg)
        self._redraw()

    def animate_border(self, target_color: str, duration_ms: int = 160) -> None:
        self._cancel_border_anim()
        start_color = self._cur_border
        if start_color.lower() == target_color.lower():
            return
        t0 = time.perf_counter()
        dur = max(0.03, duration_ms / 1000.0)

        def _step():
            if not self.winfo_exists():
                return
            p = min(1.0, (time.perf_counter() - t0) / dur)
            self._cur_border = lerp_color(start_color, target_color, ease_out_cubic(p))
            w, h = self.winfo_width(), self.winfo_height()
            if w >= 6 and h >= 6:
                self._draw_fast_poly(w, h)
            if p < 1.0:
                self._border_anim_id = self.after(16, _step)
            else:
                self._border_anim_id = None
                self._schedule_aa_polish(delay_ms=15)

        _step()

    def _cancel_border_anim(self):
        if self._border_anim_id:
            try:
                self.after_cancel(self._border_anim_id)
            except Exception:
                pass
            self._border_anim_id = None


class RoundedButton(tk.Canvas):
    """Crisp anti-aliased rounded button with optional RGBA vector icon, smooth 60fps hover, and click flash."""

    def __init__(
        self,
        parent,
        text: str,
        command: Callable[[], None],
        radius: int = 9,
        padx: int = 14,
        pady: int = 7,
        font=("Segoe UI Variable Text", 9),
        parent_bg: str = "#1C1E24",
        bg: str = "#242731",
        hover_bg: str = "#2D313E",
        fg: str = "#F3F4F6",
        hover_fg: Optional[str] = None,
        border: Optional[str] = None,
        min_width: int = 0,
        height: Optional[int] = None,
        anchor_text: str = "center",
        icon=None,
        hover_icon=None,
        icon_gap: int = 7,
    ):
        self._text = text
        self._command = command
        self.radius = radius
        self._padx = padx
        self._pady = pady
        self._font = font
        self._anchor_text = anchor_text
        self._min_width = min_width
        self._fixed_height = height
        self._icon = icon
        self._hover_icon = hover_icon or icon
        self._icon_gap = icon_gap

        self._parent_bg = parent_bg
        self._bg = bg
        self._hover_bg = hover_bg
        self._fg = fg
        self._hover_fg = hover_fg or fg
        self._border = border

        self._cur_bg = bg
        self._cur_fg = fg
        self._hovered = False
        self._focused = False
        self._suppress_click = False
        self._anim_id = None

        req_w, req_h = self._measure_size()
        super().__init__(
            parent,
            width=req_w,
            height=req_h,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )

        self._shape_id = None
        self._icon_id = None
        self._text_id = None
        self._bg_photo = None
        self._last_bg_key = None
        self._last_size = (0, 0)
        self._aa_after_id = None

        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._on_key_activate)
        self.bind("<space>", self._on_key_activate)

    def _on_configure(self, _event=None):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 6 or h < 6:
            return
        size_changed = (w, h) != self._last_size
        self._last_size = (w, h)
        fast = size_changed or _is_window_animating(self)
        self._redraw(fast=fast)
        if fast and _HAS_PIL and self._parent_bg.lower() != "#010101":
            if self._aa_after_id:
                try:
                    self.after_cancel(self._aa_after_id)
                except Exception:
                    pass
            self._aa_after_id = self.after(60, self._apply_aa_polish)

    def _apply_aa_polish(self):
        self._aa_after_id = None
        if self.winfo_exists():
            self._last_bg_key = None
            self._redraw(fast=False)

    def _measure_size(self):
        f = _get_cached_font(self._font)
        tw = f.measure(self._text) if self._text else 0
        th = f.metrics("linespace") if self._text else 0
        iw = self._icon.width() if self._icon is not None else 0
        ih = self._icon.height() if self._icon is not None else 0
        gap = self._icon_gap if (self._icon is not None and self._text) else 0
        content_w = iw + gap + tw
        content_h = max(ih, th)
        w = max(self._min_width, content_w + self._padx * 2)
        h = self._fixed_height if self._fixed_height is not None else (content_h + self._pady * 2)
        return w, h

    def _redraw(self, _event=None, fast: bool = False):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 6 or h < 6:
            return

        outline_col = lerp_color(self._border or self._cur_bg, self._fg, 0.45) if self._focused else self._border
        bg_key = (w, h, self._parent_bg, self._cur_bg, outline_col, fast)
        if bg_key != self._last_bg_key:
            self._last_bg_key = bg_key
            photo = None if fast else render_aa_rounded_rect(w, h, self.radius, self._parent_bg, self._cur_bg, outline_col, 1, scale=2)
            if photo is not None:
                if self._shape_id is not None and self.type(self._shape_id) != "image":
                    self.delete(self._shape_id)
                    self._shape_id = None
                self._bg_photo = photo
                if self._shape_id is None:
                    self._shape_id = self.create_image(0, 0, image=photo, anchor="nw")
                    self.tag_lower(self._shape_id)
                else:
                    self.itemconfig(self._shape_id, image=photo)
            else:
                if self._shape_id is not None and self.type(self._shape_id) != "polygon":
                    self.delete(self._shape_id)
                    self._shape_id = None
                pts = rounded_rect_points(1, 1, w - 1, h - 1, self.radius)
                outline = outline_col if outline_col else self._cur_bg
                if self._shape_id is None:
                    self._shape_id = self.create_polygon(pts, fill=self._cur_bg, outline=outline, width=1)
                    self.tag_lower(self._shape_id)
                else:
                    self.coords(self._shape_id, *pts)
                    self.itemconfig(self._shape_id, fill=self._cur_bg, outline=outline)

        cur_icon = self._hover_icon if (self._hovered and self._hover_icon is not None) else self._icon
        f = _get_cached_font(self._font)
        tw = f.measure(self._text) if self._text else 0
        iw = cur_icon.width() if cur_icon is not None else 0
        gap = self._icon_gap if (cur_icon is not None and self._text) else 0
        total_w = iw + gap + tw
        cy = h / 2.0

        start_x = (w - total_w) / 2.0 if self._anchor_text == "center" else float(self._padx)

        if cur_icon is not None:
            ix = start_x + iw / 2.0
            if self._icon_id is None:
                self._icon_id = self.create_image(ix, cy, image=cur_icon, anchor="center")
            else:
                self.coords(self._icon_id, ix, cy)
                self.itemconfig(self._icon_id, image=cur_icon)
        elif self._icon_id is not None:
            self.delete(self._icon_id)
            self._icon_id = None

        if self._text:
            tx = start_x + iw + gap
            if self._text_id is None:
                self._text_id = self.create_text(tx, cy, text=self._text, fill=self._cur_fg, font=self._font, anchor="w")
            else:
                self.coords(self._text_id, tx, cy)
                self.itemconfig(self._text_id, text=self._text, fill=self._cur_fg, font=self._font)
        elif self._text_id is not None:
            self.delete(self._text_id)
            self._text_id = None

    def set_icon(self, icon, hover_icon=None, resize: bool = False) -> None:
        self._icon = icon
        self._hover_icon = hover_icon or icon
        if resize:
            req_w, req_h = self._measure_size()
            self.configure(width=req_w, height=req_h)
        self._redraw()

    def set_text(self, text: str, resize: bool = True) -> None:
        self._text = text
        if resize:
            req_w, req_h = self._measure_size()
            self.configure(width=req_w, height=req_h)
        self._redraw()

    def config_colors(
        self,
        parent_bg: str,
        bg: str,
        hover_bg: str,
        fg: str,
        hover_fg: Optional[str] = None,
        border: Optional[str] = None,
    ) -> None:
        self._cancel_anim()
        self._parent_bg = parent_bg
        self._bg = bg
        self._hover_bg = hover_bg
        self._fg = fg
        self._hover_fg = hover_fg or fg
        self._border = border
        self._cur_bg = hover_bg if self._hovered else bg
        self._cur_fg = self._hover_fg if self._hovered else fg
        self.configure(bg=parent_bg)
        self._redraw()

    def _cancel_anim(self):
        if self._anim_id:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None

    def _animate_to(self, target_bg: str, target_fg: str, duration_ms: int = 110):
        self._cancel_anim()
        start_bg = self._cur_bg
        start_fg = self._cur_fg
        if start_bg.lower() == target_bg.lower() and start_fg.lower() == target_fg.lower():
            return
        t0 = time.perf_counter()
        dur = max(0.025, duration_ms / 1000.0)

        def _step():
            if not self.winfo_exists():
                return
            p = min(1.0, (time.perf_counter() - t0) / dur)
            e = ease_out_cubic(p)
            self._cur_bg = lerp_color(start_bg, target_bg, e)
            self._cur_fg = lerp_color(start_fg, target_fg, e)
            self._redraw()
            if p < 1.0:
                self._anim_id = self.after(16, _step)
            else:
                self._anim_id = None

        _step()

    def flash(self, flash_bg: str, flash_fg: str = "#FFFFFF", duration_ms: int = 340) -> None:
        self._cancel_anim()
        self._cur_bg = flash_bg
        self._cur_fg = flash_fg
        self._redraw()
        target_bg = self._hover_bg if self._hovered else self._bg
        target_fg = self._hover_fg if self._hovered else self._fg
        self._anim_id = self.after(70, lambda: self._animate_to(target_bg, target_fg, duration_ms=duration_ms))

    def _on_enter(self, _event=None):
        self._hovered = True
        self._animate_to(self._hover_bg, self._hover_fg, duration_ms=110)

    def _on_leave(self, _event=None):
        self._hovered = False
        self._animate_to(self._bg, self._fg, duration_ms=130)

    def _on_press(self, _event=None):
        pressed_bg = lerp_color(self._hover_bg, self._fg, 0.12)
        self._cur_bg = pressed_bg
        self._redraw()

    def suppress_next_click(self) -> None:
        """Prevent the next ButtonRelease-1 from invoking command (used after drag-and-drop)."""
        self._suppress_click = True

    def _on_focus_in(self, _event=None):
        self._focused = True
        self._redraw()

    def _on_focus_out(self, _event=None):
        self._focused = False
        self._redraw()

    def _on_key_activate(self, _event=None):
        if self._command:
            self._command()
        return "break"

    def _on_release(self, event=None):
        suppressed = self._suppress_click
        self._suppress_click = False
        inside = (
            event is not None
            and 0 <= event.x <= self.winfo_width()
            and 0 <= event.y <= self.winfo_height()
        )
        self._animate_to(self._hover_bg if inside else self._bg, self._hover_fg if inside else self._fg, duration_ms=100)
        if not suppressed and inside and self._command:
            self._command()


class RoundedStatusPill(tk.Canvas):
    """Anti-aliased pill badge with breathing pulse dot while generating or speaking."""

    def __init__(
        self,
        parent,
        text: str = "Pronto",
        font=("Segoe UI Variable Text Semibold", 8),
        parent_bg: str = "#141519",
        bg: str = "#172E22",
        fg: str = "#22C55E",
    ):
        self._text = text
        self._font = font
        self._parent_bg = parent_bg
        self._bg = bg
        self._fg = fg
        self._pulsing = False
        self._pulse_phase = 0.0
        self._pulse_after = None

        w, h = self._measure()
        super().__init__(parent, width=w, height=h, bg=parent_bg, highlightthickness=0, bd=0)
        self._shape_id = None
        self._bg_photo = None
        self._last_bg_key = None
        self._dot_id = None
        self._text_id = None
        self.bind("<Configure>", self._redraw)

    def _measure(self):
        f = _get_cached_font(self._font)
        tw = f.measure(self._text)
        th = f.metrics("linespace")
        return max(74, tw + 28), max(22, th + 6)

    def _redraw(self, _event=None):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 10 or h < 10:
            return

        bg_key = (w, h, self._parent_bg, self._bg)
        if bg_key != self._last_bg_key:
            self._last_bg_key = bg_key
            photo = render_aa_rounded_rect(w, h, h / 2.0, self._parent_bg, self._bg, None, 0, scale=2)
            if photo is not None:
                if self._shape_id is not None and self.type(self._shape_id) != "image":
                    self.delete(self._shape_id)
                    self._shape_id = None
                self._bg_photo = photo
                if self._shape_id is None:
                    self._shape_id = self.create_image(0, 0, image=photo, anchor="nw")
                    self.tag_lower(self._shape_id)
                else:
                    self.itemconfig(self._shape_id, image=photo)
            else:
                if self._shape_id is not None and self.type(self._shape_id) != "polygon":
                    self.delete(self._shape_id)
                    self._shape_id = None
                pts = rounded_rect_points(1, 1, w - 1, h - 1, h / 2.0)
                if self._shape_id is None:
                    self._shape_id = self.create_polygon(pts, fill=self._bg, outline=self._bg, width=1)
                    self.tag_lower(self._shape_id)
                else:
                    self.coords(self._shape_id, *pts)
                    self.itemconfig(self._shape_id, fill=self._bg, outline=self._bg)

        dot_r = 3.2 + (0.9 * math.sin(self._pulse_phase) if self._pulsing else 0.0)
        dot_color = (
            lerp_color(self._bg, self._fg, 0.55 + 0.45 * (0.5 + 0.5 * math.sin(self._pulse_phase)))
            if self._pulsing
            else self._fg
        )
        cx, cy = 12, h / 2.0
        if self._dot_id is None:
            self._dot_id = self.create_oval(cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r, fill=dot_color, outline="")
        else:
            self.coords(self._dot_id, cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r)
            self.itemconfig(self._dot_id, fill=dot_color)

        if self._text_id is None:
            self._text_id = self.create_text(21, cy, text=self._text, fill=self._fg, font=self._font, anchor="w")
        else:
            self.coords(self._text_id, 21, cy)
            self.itemconfig(self._text_id, text=self._text, fill=self._fg, font=self._font)

    def update_status(self, text: str, parent_bg: str, bg: str, fg: str, pulsing: bool = False) -> None:
        self._text = text.lstrip("● ").strip()
        self._parent_bg = parent_bg
        self._bg = bg
        self._fg = fg
        self._pulsing = pulsing
        self.configure(bg=parent_bg)
        w, h = self._measure()
        self.configure(width=w, height=h)
        self._redraw()

        if pulsing and self._pulse_after is None:
            self._tick_pulse()
        elif not pulsing and self._pulse_after is not None:
            try:
                self.after_cancel(self._pulse_after)
            except Exception:
                pass
            self._pulse_after = None

    def _tick_pulse(self):
        if not self._pulsing or not self.winfo_exists():
            self._pulse_after = None
            return
        self._pulse_phase += 0.25
        self._redraw()
        self._pulse_after = self.after(40, self._tick_pulse)


class RoundedSlider(tk.Canvas):
    """Modern anti-aliased rounded pill slider with accent fill and circular thumb."""

    def __init__(
        self,
        parent,
        from_: float = 0,
        to: float = 100,
        variable: Optional[tk.IntVar] = None,
        command: Optional[Callable[[float], None]] = None,
        width: int = 130,
        height: int = 24,
        parent_bg: str = "#1C1E24",
        track_bg: str = "#242731",
        accent: str = "#6366F1",
        thumb_fill: str = "#FFFFFF",
    ):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._from = float(from_)
        self._to = float(to)
        self._var = variable
        self._command = command
        self._value = float(variable.get()) if variable is not None else float(from_)

        self._parent_bg = parent_bg
        self._track_bg = track_bg
        self._accent = accent
        self._thumb_fill = thumb_fill
        self._hovered = False
        self._dragging = False
        self._photo = None
        self._img_id = None
        self._aa_after_id = None

        self.bind("<Configure>", self._redraw)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)

    def _set_hover(self, state: bool):
        self._hovered = state
        self._redraw()

    def set_theme_colors(self, parent_bg: str, track_bg: str, accent: str, thumb_fill: str = "#FFFFFF") -> None:
        self._parent_bg = parent_bg
        self._track_bg = track_bg
        self._accent = accent
        self._thumb_fill = thumb_fill
        self.configure(bg=parent_bg)
        self._redraw()

    def get(self) -> float:
        return self._value

    def set(self, val: float, notify: bool = False) -> None:
        clamped = max(self._from, min(self._to, float(val)))
        self._value = clamped
        if self._var is not None:
            self._var.set(int(round(clamped)))
        self._redraw()
        if notify and self._command:
            self._command(clamped)

    def _x_to_val(self, x: float) -> float:
        w = max(24, self.winfo_width())
        pad = 9.0
        span = max(1.0, w - pad * 2)
        ratio = max(0.0, min(1.0, (x - pad) / span))
        return self._from + ratio * (self._to - self._from)

    def _on_press(self, event):
        self._dragging = True
        self.set(self._x_to_val(event.x), notify=True)

    def _on_drag(self, event):
        if self._dragging:
            self.set(self._x_to_val(event.x), notify=True)

    def _on_release(self, _event):
        self._dragging = False
        self._redraw()

    def _on_wheel(self, event):
        step = (self._to - self._from) * 0.04
        delta = step if event.delta > 0 else -step
        self.set(self._value + delta, notify=True)

    def _schedule_aa_polish(self):
        if self._aa_after_id:
            try:
                self.after_cancel(self._aa_after_id)
            except Exception:
                pass
        self._aa_after_id = self.after(60, self._apply_aa_polish)

    def _apply_aa_polish(self):
        self._aa_after_id = None
        if self.winfo_exists():
            self._redraw(force_aa=True)

    def _redraw(self, _event=None, force_aa: bool = False):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 20 or h < 12:
            return

        pad = 9.0
        ratio = 0.0 if self._to == self._from else (self._value - self._from) / (self._to - self._from)
        ratio = max(0.0, min(1.0, ratio))
        cx = pad + ratio * (w - pad * 2)
        cy = h / 2.0

        use_fast = (not force_aa) and _is_window_animating(self)
        if _HAS_PIL and not use_fast:
            scale = 3
            sw, sh = w * scale, h * scale
            img = Image.new("RGB", (sw, sh), hex_to_rgb(self._parent_bg))
            d = ImageDraw.Draw(img)

            track_h = 6 * scale
            ty0 = int(round(cy * scale - track_h / 2))
            ty1 = ty0 + track_h
            tx0 = int(round(pad * scale))
            tx1 = int(round((w - pad) * scale))
            tr = track_h // 2

            d.rounded_rectangle([tx0, ty0, tx1, ty1], radius=tr, fill=hex_to_rgb(self._track_bg))
            fill_x1 = max(tx0 + tr * 2, int(round(cx * scale)))
            if ratio > 0.005:
                d.rounded_rectangle([tx0, ty0, min(tx1, fill_x1), ty1], radius=tr, fill=hex_to_rgb(self._accent))

            r_outer = (7.2 if (self._hovered or self._dragging) else 6.3) * scale
            r_inner = (3.4 if self._dragging else 4.0) * scale
            scx, scy = cx * scale, cy * scale
            d.ellipse([scx - r_outer, scy - r_outer, scx + r_outer, scy + r_outer], fill=hex_to_rgb(self._accent))
            d.ellipse([scx - r_inner, scy - r_inner, scx + r_inner, scy + r_inner], fill=hex_to_rgb(self._thumb_fill))

            photo = ImageTk.PhotoImage(img.resize((w, h), Image.Resampling.LANCZOS))
            self._photo = photo
            self._img_id = self.create_image(0, 0, image=photo, anchor="nw")
        else:
            self.delete("all")
            self._img_id = None
            self.create_line(pad, cy, w - pad, cy, fill=self._track_bg, width=6, capstyle="round")
            if ratio > 0.005:
                self.create_line(pad, cy, cx, cy, fill=self._accent, width=6, capstyle="round")
            r = 6.5 if (self._hovered or self._dragging) else 5.8
            self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=self._thumb_fill, outline=self._accent, width=2)
            if use_fast:
                self._schedule_aa_polish()


class RoundedSelect(tk.Canvas):
    """Modern anti-aliased rounded select box with animated rounded dropdown popup."""

    def __init__(
        self,
        parent,
        values: Optional[List[str]] = None,
        variable: Optional[tk.StringVar] = None,
        command: Optional[Callable[[str], None]] = None,
        width: int = 180,
        height: int = 31,
        radius: int = 9,
        font=("Segoe UI Variable Text", 9),
        parent_bg: str = "#1C1E24",
        bg: str = "#242731",
        hover_bg: str = "#2D313E",
        surface_bg: str = "#1C1E24",
        border: str = "#2B2F3B",
        accent: str = "#6366F1",
        accent_soft: str = "#242642",
        fg: str = "#F3F4F6",
        muted: str = "#8B93A7",
    ):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._values = list(values or [])
        self._var = variable
        self._command = command
        self._radius = radius
        self._font = font
        self._value = variable.get() if variable is not None else (self._values[0] if self._values else "")

        self._parent_bg = parent_bg
        self._bg = bg
        self._hover_bg = hover_bg
        self._surface_bg = surface_bg
        self._border = border
        self._accent = accent
        self._accent_soft = accent_soft
        self._fg = fg
        self._muted = muted

        self._hovered = False
        self._popup = None
        self._suppress_reopen_until = 0.0
        self._bg_photo = None
        self._shape_id = None
        self._text_id = None
        self._arrow_id = None
        self._last_key = None
        self._last_size = (0, 0)
        self._aa_after_id = None

        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self._toggle_popup())

    def _on_configure(self, _event=None):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 16 or h < 12:
            return
        size_changed = (w, h) != self._last_size
        self._last_size = (w, h)
        fast = size_changed or _is_window_animating(self)
        self._redraw(fast=fast)
        if fast and _HAS_PIL and self._parent_bg.lower() != "#010101":
            if self._aa_after_id:
                try:
                    self.after_cancel(self._aa_after_id)
                except Exception:
                    pass
            self._aa_after_id = self.after(60, self._apply_aa_polish)

    def _apply_aa_polish(self):
        self._aa_after_id = None
        if self.winfo_exists():
            self._last_key = None
            self._redraw(fast=False)

    def _set_hover(self, state: bool):
        self._hovered = state
        self._redraw()

    def get(self) -> str:
        return self._value

    def set(self, value: str, notify: bool = False) -> None:
        self._value = value
        if self._var is not None:
            self._var.set(value)
        self._redraw()
        if notify and self._command:
            self._command(value)

    def set_values(self, values: List[str]) -> None:
        self._values = list(values)
        self._redraw()

    def get_values(self) -> List[str]:
        return list(self._values)

    def set_theme_colors(
        self,
        parent_bg: str,
        bg: str,
        hover_bg: str,
        surface_bg: str,
        border: str,
        accent: str,
        accent_soft: str,
        fg: str,
        muted: str,
    ) -> None:
        self._parent_bg = parent_bg
        self._bg = bg
        self._hover_bg = hover_bg
        self._surface_bg = surface_bg
        self._border = border
        self._accent = accent
        self._accent_soft = accent_soft
        self._fg = fg
        self._muted = muted
        self.configure(bg=parent_bg)
        self._last_key = None
        self._redraw()

    def _truncate(self, text: str, max_px: int) -> str:
        if max_px <= 20:
            return text[:4]
        f = _get_cached_font(self._font)
        if f.measure(text) <= max_px:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if f.measure(text[:mid] + "…") <= max_px:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo] + "…"

    def _redraw(self, _event=None, fast: bool = False):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 16 or h < 12:
            return

        is_open = self._popup is not None and self._popup.winfo_exists()
        cur_bg = self._hover_bg if (self._hovered or is_open) else self._bg
        cur_border = self._accent if is_open else (self._muted if self._hovered else self._border)

        key = (w, h, self._parent_bg, cur_bg, cur_border, fast)
        if key != self._last_key:
            self._last_key = key
            photo = None if fast else render_aa_rounded_rect(w, h, self._radius, self._parent_bg, cur_bg, cur_border, 1, scale=2)
            if photo is not None:
                if self._shape_id is not None and self.type(self._shape_id) != "image":
                    self.delete(self._shape_id)
                    self._shape_id = None
                self._bg_photo = photo
                if self._shape_id is None:
                    self._shape_id = self.create_image(0, 0, image=photo, anchor="nw")
                    self.tag_lower(self._shape_id)
                else:
                    self.itemconfig(self._shape_id, image=photo)
            else:
                if self._shape_id is not None and self.type(self._shape_id) != "polygon":
                    self.delete(self._shape_id)
                    self._shape_id = None
                pts = rounded_rect_points(1, 1, w - 1, h - 1, self._radius)
                if self._shape_id is None:
                    self._shape_id = self.create_polygon(pts, fill=cur_bg, outline=cur_border, width=1)
                    self.tag_lower(self._shape_id)
                else:
                    self.coords(self._shape_id, *pts)
                    self.itemconfig(self._shape_id, fill=cur_bg, outline=cur_border)

        shown = self._truncate(self._value or "", w - 34)
        cy = h / 2.0
        if self._text_id is None:
            self._text_id = self.create_text(11, cy, text=shown, fill=self._fg, font=self._font, anchor="w")
        else:
            self.coords(self._text_id, 11, cy)
            self.itemconfig(self._text_id, text=shown, fill=self._fg, font=self._font)

        arrow = "▴" if is_open else "▾"
        if self._arrow_id is None:
            self._arrow_id = self.create_text(w - 12, cy, text=arrow, fill=self._accent if is_open else self._muted, font=self._font, anchor="center")
        else:
            self.coords(self._arrow_id, w - 12, cy)
            self.itemconfig(self._arrow_id, text=arrow, fill=self._accent if is_open else self._muted)

    def _on_popup_focus_out(self, _event=None):
        try:
            px, py = self.winfo_pointerxy()
            rx = self.winfo_rootx()
            ry = self.winfo_rooty()
            if rx <= px <= rx + self.winfo_width() and ry <= py <= ry + self.winfo_height():
                self._suppress_reopen_until = time.perf_counter() + 0.30
        except Exception:
            pass
        self._close_popup()

    def _toggle_popup(self):
        if self._popup is not None and self._popup.winfo_exists():
            self._close_popup()
            return
        if time.perf_counter() < self._suppress_reopen_until:
            self._suppress_reopen_until = 0.0
            return
        if not self._values:
            return

        popup = tk.Toplevel(self)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=self._parent_bg)
        self._popup = popup

        card = RoundedCard(
            popup,
            radius=11,
            padx=5,
            pady=5,
            parent_bg=self._parent_bg,
            surface_bg=self._surface_bg,
            border_color=self._border,
        )
        card.pack(fill="both", expand=True)

        max_visible = 8
        row_h = 30
        use_scroll = len(self._values) > max_visible
        pop_w = max(self.winfo_width(), 190)

        if use_scroll:
            list_h = max_visible * row_h
            sc = tk.Canvas(card.inner, width=pop_w - 14, height=list_h, bg=self._surface_bg, highlightthickness=0, bd=0)
            sc.pack(fill="both", expand=True)
            holder = tk.Frame(sc, bg=self._surface_bg)
            win_id = sc.create_window((0, 0), window=holder, anchor="nw", width=pop_w - 14)

            def _on_wheel(ev):
                sc.yview_scroll(int(-1 * (ev.delta / 120)), "units")

            sc.bind("<MouseWheel>", _on_wheel)
            holder.bind("<MouseWheel>", _on_wheel)
            container = holder
        else:
            container = card.inner

        for val in self._values:
            is_cur = val == self._value
            prefix = "✓  " if is_cur else ""
            row = RoundedButton(
                container,
                text=f"{prefix}{val}",
                command=lambda v=val: self._pick(v),
                radius=7,
                padx=10,
                pady=5,
                font=self._font,
                parent_bg=self._surface_bg,
                bg=self._accent_soft if is_cur else self._surface_bg,
                hover_bg=self._hover_bg,
                fg=self._accent if is_cur else self._fg,
                min_width=pop_w - 14,
                anchor_text="w",
            )
            row.pack(fill="x", pady=1)
            if use_scroll:
                row.bind("<MouseWheel>", lambda ev, c=sc: c.yview_scroll(int(-1 * (ev.delta / 120)), "units"))

        if use_scroll:
            holder.update_idletasks()
            sc.configure(scrollregion=sc.bbox("all"))

        popup.update_idletasks()
        pop_h = min(max_visible * row_h + 18, popup.winfo_reqheight())
        rx = self.winfo_rootx()
        ry = self.winfo_rooty() + self.winfo_height() + 4
        sh = self.winfo_screenheight()
        if ry + pop_h > sh - 40:
            ry = max(10, self.winfo_rooty() - pop_h - 4)

        popup.geometry(f"{pop_w}x{pop_h}+{rx}+{ry}")
        popup.bind("<FocusOut>", self._on_popup_focus_out)
        popup.bind("<Escape>", lambda e: self._close_popup())
        popup.focus_set()
        self._redraw()

    def _pick(self, val: str):
        self._close_popup()
        self.set(val, notify=True)

    def _close_popup(self):
        if self._popup is not None and self._popup.winfo_exists():
            self._popup.destroy()
        self._popup = None
        self._redraw()


class AnimatedSegmentedTabs(tk.Canvas):
    """Rounded segmented tab bar with a smooth 60fps sliding accent pill indicator."""

    def __init__(
        self,
        parent,
        tabs: List[tuple],
        on_select: Callable[[str], None],
        font=("Segoe UI Variable Text Semibold", 9),
        height: int = 38,
    ):
        self._tabs = list(tabs)  # [(id, label), ...]
        self._on_select = on_select
        self._font = font
        self._active_idx = 0
        self._hover_idx = -1
        self._pill_x = 4.0
        self._pill_w = 80.0
        self._anim_id = None

        self._parent_bg = "#141519"
        self._surface = "#1C1E24"
        self._surface_alt = "#242731"
        self._border = "#2B2F3B"
        self._accent = "#6366F1"
        self._accent_fg = "#FFFFFF"
        self._muted = "#8B93A7"
        self._text = "#F3F4F6"

        self._icons_active = {}
        self._icons_inactive = {}
        self._segments = []  # [(x0, x1), ...]
        self._bg_photo = None
        self._pill_photo = None
        self._last_bg_key = None
        self._aa_after_id = None

        total_w = self._compute_layout_widths()
        super().__init__(parent, width=total_w, height=height, bg=self._parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._pill_x = self._segments[0][0]
        self._pill_w = self._segments[0][1] - self._segments[0][0]

        self.bind("<Configure>", self._redraw)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def _compute_layout_widths(self) -> int:
        f = _get_cached_font(self._font)
        x = 4
        self._segments = []
        for _tid, label in self._tabs:
            tw = f.measure(label)
            seg_w = tw + 14 + 7 + 24  # icon(14) + gap(7) + horizontal pad(24)
            self._segments.append((x, x + seg_w))
            x += seg_w + 2
        return x + 2

    def set_theme(self, theme: dict, icons_active: dict, icons_inactive: dict) -> None:
        self._parent_bg = theme["bg"]
        self._surface = theme["surface"]
        self._surface_alt = theme["surface_alt"]
        self._border = theme["border"]
        self._accent = theme["accent"]
        self._accent_fg = theme["accent_fg"]
        self._muted = theme["muted"]
        self._text = theme["text"]
        self._icons_active = dict(icons_active)
        self._icons_inactive = dict(icons_inactive)
        self._last_bg_key = None
        self.configure(bg=self._parent_bg)
        self._redraw()

    def set_active(self, tab_id: str, animate: bool = True) -> None:
        new_idx = next((i for i, (tid, _) in enumerate(self._tabs) if tid == tab_id), 0)
        self._active_idx = new_idx
        tx0, tx1 = self._segments[new_idx]
        target_x, target_w = float(tx0), float(tx1 - tx0)

        if self._anim_id:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None

        if not animate:
            self._pill_x = target_x
            self._pill_w = target_w
            self._redraw()
            return

        sx, sw = self._pill_x, self._pill_w
        t0 = time.perf_counter()
        dur = 0.18

        def _step():
            if not self.winfo_exists():
                return
            p = min(1.0, (time.perf_counter() - t0) / dur)
            e = ease_out_cubic(p)
            self._pill_x = sx + (target_x - sx) * e
            self._pill_w = sw + (target_w - sw) * e
            self._redraw()
            if p < 1.0:
                self._anim_id = self.after(14, _step)
            else:
                self._anim_id = None

        _step()

    def _idx_at_x(self, x: float) -> int:
        for i, (x0, x1) in enumerate(self._segments):
            if x0 <= x <= x1:
                return i
        return -1

    def _on_motion(self, event):
        idx = self._idx_at_x(event.x)
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._redraw()

    def _on_leave(self, _event):
        if self._hover_idx != -1:
            self._hover_idx = -1
            self._redraw()

    def _on_click(self, event):
        idx = self._idx_at_x(event.x)
        if idx >= 0:
            tid = self._tabs[idx][0]
            if idx != self._active_idx:
                self.set_active(tid, animate=True)
                self._on_select(tid)

    def _schedule_aa_polish(self):
        if self._aa_after_id:
            try:
                self.after_cancel(self._aa_after_id)
            except Exception:
                pass
        self._aa_after_id = self.after(60, self._apply_aa_polish)

    def _apply_aa_polish(self):
        self._aa_after_id = None
        if self.winfo_exists():
            self._last_bg_key = None
            self._redraw(force_aa=True)

    def _redraw(self, _event=None, force_aa: bool = False):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 20 or h < 16:
            return

        use_fast = (not force_aa) and _is_window_animating(self)
        self.delete("dyn")
        bg_key = (w, h, self._parent_bg, self._surface, self._border, use_fast)
        if bg_key != self._last_bg_key:
            self._last_bg_key = bg_key
            self.delete("bg")
            photo = None if use_fast else render_aa_rounded_rect(w, h, 12, self._parent_bg, self._surface, self._border, 1, scale=3)
            if photo is not None:
                self._bg_photo = photo
                self.create_image(0, 0, image=photo, anchor="nw", tags="bg")
            else:
                pts = rounded_rect_points(1, 1, w - 1, h - 1, 12)
                self.create_polygon(pts, fill=self._surface, outline=self._border, width=1, tags="bg")

        # Hover highlight on inactive tab
        if 0 <= self._hover_idx < len(self._segments) and self._hover_idx != self._active_idx:
            hx0, hx1 = self._segments[self._hover_idx]
            hpts = rounded_rect_points(hx0, 4, hx1, h - 4, 8)
            self.create_polygon(hpts, fill=self._surface_alt, outline="", tags="dyn")

        # Sliding rounded accent pill
        pw = max(12, int(round(self._pill_w)))
        ph = max(12, h - 8)
        pill_photo = None if use_fast else render_aa_rounded_rect(pw, ph, 9, self._surface, self._accent, None, 0, scale=3)
        if pill_photo is not None:
            self._pill_photo = pill_photo
            self.create_image(int(round(self._pill_x)), 4, image=pill_photo, anchor="nw", tags="dyn")
        else:
            ppts = rounded_rect_points(self._pill_x, 4, self._pill_x + self._pill_w, h - 4, 9)
            self.create_polygon(ppts, fill=self._accent, outline="", tags="dyn")

        if use_fast:
            self._schedule_aa_polish()

        # Tab icons & labels
        f = _get_cached_font(self._font)
        cy = h / 2.0
        for i, (tid, label) in enumerate(self._tabs):
            x0, x1 = self._segments[i]
            is_act = i == self._active_idx
            is_hov = i == self._hover_idx
            ic = self._icons_active.get(tid) if is_act else self._icons_inactive.get(tid)
            fg = self._accent_fg if is_act else (self._text if is_hov else self._muted)
            tw = f.measure(label)
            iw = ic.width() if ic is not None else 0
            gap = 7 if ic is not None else 0
            start_x = (x0 + x1) / 2.0 - (iw + gap + tw) / 2.0
            if ic is not None:
                self.create_image(start_x + iw / 2.0, cy, image=ic, anchor="center", tags="dyn")
            self.create_text(start_x + iw + gap, cy, text=label, fill=fg, font=self._font, anchor="w", tags="dyn")


class HotkeyRecorderButton(tk.Canvas):
    """Interactive rounded hotkey capture pill supporting any free-form key combination."""

    def __init__(
        self,
        parent,
        variable: Optional[tk.StringVar] = None,
        value: str = "",
        command: Optional[Callable[[str], None]] = None,
        on_record_start: Optional[Callable[[], None]] = None,
        on_record_end: Optional[Callable[[], None]] = None,
        width: int = 155,
        height: int = 30,
        radius: int = 9,
        font=("Segoe UI Variable Text Semibold", 8),
        parent_bg: str = "#1C1E24",
        bg: str = "#242731",
        hover_bg: str = "#2D313E",
        border: str = "#2B2F3B",
        accent: str = "#6366F1",
        accent_soft: str = "#242642",
        fg: str = "#F3F4F6",
        muted: str = "#8B93A7",
    ):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2", takefocus=True)
        self._var = variable
        self._value = (variable.get() if variable is not None else value) or "Desativado"
        self._command = command
        self._on_record_start = on_record_start
        self._on_record_end = on_record_end
        self._radius = radius
        self._font = font

        self._parent_bg = parent_bg
        self._bg = bg
        self._hover_bg = hover_bg
        self._border = border
        self._accent = accent
        self._accent_soft = accent_soft
        self._fg = fg
        self._muted = muted

        self._hovered = False
        self._recording = False
        self._prev_value = self._value
        self._shape_id = None
        self._text_id = None
        self._bg_photo = None
        self._last_key = None

        self.bind("<Configure>", self._redraw)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", self._on_left_click)
        self.bind("<Button-3>", self._on_right_click)
        self.bind("<KeyPress>", self._on_key_press)
        self.bind("<FocusOut>", self._on_focus_out)

    def _set_hover(self, state: bool):
        self._hovered = state
        self._redraw()

    def is_recording(self) -> bool:
        return self._recording

    def get(self) -> str:
        return self._value

    def set(self, value: str, notify: bool = False) -> None:
        self._value = (value or "").strip() or "Desativado"
        if self._var is not None:
            self._var.set(self._value)
        self._redraw()
        if notify and self._command:
            self._command(self._value)

    def set_theme_colors(
        self,
        parent_bg: str,
        bg: str,
        hover_bg: str,
        border: str,
        accent: str,
        accent_soft: str,
        fg: str,
        muted: str,
    ) -> None:
        self._parent_bg = parent_bg
        self._bg = bg
        self._hover_bg = hover_bg
        self._border = border
        self._accent = accent
        self._accent_soft = accent_soft
        self._fg = fg
        self._muted = muted
        self.configure(bg=parent_bg)
        self._last_key = None
        self._redraw()

    def _start_recording(self):
        if self._recording:
            return
        self._prev_value = self._value
        self._recording = True
        if self._on_record_start:
            self._on_record_start()
        self.focus_set()
        self._redraw()

    def _stop_recording(self, restore: bool = False):
        if not self._recording:
            return
        self._recording = False
        if restore:
            self.set(self._prev_value, notify=False)
        else:
            self._redraw()
        if self._on_record_end:
            self._on_record_end()

    def _on_left_click(self, _event=None):
        if self._recording:
            self._stop_recording(restore=True)
        else:
            self._start_recording()

    def _on_right_click(self, _event=None):
        self._stop_recording(restore=False)
        self.set("Desativado", notify=True)

    def _on_focus_out(self, _event=None):
        if self._recording:
            self._stop_recording(restore=True)

    def _on_key_press(self, event):
        if not self._recording:
            return None
        from hotkey_manager import format_tk_key_event

        ks = (getattr(event, "keysym", "") or "").strip()
        state = int(getattr(event, "state", 0) or 0)
        has_mods = bool(state & (0x0004 | 0x0008 | 0x20000 | 0x0001))

        if ks == "Escape" and not has_mods:
            self._stop_recording(restore=True)
            return "break"
        if ks in ("BackSpace", "Delete") and not has_mods:
            self._stop_recording(restore=False)
            self.set("Desativado", notify=True)
            return "break"

        combo = format_tk_key_event(event)
        if combo:
            self._stop_recording(restore=False)
            self.set(combo, notify=True)
        return "break"

    def _redraw(self, _event=None):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 16 or h < 12:
            return

        if self._recording:
            cur_bg = self._accent_soft
            cur_border = self._accent
            txt = "Pressione atalho..."
            txt_col = self._accent
        else:
            cur_bg = self._hover_bg if self._hovered else self._bg
            cur_border = self._muted if self._hovered else self._border
            txt = self._value or "Desativado"
            txt_col = self._muted if txt.lower() == "desativado" else self._fg

        key = (w, h, self._parent_bg, cur_bg, cur_border, _is_window_animating(self))
        if key != self._last_key:
            self._last_key = key
            photo = None if _is_window_animating(self) else render_aa_rounded_rect(w, h, self._radius, self._parent_bg, cur_bg, cur_border, 1, scale=2)
            if photo is not None:
                if self._shape_id is not None and self.type(self._shape_id) != "image":
                    self.delete(self._shape_id)
                    self._shape_id = None
                self._bg_photo = photo
                if self._shape_id is None:
                    self._shape_id = self.create_image(0, 0, image=photo, anchor="nw")
                    self.tag_lower(self._shape_id)
                else:
                    self.itemconfig(self._shape_id, image=photo)
            else:
                if self._shape_id is not None and self.type(self._shape_id) != "polygon":
                    self.delete(self._shape_id)
                    self._shape_id = None
                pts = rounded_rect_points(1, 1, w - 1, h - 1, self._radius)
                if self._shape_id is None:
                    self._shape_id = self.create_polygon(pts, fill=cur_bg, outline=cur_border, width=1)
                    self.tag_lower(self._shape_id)
                else:
                    self.coords(self._shape_id, *pts)
                    self.itemconfig(self._shape_id, fill=cur_bg, outline=cur_border)

        f = _get_cached_font(self._font)
        max_px = max(16, w - 16)
        if f.measure(txt) > max_px:
            lo, hi = 0, len(txt)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if f.measure(txt[:mid] + "…") <= max_px:
                    lo = mid
                else:
                    hi = mid - 1
            txt = (txt[:lo] + "…") if lo > 0 else txt[:1]

        if self._text_id is None:
            self._text_id = self.create_text(w / 2.0, h / 2.0, text=txt, fill=txt_col, font=self._font, anchor="center")
        else:
            self.coords(self._text_id, w / 2.0, h / 2.0)
            self.itemconfig(self._text_id, text=txt, fill=txt_col, font=self._font)


class ModernScrollbar(tk.Canvas):
    """Minimal pill-shaped theme-aware vertical scrollbar with hover/drag states."""

    def __init__(
        self,
        parent,
        command=None,
        bg: str = "#1C1E24",
        thumb_color: str = "#474E5F",
        thumb_hover: str = "#6B7388",
        thumb_active: str = "#6366F1",
        track_color: Optional[str] = None,
        width: int = 10,
        pad_y: int = 4,
        min_thumb_px: int = 28,
    ):
        super().__init__(
            parent,
            width=width,
            bg=bg,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self._command = command
        self._bg = bg
        self._thumb_color = thumb_color
        self._thumb_hover = thumb_hover
        self._thumb_active = thumb_active
        self._track_color = track_color
        self._pad_y = pad_y
        self._min_thumb_px = min_thumb_px

        self._first = 0.0
        self._last = 1.0
        self._hover = False
        self._dragging = False
        self._drag_offset_y = 0.0
        self._thumb_bounds = (0.0, 0.0)

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def config_colors(
        self,
        bg: str,
        thumb_color: Optional[str] = None,
        thumb_hover: Optional[str] = None,
        thumb_active: Optional[str] = None,
        track_color: Optional[str] = None,
    ) -> None:
        self._bg = bg
        if thumb_color is not None:
            self._thumb_color = thumb_color
        if thumb_hover is not None:
            self._thumb_hover = thumb_hover
        if thumb_active is not None:
            self._thumb_active = thumb_active
        self._track_color = track_color
        self.configure(bg=bg)
        self._redraw()

    def set(self, first, last) -> None:
        try:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(self._first, min(1.0, float(last)))
        except Exception:
            return
        self._redraw()

    def _metrics(self):
        h = max(1, self.winfo_height())
        usable_h = max(1.0, h - 2 * self._pad_y)
        span = max(0.0, min(1.0, self._last - self._first))
        if span >= 0.999:
            return h, usable_h, 0.0, 0.0
        thumb_h = max(float(self._min_thumb_px), span * usable_h)
        thumb_h = min(thumb_h, usable_h)
        travel = max(0.0, usable_h - thumb_h)
        max_first = max(1e-6, 1.0 - span)
        y1 = self._pad_y + (self._first / max_first) * travel
        y2 = y1 + thumb_h
        return h, usable_h, y1, y2

    def _redraw(self) -> None:
        self.delete("all")
        w = max(1, self.winfo_width())
        h, usable_h, y1, y2 = self._metrics()
        self._thumb_bounds = (y1, y2)

        if y2 <= y1:
            return

        cx = w / 2.0
        # Draw subtle track only when hovered or dragging for a clean minimal look
        if self._track_color and (self._hover or self._dragging):
            track_w = max(4.0, w - 3.0)
            tr = track_w / 2.0
            ty1 = self._pad_y + tr
            ty2 = max(ty1, h - self._pad_y - tr)
            self.create_line(
                cx,
                ty1,
                cx,
                ty2,
                width=track_w,
                capstyle="round",
                fill=self._track_color,
            )

        if self._dragging:
            color = self._thumb_active
            thumb_w = max(5.0, w - 3.0)
        elif self._hover:
            color = self._thumb_hover
            thumb_w = max(5.0, w - 3.0)
        else:
            color = self._thumb_color
            thumb_w = max(4.0, w - 5.0)

        r = thumb_w / 2.0
        if (y2 - y1) >= thumb_w:
            self.create_line(
                cx,
                y1 + r,
                cx,
                y2 - r,
                width=thumb_w,
                capstyle="round",
                fill=color,
            )
        else:
            self.create_oval(
                cx - r,
                y1,
                cx + r,
                y2,
                fill=color,
                outline="",
            )

    def _move_to_fraction(self, new_first: float) -> None:
        if self._command is None:
            return
        span = max(0.0, min(1.0, self._last - self._first))
        clamped = max(0.0, min(max(0.0, 1.0 - span), new_first))
        try:
            self._command("moveto", f"{clamped:.6f}")
        except Exception:
            pass

    def _on_enter(self, _event=None):
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None):
        self._hover = False
        if not self._dragging:
            self._redraw()

    def _on_press(self, event):
        _h, usable_h, y1, y2 = self._metrics()
        if y2 <= y1:
            return
        thumb_h = y2 - y1
        travel = max(1.0, usable_h - thumb_h)
        span = max(0.0, min(1.0, self._last - self._first))
        max_first = max(0.0, 1.0 - span)

        if y1 <= event.y <= y2:
            self._dragging = True
            self._drag_offset_y = event.y - y1
            self._redraw()
        else:
            self._dragging = True
            self._drag_offset_y = thumb_h / 2.0
            new_y1 = event.y - self._drag_offset_y - self._pad_y
            new_first = (new_y1 / travel) * max_first
            self._move_to_fraction(new_first)
            self._redraw()

    def _on_drag(self, event):
        if not self._dragging:
            return
        _h, usable_h, y1, y2 = self._metrics()
        if y2 <= y1:
            return
        thumb_h = y2 - y1
        travel = max(1.0, usable_h - thumb_h)
        span = max(0.0, min(1.0, self._last - self._first))
        max_first = max(0.0, 1.0 - span)

        new_y1 = event.y - self._drag_offset_y - self._pad_y
        new_first = (new_y1 / travel) * max_first
        self._move_to_fraction(new_first)

    def _on_release(self, _event=None):
        self._dragging = False
        self._redraw()


class ScrollableFrame(tk.Frame):
    """Responsive vertical scroll container whose scrollbar auto-hides when content fits."""

    def __init__(self, parent, bg: str = "#1C1E24"):
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ModernScrollbar(self, command=self.canvas.yview, bg=bg, width=10)
        self.inner = tk.Frame(self.canvas, bg=bg)

        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self._win_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self._scroll_visible = False

        self.inner.bind("<Configure>", self._sync_scroll)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", lambda _e: self._bind_wheel(True))
        self.canvas.bind("<Leave>", lambda _e: self._bind_wheel(False))
        self.inner.bind("<Enter>", lambda _e: self._bind_wheel(True))
        self.inner.bind("<Leave>", lambda _e: self._bind_wheel(False))
        self.scrollbar.bind("<Enter>", lambda _e: self._bind_wheel(True), add="+")
        self.scrollbar.bind("<Leave>", lambda _e: self._bind_wheel(False), add="+")

    def set_bg(self, bg_hex: str) -> None:
        self.configure(bg=bg_hex)
        self.canvas.configure(bg=bg_hex)
        self.inner.configure(bg=bg_hex)
        self.scrollbar.config_colors(bg=bg_hex)

    def set_theme(
        self,
        bg_hex: str,
        thumb: str,
        thumb_hover: str,
        thumb_active: str,
        track: Optional[str] = None,
    ) -> None:
        self.configure(bg=bg_hex)
        self.canvas.configure(bg=bg_hex)
        self.inner.configure(bg=bg_hex)
        self.scrollbar.config_colors(
            bg=bg_hex,
            thumb_color=thumb,
            thumb_hover=thumb_hover,
            thumb_active=thumb_active,
            track_color=track,
        )

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._win_id, width=event.width)
        self._sync_scroll()

    def _sync_scroll(self, _event=None):
        try:
            if not self.winfo_exists():
                return
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            inner_h = self.inner.winfo_reqheight()
            canvas_h = self.canvas.winfo_height()
            need_scroll = canvas_h > 10 and inner_h > canvas_h + 2
            if need_scroll and not self._scroll_visible:
                self._scroll_visible = True
                self.scrollbar.pack(side="right", fill="y", padx=(4, 0))
            elif not need_scroll and self._scroll_visible:
                self._scroll_visible = False
                self.scrollbar.pack_forget()
                self.canvas.yview_moveto(0.0)
            if self._scroll_visible:
                self.scrollbar.set(*self.canvas.yview())
        except Exception:
            pass

    def _bind_wheel(self, active: bool):
        try:
            if active:
                self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
            else:
                self.canvas.unbind_all("<MouseWheel>")
        except Exception:
            pass

    def _on_mousewheel(self, event):
        try:
            if not self.winfo_exists() or not self._scroll_visible:
                return
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass


class HoverTooltip:
    """Lightweight theme-aware hover tooltip with 420ms delay for icon-only controls."""

    def __init__(self, widget, text: str, get_theme_fn: Callable[[], dict], delay_ms: int = 420):
        self.widget = widget
        self.text = text
        self.get_theme = get_theme_fn
        self.delay_ms = delay_ms
        self._after_id = None
        self._tip_win: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress-1>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        try:
            self._after_id = self.widget.after(self.delay_ms, self._show)
        except Exception:
            pass

    def _cancel(self):
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _show(self):
        self._after_id = None
        try:
            if not self.widget.winfo_exists() or not self.widget.winfo_ismapped():
                return
            t = self.get_theme()
            tip = tk.Toplevel(self.widget)
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            tip.configure(bg=t["border"])
            lbl = tk.Label(
                tip,
                text=self.text,
                bg=t["surface_alt"],
                fg=t["text"],
                font=("Segoe UI Variable Text", 8),
                padx=8,
                pady=4,
            )
            lbl.pack(padx=1, pady=1)
            wx = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
            wy = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            tip.update_idletasks()
            tw = tip.winfo_reqwidth()
            tip.geometry(f"+{max(4, wx - tw // 2)}+{wy}")
            self._tip_win = tip
        except Exception:
            self._tip_win = None

    def _hide(self, _event=None):
        self._cancel()
        if self._tip_win is not None:
            try:
                if self._tip_win.winfo_exists():
                    self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None


def attach_tooltip(widget, text: str, get_theme_fn: Callable[[], dict]) -> HoverTooltip:
    """Attach a delayed, theme-aware hover tooltip to any widget."""
    return HoverTooltip(widget, text, get_theme_fn)

