import asyncio
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, Dict, List, Optional
import webbrowser

from config_store import DEFAULT_QUICK_HOTKEYS, DEFAULT_QUICK_PHRASES, DEFAULT_SLANG, expand_slang
from icons import get_icon
from themes import (
    FONTS,
    apply_backdrop_stack,
    apply_win32_window_chrome,
    attach_modal_above_parent,
    clear_layered_style,
    get_cursor_pos,
    get_monitor_work_area,
    get_theme,
    get_window_rect,
    lock_window_redraw,
    move_window_native,
    sync_backdrop_stack,
    unlock_window_redraw,
)
from tts_engines import OPENAI_MODELS, OPENAI_VOICES, fetch_elevenlabs_voices
from ui_widgets import HotkeyRecorderButton, ModernScrollbar, RoundedButton, RoundedCard, RoundedSelect, animate_alpha, lerp_color


ELEVENLABS_MODELS = [
    "eleven_multilingual_v2",
    "eleven_flash_v2_5",
    "eleven_turbo_v2_5",
]


def _make_btn(parent, text, command, theme, parent_bg=None, kind="neutral", bold=False, padx=12, pady=6, radius=9):
    pbg = parent_bg or theme["bg"]
    if kind == "accent":
        bg, hov, fg = theme["accent"], theme["accent_hover"], theme["accent_fg"]
    elif kind == "danger":
        bg, hov, fg = theme["danger_soft"], theme["danger"], theme["danger"]
        return RoundedButton(
            parent,
            text=text,
            command=command,
            radius=radius,
            padx=padx,
            pady=pady,
            font=FONTS["semibold"] if bold else FONTS["regular"],
            parent_bg=pbg,
            bg=bg,
            hover_bg=hov,
            fg=fg,
            hover_fg="#FFFFFF",
        )
    else:
        bg, hov, fg = theme["surface_alt"], theme["hover"], theme["text"]

    return RoundedButton(
        parent,
        text=text,
        command=command,
        radius=radius,
        padx=padx,
        pady=pady,
        font=FONTS["semibold"] if bold else FONTS["regular"],
        parent_bg=pbg,
        bg=bg,
        hover_bg=hov,
        fg=fg,
    )


class ThemedModalDialog(tk.Toplevel):
    """
    Frameless rounded modal base class supporting full Transparent glass blur + solid containers,
    synchronized backdrop stack (zero click-through), drag-to-move header, and optional edge resizing.
    """

    def __init__(
        self,
        parent,
        title: str,
        width: int,
        height: int,
        min_w: int,
        min_h: int,
        theme_id: str = "dark",
        blur_pct: int = 45,
        opacity_pct: int = 45,
        resizable: bool = True,
    ):
        super().__init__(parent)
        self.theme = get_theme(theme_id)
        t = self.theme
        self._is_glass = t.get("is_glass") == "1"
        self._min_w = min_w
        self._min_h = min_h
        self._blur_pct = blur_pct
        self._opacity_pct = opacity_pct
        self._drag_state = None
        self._edge_resize_state = None
        self._backdrop_drag_mode = None
        self._last_resize_ts = 0.0
        self._backdrop_win: Optional[tk.Toplevel] = None
        self._blur_layers: List[tk.Toplevel] = []
        self._active_backdrops: List[tk.Toplevel] = []
        self._destroying = False
        self._parent_win = parent

        self.overrideredirect(True)
        self.title(title)
        self.configure(bg=t["bg"])

        # Center cleanly over parent within current monitor work area and clamp to screen size
        try:
            px, py, pw, ph = get_window_rect(parent)
        except Exception:
            px, py, pw, ph = 120, 80, 860, 740
        mx, my, mw, mh = get_monitor_work_area(parent)
        width = min(width, max(min_w, mw - 32))
        height = min(height, max(min_h, mh - 32))
        x = max(mx + 12, min(mx + mw - width - 12, px + (pw - width) // 2))
        y = max(my + 12, min(my + mh - height - 12, py + (ph - height) // 2))
        self.geometry(f"{width}x{height}+{x}+{y}")

        try:
            topmost = bool(parent.attributes("-topmost"))
            self.attributes("-topmost", topmost)
        except Exception:
            topmost = False

        # Integrated header bar (42px)
        self.header_bar = tk.Frame(self, bg=t["titlebar"], height=42)
        self.header_bar.pack(fill="x")
        self.header_bar.pack_propagate(False)

        self._header_title = tk.Label(
            self.header_bar, text=title, bg=t["titlebar"], fg=t["text"], font=FONTS["semibold"]
        )
        self._header_title.pack(side="left", padx=(16, 8))

        tb_btn_bg = t["surface"] if self._is_glass else t["titlebar"]
        close_ic = get_icon("close", size=12, fg=t["muted"], cutout=tb_btn_bg)
        close_ic_hov = get_icon("close", size=12, fg="#FFFFFF", cutout=t["close_hover"])
        self._close_btn = RoundedButton(
            self.header_bar,
            text="",
            command=self.destroy,
            radius=8,
            padx=8,
            pady=4,
            min_width=30,
            height=26,
            parent_bg=t["titlebar"],
            bg=tb_btn_bg,
            hover_bg=t["close_hover"],
            fg=t["muted"],
            hover_fg="#FFFFFF",
            icon=close_ic,
            hover_icon=close_ic_hov,
        )
        self._close_btn.pack(side="right", padx=(0, 8), pady=8)

        for w in (self.header_bar, self._header_title):
            w.bind("<ButtonPress-1>", self._start_move)
            w.bind("<B1-Motion>", self._do_move)
            w.bind("<ButtonRelease-1>", self._end_move)

        self._header_div = tk.Frame(self, bg=t["border"], height=1)
        self._header_div.pack(fill="x")

        self.body_frame = tk.Frame(self, bg=t["bg"])
        self.body_frame.pack(fill="both", expand=True)

        if resizable:
            self._build_modal_resize_handles(t["bg"])

        attach_modal_above_parent(self, parent, topmost=topmost)
        apply_win32_window_chrome(
            self,
            t,
            is_frameless=True,
            init_taskbar=False,
            blur_pct=blur_pct,
            opacity_pct=opacity_pct,
        )

        if self._is_glass:
            self._setup_glass_backdrop(topmost)
        else:
            animate_alpha(self, 0.0, 1.0, duration_ms=130, on_done=lambda: clear_layered_style(self))

        attach_modal_above_parent(self, parent, topmost=topmost)
        self._sync_backdrop()

        self.bind("<Escape>", self._on_escape_key)
        self.bind("<Map>", lambda e: self.after(10, self._sync_backdrop) if e.widget is self else None)
        self.bind("<Unmap>", lambda e: self._hide_backdrops() if e.widget is self else None)
        self.bind("<FocusIn>", lambda e: self._sync_backdrop() if e.widget is self else None)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        try:
            self.grab_set()
        except Exception:
            pass
        try:
            self.focus_force()
        except Exception:
            pass

    def _on_escape_key(self, _event=None):
        foc = self.focus_get()
        if isinstance(foc, HotkeyRecorderButton) and foc.is_recording():
            return None
        self.destroy()
        return "break"

    def _build_modal_resize_handles(self, bg_hex: str):
        edge = 5
        corner = 8
        specs = [
            ("s", "size_ns", {"relx": 0.0, "rely": 1.0, "anchor": "sw", "relwidth": 1.0, "height": edge}),
            ("w", "size_we", {"relx": 0.0, "rely": 0.0, "relheight": 1.0, "width": edge}),
            ("e", "size_we", {"relx": 1.0, "rely": 0.0, "anchor": "ne", "relheight": 1.0, "width": edge}),
            ("sw", "size_ne_sw", {"relx": 0.0, "rely": 1.0, "anchor": "sw", "width": corner, "height": corner}),
            ("se", "size_nw_se", {"relx": 1.0, "rely": 1.0, "anchor": "se", "width": corner, "height": corner}),
        ]
        for direction, cursor, place_kw in specs:
            strip = tk.Frame(self, bg=bg_hex, cursor=cursor, bd=0, highlightthickness=0)
            strip.place(**place_kw)
            strip.bind("<ButtonPress-1>", lambda e, d=direction: self._start_edge_resize(d))
            strip.bind("<B1-Motion>", lambda e, d=direction: self._do_edge_resize(d))
            strip.bind("<ButtonRelease-1>", lambda e: self._end_edge_resize())

    def _setup_glass_backdrop(self, topmost: bool):
        def _make_layer():
            win = tk.Toplevel(self)
            win.overrideredirect(True)
            win.geometry("1x1+-32000+-32000")
            win.configure(bg="#000000")
            return win

        self._backdrop_win = _make_layer()
        self._blur_layers = [_make_layer(), _make_layer(), _make_layer()]
        self._active_backdrops = apply_backdrop_stack(
            self._backdrop_win,
            self._blur_layers,
            blur_pct=self._blur_pct,
            opacity_pct=self._opacity_pct,
            border_hex=self.theme["border"],
        )
        for w in self._active_backdrops:
            try:
                w.attributes("-topmost", topmost)
            except Exception:
                pass

        self._backdrop_win.bind("<ButtonPress-1>", self._on_backdrop_press)
        self._backdrop_win.bind("<B1-Motion>", self._on_backdrop_drag)
        self._backdrop_win.bind("<ButtonRelease-1>", self._on_backdrop_release)
        self._sync_backdrop()

    def _sync_backdrop(self, x=None, y=None, w=None, h=None, exact_outer: bool = False):
        if self._destroying or not self._is_glass or not self._active_backdrops:
            return
        if not exact_outer or x is None:
            x, y, w, h = get_window_rect(self)
        sync_backdrop_stack(self._active_backdrops, self, x, y, w, h)

    def _hide_backdrops(self):
        for w in ([self._backdrop_win] + list(self._blur_layers)):
            if w is not None:
                try:
                    if w.winfo_exists():
                        w.withdraw()
                except Exception:
                    pass

    def _on_backdrop_press(self, event):
        self._sync_backdrop()
        if event.y <= 42:
            self._backdrop_drag_mode = "move"
            self._start_move(event)
        else:
            self._backdrop_drag_mode = None

    def _on_backdrop_drag(self, event):
        if self._backdrop_drag_mode == "move":
            self._do_move(event)

    def _on_backdrop_release(self, event):
        if self._backdrop_drag_mode == "move":
            self._end_move(event)
        self._backdrop_drag_mode = None

    def _start_move(self, _event):
        cx, cy = get_cursor_pos()
        wx, wy, ww, wh = get_window_rect(self)
        self._drag_state = (cx, cy, wx, wy, ww, wh)

    def _do_move(self, _event):
        if self._drag_state is None:
            return
        cx, cy = get_cursor_pos()
        scx, scy, swx, swy, ww, wh = self._drag_state
        nx = swx + (cx - scx)
        ny = swy + (cy - scy)
        move_window_native(self, nx, ny)
        self._sync_backdrop(nx, ny, ww, wh, exact_outer=True)

    def _end_move(self, _event):
        self._drag_state = None
        self._sync_backdrop()

    def _start_edge_resize(self, direction: str):
        cx, cy = get_cursor_pos()
        wx, wy, ww, wh = get_window_rect(self)
        self._edge_resize_state = (direction, cx, cy, wx, wy, ww, wh)
        setattr(self, "_is_animating_rect", True)

    def _do_edge_resize(self, _direction: str):
        if self._edge_resize_state is None:
            return
        now = time.perf_counter()
        if now - self._last_resize_ts < 0.016:
            return
        self._last_resize_ts = now

        d, scx, scy, wx, wy, ww, wh = self._edge_resize_state
        cx, cy = get_cursor_pos()
        dx = cx - scx
        dy = cy - scy
        nx, ny, nw, nh = wx, wy, ww, wh

        if "e" in d:
            nw = max(self._min_w, ww + dx)
        if "s" in d:
            nh = max(self._min_h, wh + dy)
        if "w" in d:
            new_w = max(self._min_w, ww - dx)
            nx = wx + (ww - new_w)
            nw = new_w

        self.geometry(f"{nw}x{nh}+{nx}+{ny}")
        self.update_idletasks()
        self._sync_backdrop(nx, ny, nw, nh)

    def _end_edge_resize(self):
        self._edge_resize_state = None
        setattr(self, "_is_animating_rect", False)
        self._sync_backdrop()

    def destroy(self):
        if self._destroying:
            return
        self._destroying = True
        for w in ([self._backdrop_win] + list(self._blur_layers)):
            if w is not None:
                try:
                    if w.winfo_exists():
                        w.destroy()
                except Exception:
                    pass
        self._backdrop_win = None
        self._blur_layers = []
        self._active_backdrops = []
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            if self._parent_win and self._parent_win.winfo_exists():
                self._parent_win.focus_set()
        except Exception:
            pass
        super().destroy()


class QuickPhrasesDialog(ThemedModalDialog):
    """Modal editor to add, edit, reorder, delete quick phrases AND customize 10 free-form global hotkeys."""

    def __init__(
        self,
        parent,
        phrases: List[str],
        quick_hotkeys: List[str],
        on_save: Callable[[List[str], List[str]], None],
        theme_id: str = "dark",
        blur_pct: int = 45,
        opacity_pct: int = 45,
        on_record_start: Optional[Callable[[], None]] = None,
        on_record_end: Optional[Callable[[], None]] = None,
    ):
        super().__init__(
            parent,
            title="Editar Frases Rápidas & Atalhos (1–10)",
            width=585,
            height=535,
            min_w=500,
            min_h=450,
            theme_id=theme_id,
            blur_pct=blur_pct,
            opacity_pct=opacity_pct,
        )
        t = self.theme
        self.phrases = list(phrases)
        self.quick_hotkeys = list(quick_hotkeys[:10])
        while len(self.quick_hotkeys) < 10:
            self.quick_hotkeys.append("Desativado")
        self.on_save = on_save

        tk.Label(self.body_frame, text="Frases Rápidas (10 slots com atalho livre)", bg=t["bg"], fg=t["text"], font=FONTS["heading"]).pack(
            anchor="w", padx=18, pady=(12, 2)
        )
        tk.Label(
            self.body_frame,
            text="Selecione uma frase das 10 primeiras para editar o texto e gravar qualquer atalho global.",
            bg=t["bg"],
            fg=t["muted"],
            font=FONTS["small"],
        ).pack(anchor="w", padx=18, pady=(0, 8))

        body = tk.Frame(self.body_frame, bg=t["bg"])
        body.pack(fill="both", expand=True, padx=18, pady=4)

        list_card = RoundedCard(body, radius=12, padx=8, pady=8, parent_bg=t["bg"], surface_bg=t["surface"], border_color=t["border"])
        list_card.pack(side="left", fill="both", expand=True)

        self.listbox = tk.Listbox(
            list_card.inner,
            bg=t["surface"],
            fg=t["text"],
            selectbackground=t["accent"],
            selectforeground=t["accent_fg"],
            relief="flat",
            bd=2,
            highlightthickness=0,
            font=FONTS["regular_md"],
        )
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        side = tk.Frame(body, bg=t["bg"])
        side.pack(side="right", fill="y", padx=(10, 0))
        _make_btn(side, "▲ Subir", self._move_up, t, padx=12, pady=6).pack(fill="x", pady=3)
        _make_btn(side, "▼ Descer", self._move_down, t, padx=12, pady=6).pack(fill="x", pady=3)
        _make_btn(side, "Remover", self._remove, t, kind="danger", padx=12, pady=6).pack(fill="x", pady=(12, 3))
        _make_btn(side, "↺ Padrão", self._reset_default, t, padx=12, pady=6).pack(fill="x", pady=(12, 3))

        edit_card = RoundedCard(self.body_frame, radius=12, padx=10, pady=8, parent_bg=t["bg"], surface_bg=t["surface"], border_color=t["border"])
        edit_card.pack(fill="x", padx=18, pady=(8, 6))

        phrase_row = tk.Frame(edit_card.inner, bg=t["surface"])
        phrase_row.pack(fill="x")
        self.entry_var = tk.StringVar()
        self.entry = tk.Entry(
            phrase_row,
            textvariable=self.entry_var,
            bg=t["surface_alt"],
            fg=t["text"],
            insertbackground=t["accent"],
            relief="flat",
            font=FONTS["regular_md"],
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        self.entry.bind("<Return>", lambda e: self._add_phrase())

        _make_btn(phrase_row, "+ Adicionar", self._add_phrase, t, parent_bg=t["surface"], kind="accent", bold=True, padx=12, pady=5).pack(
            side="left", padx=(0, 6)
        )
        _make_btn(phrase_row, "Atualizar", self._update_selected, t, parent_bg=t["surface"], padx=10, pady=5).pack(side="left")

        hk_row = tk.Frame(edit_card.inner, bg=t["surface"])
        hk_row.pack(fill="x", pady=(8, 0))
        self._slot_hk_lbl = tk.Label(hk_row, text="Atalho do slot selecionado:", bg=t["surface"], fg=t["muted"], font=FONTS["small"])
        self._slot_hk_lbl.pack(side="left", padx=(0, 8))

        self.slot_hk_var = tk.StringVar(value="Desativado")
        self.slot_hk_btn = HotkeyRecorderButton(
            hk_row,
            variable=self.slot_hk_var,
            command=self._on_slot_hotkey_changed,
            on_record_start=on_record_start,
            on_record_end=on_record_end,
            width=165,
            height=28,
            font=FONTS["semibold_sm"],
            parent_bg=t["surface"],
            bg=t["surface_alt"],
            hover_bg=t["hover"],
            border=t["border"],
            accent=t["accent"],
            accent_soft=t["accent_soft"],
            fg=t["text"],
            muted=t["muted"],
        )
        self.slot_hk_btn.pack(side="left")

        _make_btn(hk_row, "↺ 1..0", self._reset_hotkeys_only, t, parent_bg=t["surface"], padx=9, pady=4).pack(side="right")

        footer = tk.Frame(self.body_frame, bg=t["bg"])
        footer.pack(fill="x", padx=18, pady=(4, 14))
        _make_btn(footer, "Cancelar", self.destroy, t).pack(side="right", padx=(8, 0))
        _make_btn(footer, "Salvar", self._save, t, kind="accent", bold=True).pack(side="right")

        self._refresh_list(select_idx=0 if self.phrases else None)

    def _refresh_list(self, select_idx=None):
        self.listbox.delete(0, "end")
        for i, p in enumerate(self.phrases):
            if i < 10:
                hk = self.quick_hotkeys[i] if i < len(self.quick_hotkeys) else "Desativado"
                tag = "Sem atalho" if hk.lower() == "desativado" else hk
                prefix = f"[{tag}]  "
            else:
                prefix = "     "
            self.listbox.insert("end", f"{prefix}{p}")
        if select_idx is not None and 0 <= select_idx < len(self.phrases):
            self.listbox.selection_set(select_idx)
            self.listbox.see(select_idx)
            self._on_select()

    def _selected_index(self):
        sel = self.listbox.curselection()
        return sel[0] if sel else None

    def _on_select(self, _event=None):
        idx = self._selected_index()
        if idx is not None and 0 <= idx < len(self.phrases):
            self.entry_var.set(self.phrases[idx])
            if idx < 10:
                self._slot_hk_lbl.config(text=f"Atalho do slot [{idx + 1}]:")
                self.slot_hk_btn.set(self.quick_hotkeys[idx], notify=False)
            else:
                self._slot_hk_lbl.config(text="Slot > 10 (sem atalho global):")
                self.slot_hk_btn.set("Desativado", notify=False)

    def _on_slot_hotkey_changed(self, new_combo: str):
        idx = self._selected_index()
        if idx is not None and 0 <= idx < 10:
            self.quick_hotkeys[idx] = new_combo
            self._refresh_list(select_idx=idx)

    def _reset_hotkeys_only(self):
        self.quick_hotkeys = list(DEFAULT_QUICK_HOTKEYS)
        idx = self._selected_index()
        self._refresh_list(select_idx=idx)

    def _add_phrase(self):
        text = self.entry_var.get().strip()
        if not text:
            return
        self.phrases.append(text)
        self.entry_var.set("")
        self._refresh_list(len(self.phrases) - 1)

    def _update_selected(self):
        idx = self._selected_index()
        text = self.entry_var.get().strip()
        if idx is None or not text:
            return
        self.phrases[idx] = text
        self._refresh_list(idx)

    def _move_up(self):
        idx = self._selected_index()
        if idx is not None and idx > 0:
            self.phrases[idx - 1], self.phrases[idx] = self.phrases[idx], self.phrases[idx - 1]
            self._refresh_list(idx - 1)

    def _move_down(self):
        idx = self._selected_index()
        if idx is not None and idx < len(self.phrases) - 1:
            self.phrases[idx + 1], self.phrases[idx] = self.phrases[idx], self.phrases[idx + 1]
            self._refresh_list(idx + 1)

    def _remove(self):
        idx = self._selected_index()
        if idx is not None:
            self.phrases.pop(idx)
            self._refresh_list(min(idx, len(self.phrases) - 1) if self.phrases else None)

    def _reset_default(self):
        self.phrases = list(DEFAULT_QUICK_PHRASES)
        self.quick_hotkeys = list(DEFAULT_QUICK_HOTKEYS)
        self._refresh_list(0)

    def _save(self):
        if not self.phrases:
            messagebox.showwarning("Aviso", "Adicione pelo menos 1 frase rápida.", parent=self)
            return
        self.on_save(self.phrases, self.quick_hotkeys)
        self.destroy()


class SlangDictionaryDialog(ThemedModalDialog):
    """Modal editor for PT-BR slang/abbreviations with live preview and full Transparent glass support."""

    def __init__(self, parent, slang_dict: Dict[str, str], on_save: Callable[[Dict[str, str]], None], theme_id: str = "dark", blur_pct: int = 45, opacity_pct: int = 45):
        super().__init__(
            parent,
            title="Dicionário de Gírias PT-BR",
            width=620,
            height=650,
            min_w=520,
            min_h=560,
            theme_id=theme_id,
            blur_pct=blur_pct,
            opacity_pct=opacity_pct,
        )
        t = self.theme
        self.slang = dict(slang_dict)
        self.on_save = on_save

        tk.Label(self.body_frame, text="Dicionário de Gírias e Abreviações", bg=t["bg"], fg=t["text"], font=FONTS["heading"]).pack(
            anchor="w", padx=18, pady=(12, 2)
        )
        tk.Label(
            self.body_frame,
            text="Risadas como 'kkkk' e 'rsrs' já viram 'hahaha' automaticamente.",
            bg=t["bg"],
            fg=t["muted"],
            font=FONTS["small"],
        ).pack(anchor="w", padx=18, pady=(0, 8))

        # Anchor footer, preview, and editor to bottom BEFORE expandable table so buttons never clip
        self.footer_bar = tk.Frame(self.body_frame, bg=t["bg"])
        self.footer_bar.pack(side="bottom", fill="x", padx=18, pady=(6, 14))
        _make_btn(self.footer_bar, "↺ Padrão", self._reset_default, t).pack(side="left")
        _make_btn(self.footer_bar, "Cancelar", self.destroy, t).pack(side="right", padx=(8, 0))
        _make_btn(self.footer_bar, "Salvar", self._save, t, kind="accent", bold=True).pack(side="right")

        preview_card = RoundedCard(self.body_frame, radius=12, padx=12, pady=8, parent_bg=t["bg"], surface_bg=t["surface"], border_color=t["border"])
        preview_card.pack(side="bottom", fill="x", padx=18, pady=(0, 6))

        tk.Label(preview_card.inner, text="Testar frase ao vivo:", bg=t["surface"], fg=t["muted"], font=FONTS["small"]).pack(anchor="w")
        self.test_var = tk.StringVar(value="oi glr, vlw pq vc esperou kkkk")
        self.test_var.trace_add("write", lambda *_: self._update_preview())
        tk.Entry(
            preview_card.inner,
            textvariable=self.test_var,
            bg=t["surface_alt"],
            fg=t["text"],
            insertbackground=t["accent"],
            relief="flat",
            font=FONTS["regular"],
        ).pack(fill="x", ipady=4, pady=(4, 4))

        self.preview_lbl = tk.Label(
            preview_card.inner, text="", bg=t["surface"], fg=t["success"], font=("Segoe UI", 9, "italic"), anchor="w", justify="left"
        )
        self.preview_lbl.pack(fill="x")

        edit_card = RoundedCard(self.body_frame, radius=12, padx=10, pady=8, parent_bg=t["bg"], surface_bg=t["surface"], border_color=t["border"])
        edit_card.pack(side="bottom", fill="x", padx=18, pady=8)

        tk.Label(edit_card.inner, text="Digita:", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left")
        self.abbr_var = tk.StringVar()
        tk.Entry(
            edit_card.inner,
            textvariable=self.abbr_var,
            width=11,
            bg=t["surface_alt"],
            fg=t["text"],
            insertbackground=t["accent"],
            relief="flat",
            font=FONTS["regular"],
        ).pack(side="left", padx=(6, 10), ipady=4)

        tk.Label(edit_card.inner, text="Fala:", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left")
        self.full_var = tk.StringVar()
        full_entry = tk.Entry(
            edit_card.inner,
            textvariable=self.full_var,
            bg=t["surface_alt"],
            fg=t["text"],
            insertbackground=t["accent"],
            relief="flat",
            font=FONTS["regular"],
        )
        full_entry.pack(side="left", fill="x", expand=True, padx=(6, 8), ipady=4)
        full_entry.bind("<Return>", lambda e: self._upsert())

        _make_btn(edit_card.inner, "+ Salvar", self._upsert, t, parent_bg=t["surface"], kind="accent", bold=True, padx=10, pady=4).pack(
            side="left", padx=(0, 6)
        )
        _make_btn(edit_card.inner, "✕", self._remove, t, parent_bg=t["surface"], kind="danger", padx=9, pady=4).pack(side="left")

        table_card = RoundedCard(self.body_frame, radius=12, padx=8, pady=8, parent_bg=t["bg"], surface_bg=t["surface"], border_color=t["border"])
        table_card.pack(fill="both", expand=True, padx=18, pady=4)

        style = ttk.Style()
        style.configure(
            "Slang.Treeview",
            background=t["surface"],
            fieldbackground=t["surface"],
            foreground=t["text"],
            rowheight=26,
            borderwidth=0,
        )
        style.configure("Slang.Treeview.Heading", background=t["surface_alt"], foreground=t["text"], relief="flat")
        style.map("Slang.Treeview", background=[("selected", t["accent"])], foreground=[("selected", t["accent_fg"])])

        self.tree = ttk.Treeview(table_card.inner, columns=("abbr", "full"), show="headings", height=8, style="Slang.Treeview")
        self.tree.heading("abbr", text="Você digita")
        self.tree.heading("full", text="A IA fala")
        self.tree.column("abbr", width=150)
        self.tree.column("full", width=360)
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        scroll = ModernScrollbar(
            table_card.inner,
            command=self.tree.yview,
            bg=t["surface"],
            thumb_color=lerp_color(t["surface"], t["muted"], 0.42),
            thumb_hover=lerp_color(t["surface"], t["muted"], 0.72),
            thumb_active=t["accent"],
            track_color=lerp_color(t["surface"], t["border"], 0.45),
            width=10,
        )
        scroll.pack(side="right", fill="y", padx=(4, 0))
        self.tree.configure(yscrollcommand=scroll.set)

        self._refresh_table()
        self._update_preview()

    def _refresh_table(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        for k in sorted(self.slang.keys()):
            self.tree.insert("", "end", iid=k, values=(k, self.slang[k]))

    def _on_select(self, _event=None):
        sel = self.tree.selection()
        if sel:
            key = sel[0]
            self.abbr_var.set(key)
            self.full_var.set(self.slang.get(key, ""))

    def _upsert(self):
        abbr = self.abbr_var.get().strip().lower()
        full = self.full_var.get().strip()
        if not abbr or not full:
            return
        self.slang[abbr] = full
        self.abbr_var.set("")
        self.full_var.set("")
        self._refresh_table()
        self._update_preview()

    def _remove(self):
        sel = self.tree.selection()
        if sel:
            self.slang.pop(sel[0], None)
            self._refresh_table()
            self._update_preview()

    def _reset_default(self):
        self.slang = dict(DEFAULT_SLANG)
        self._refresh_table()
        self._update_preview()

    def _update_preview(self):
        out = expand_slang(self.test_var.get(), self.slang)
        self.preview_lbl.config(text=f"→ \"{out}\"")

    def _save(self):
        self.on_save(self.slang)
        self.destroy()


class ApiSettingsDialog(ThemedModalDialog):
    """Optional API configuration for OpenAI TTS and ElevenLabs with full Transparent glass support."""

    def __init__(self, parent, config: Dict, on_save: Callable[[Dict], None], theme_id: str = "dark", blur_pct: int = 45, opacity_pct: int = 45):
        super().__init__(
            parent,
            title="Configurar APIs (OpenAI / ElevenLabs)",
            width=580,
            height=540,
            min_w=510,
            min_h=490,
            theme_id=theme_id,
            blur_pct=blur_pct,
            opacity_pct=opacity_pct,
        )
        t = self.theme
        self.config_data = dict(config)
        self.on_save = on_save
        cached_el = config.get("elevenlabs_voices_cache", [])
        self.eleven_voices_list = [tuple(item) for item in cached_el if isinstance(item, (list, tuple)) and len(item) == 2]
        self.eleven_voices_map: Dict[str, str] = {lbl: vid for lbl, vid in self.eleven_voices_list}

        tk.Label(self.body_frame, text="Provedores de API (Opcional)", bg=t["bg"], fg=t["text"], font=FONTS["heading"]).pack(
            anchor="w", padx=18, pady=(12, 2)
        )
        tk.Label(
            self.body_frame,
            text="Edge TTS e Kokoro IA Local funcionam grátis sem chave.",
            bg=t["bg"],
            fg=t["muted"],
            font=FONTS["small"],
        ).pack(anchor="w", padx=18, pady=(0, 8))

        # OpenAI Card
        oai_card = RoundedCard(self.body_frame, radius=12, padx=14, pady=12, parent_bg=t["bg"], surface_bg=t["surface"], border_color=t["border"])
        oai_card.pack(fill="x", padx=18, pady=(0, 10))
        oai = oai_card.inner

        tk.Label(oai, text="OpenAI TTS", bg=t["surface"], fg=t.get("accent_text", t["accent"]), font=FONTS["semibold"]).pack(anchor="w", pady=(0, 8))

        oai_key_row = tk.Frame(oai, bg=t["surface"])
        oai_key_row.pack(fill="x", pady=3)
        tk.Label(oai_key_row, text="API Key", width=10, anchor="w", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left")
        self.oai_key_var = tk.StringVar(value=config.get("openai_api_key", ""))
        self.oai_key_entry = tk.Entry(
            oai_key_row,
            textvariable=self.oai_key_var,
            show="*",
            bg=t["surface_alt"],
            fg=t["text"],
            insertbackground=t["accent"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=t["border"],
            highlightcolor=t["accent"],
        )
        self.oai_key_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self.oai_toggle_btn = _make_btn(
            oai_key_row,
            "Ver",
            lambda: self._toggle_show(self.oai_key_entry, self.oai_toggle_btn),
            t,
            parent_bg=t["surface"],
            padx=10,
            pady=3,
        )
        self.oai_toggle_btn.pack(side="right")

        oai_opt_row = tk.Frame(oai, bg=t["surface"])
        oai_opt_row.pack(fill="x", pady=(8, 2))
        tk.Label(oai_opt_row, text="Modelo", width=10, anchor="w", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left")
        self.oai_model_var = tk.StringVar(value=config.get("openai_model", "gpt-4o-mini-tts"))
        RoundedSelect(
            oai_opt_row,
            values=OPENAI_MODELS,
            variable=self.oai_model_var,
            width=165,
            height=30,
            font=FONTS["regular"],
            parent_bg=t["surface"],
            bg=t["surface_alt"],
            hover_bg=t["hover"],
            surface_bg=t["surface"],
            border=t["border"],
            accent=t["accent"],
            accent_soft=t["accent_soft"],
            fg=t["text"],
            muted=t["muted"],
        ).pack(side="left", padx=(0, 12))

        tk.Label(oai_opt_row, text="Voz", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left", padx=(0, 6))
        oai_labels = [lbl for lbl, _ in OPENAI_VOICES]
        cur_oai_voice = config.get("openai_voice", "coral")
        cur_oai_lbl = next((lbl for lbl, vid in OPENAI_VOICES if vid == cur_oai_voice), oai_labels[0])
        self.oai_voice_var = tk.StringVar(value=cur_oai_lbl)
        RoundedSelect(
            oai_opt_row,
            values=oai_labels,
            variable=self.oai_voice_var,
            width=165,
            height=30,
            font=FONTS["regular"],
            parent_bg=t["surface"],
            bg=t["surface_alt"],
            hover_bg=t["hover"],
            surface_bg=t["surface"],
            border=t["border"],
            accent=t["accent"],
            accent_soft=t["accent_soft"],
            fg=t["text"],
            muted=t["muted"],
        ).pack(side="left")

        # ElevenLabs Card
        el_card = RoundedCard(self.body_frame, radius=12, padx=14, pady=12, parent_bg=t["bg"], surface_bg=t["surface"], border_color=t["border"])
        el_card.pack(fill="x", padx=18, pady=(0, 10))
        el = el_card.inner

        tk.Label(el, text="ElevenLabs (Voice Design & Clones)", bg=t["surface"], fg=t.get("accent_text", t["accent"]), font=FONTS["semibold"]).pack(
            anchor="w", pady=(0, 8)
        )

        el_key_row = tk.Frame(el, bg=t["surface"])
        el_key_row.pack(fill="x", pady=3)
        tk.Label(el_key_row, text="API Key", width=10, anchor="w", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left")
        self.el_key_var = tk.StringVar(value=config.get("elevenlabs_api_key", ""))
        self.el_key_entry = tk.Entry(
            el_key_row,
            textvariable=self.el_key_var,
            show="*",
            bg=t["surface_alt"],
            fg=t["text"],
            insertbackground=t["accent"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=t["border"],
            highlightcolor=t["accent"],
        )
        self.el_key_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self.el_toggle_btn = _make_btn(
            el_key_row,
            "Ver",
            lambda: self._toggle_show(self.el_key_entry, self.el_toggle_btn),
            t,
            parent_bg=t["surface"],
            padx=10,
            pady=3,
        )
        self.el_toggle_btn.pack(side="right")

        el_vid_row = tk.Frame(el, bg=t["surface"])
        el_vid_row.pack(fill="x", pady=5)
        tk.Label(el_vid_row, text="Voice ID", width=10, anchor="w", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left")
        self.el_vid_var = tk.StringVar(value=config.get("elevenlabs_voice_id", ""))
        tk.Entry(
            el_vid_row,
            textvariable=self.el_vid_var,
            bg=t["surface_alt"],
            fg=t["text"],
            insertbackground=t["accent"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=t["border"],
            highlightcolor=t["accent"],
        ).pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self.load_el_btn = _make_btn(
            el_vid_row, "↻ Carregar vozes", self._load_eleven_voices, t, parent_bg=t["surface"], kind="accent", padx=10, pady=4
        )
        self.load_el_btn.pack(side="right")

        el_pick_row = tk.Frame(el, bg=t["surface"])
        el_pick_row.pack(fill="x", pady=4)
        tk.Label(el_pick_row, text="Escolher", width=10, anchor="w", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left")
        self.el_pick_var = tk.StringVar(value=config.get("elevenlabs_voice_name", ""))
        initial_el_labels = [lbl for lbl, _ in self.eleven_voices_list]
        if not initial_el_labels and config.get("elevenlabs_voice_name"):
            initial_el_labels = [config.get("elevenlabs_voice_name", "")]
        self.el_pick_select = RoundedSelect(
            el_pick_row,
            values=initial_el_labels,
            variable=self.el_pick_var,
            command=lambda _v: self._on_el_voice_picked(),
            width=260,
            height=30,
            font=FONTS["regular"],
            parent_bg=t["surface"],
            bg=t["surface_alt"],
            hover_bg=t["hover"],
            surface_bg=t["surface"],
            border=t["border"],
            accent=t["accent"],
            accent_soft=t["accent_soft"],
            fg=t["text"],
            muted=t["muted"],
        )
        self.el_pick_select.pack(side="left", fill="x", expand=True)

        el_mod_row = tk.Frame(el, bg=t["surface"])
        el_mod_row.pack(fill="x", pady=(6, 2))
        tk.Label(el_mod_row, text="Modelo", width=10, anchor="w", bg=t["surface"], fg=t["muted"], font=FONTS["regular"]).pack(side="left")
        self.el_model_var = tk.StringVar(value=config.get("elevenlabs_model", "eleven_multilingual_v2"))
        RoundedSelect(
            el_mod_row,
            values=ELEVENLABS_MODELS,
            variable=self.el_model_var,
            width=230,
            height=30,
            font=FONTS["regular"],
            parent_bg=t["surface"],
            bg=t["surface_alt"],
            hover_bg=t["hover"],
            surface_bg=t["surface"],
            border=t["border"],
            accent=t["accent"],
            accent_soft=t["accent_soft"],
            fg=t["text"],
            muted=t["muted"],
        ).pack(side="left")

        self.el_status_lbl = tk.Label(
            el,
            text="No plano grátis da API, use vozes (generated / Voice Design) ou (premade).",
            bg=t["surface"],
            fg=t["muted"],
            font=FONTS["small"],
        )
        self.el_status_lbl.pack(anchor="w", pady=(6, 0))

        footer = tk.Frame(self.body_frame, bg=t["bg"])
        footer.pack(fill="x", padx=18, pady=(4, 14))
        _make_btn(footer, "Cancelar", self.destroy, t).pack(side="right", padx=(8, 0))
        _make_btn(footer, "Salvar", self._save, t, kind="accent", bold=True).pack(side="right")

    @staticmethod
    def _toggle_show(entry: tk.Entry, btn=None):
        showing_hidden = entry.cget("show") == "*"
        entry.config(show="" if showing_hidden else "*")
        if btn is not None and hasattr(btn, "set_text"):
            btn.set_text("Ocultar" if showing_hidden else "Ver")

    def _load_eleven_voices(self):
        api_key = self.el_key_var.get().strip()
        if not api_key:
            self.el_status_lbl.config(text="Informe a chave API do ElevenLabs primeiro.", fg=self.theme["warning"])
            return
        self.el_status_lbl.config(text="Carregando vozes da sua conta ElevenLabs...", fg=self.theme["muted"])

        def worker():
            try:
                voices = asyncio.run(fetch_elevenlabs_voices(api_key))
                self.after(0, lambda: self._on_el_voices_loaded(voices, None))
            except Exception as exc:
                self.after(0, lambda: self._on_el_voices_loaded([], str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_el_voices_loaded(self, voices, err):
        if err:
            self.el_status_lbl.config(text=err[:100], fg=self.theme["danger"])
            return

        def _voice_rank(item):
            lbl = item[0].lower()
            if "(generated)" in lbl or "(cloned)" in lbl:
                return 0
            if "(premade)" in lbl:
                return 1
            return 2

        voices = sorted(voices, key=_voice_rank)
        self.eleven_voices_list = list(voices)
        self.eleven_voices_map = {lbl: vid for lbl, vid in voices}
        labels = [lbl for lbl, _ in voices]
        self.el_pick_select.set_values(labels)
        if labels:
            self.el_pick_select.set(labels[0], notify=False)
            self.el_vid_var.set(self.eleven_voices_map[labels[0]])
        self.el_status_lbl.config(text=f"{len(voices)} vozes carregadas!", fg=self.theme["success"])

    def _on_el_voice_picked(self, _event=None):
        lbl = self.el_pick_var.get()
        if lbl in self.eleven_voices_map:
            self.el_vid_var.set(self.eleven_voices_map[lbl])

    def _save(self):
        oai_lbl = self.oai_voice_var.get()
        oai_vid = next((vid for lbl, vid in OPENAI_VOICES if lbl == oai_lbl), "coral")
        updated = {
            "openai_api_key": self.oai_key_var.get().strip(),
            "openai_model": self.oai_model_var.get(),
            "openai_voice": oai_vid,
            "elevenlabs_api_key": self.el_key_var.get().strip(),
            "elevenlabs_voice_id": self.el_vid_var.get().strip(),
            "elevenlabs_voice_name": self.el_pick_var.get().strip(),
            "elevenlabs_model": self.el_model_var.get(),
            "elevenlabs_voices_cache": [[lbl, vid] for lbl, vid in self.eleven_voices_list],
        }
        self.on_save(updated)
        self.destroy()


class DiscordHelpDialog(ThemedModalDialog):
    """Themed Discord + VB-Cable setup guide modal with Transparent glass support."""

    def __init__(self, parent, theme_id: str = "dark", blur_pct: int = 45, opacity_pct: int = 45):
        super().__init__(
            parent,
            title="Guia Discord — Discord AI Mic",
            width=540,
            height=410,
            min_w=460,
            min_h=360,
            theme_id=theme_id,
            blur_pct=blur_pct,
            opacity_pct=opacity_pct,
            resizable=False,
        )
        t = self.theme

        card = RoundedCard(
            self.body_frame, radius=12, padx=16, pady=14, parent_bg=t["bg"], surface_bg=t["surface"], border_color=t["border"]
        )
        card.pack(fill="both", expand=True, padx=18, pady=(14, 10))

        guide_text = (
            "Como fazer seus amigos no Discord ouvirem a IA pelo microfone:\n\n"
            "1. Instale o VB-Cable gratuito (vb-audio.com/Cable)\n"
            "   Execute VBCABLE_Setup_x64.exe como Administrador → Install Driver.\n\n"
            "2. Na aba 'Ajustes' aqui do app:\n"
            "   • Saída Discord: CABLE Input (VB-Audio Virtual Cable)\n"
            "   • Fones: seu headset\n"
            "   • Microfone (Ditar → IA): seu microfone real\n\n"
            "3. No Discord → Configurações → Voz e Vídeo:\n"
            "   • Microfone: CABLE Output (VB-Audio Virtual Cable)\n"
            "   • Dica: desative 'Supressão de ruído (Krisp)' se a voz cortar.\n\n"
            "4. Atalhos livres:\n"
            "   • Configure livremente Focar app, Menu Radial, Ditar, Parar e os\n"
            "     10 slots de Frases Rápidas em 'Ajustes' ou clicando em 'Editar'."
        )
        tk.Label(
            card.inner,
            text=guide_text,
            bg=t["surface"],
            fg=t["text"],
            font=FONTS["regular"],
            justify="left",
            anchor="nw",
        ).pack(fill="both", expand=True)

        footer = tk.Frame(self.body_frame, bg=t["bg"])
        footer.pack(fill="x", padx=18, pady=(0, 14))
        _make_btn(footer, "Fechar", self.destroy, t).pack(side="right", padx=(8, 0))
        _make_btn(
            footer,
            "Abrir site do VB-Cable",
            lambda: webbrowser.open("https://vb-audio.com/Cable/"),
            t,
            kind="accent",
            bold=True,
        ).pack(side="right")
