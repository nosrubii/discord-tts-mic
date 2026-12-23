import asyncio
from datetime import datetime
import os
import queue
import shutil
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

import sounddevice as sd

from audio_engine import (
    SUPPORTED_AUDIO_EXTS,
    VIRTUAL_KEYWORDS,
    get_input_devices,
    get_output_devices,
    load_audio_file,
    play_audio_to_devices,
    record_and_transcribe_mic,
    refresh_audio_backend,
)
from config_store import (
    CLONED_VOICES_DIR,
    SOUNDS_DIR,
    ensure_cloned_voices_dir,
    ensure_starter_sounds,
    expand_slang,
    load_config,
    save_config,
)
from dialogs import ApiSettingsDialog, DiscordHelpDialog, QuickPhrasesDialog, SlangDictionaryDialog
from hotkey_manager import (
    QUICK_PREFIX_PRESETS,
    GlobalHotkeyManager,
    bring_tk_window_to_front,
    build_quick_hotkeys_from_prefix,
    hotkey_to_tk_bind,
)
from icons import ensure_app_ico, get_app_icon_photos, get_icon
from quick_speak_overlay import QuickSpeakOverlay
from radial_overlay import RadialWheelOverlay
from song_engine import (
    SING_MODES,
    SUPPORTED_MEDIA_EXTS,
    acquire_song_audio,
    convert_vocal_elevenlabs_sts,
    mix_vocal_and_instrumental,
    resolve_song_inputs,
    save_song_to_soundboard,
    separate_vocals_instrumental,
    synthesize_melody_tts_cover,
)
from themes import (
    FONTS,
    THEMES,
    THEME_ORDER,
    apply_backdrop_stack,
    apply_win32_window_chrome,
    apply_win32_window_icon,
    enable_high_dpi_antialiasing,
    get_cursor_pos,
    get_monitor_work_area,
    get_theme,
    get_window_rect,
    lock_window_redraw,
    minimize_frameless_window,
    move_window_native,
    resolve_app_fonts,
    set_app_user_model_id,
    sync_backdrop_stack,
    unlock_window_redraw,
)
from tts_engines import (
    EDGE_VOICES,
    ENGINES,
    KOKORO_VOICES,
    OPENAI_VOICES,
    TTSCache,
    fetch_elevenlabs_subscription,
    fetch_elevenlabs_voices,
    synthesize_speech,
)
from ui_widgets import (
    AnimatedSegmentedTabs,
    HotkeyRecorderButton,
    RoundedButton,
    RoundedCard,
    RoundedSelect,
    RoundedSlider,
    RoundedStatusPill,
    ScrollableFrame,
    animate_alpha,
    animate_geometry,
    animate_window_rect,
    attach_tooltip,
    ease_out_cubic,
    lerp_color,
    rounded_rect_points,
)
from voice_clone_engine import (
    SUPPORTED_CLONE_EXTS,
    ModelLicenseRequiredError,
    accept_voicestudio_license,
    clone_from_elevenlabs_voice,
    clone_runtime_available,
    get_voicestudio_license_status,
    import_cloned_voice,
    is_voice_clone_loaded,
    list_cloned_voices,
    shutdown_voice_clone_worker,
    warmup_voice_clone_worker,
)


TAB_ORDER = ["phrases", "sounds", "sing", "history", "settings"]
MAX_CONTENT_WIDTH = 900


class DiscordTTSApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Discord AI Mic")
        self.root.overrideredirect(True)
        self._app_icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_icon.ico")
        self._app_icon_refs = None
        self._apply_app_icon()
        resolve_app_fonts(self.root)
        self.root.option_add("*Font", FONTS["regular"])

        ensure_cloned_voices_dir()
        self.config = load_config()
        if not self.config.get("starter_sounds_seeded", False):
            ensure_starter_sounds()
            self.config["starter_sounds_seeded"] = True
            save_config(self.config)
        self.theme_id = self.config.get("theme", "dark")
        if self.theme_id not in THEMES:
            self.theme_id = "dark"
        self.transparent_blur = max(0, min(100, int(self.config.get("transparent_blur", 45))))
        self.transparent_opacity = max(5, min(95, int(self.config.get("transparent_opacity", 40))))
        self.theme = get_theme(self.theme_id)

        # Clamp initial size to monitor work area so startup never clips taskbar on small screens / high DPI
        mx, my, mw, mh = get_monitor_work_area(self.root)
        def_w = min(860, max(750, mw - 40))
        def_h = min(740, max(590, mh - 40))
        self.full_size = (def_w, def_h)
        self.compact_size = (min(780, max(720, mw - 40)), 202)
        self.is_compact = False
        self.is_maximized = False
        self._pre_max_rect = (100, 100, def_w, def_h)
        self._drag_state = None
        self._edge_resize_state = None
        self._last_resize_ts = 0.0
        self._theme_popup = None
        self._theme_suppress_reopen_until = 0.0
        self._tab_anim_id = None
        self.backdrop_win = None
        self._blur_layers = []
        self._active_backdrops = []
        self._backdrop_drag_mode = None
        self._last_margin_px = 16
        self._last_content_w = def_w - 32
        self._local_hotkey_seqs = []
        self._phrases_cols = 5
        self._sounds_cols = 4
        self._song_stop_event = threading.Event()
        self._song_busy = False
        self._last_song_stems = None  # (ai_vocal, inst_stereo, sr, title)

        x = mx + max(12, (mw - def_w) // 2)
        y = my + max(12, (mh - def_h) // 2)
        self.root.geometry(f"{def_w}x{def_h}+{x}+{y}")

        self.cache = TTSCache()
        self.devices = []
        self.device_by_name = {}
        self.input_devices = []
        self.input_by_name = {}
        self.history = []
        self.sound_files = []
        self.quick_phrase_buttons = []
        self.sound_buttons = {}
        self._sfx_delete_mode = False
        self._sfx_tiles = []
        self._sfx_drag = None
        self._sfx_anim_id = None
        self._sfx_audio_cache = {}
        self._history_rows = []
        self._save_cfg_after_id = None
        self._live_volume = max(0.2, min(1.5, int(self.config.get("volume", 100)) / 100.0))
        self._live_sfx_volume = max(0.1, min(1.5, int(self.config.get("soundboard_volume", 85)) / 100.0))
        self._live_rate = int(self.config.get("rate", 5))
        self._live_pitch = int(self.config.get("pitch", 0))
        self.active_tab = "phrases"
        self.eleven_voices_list = [
            tuple(item)
            for item in self.config.get("elevenlabs_voices_cache", [])
            if isinstance(item, (list, tuple)) and len(item) == 2
        ]
        self.eleven_voices_map = {lbl: vid for lbl, vid in self.eleven_voices_list}
        self._eleven_loading = False
        self._el_credits = None
        self._el_credits_err = None
        self._el_credits_loading = False
        self.cloned_voices_list = []
        self.cloned_voices_map = {}
        self._cloning_busy = False
        self._clone_warming = False

        # Audio / Playback / Speech-to-TTS concurrency
        self.job_queue: queue.Queue = queue.Queue()
        self.stop_lock = threading.Lock()
        self.current_stop_event = threading.Event()
        self.tts_mute_event = threading.Event()
        self.active_sfx_stops = set()

        # Speech-to-TTS (Mic -> Text -> AI Voice) state
        self.is_dictating = False
        self.dictate_stop_event = threading.Event()

        # Live VU meter state (combines TTS + overlaid SFX + Mic input)
        self._vu_tts = 0.0
        self._vu_sfx = 0.0
        self._vu_mic = 0.0
        self._vu_display = 0.0
        self._vu_peak = 0.0
        self._vu_after_id = None
        self._status_text = "Pronto"
        self._status_kind = "success"
        self._status_pulsing = False

        self.hotkey_manager = GlobalHotkeyManager(
            on_focus=self._on_global_hotkey,
            on_quick_phrase=self._on_global_quick_phrase,
            on_radial=self._on_global_radial,
            on_dictate=self._on_global_dictate,
            on_stop=self._on_global_stop,
            on_quick_overlay=self._on_global_quick_overlay,
        )
        self.radial_overlay = RadialWheelOverlay(
            root=self.root,
            get_theme_fn=lambda: self.theme,
            get_transparent_settings_fn=lambda: (self.transparent_blur, self.transparent_opacity),
            get_items_fn=self._get_radial_items,
            on_trigger_item=self._on_radial_trigger,
            get_hotkey_label_fn=lambda: self.radial_hotkey_btn.get() if hasattr(self, "radial_hotkey_btn") else self.config.get("radial_hotkey", "Alt+R"),
        )
        self.quick_speak_overlay = QuickSpeakOverlay(
            root=self.root,
            get_theme_fn=lambda: self.theme,
            get_transparent_settings_fn=lambda: (self.transparent_blur, self.transparent_opacity),
            get_auto_hide_fn=lambda: bool(self.config.get("quick_overlay_auto_hide", True)),
            set_auto_hide_fn=self._set_quick_overlay_auto_hide,
            get_hotkey_label_fn=lambda: self.quick_overlay_hotkey_btn.get() if hasattr(self, "quick_overlay_hotkey_btn") else self.config.get("quick_overlay_hotkey", "Alt+T"),
            on_speak_fn=lambda txt: self.enqueue_speech(txt, is_quick=False),
            get_voice_label_fn=self._get_active_voice_badge_text,
        )

        self._build_ui()
        self._build_edge_resize_handles()
        self.apply_theme(self.theme_id, save=False)
        self._apply_always_on_top(bool(self.config.get("always_on_top", False)), save=False)
        self._refresh_devices(initial=True)
        self._sync_voice_options()
        self._select_tab("phrases", animate=False)
        self._rebuild_quick_phrases()
        self._refresh_soundboard()
        self._update_cache_label()
        self._apply_global_hotkeys(save=False)

        # Native Windows 11 rounded corners + taskbar presence (zero WS_EX_LAYERED)
        self.root.after(15, self._init_window_chrome)

        # Auto-load ElevenLabs voices in background so generated voices appear immediately in main bar
        if self.config.get("elevenlabs_api_key", "").strip():
            self.root.after(250, self._refresh_elevenlabs_voices_async)
            if self._is_elevenlabs_voice_selected():
                self.root.after(300, self._refresh_elevenlabs_credits_async)

        # Background TTS worker
        self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker_thread.start()

        # Window shortcuts & glass backdrop Z-order lifecycle
        self.root.bind("<Escape>", lambda e: self.stop_all())
        self.root.bind("<Map>", self._on_root_map)
        self.root.bind("<Unmap>", self._on_root_unmap)
        self.root.bind("<FocusIn>", self._on_root_focus_in)
        for num in range(1, 10):
            self.root.bind(f"<Control-Key-{num}>", lambda e, idx=num - 1: self._trigger_quick_phrase_index(idx))
        self.root.bind("<Control-Key-0>", lambda e: self._trigger_quick_phrase_index(9))
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._animate_vu()

    def _apply_app_icon(self):
        try:
            if not os.path.exists(self._app_icon_path):
                ensure_app_ico(self._app_icon_path)
            self._app_icon_refs = get_app_icon_photos()
            self.root.iconphoto(True, *self._app_icon_refs)
            apply_win32_window_icon(self.root, self._app_icon_path)
        except Exception:
            pass

    def _init_window_chrome(self):
        apply_win32_window_chrome(
            self.root,
            self.theme,
            is_frameless=True,
            init_taskbar=True,
            blur_pct=self.transparent_blur,
            opacity_pct=self.transparent_opacity,
        )
        apply_win32_window_icon(self.root, self._app_icon_path)
        self.root.withdraw()
        self.root.after(10, self._finish_startup_show)

    def _finish_startup_show(self):
        self.root.deiconify()
        apply_win32_window_chrome(
            self.root,
            self.theme,
            is_frameless=True,
            init_taskbar=False,
            blur_pct=self.transparent_blur,
            opacity_pct=self.transparent_opacity,
        )
        apply_win32_window_icon(self.root, self._app_icon_path)
        self._refresh_backdrop_stack()
        self._update_responsive_margins()
        self.text_box.focus_set()

    # =========================================================================
    # UI CONSTRUCTION
    # =========================================================================
    def _build_ui(self):
        self.main_frame = tk.Frame(self.root)
        self.main_frame.pack(fill="both", expand=True)

        # === INTEGRATED TITLE BAR (46px) ===
        self.titlebar = tk.Frame(self.main_frame, height=46)
        self.titlebar.pack(fill="x")
        self.titlebar.pack_propagate(False)

        self.tb_left = tk.Frame(self.titlebar)
        self.tb_left.pack(side="left", fill="y", padx=(14, 0))

        self.logo_badge = RoundedButton(
            self.tb_left, text="", command=lambda: None, radius=9, padx=6, pady=4, min_width=28, height=28
        )
        self.logo_badge.configure(cursor="arrow")
        self.logo_badge.pack(side="left", pady=9)

        self.title_lbl = tk.Label(self.tb_left, text="Discord AI Mic", font=FONTS["title"])
        self.title_lbl.pack(side="left", padx=(8, 10))

        self.status_pill = RoundedStatusPill(self.tb_left, text="Pronto", font=FONTS["semibold_sm"])
        self.status_pill.pack(side="left", padx=(0, 10), pady=12)

        self.vu_canvas = tk.Canvas(self.tb_left, width=88, height=14, highlightthickness=0, bd=0)
        self.vu_canvas.pack(side="left", padx=(0, 6), pady=16)

        for w in (self.titlebar, self.tb_left, self.logo_badge, self.title_lbl, self.status_pill, self.vu_canvas):
            w.bind("<ButtonPress-1>", self._start_move)
            w.bind("<B1-Motion>", self._do_move)
            w.bind("<ButtonRelease-1>", self._end_move)
            w.bind("<Double-Button-1>", lambda e: self.toggle_maximize())

        self.tb_right = tk.Frame(self.titlebar)
        self.tb_right.pack(side="right", fill="y", padx=(0, 6))

        self.btn_close = RoundedButton(self.tb_right, text="", command=self._on_close, radius=8, padx=8, pady=4, min_width=32, height=28)
        self.btn_close.pack(side="right", padx=2, pady=9)

        self.btn_max = RoundedButton(self.tb_right, text="", command=self.toggle_maximize, radius=8, padx=8, pady=4, min_width=32, height=28)
        self.btn_max.pack(side="right", padx=2, pady=9)

        self.btn_min = RoundedButton(self.tb_right, text="", command=self.minimize_window, radius=8, padx=8, pady=4, min_width=32, height=28)
        self.btn_min.pack(side="right", padx=2, pady=9)

        self.tb_sep = tk.Frame(self.tb_right, width=1)
        self.tb_sep.pack(side="right", fill="y", pady=13, padx=(6, 6))

        self.compact_btn = RoundedButton(self.tb_right, text="", command=self.toggle_compact_mode, radius=9, padx=8, pady=4, min_width=32, height=28)
        self.compact_btn.pack(side="right", padx=2, pady=9)

        self.topmost_btn = RoundedButton(self.tb_right, text="", command=self.toggle_always_on_top, radius=9, padx=8, pady=4, min_width=32, height=28)
        self.topmost_btn.pack(side="right", padx=2, pady=9)

        attach_tooltip(self.btn_close, "Fechar", lambda: self.theme)
        attach_tooltip(self.btn_max, "Maximizar / Restaurar", lambda: self.theme)
        attach_tooltip(self.btn_min, "Minimizar", lambda: self.theme)
        attach_tooltip(self.compact_btn, "Modo compacto", lambda: self.theme)
        attach_tooltip(self.topmost_btn, "Fixar no topo", lambda: self.theme)

        self.theme_btn = RoundedButton(
            self.tb_right, text="Escuro ▾", command=self._open_theme_menu, radius=10, padx=11, pady=3, font=FONTS["semibold_sm"], height=28
        )
        self.theme_btn.pack(side="right", padx=(2, 4), pady=9)

        self.tb_divider = tk.Frame(self.main_frame, height=1)
        self.tb_divider.pack(fill="x")

        # === RESPONSIVE CENTERED STAGE (creates symmetrical side margins as window widens) ===
        self.content_stage = tk.Frame(self.main_frame)
        self.content_stage.pack(fill="both", expand=True)
        self.content_stage.bind("<Configure>", self._update_responsive_margins)

        self.content_shell = tk.Frame(self.content_stage)
        self.content_shell.place(relx=0.5, rely=0.0, anchor="n", relheight=1.0, width=self._last_content_w)

        # === ROUNDED BOTTOM COMPOSER CARD (packed side=bottom FIRST so it is NEVER pushed off-screen!) ===
        self.composer_outer = tk.Frame(self.content_shell)
        self.composer_outer.pack(side="bottom", fill="x", padx=0, pady=(0, 12))

        self.composer_card = RoundedCard(self.composer_outer, radius=14, padx=14, pady=10)
        self.composer_card.pack(fill="x")
        cc = self.composer_card.inner

        # === VB-CABLE WARNING BANNER ===
        self.warning_card = RoundedCard(self.content_shell, radius=11, padx=12, pady=7)
        self.warning_icon_lbl = tk.Label(self.warning_card.inner, bd=0)
        self.warning_icon_lbl.pack(side="left", padx=(0, 8))
        self.warning_label = tk.Label(
            self.warning_card.inner,
            text="VB-Cable não detectado — instale para o Discord ouvir a IA pelo microfone.",
            font=FONTS["semibold_sm"],
            anchor="w",
        )
        self.warning_label.pack(side="left", fill="x", expand=True)
        self.warning_btn = RoundedButton(
            self.warning_card.inner,
            text="Baixar VB-Cable",
            command=lambda: webbrowser.open("https://vb-audio.com/Cable/"),
            radius=8,
            padx=10,
            pady=4,
            font=FONTS["semibold_sm"],
        )
        self.warning_btn.pack(side="right", padx=(8, 0))

        # === FULL-MODE BODY ===
        self.full_body = tk.Frame(self.content_shell)
        self.full_body.pack(fill="both", expand=True, padx=0, pady=(12, 8))

        # --- Rounded Voice Strip ---
        self.voice_card = RoundedCard(self.full_body, radius=13, padx=14, pady=10)
        self.voice_card.pack(fill="x", pady=(0, 10))
        vc = self.voice_card.inner

        self.vc_top_row = tk.Frame(vc)
        self.vc_top_row.pack(fill="x")

        self.vc_eng_col = tk.Frame(self.vc_top_row)
        self.vc_eng_col.pack(side="left", padx=(0, 10))
        self.vc_eng_lbl = tk.Label(self.vc_eng_col, text="MOTOR", font=FONTS["section"])
        self.vc_eng_lbl.pack(anchor="w", pady=(0, 3))
        eng_labels = [lbl for lbl, _ in ENGINES]
        saved_eng = self.config.get("engine", "edge")
        cur_eng_lbl = next((lbl for lbl, eid in ENGINES if eid == saved_eng), eng_labels[0])
        self.engine_var = tk.StringVar(value=cur_eng_lbl)
        self.engine_select = RoundedSelect(
            self.vc_eng_col,
            values=eng_labels,
            variable=self.engine_var,
            command=lambda _v: self._on_engine_change(),
            width=170,
            height=31,
            font=FONTS["regular"],
        )
        self.engine_select.pack()

        self.vc_voice_col = tk.Frame(self.vc_top_row)
        self.vc_voice_col.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.vc_voice_lbl = tk.Label(self.vc_voice_col, text="VOZ", font=FONTS["section"])
        self.vc_voice_lbl.pack(anchor="w", pady=(0, 3))
        self.voice_var = tk.StringVar()
        self.voice_select = RoundedSelect(
            self.vc_voice_col,
            values=[],
            variable=self.voice_var,
            command=lambda _v: self._on_voice_change(),
            width=220,
            height=31,
            font=FONTS["regular"],
        )
        self.voice_select.pack(fill="x")

        self.vc_toggles = tk.Frame(self.vc_top_row)
        self.vc_toggles.pack(side="right", anchor="s", pady=(12, 0))

        self.el_credits_bar = tk.Frame(vc)
        self.el_credits_pill = RoundedStatusPill(self.el_credits_bar, text="ElevenLabs: —", font=FONTS["small"])
        self.el_credits_pill.pack(side="left")
        self.el_credits_bar_wrap = tk.Frame(self.el_credits_bar)
        self.el_credits_bar_wrap.pack(side="left", fill="x", expand=True, padx=(10, 8))
        self.el_credits_canvas = tk.Canvas(
            self.el_credits_bar_wrap, height=8, highlightthickness=0, bd=0
        )
        self.el_credits_canvas.pack(fill="x", pady=5)
        self.el_credits_canvas.bind("<Configure>", lambda _e: self._draw_elevenlabs_credits_bar())
        self.el_credits_pct_lbl = tk.Label(self.el_credits_bar, text="", font=FONTS["small"])
        self.el_credits_pct_lbl.pack(side="left", padx=(0, 6))
        self.el_credits_ref_btn = RoundedButton(
            self.el_credits_bar,
            text="",
            command=self._refresh_elevenlabs_credits_async,
            radius=7,
            padx=6,
            pady=2,
            min_width=24,
            height=22,
        )
        self.el_credits_ref_btn.pack(side="right")
        attach_tooltip(self.el_credits_ref_btn, "Atualizar créditos ElevenLabs", lambda: self.theme)

        self.el_clone_gpu_btn = RoundedButton(
            self.el_credits_bar,
            text="Clonar p/ VoiceStudio",
            command=self._clone_current_elevenlabs_to_local,
            radius=7,
            padx=9,
            pady=2,
            font=FONTS["small"],
            height=22,
        )
        self.el_clone_gpu_btn.pack(side="right", padx=(0, 6))

        self.clone_tools_bar = tk.Frame(vc)
        self.clone_status_pill = RoundedStatusPill(self.clone_tools_bar, text="VoiceStudio · Grátis", font=FONTS["small"])
        self.clone_status_pill.pack(side="left")

        self.clone_refresh_btn = RoundedButton(
            self.clone_tools_bar,
            text="",
            command=self._refresh_cloned_voices,
            radius=7,
            padx=6,
            pady=2,
            min_width=24,
            height=24,
        )
        self.clone_refresh_btn.pack(side="right")

        self.clone_folder_btn = RoundedButton(
            self.clone_tools_bar,
            text="Pasta",
            command=lambda: os.startfile(CLONED_VOICES_DIR),
            radius=7,
            padx=8,
            pady=2,
            font=FONTS["small"],
            height=24,
        )
        self.clone_folder_btn.pack(side="right", padx=(0, 6))

        self.clone_from_el_btn = RoundedButton(
            self.clone_tools_bar,
            text="Clonar do ElevenLabs",
            command=self._clone_current_elevenlabs_to_local,
            radius=7,
            padx=9,
            pady=2,
            font=FONTS["small"],
            height=24,
        )
        self.clone_from_el_btn.pack(side="right", padx=(0, 6))

        self.clone_import_btn = RoundedButton(
            self.clone_tools_bar,
            text="Importar áudio",
            command=self._import_cloned_voice_dialog,
            radius=7,
            padx=9,
            pady=2,
            font=FONTS["semibold_sm"],
            height=24,
        )
        self.clone_import_btn.pack(side="right", padx=(0, 6))

        self.monitor_enabled = tk.BooleanVar(value=self.config.get("monitor_enabled", True))
        self.monitor_pill = RoundedButton(
            self.vc_toggles, text="Ouvir", command=self._toggle_monitor_pill, radius=10, padx=11, pady=5, font=FONTS["semibold_sm"]
        )
        self.monitor_pill.pack(side="left", padx=(0, 6))

        self.interrupt_var = tk.BooleanVar(value=self.config.get("interrupt_mode", True))
        self.interrupt_pill = RoundedButton(
            self.vc_toggles, text="Cortar", command=self._toggle_interrupt_pill, radius=10, padx=11, pady=5, font=FONTS["semibold_sm"]
        )
        self.interrupt_pill.pack(side="left")

        # --- Animated Sliding Pill Tab Bar ---
        self.tab_bar_row = tk.Frame(self.full_body)
        self.tab_bar_row.pack(fill="x", pady=(0, 9))
        self.tab_bar_row.bind("<Configure>", self._update_tab_bar_badge_visibility)

        self.tab_bar = AnimatedSegmentedTabs(
            self.tab_bar_row,
            tabs=[
                ("phrases", "Frases"),
                ("sounds", "Sons"),
                ("sing", "Cantar"),
                ("history", "Histórico"),
                ("settings", "Ajustes"),
            ],
            on_select=lambda tid: self._select_tab(tid, animate=True),
            font=FONTS["semibold"],
            height=38,
        )
        self.tab_bar.pack(side="left")

        self.active_dev_wrap = tk.Frame(self.tab_bar_row)
        self.active_dev_wrap.pack(side="right", padx=(8, 4))
        self.active_dev_icon = tk.Label(self.active_dev_wrap, bd=0)
        self.active_dev_icon.pack(side="left", padx=(0, 5))
        self.active_dev_lbl = tk.Label(self.active_dev_wrap, text="", font=FONTS["small"])
        self.active_dev_lbl.pack(side="left")

        # --- Rounded Tab Workspace Card ---
        self.tab_card = RoundedCard(self.full_body, radius=14, padx=14, pady=12)
        self.tab_card.pack(fill="both", expand=True)

        self.tab_frames = {}
        self._build_tab_phrases()
        self._build_tab_sounds()
        self._build_tab_sing()
        self._build_tab_history()
        self._build_tab_settings()

        # Composer inner widgets (outer & card already created above with side="bottom")

        self.text_box = tk.Text(
            cc,
            height=3,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=FONTS["input"],
            wrap="word",
            padx=4,
            pady=2,
        )
        self.text_box.pack(fill="x")
        self.text_box.bind("<Return>", self._on_enter_key)
        self.text_box.bind("<Control-m>", self._on_dictate_shortcut)
        self.text_box.bind("<Control-M>", self._on_dictate_shortcut)
        self.text_box.bind("<FocusIn>", lambda e: self._set_composer_focus(True))
        self.text_box.bind("<FocusOut>", lambda e: self._set_composer_focus(False))

        self.composer_actions = tk.Frame(cc)
        self.composer_actions.pack(fill="x", pady=(8, 0))

        self.speak_btn = RoundedButton(
            self.composer_actions,
            text="Falar",
            command=self.speak_from_box,
            radius=10,
            padx=16,
            pady=7,
            font=FONTS["semibold"],
        )
        self.speak_btn.pack(side="left")

        self.dictate_btn = RoundedButton(
            self.composer_actions,
            text="Ditar (Mic)",
            command=self.toggle_dictation,
            radius=10,
            padx=13,
            pady=7,
            font=FONTS["semibold"],
        )
        self.dictate_btn.pack(side="left", padx=(8, 0))

        self.stop_btn = RoundedButton(
            self.composer_actions,
            text="Parar",
            command=self.stop_all,
            radius=10,
            padx=13,
            pady=7,
            font=FONTS["semibold"],
        )
        self.stop_btn.pack(side="left", padx=(8, 0))

        self.clear_btn = RoundedButton(
            self.composer_actions,
            text="Limpar",
            command=lambda: self.text_box.delete("1.0", "end"),
            radius=9,
            padx=11,
            pady=6,
            font=FONTS["regular"],
        )
        self.clear_btn.pack(side="right")

        self.hint_var = tk.StringVar(value="Enter falar · Ctrl+M ditar · Esc parar")
        self.hint_label = tk.Label(self.composer_actions, textvariable=self.hint_var, font=FONTS["small"])
        self.hint_label.pack(side="right", padx=(0, 10))
        self.composer_actions.bind("<Configure>", self._update_composer_hint_visibility)

        # Subtle bottom-right visual grip dot
        self.resize_grip = tk.Label(self.main_frame, text="⋱", font=("Segoe UI", 9), cursor="size_nw_se")
        self.resize_grip.place(relx=1.0, rely=1.0, anchor="se", x=-4, y=-2)

    def _build_edge_resize_handles(self):
        """Create 8 invisible perimeter hit-strips so the window resizes cleanly from any edge or corner."""
        self._edge_handles = []
        edge = 5
        corner = 8

        specs = [
            # 4 edges
            ("n", "size_ns", {"relx": 0.0, "rely": 0.0, "relwidth": 1.0, "height": edge}),
            ("s", "size_ns", {"relx": 0.0, "rely": 1.0, "anchor": "sw", "relwidth": 1.0, "height": edge}),
            ("w", "size_we", {"relx": 0.0, "rely": 0.0, "relheight": 1.0, "width": edge}),
            ("e", "size_we", {"relx": 1.0, "rely": 0.0, "anchor": "ne", "relheight": 1.0, "width": edge}),
            # 4 corners (placed after edges so corners win hit-testing)
            ("nw", "size_nw_se", {"relx": 0.0, "rely": 0.0, "width": corner, "height": corner}),
            ("ne", "size_ne_sw", {"relx": 1.0, "rely": 0.0, "anchor": "ne", "width": corner, "height": corner}),
            ("sw", "size_ne_sw", {"relx": 0.0, "rely": 1.0, "anchor": "sw", "width": corner, "height": corner}),
            ("se", "size_nw_se", {"relx": 1.0, "rely": 1.0, "anchor": "se", "width": corner, "height": corner}),
        ]

        for direction, cursor, place_kw in specs:
            strip = tk.Frame(self.main_frame, cursor=cursor, bd=0, highlightthickness=0)
            strip.place(**place_kw)
            strip.bind("<ButtonPress-1>", lambda e, d=direction: self._start_edge_resize(d))
            strip.bind("<B1-Motion>", lambda e, d=direction: self._do_edge_resize(d))
            strip.bind("<ButtonRelease-1>", lambda e: self._end_edge_resize())
            self._edge_handles.append(strip)

        # Also bind the visual ⋱ corner label to SE resize
        self.resize_grip.bind("<ButtonPress-1>", lambda e: self._start_edge_resize("se"))
        self.resize_grip.bind("<B1-Motion>", lambda e: self._do_edge_resize("se"))
        self.resize_grip.bind("<ButtonRelease-1>", lambda e: self._end_edge_resize())
        self.resize_grip.lift()

    def _build_tab_phrases(self):
        f = tk.Frame(self.tab_card.inner)
        self.tab_frames["phrases"] = f

        self.q_bar = tk.Frame(f)
        self.q_bar.pack(fill="x", pady=(0, 10))
        self.q_bar.bind("<Configure>", self._update_phrases_bar_visibility)

        self.q_hk_lbl = tk.Label(self.q_bar, text="Prefixo rápido:", font=FONTS["small"])
        self.q_hk_lbl.pack(side="left", padx=(0, 6))

        saved_prefix = self.config.get("quick_hotkey_mode", "Ctrl+Alt+1..0")
        if saved_prefix not in QUICK_PREFIX_PRESETS:
            saved_prefix = QUICK_PREFIX_PRESETS[0]
        self.quick_hotkey_var = tk.StringVar(value=saved_prefix)
        self.quick_hotkey_select = RoundedSelect(
            self.q_bar,
            values=QUICK_PREFIX_PRESETS,
            variable=self.quick_hotkey_var,
            command=lambda v: self._apply_quick_prefix_preset(v),
            width=165,
            height=29,
            font=FONTS["small"],
        )
        self.quick_hotkey_select.pack(side="left", padx=(0, 12))

        self.cache_lbl = tk.Label(self.q_bar, text="", font=FONTS["small"])
        self.cache_lbl.pack(side="left")

        self.q_clear_cache_btn = RoundedButton(
            self.q_bar, text="Limpar cache", command=self._clear_cache, radius=8, padx=10, pady=4, font=FONTS["small"]
        )
        self.q_clear_cache_btn.pack(side="right", padx=(6, 0))

        self.q_edit_btn = RoundedButton(
            self.q_bar, text="Editar", command=self.open_quick_phrases_editor, radius=8, padx=11, pady=4, font=FONTS["semibold_sm"]
        )
        self.q_edit_btn.pack(side="right")

        self.phrases_scroll = ScrollableFrame(f)
        self.phrases_scroll.pack(fill="both", expand=True)
        self.phrases_scroll.bind("<Configure>", self._on_phrases_scroll_configure)
        self.quick_grid_frame = self.phrases_scroll.inner

    def _build_tab_sounds(self):
        f = tk.Frame(self.tab_card.inner)
        self.tab_frames["sounds"] = f

        self.s_bar = tk.Frame(f)
        self.s_bar.pack(fill="x", pady=(0, 10))
        self.s_bar.bind("<Configure>", self._update_sounds_bar_visibility)

        self.sfx_vol_var = tk.IntVar(value=self.config.get("soundboard_volume", 85))
        self.sfx_vol_lbl = tk.StringVar(value=f"Volume SFX: {self.sfx_vol_var.get()}%")
        self.s_vol_label = tk.Label(self.s_bar, textvariable=self.sfx_vol_lbl, font=FONTS["small"])
        self.s_vol_label.pack(side="left")

        self.sfx_vol_slider = RoundedSlider(
            self.s_bar, from_=10, to=150, variable=self.sfx_vol_var, command=self._on_sfx_vol_change, width=115, height=22
        )
        self.sfx_vol_slider.pack(side="left", padx=(8, 12))

        self.s_overlay_lbl = tk.Label(self.s_bar, text="Muta a fala (sem pausar) enquanto toca", font=FONTS["small"])
        self.s_overlay_lbl.pack(side="left")

        self.s_refresh_btn = RoundedButton(
            self.s_bar, text="", command=self._refresh_soundboard, radius=8, padx=8, pady=4, min_width=30
        )
        self.s_refresh_btn.pack(side="right", padx=(4, 0))
        attach_tooltip(self.s_refresh_btn, "Recarregar sons da pasta", lambda: self.theme)

        self.s_folder_btn = RoundedButton(
            self.s_bar, text="Pasta", command=lambda: os.startfile(SOUNDS_DIR), radius=8, padx=10, pady=4, font=FONTS["small"]
        )
        self.s_folder_btn.pack(side="right", padx=(4, 0))

        self.s_add_btn = RoundedButton(
            self.s_bar, text="Adicionar som", command=self._add_soundboard_file, radius=8, padx=11, pady=4, font=FONTS["semibold_sm"]
        )
        self.s_add_btn.pack(side="right")

        self.s_del_btn = RoundedButton(
            self.s_bar, text="Remover", command=self._toggle_sfx_delete_mode, radius=8, padx=10, pady=4, font=FONTS["small"]
        )
        self.s_del_btn.pack(side="right", padx=(0, 4))

        self.sounds_scroll = ScrollableFrame(f)
        self.sounds_scroll.pack(fill="both", expand=True)
        self.sounds_scroll.bind("<Configure>", self._on_sounds_scroll_configure)
        self.sfx_grid_frame = self.sounds_scroll.inner

    def _build_tab_sing(self):
        f = tk.Frame(self.tab_card.inner)
        self.tab_frames["sing"] = f

        self.sing_scroll = ScrollableFrame(f)
        self.sing_scroll.pack(fill="both", expand=True)
        sf = self.sing_scroll.inner

        self.sg_sec_lbl = tk.Label(sf, text="CANTAR MÚSICA (ARQUIVO, DIRETÓRIO OU LINK)", font=FONTS["section"])
        self.sg_sec_lbl.pack(anchor="w", pady=(0, 6))

        self._sing_last_source = ""

        # Field 1: Single local file
        self.sg_file_row = tk.Frame(sf)
        self.sg_file_row.pack(fill="x", pady=(0, 5))
        self.sg_file_lbl = tk.Label(self.sg_file_row, text="Arquivo:", width=11, anchor="w", font=FONTS["regular"])
        self.sg_file_lbl.pack(side="left")
        self.sing_file_var = tk.StringVar()
        self.sing_file_var.trace_add("write", lambda *_: setattr(self, "_sing_last_source", "file"))
        self.sing_file_entry = tk.Entry(
            self.sg_file_row, textvariable=self.sing_file_var, relief="flat", bd=0, highlightthickness=0, font=FONTS["regular"]
        )
        self.sing_file_entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 6))
        self.sg_file_clr_btn = RoundedButton(
            self.sg_file_row, text="×", command=lambda: self._clear_sing_field("file"), radius=7, padx=7, pady=3, min_width=26, font=FONTS["small"]
        )
        self.sg_file_clr_btn.pack(side="right", padx=(4, 0))
        self.sg_file_btn = RoundedButton(
            self.sg_file_row, text="Escolher...", command=self._pick_song_file, radius=8, padx=10, pady=4, font=FONTS["semibold_sm"]
        )
        self.sg_file_btn.pack(side="right")

        # Field 2: Directory path
        self.sg_dir_row = tk.Frame(sf)
        self.sg_dir_row.pack(fill="x", pady=(0, 5))
        self.sg_dir_lbl = tk.Label(self.sg_dir_row, text="Diretório:", width=11, anchor="w", font=FONTS["regular"])
        self.sg_dir_lbl.pack(side="left")
        self.sing_dir_var = tk.StringVar()
        self.sing_dir_var.trace_add("write", lambda *_: setattr(self, "_sing_last_source", "dir"))
        self.sing_dir_entry = tk.Entry(
            self.sg_dir_row, textvariable=self.sing_dir_var, relief="flat", bd=0, highlightthickness=0, font=FONTS["regular"]
        )
        self.sing_dir_entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 6))
        self.sg_dir_clr_btn = RoundedButton(
            self.sg_dir_row, text="×", command=lambda: self._clear_sing_field("dir"), radius=7, padx=7, pady=3, min_width=26, font=FONTS["small"]
        )
        self.sg_dir_clr_btn.pack(side="right", padx=(4, 0))
        self.sg_dir_btn = RoundedButton(
            self.sg_dir_row, text="Pasta...", command=self._pick_song_dir, radius=8, padx=10, pady=4, font=FONTS["semibold_sm"]
        )
        self.sg_dir_btn.pack(side="right")

        # Field 3: Link (YouTube, Spotify, etc.)
        self.sg_link_row = tk.Frame(sf)
        self.sg_link_row.pack(fill="x", pady=(0, 8))
        self.sg_link_lbl = tk.Label(self.sg_link_row, text="Link:", width=11, anchor="w", font=FONTS["regular"])
        self.sg_link_lbl.pack(side="left")
        self.sing_link_var = tk.StringVar()
        self.sing_link_var.trace_add("write", lambda *_: setattr(self, "_sing_last_source", "link"))
        self.sing_link_entry = tk.Entry(
            self.sg_link_row, textvariable=self.sing_link_var, relief="flat", bd=0, highlightthickness=0, font=FONTS["regular"]
        )
        self.sing_link_entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 6))
        self.sg_link_clr_btn = RoundedButton(
            self.sg_link_row, text="×", command=lambda: self._clear_sing_field("link"), radius=7, padx=7, pady=3, min_width=26, font=FONTS["small"]
        )
        self.sg_link_clr_btn.pack(side="right")

        self.sg_mode_row = tk.Frame(sf)
        self.sg_mode_row.pack(fill="x", pady=(0, 10))
        self.sg_mode_lbl = tk.Label(self.sg_mode_row, text="Modo:", width=14, anchor="w", font=FONTS["regular"])
        self.sg_mode_lbl.pack(side="left")

        mode_labels = [lbl for lbl, _ in SING_MODES]
        default_mode = mode_labels[0] if self._get_engine_id() == "elevenlabs" else mode_labels[1]
        self.sing_mode_var = tk.StringVar(value=default_mode)
        self.sing_mode_select = RoundedSelect(
            self.sg_mode_row,
            values=mode_labels,
            variable=self.sing_mode_var,
            command=lambda _v: self._sync_sing_mode_ui(),
            width=265,
            height=30,
            font=FONTS["small"],
        )
        self.sing_mode_select.pack(side="left", fill="x", expand=True, padx=(0, 12))

        self.sg_start_lbl = tk.Label(self.sg_mode_row, text="Início (s):", font=FONTS["small"])
        self.sg_start_lbl.pack(side="left", padx=(0, 4))
        self.sing_start_var = tk.StringVar(value="0")
        self.sing_start_entry = tk.Entry(
            self.sg_mode_row, textvariable=self.sing_start_var, width=5, justify="center", relief="flat", font=FONTS["regular"]
        )
        self.sing_start_entry.pack(side="left", ipady=4, padx=(0, 10))

        self.sg_dur_lbl = tk.Label(self.sg_mode_row, text="Duração (s):", font=FONTS["small"])
        self.sg_dur_lbl.pack(side="left", padx=(0, 4))
        self.sing_dur_var = tk.StringVar(value="30")
        self.sing_dur_entry = tk.Entry(
            self.sg_mode_row, textvariable=self.sing_dur_var, width=5, justify="center", relief="flat", font=FONTS["regular"]
        )
        self.sing_dur_entry.pack(side="left", ipady=4)

        self.sg_mix_row = tk.Frame(sf)
        self.sg_mix_row.pack(fill="x", pady=(0, 10))

        self.sing_vocal_vol_var = tk.IntVar(value=110)
        self.sing_vocal_lbl_var = tk.StringVar()
        self.sg_v_col = tk.Frame(self.sg_mix_row)
        self.sg_v_col.pack(side="left", fill="x", expand=True, padx=(0, 14))
        self.sg_v_lbl = tk.Label(self.sg_v_col, textvariable=self.sing_vocal_lbl_var, font=FONTS["small"])
        self.sg_v_lbl.pack(anchor="w")
        self.sing_vocal_slider = RoundedSlider(
            self.sg_v_col, from_=0, to=180, variable=self.sing_vocal_vol_var, command=lambda _v: self._update_sing_mix_labels(), height=22
        )
        self.sing_vocal_slider.pack(fill="x", pady=(2, 0))

        self.sing_inst_vol_var = tk.IntVar(value=75)
        self.sing_inst_lbl_var = tk.StringVar()
        self.sg_i_col = tk.Frame(self.sg_mix_row)
        self.sg_i_col.pack(side="left", fill="x", expand=True)
        self.sg_i_lbl = tk.Label(self.sg_i_col, textvariable=self.sing_inst_lbl_var, font=FONTS["small"])
        self.sg_i_lbl.pack(anchor="w")
        self.sing_inst_slider = RoundedSlider(
            self.sg_i_col, from_=0, to=150, variable=self.sing_inst_vol_var, command=lambda _v: self._update_sing_mix_labels(), height=22
        )
        self.sing_inst_slider.pack(fill="x", pady=(2, 0))
        self._update_sing_mix_labels()

        # Optional lyrics box (shown in free Melody + Letra mode)
        self.sing_lyrics_frame = tk.Frame(sf)
        self.sg_lyr_lbl = tk.Label(
            self.sing_lyrics_frame,
            text="Letra opcional (se deixar vazio, tenta transcrever automaticamente):",
            font=FONTS["small"],
            anchor="w",
        )
        self.sg_lyr_lbl.pack(anchor="w", pady=(0, 4))
        self.sing_lyrics_box = tk.Text(
            self.sing_lyrics_frame, height=3, relief="flat", bd=0, highlightthickness=0, font=FONTS["regular"], wrap="word", padx=6, pady=4
        )
        self.sing_lyrics_box.pack(fill="x")

        self.sg_act_row = tk.Frame(sf)
        self.sg_act_row.pack(fill="x", pady=(6, 4))

        self.sg_play_btn = RoundedButton(
            self.sg_act_row, text="Gerar e Cantar", command=self._start_sing_song, radius=10, padx=14, pady=6, font=FONTS["semibold"]
        )
        self.sg_play_btn.pack(side="left")

        self.sg_replay_btn = RoundedButton(
            self.sg_act_row, text="Tocar de novo", command=self._replay_last_song, radius=9, padx=11, pady=6, font=FONTS["small"]
        )
        self.sg_replay_btn.pack(side="left", padx=(8, 0))

        self.sg_save_btn = RoundedButton(
            self.sg_act_row, text="Salvar nos Sons", command=self._save_last_song_to_soundboard, radius=9, padx=11, pady=6, font=FONTS["small"]
        )
        self.sg_save_btn.pack(side="left", padx=(8, 0))

        self.sing_status_var = tk.StringVar(value="Aceita YouTube, Spotify, links diretos ou arquivos locais · '0' em Duração canta inteira.")
        self.sg_status_lbl = tk.Label(sf, textvariable=self.sing_status_var, font=FONTS["small"], anchor="w")
        self.sg_status_lbl.pack(fill="x", pady=(2, 0))

        self._sync_sing_mode_ui()

    def _build_tab_history(self):
        f = tk.Frame(self.tab_card.inner)
        self.tab_frames["history"] = f

        self.h_bar = tk.Frame(f)
        self.h_bar.pack(fill="x", pady=(0, 8))

        self.h_hint_lbl = tk.Label(self.h_bar, text="Clique em Tocar ou clique duplo em qualquer frase:", font=FONTS["small"])
        self.h_hint_lbl.pack(side="left")

        self.h_clear_btn = RoundedButton(
            self.h_bar, text="Limpar histórico", command=self._clear_history, radius=8, padx=10, pady=4, font=FONTS["small"]
        )
        self.h_clear_btn.pack(side="right")

        self.history_card = RoundedCard(f, radius=10, padx=6, pady=6)
        self.history_card.pack(fill="both", expand=True)

        self.history_scroll = ScrollableFrame(self.history_card.inner)
        self.history_scroll.pack(fill="both", expand=True)
        self._rebuild_history_list()

    def _build_tab_settings(self):
        f = tk.Frame(self.tab_card.inner)
        self.tab_frames["settings"] = f

        self.settings_scroll = ScrollableFrame(f)
        self.settings_scroll.pack(fill="both", expand=True)
        sf = self.settings_scroll.inner

        self.st_sec1_lbl = tk.Label(sf, text="DISPOSITIVOS DE ÁUDIO", font=FONTS["section"])
        self.st_sec1_lbl.pack(anchor="w", pady=(0, 6))

        self.st_r1 = tk.Frame(sf)
        self.st_r1.pack(fill="x", pady=(0, 6))
        self.st_out_lbl = tk.Label(self.st_r1, text="Saída Discord (Cabo Virtual)", width=24, anchor="w", font=FONTS["regular"])
        self.st_out_lbl.pack(side="left")
        self.output_var = tk.StringVar()
        self.output_select = RoundedSelect(
            self.st_r1, values=[], variable=self.output_var, command=lambda _v: self._on_device_selected(), width=220, height=30, font=FONTS["regular"]
        )
        self.output_select.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.st_ref_btn = RoundedButton(
            self.st_r1, text="Atualizar", command=lambda: self._refresh_devices(initial=False), radius=8, padx=10, pady=4, font=FONTS["small"]
        )
        self.st_ref_btn.pack(side="right")

        self.st_r2 = tk.Frame(sf)
        self.st_r2.pack(fill="x", pady=(0, 6))
        self.st_mon_lbl = tk.Label(self.st_r2, text="Fones (Ouvir também)", width=24, anchor="w", font=FONTS["regular"])
        self.st_mon_lbl.pack(side="left")
        self.monitor_var = tk.StringVar()
        self.monitor_select = RoundedSelect(
            self.st_r2, values=[], variable=self.monitor_var, command=lambda _v: self._on_device_selected(), width=220, height=30, font=FONTS["regular"]
        )
        self.monitor_select.pack(side="left", fill="x", expand=True)

        self.st_r_in = tk.Frame(sf)
        self.st_r_in.pack(fill="x", pady=(0, 12))
        self.st_in_lbl = tk.Label(self.st_r_in, text="Microfone (Ditar → IA)", width=24, anchor="w", font=FONTS["regular"])
        self.st_in_lbl.pack(side="left")
        self.input_var = tk.StringVar()
        self.input_select = RoundedSelect(
            self.st_r_in, values=[], variable=self.input_var, command=lambda _v: self._save_current_config(), width=220, height=30, font=FONTS["regular"]
        )
        self.input_select.pack(side="left", fill="x", expand=True)

        # Rounded Sliders section
        self.st_sec2_lbl = tk.Label(sf, text="AJUSTES DA VOZ", font=FONTS["section"])
        self.st_sec2_lbl.pack(anchor="w", pady=(0, 5))

        self.st_sliders = tk.Frame(sf)
        self.st_sliders.pack(fill="x", pady=(0, 12))

        self.rate_var = tk.IntVar(value=self.config.get("rate", 5))
        self.rate_label_var = tk.StringVar()
        self.sl_c1 = tk.Frame(self.st_sliders)
        self.sl_c1.pack(side="left", fill="x", expand=True, padx=(0, 14))
        self.sl_l1 = tk.Label(self.sl_c1, textvariable=self.rate_label_var, font=FONTS["small"])
        self.sl_l1.pack(anchor="w")
        self.rate_slider = RoundedSlider(self.sl_c1, from_=-30, to=50, variable=self.rate_var, command=self._on_slider_change, height=22)
        self.rate_slider.pack(fill="x", pady=(2, 0))

        self.pitch_var = tk.IntVar(value=self.config.get("pitch", 0))
        self.pitch_label_var = tk.StringVar()
        self.sl_c2 = tk.Frame(self.st_sliders)
        self.sl_c2.pack(side="left", fill="x", expand=True, padx=(0, 14))
        self.sl_l2 = tk.Label(self.sl_c2, textvariable=self.pitch_label_var, font=FONTS["small"])
        self.sl_l2.pack(anchor="w")
        self.pitch_slider = RoundedSlider(self.sl_c2, from_=-15, to=15, variable=self.pitch_var, command=self._on_slider_change, height=22)
        self.pitch_slider.pack(fill="x", pady=(2, 0))

        self.volume_var = tk.IntVar(value=self.config.get("volume", 100))
        self.volume_label_var = tk.StringVar()
        self.sl_c3 = tk.Frame(self.st_sliders)
        self.sl_c3.pack(side="left", fill="x", expand=True)
        self.sl_l3 = tk.Label(self.sl_c3, textvariable=self.volume_label_var, font=FONTS["small"])
        self.sl_l3.pack(anchor="w")
        self.volume_slider = RoundedSlider(self.sl_c3, from_=20, to=150, variable=self.volume_var, command=self._on_slider_change, height=22)
        self.volume_slider.pack(fill="x", pady=(2, 0))

        self._update_slider_labels()

        # Transparent Theme Sliders (Blur intensity & Transparency Opacity)
        self.st_trans_row = tk.Frame(sf)
        self.st_trans_row.pack(fill="x", pady=(0, 10))

        self.blur_var = tk.IntVar(value=self.transparent_blur)
        self.blur_label_var = tk.StringVar()
        self.tr_c1 = tk.Frame(self.st_trans_row)
        self.tr_c1.pack(side="left", fill="x", expand=True, padx=(0, 14))
        self.tr_l1 = tk.Label(self.tr_c1, textvariable=self.blur_label_var, font=FONTS["small"])
        self.tr_l1.pack(anchor="w")
        self.blur_slider = RoundedSlider(
            self.tr_c1, from_=0, to=100, variable=self.blur_var, command=self._on_transparent_slider_change, height=22
        )
        self.blur_slider.pack(fill="x", pady=(2, 0))

        self.opacity_var = tk.IntVar(value=self.transparent_opacity)
        self.opacity_label_var = tk.StringVar()
        self.tr_c2 = tk.Frame(self.st_trans_row)
        self.tr_c2.pack(side="left", fill="x", expand=True)
        self.tr_l2 = tk.Label(self.tr_c2, textvariable=self.opacity_label_var, font=FONTS["small"])
        self.tr_l2.pack(anchor="w")
        self.opacity_slider = RoundedSlider(
            self.tr_c2, from_=5, to=95, variable=self.opacity_var, command=self._on_transparent_slider_change, height=22
        )
        self.opacity_slider.pack(fill="x", pady=(2, 0))

        self._update_transparent_labels()

        # Preferences, Hotkeys & APIs
        self.st_sec3_lbl = tk.Label(sf, text="PREFERÊNCIAS, ATALHOS E APIS", font=FONTS["section"])
        self.st_sec3_lbl.pack(anchor="w", pady=(0, 6))

        self.st_r3 = tk.Frame(sf)
        self.st_r3.pack(fill="x", pady=(0, 8))

        self.slang_var = tk.BooleanVar(value=self.config.get("slang_enabled", True))
        self.slang_chk = ttk.Checkbutton(self.st_r3, text="Gírias PT-BR", variable=self.slang_var, command=self._save_current_config)
        self.slang_chk.pack(side="left")

        self.st_slang_btn = RoundedButton(
            self.st_r3, text="Dicionário", command=self.open_slang_editor, radius=8, padx=9, pady=3, font=FONTS["small"]
        )
        self.st_slang_btn.pack(side="left", padx=(6, 14))

        self.fallback_var = tk.BooleanVar(value=self.config.get("offline_fallback", True))
        self.fallback_chk = ttk.Checkbutton(self.st_r3, text="Fallback offline", variable=self.fallback_var, command=self._save_current_config)
        self.fallback_chk.pack(side="left", padx=(0, 14))

        self.stt_auto_silence_var = tk.BooleanVar(value=self.config.get("stt_auto_silence", True))
        self.stt_silence_chk = ttk.Checkbutton(
            self.st_r3, text="Ditar: envio por silêncio", variable=self.stt_auto_silence_var, command=self._save_current_config
        )
        self.stt_silence_chk.pack(side="left")

        # Aligned responsive 2x2 hotkey grid
        self.st_hk_grid = tk.Frame(sf)
        self.st_hk_grid.pack(fill="x", pady=(0, 8))
        self.st_hk_grid.columnconfigure(1, weight=1)
        self.st_hk_grid.columnconfigure(3, weight=1)

        self.st_hk_lbl = tk.Label(self.st_hk_grid, text="Focar app:", anchor="w", font=FONTS["regular"])
        self.st_hk_lbl.grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 6))
        self.hotkey_var = tk.StringVar(value=self.config.get("global_hotkey", "Ctrl+Shift+Espaço"))
        self.focus_hotkey_btn = HotkeyRecorderButton(
            self.st_hk_grid,
            variable=self.hotkey_var,
            command=lambda _v: self._apply_global_hotkeys(save=True),
            on_record_start=self._pause_global_hotkeys,
            on_record_end=self._resume_global_hotkeys,
            width=145,
            height=28,
            font=FONTS["semibold_sm"],
        )
        self.focus_hotkey_btn.grid(row=0, column=1, sticky="ew", padx=(0, 16), pady=(0, 6))

        self.st_rad_lbl = tk.Label(self.st_hk_grid, text="Menu Radial (jogos):", anchor="w", font=FONTS["regular"])
        self.st_rad_lbl.grid(row=0, column=2, sticky="w", padx=(0, 8), pady=(0, 6))
        self.radial_hotkey_var = tk.StringVar(value=self.config.get("radial_hotkey", "Alt+R"))
        self.radial_hotkey_btn = HotkeyRecorderButton(
            self.st_hk_grid,
            variable=self.radial_hotkey_var,
            command=lambda _v: self._apply_global_hotkeys(save=True),
            on_record_start=self._pause_global_hotkeys,
            on_record_end=self._resume_global_hotkeys,
            width=145,
            height=28,
            font=FONTS["semibold_sm"],
        )
        self.radial_hotkey_btn.grid(row=0, column=3, sticky="ew", pady=(0, 6))

        self.st_dic_lbl = tk.Label(self.st_hk_grid, text="Ditar (Mic):", anchor="w", font=FONTS["regular"])
        self.st_dic_lbl.grid(row=1, column=0, sticky="w", padx=(0, 8))
        self.dictate_hotkey_var = tk.StringVar(value=self.config.get("dictate_hotkey", "Ctrl+M"))
        self.dictate_hotkey_btn = HotkeyRecorderButton(
            self.st_hk_grid,
            variable=self.dictate_hotkey_var,
            command=lambda _v: self._apply_global_hotkeys(save=True),
            on_record_start=self._pause_global_hotkeys,
            on_record_end=self._resume_global_hotkeys,
            width=145,
            height=28,
            font=FONTS["semibold_sm"],
        )
        self.dictate_hotkey_btn.grid(row=1, column=1, sticky="ew", padx=(0, 16))

        self.st_stp_lbl = tk.Label(self.st_hk_grid, text="Parar tudo:", anchor="w", font=FONTS["regular"])
        self.st_stp_lbl.grid(row=1, column=2, sticky="w", padx=(0, 8))
        self.stop_hotkey_var = tk.StringVar(value=self.config.get("stop_hotkey", "Esc"))
        self.stop_hotkey_btn = HotkeyRecorderButton(
            self.st_hk_grid,
            variable=self.stop_hotkey_var,
            command=lambda _v: self._apply_global_hotkeys(save=True),
            on_record_start=self._pause_global_hotkeys,
            on_record_end=self._resume_global_hotkeys,
            width=145,
            height=28,
            font=FONTS["semibold_sm"],
        )
        self.stop_hotkey_btn.grid(row=1, column=3, sticky="ew")

        self.st_qo_lbl = tk.Label(self.st_hk_grid, text="Caixa Rápida (jogos):", anchor="w", font=FONTS["regular"])
        self.st_qo_lbl.grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(6, 0))
        self.quick_overlay_hotkey_var = tk.StringVar(value=self.config.get("quick_overlay_hotkey", "Alt+T"))
        self.quick_overlay_hotkey_btn = HotkeyRecorderButton(
            self.st_hk_grid,
            variable=self.quick_overlay_hotkey_var,
            command=lambda _v: self._apply_global_hotkeys(save=True),
            on_record_start=self._pause_global_hotkeys,
            on_record_end=self._resume_global_hotkeys,
            width=145,
            height=28,
            font=FONTS["semibold_sm"],
        )
        self.quick_overlay_hotkey_btn.grid(row=2, column=1, sticky="ew", padx=(0, 16), pady=(6, 0))

        self.quick_overlay_auto_hide_var = tk.BooleanVar(value=bool(self.config.get("quick_overlay_auto_hide", True)))
        self.quick_overlay_auto_hide_chk = ttk.Checkbutton(
            self.st_hk_grid,
            text="Fechar caixa rápida ao enviar (Enter)",
            variable=self.quick_overlay_auto_hide_var,
            command=self._on_quick_overlay_auto_hide_change,
        )
        self.quick_overlay_auto_hide_chk.grid(row=2, column=2, columnspan=2, sticky="w", pady=(6, 0))

        self.st_r4 = tk.Frame(sf)
        self.st_r4.pack(fill="x", pady=(0, 4))

        self.st_radial_test_btn = RoundedButton(
            self.st_r4, text="Abrir Menu Radial", command=self._toggle_radial_overlay, radius=8, padx=11, pady=4, font=FONTS["semibold_sm"]
        )
        self.st_radial_test_btn.pack(side="left")

        self.st_qo_test_btn = RoundedButton(
            self.st_r4, text="Caixa Rápida", command=self._toggle_quick_speak_overlay, radius=8, padx=11, pady=4, font=FONTS["semibold_sm"]
        )
        self.st_qo_test_btn.pack(side="left", padx=(6, 0))

        self.st_help_btn = RoundedButton(
            self.st_r4, text="Guia Discord", command=self.show_discord_help, radius=8, padx=10, pady=4, font=FONTS["small"]
        )
        self.st_help_btn.pack(side="right", padx=(6, 0))

        self.st_api_btn = RoundedButton(
            self.st_r4, text="APIs (OpenAI / ElevenLabs)", command=self.open_api_settings, radius=8, padx=11, pady=4, font=FONTS["semibold_sm"]
        )
        self.st_api_btn.pack(side="right")

    # =========================================================================
    # LIVE THEMING (Escuro / Claro / Midnight / Transparent)
    # =========================================================================
    def _open_theme_menu(self):
        if self._theme_popup and self._theme_popup.winfo_exists():
            self._close_theme_menu()
            return
        if time.perf_counter() < self._theme_suppress_reopen_until:
            self._theme_suppress_reopen_until = 0.0
            return

        t = self.theme
        popup_bg = t["surface"] if t.get("is_glass") == "1" else t["bg"]
        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=popup_bg)
        self._theme_popup = popup

        card = RoundedCard(popup, radius=12, padx=6, pady=6, parent_bg=popup_bg, surface_bg=t["surface"], border_color=t["border"])
        card.pack(fill="both", expand=True)

        for tid in THEME_ORDER:
            th = THEMES[tid]
            is_cur = tid == self.theme_id
            mark = "✓  " if is_cur else ""
            ic = get_icon(
                f"theme_{tid}",
                size=14,
                accent=t["accent"],
                fg=t["text"],
                muted=t["muted"],
                cutout=t["accent_soft"] if is_cur else t["surface"],
            )
            btn = RoundedButton(
                card.inner,
                text=f"{mark}{th['label']}",
                command=lambda chosen=tid: (self._close_theme_menu(), self.apply_theme(chosen, save=True)),
                radius=8,
                padx=12,
                pady=6,
                font=FONTS["semibold"] if is_cur else FONTS["regular"],
                parent_bg=t["surface"],
                bg=t["accent_soft"] if is_cur else t["surface"],
                hover_bg=t["hover"],
                fg=t["accent"] if is_cur else t["text"],
                min_width=144,
                anchor_text="w",
                icon=ic,
            )
            btn.pack(fill="x", pady=1)

        # Quick Blur & Opacity sliders right inside the Theme Menu ONLY when Transparent is active
        if self.theme_id == "glass":
            sep = tk.Frame(card.inner, height=1, bg=t["border"])
            sep.pack(fill="x", pady=(6, 6))

            tk.Label(card.inner, text="TRANSPARENT (BLUR & OPACIDADE)", bg=t["surface"], fg=t["muted"], font=FONTS["section"], anchor="w").pack(
                fill="x", padx=4, pady=(0, 3)
            )

            m_blur_lbl = tk.Label(card.inner, textvariable=self.blur_label_var, bg=t["surface"], fg=t["text"], font=FONTS["small"], anchor="w")
            m_blur_lbl.pack(fill="x", padx=4)
            RoundedSlider(
                card.inner,
                from_=0,
                to=100,
                variable=self.blur_var,
                command=self._on_transparent_slider_change,
                width=164,
                height=20,
                parent_bg=t["surface"],
                track_bg=t["surface_alt"],
                accent=t["accent"],
            ).pack(fill="x", padx=2, pady=(1, 5))

            m_op_lbl = tk.Label(card.inner, textvariable=self.opacity_label_var, bg=t["surface"], fg=t["text"], font=FONTS["small"], anchor="w")
            m_op_lbl.pack(fill="x", padx=4)
            RoundedSlider(
                card.inner,
                from_=5,
                to=95,
                variable=self.opacity_var,
                command=self._on_transparent_slider_change,
                width=164,
                height=20,
                parent_bg=t["surface"],
                track_bg=t["surface_alt"],
                accent=t["accent"],
            ).pack(fill="x", padx=2, pady=(1, 2))

        bx = self.theme_btn.winfo_rootx() - 28
        by = self.theme_btn.winfo_rooty() + self.theme_btn.winfo_height() + 5
        popup.geometry(f"+{max(8, bx)}+{by}")
        apply_win32_window_chrome(popup, t, is_frameless=False, init_taskbar=False)
        animate_alpha(popup, 0.0, 1.0, duration_ms=110)
        popup.bind("<FocusOut>", lambda e: self._on_theme_popup_focus_out())
        popup.focus_set()

    def _on_theme_popup_focus_out(self):
        # Keep popup open while interacting with sliders inside it
        if self._theme_popup and self._theme_popup.winfo_exists():
            foc = self.root.focus_get()
            if foc is not None and str(foc).startswith(str(self._theme_popup)):
                return
        try:
            px, py = self.root.winfo_pointerxy()
            rx = self.theme_btn.winfo_rootx()
            ry = self.theme_btn.winfo_rooty()
            if rx <= px <= rx + self.theme_btn.winfo_width() and ry <= py <= ry + self.theme_btn.winfo_height():
                self._theme_suppress_reopen_until = time.perf_counter() + 0.30
        except Exception:
            pass
        self._close_theme_menu()

    def _close_theme_menu(self):
        if self._theme_popup and self._theme_popup.winfo_exists():
            self._theme_popup.destroy()
        self._theme_popup = None

    def apply_theme(self, theme_id: str, save: bool = True):
        self.theme_id = theme_id if theme_id in THEMES else "dark"
        self.theme = get_theme(self.theme_id)
        t = self.theme

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TCheckbutton", background=t["surface"], foreground=t["text"], font=FONTS["regular"])
        style.map("TCheckbutton", background=[("active", t["surface"])], foreground=[("active", t["text"])])
        style.configure(
            "Vertical.TScrollbar",
            background=t["border"],
            darkcolor=t["border"],
            lightcolor=t["border"],
            troughcolor=t["surface"],
            bordercolor=t["surface"],
            arrowcolor=t["muted"],
            relief="flat",
        )
        style.map("Vertical.TScrollbar", background=[("active", t["muted"]), ("pressed", t["accent"])])

        # Window & Titlebar
        self.root.configure(bg=t["bg"])
        self.main_frame.config(bg=t["bg"])
        self.content_stage.config(bg=t["bg"])
        self.content_shell.config(bg=t["bg"])
        for strip in self._edge_handles:
            strip.config(bg=t["bg"])

        self.titlebar.config(bg=t["titlebar"])
        self.tb_left.config(bg=t["titlebar"])
        self.tb_right.config(bg=t["titlebar"])
        self.tb_sep.config(bg=t["border"])
        self.tb_divider.config(bg=t["border"])

        def ic(name, size=15, acc=None, fg=None, cut=None):
            return get_icon(
                name,
                size=size,
                accent=acc or t["accent"],
                fg=fg or t["text"],
                muted=t["muted"],
                cutout=cut or t["surface"],
                danger=t["danger"],
            )

        tb_btn_bg = t["surface"] if t.get("is_glass") == "1" else t["titlebar"]

        self.logo_badge.set_icon(ic("mic", size=16, cut=t["accent_soft"]))
        self.logo_badge.config_colors(t["titlebar"], t["accent_soft"], t["accent_soft"], t["accent"])
        self.title_lbl.config(bg=t["titlebar"], fg=t["text"])
        self.vu_canvas.config(bg=t["titlebar"])
        self._apply_status_colors()

        self.btn_min.set_icon(ic("min", size=13, fg=t["muted"], cut=tb_btn_bg), ic("min", size=13, fg=t["text"], cut=t["hover"]))
        self.btn_min.config_colors(t["titlebar"], tb_btn_bg, t["hover"], t["muted"], t["text"])

        max_name = "restore" if self.is_maximized else "max"
        self.btn_max.set_icon(ic(max_name, size=13, fg=t["muted"], cut=tb_btn_bg), ic(max_name, size=13, fg=t["text"], cut=t["hover"]))
        self.btn_max.config_colors(t["titlebar"], tb_btn_bg, t["hover"], t["muted"], t["text"])

        self.btn_close.set_icon(ic("close", size=13, fg=t["muted"], cut=tb_btn_bg), ic("close", size=13, fg="#FFFFFF", cut=t["close_hover"]))
        self.btn_close.config_colors(t["titlebar"], tb_btn_bg, t["close_hover"], t["muted"], "#FFFFFF")

        self.theme_btn.set_icon(ic(f"theme_{self.theme_id}", size=14, cut=t["surface_alt"]), ic(f"theme_{self.theme_id}", size=14, cut=t["hover"]))
        self.theme_btn.set_text(f"{t['label']} ▾", resize=True)
        self.theme_btn.config_colors(t["titlebar"], t["surface_alt"], t["hover"], t["text"])
        self._refresh_header_pills()

        # Warning card
        self.warning_card.set_theme_colors(t["bg"], t["warning_bg"], t["warning"])
        self._warn_icon_ref = ic("warn", size=16, acc=t["warning"], cut=t["warning_bg"])
        self.warning_icon_lbl.config(bg=t["warning_bg"], image=self._warn_icon_ref)
        self.warning_label.config(bg=t["warning_bg"], fg=t["warning"])
        self.warning_btn.config_colors(t["warning_bg"], t["warning"], t["warning"], "#111827")

        # Voice Card
        self.full_body.config(bg=t["bg"])
        self.voice_card.set_theme_colors(t["bg"], t["surface"], t["border"])
        for f in (
            self.vc_top_row,
            self.vc_eng_col,
            self.vc_voice_col,
            self.vc_toggles,
            self.el_credits_bar,
            self.el_credits_bar_wrap,
            self.clone_tools_bar,
        ):
            f.config(bg=t["surface"])
        self.vc_eng_lbl.config(bg=t["surface"], fg=t["muted"])
        self.vc_voice_lbl.config(bg=t["surface"], fg=t["muted"])
        self.el_credits_canvas.config(bg=t["surface"])
        self.el_credits_pct_lbl.config(bg=t["surface"], fg=t["muted"])
        self.el_credits_ref_btn.set_icon(
            get_icon("refresh", size=12, fg=t["muted"], cutout=t["surface_alt"])
        )
        self.el_credits_ref_btn.config_colors(
            t["surface"], t["surface_alt"], t["hover"], t["muted"], border=t["border"]
        )
        self.el_clone_gpu_btn.set_icon(
            ic("mic", size=12, acc=t["accent"], fg=t["accent"], cut=t["accent_soft"]),
            ic("mic", size=12, acc=t["accent_fg"], fg=t["accent_fg"], cut=t["accent"]),
            resize=True,
        )
        self.el_clone_gpu_btn.config_colors(
            t["surface"], t["accent_soft"], t["accent"], t["accent"], t["accent_fg"]
        )
        self.clone_import_btn.set_icon(
            ic("upload", size=12, acc=t["accent"], fg=t["accent"], cut=t["accent_soft"]),
            ic("upload", size=12, acc=t["accent_fg"], fg=t["accent_fg"], cut=t["accent"]),
            resize=True,
        )
        self.clone_import_btn.config_colors(
            t["surface"], t["accent_soft"], t["accent"], t["accent"], t["accent_fg"]
        )
        self.clone_from_el_btn.set_icon(
            ic("mic", size=12, acc=t["accent"], fg=t["text"], cut=t["surface_alt"]),
            resize=True,
        )
        self.clone_from_el_btn.config_colors(
            t["surface"], t["surface_alt"], t["hover"], t["text"], border=t["border"]
        )
        self.clone_folder_btn.set_icon(
            ic("folder", size=12, fg=t["muted"], cut=t["surface_alt"]),
            ic("folder", size=12, fg=t["text"], cut=t["hover"]),
            resize=True,
        )
        self.clone_folder_btn.config_colors(
            t["surface"], t["surface_alt"], t["hover"], t["muted"], t["text"]
        )
        self.clone_refresh_btn.set_icon(
            get_icon("refresh", size=12, fg=t["muted"], cutout=t["surface_alt"])
        )
        self.clone_refresh_btn.config_colors(
            t["surface"], t["surface_alt"], t["hover"], t["muted"], border=t["border"]
        )
        self._render_elevenlabs_credits()
        self._render_clone_status_pill()
        self._refresh_voice_toggles()

        # Animated Tab Bar
        self.tab_bar_row.config(bg=t["bg"])
        icons_active = {
            tid: get_icon(tid, size=14, accent=t["accent_fg"], fg=t["accent_fg"], muted=t["accent_soft"], cutout=t["accent"])
            for tid in TAB_ORDER
        }
        icons_inactive = {
            tid: get_icon(tid, size=14, accent=t["accent"], fg=t["muted"], muted=t["muted"], cutout=t["surface"])
            for tid in TAB_ORDER
        }
        self.tab_bar.set_theme(t, icons_active, icons_inactive)

        self.active_dev_wrap.config(bg=t["bg"])
        self._dev_mic_ref = ic("mic", size=13, fg=t["muted"], cut=t["bg"])
        self.active_dev_icon.config(bg=t["bg"], image=self._dev_mic_ref)
        self.active_dev_lbl.config(bg=t["bg"], fg=t["muted"])
        self.tab_card.set_theme_colors(t["bg"], t["surface"], t["border"])

        sb_thumb = lerp_color(t["surface"], t["muted"], 0.42)
        sb_hover = lerp_color(t["surface"], t["muted"], 0.72)
        sb_track = lerp_color(t["surface"], t["border"], 0.45)
        self.phrases_scroll.set_theme(t["surface"], sb_thumb, sb_hover, t["accent"], sb_track)
        self.sounds_scroll.set_theme(t["surface"], sb_thumb, sb_hover, t["accent"], sb_track)
        self.sing_scroll.set_theme(t["surface"], sb_thumb, sb_hover, t["accent"], sb_track)
        self.settings_scroll.set_theme(t["surface"], sb_thumb, sb_hover, t["accent"], sb_track)
        for tf in self.tab_frames.values():
            tf.config(bg=t["surface"])
        for row in (
            self.q_bar,
            self.quick_grid_frame,
            self.s_bar,
            self.sfx_grid_frame,
            self.sg_file_row,
            self.sg_dir_row,
            self.sg_link_row,
            self.sg_mode_row,
            self.sg_mix_row,
            self.sg_v_col,
            self.sg_i_col,
            self.sing_lyrics_frame,
            self.sg_act_row,
            self.h_bar,
            self.st_r1,
            self.st_r2,
            self.st_r_in,
            self.st_sliders,
            self.sl_c1,
            self.sl_c2,
            self.sl_c3,
            self.st_trans_row,
            self.tr_c1,
            self.tr_c2,
            self.st_r3,
            self.st_hk_grid,
            self.st_r4,
        ):
            row.config(bg=t["surface"])

        for lbl in (
            self.q_hk_lbl,
            self.cache_lbl,
            self.s_vol_label,
            self.s_overlay_lbl,
            self.sg_sec_lbl,
            self.sg_start_lbl,
            self.sg_dur_lbl,
            self.sg_v_lbl,
            self.sg_i_lbl,
            self.sg_lyr_lbl,
            self.sg_status_lbl,
            self.h_hint_lbl,
            self.st_sec1_lbl,
            self.st_sec2_lbl,
            self.st_sec3_lbl,
            self.sl_l1,
            self.sl_l2,
            self.sl_l3,
            self.tr_l1,
            self.tr_l2,
        ):
            lbl.config(bg=t["surface"], fg=t["muted"])

        for lbl in (self.sg_file_lbl, self.sg_dir_lbl, self.sg_link_lbl, self.sg_mode_lbl, self.st_out_lbl, self.st_mon_lbl, self.st_in_lbl, self.st_hk_lbl, self.st_rad_lbl, self.st_dic_lbl, self.st_stp_lbl, self.st_qo_lbl):
            lbl.config(bg=t["surface"], fg=t["text"])

        # Theme all RoundedSelect widgets
        for sel in (
            self.engine_select,
            self.voice_select,
            self.quick_hotkey_select,
            self.sing_mode_select,
            self.output_select,
            self.monitor_select,
            self.input_select,
        ):
            sel.set_theme_colors(
                t["surface"], t["surface_alt"], t["hover"], t["surface"], t["border"], t["accent"], t["accent_soft"], t["text"], t["muted"]
            )

        for hk_btn in (self.focus_hotkey_btn, self.radial_hotkey_btn, self.dictate_hotkey_btn, self.stop_hotkey_btn, self.quick_overlay_hotkey_btn):
            hk_btn.set_theme_colors(
                t["surface"], t["surface_alt"], t["hover"], t["border"], t["accent"], t["accent_soft"], t["text"], t["muted"]
            )

        # Theme all RoundedSlider widgets
        for sl in (self.sfx_vol_slider, self.sing_vocal_slider, self.sing_inst_slider, self.rate_slider, self.pitch_slider, self.volume_slider, self.blur_slider, self.opacity_slider):
            sl.set_theme_colors(t["surface"], t["surface_alt"], t["accent"], "#FFFFFF")

        # Secondary rounded buttons
        for btn in (
            self.q_clear_cache_btn,
            self.s_refresh_btn,
            self.s_folder_btn,
            self.sg_file_btn,
            self.sg_dir_btn,
            self.sg_file_clr_btn,
            self.sg_dir_clr_btn,
            self.sg_link_clr_btn,
            self.sg_replay_btn,
            self.sg_save_btn,
            self.h_clear_btn,
            self.st_ref_btn,
            self.st_slang_btn,
            self.st_help_btn,
            self.clear_btn,
        ):
            btn.config_colors(t["surface"], t["surface_alt"], t["hover"], t["muted"], t["text"])

        self.sg_file_btn.set_icon(ic("upload", size=13, acc=t["accent"], fg=t["text"], cut=t["surface_alt"]), resize=True)
        self.sg_dir_btn.set_icon(ic("folder", size=13, fg=t["text"], cut=t["surface_alt"]), resize=True)
        self.sg_play_btn.set_icon(ic("sing", size=14, acc=t["accent_fg"], fg=t["accent_fg"], cut=t["accent"]), resize=True)
        self.sg_play_btn.config_colors(t["surface"], t["accent"], t["accent_hover"], t["accent_fg"])
        for ent in (self.sing_file_entry, self.sing_dir_entry, self.sing_link_entry, self.sing_start_entry, self.sing_dur_entry):
            ent.config(bg=t["surface_alt"], fg=t["text"], insertbackground=t["accent"])
        self.sing_lyrics_box.config(bg=t["surface_alt"], fg=t["text"], insertbackground=t["accent"])

        self.q_clear_cache_btn.set_icon(ic("trash", size=13, fg=t["muted"], cut=t["surface_alt"]), resize=True)
        self.s_refresh_btn.set_icon(ic("refresh", size=14, fg=t["muted"], cut=t["surface_alt"]), ic("refresh", size=14, fg=t["text"], cut=t["hover"]))
        self.s_folder_btn.set_icon(ic("folder", size=14, fg=t["muted"], cut=t["surface_alt"]), ic("folder", size=14, fg=t["text"], cut=t["hover"]), resize=True)
        self.st_ref_btn.set_icon(ic("refresh", size=13, fg=t["muted"], cut=t["surface_alt"]), resize=True)
        self.st_slang_btn.set_icon(ic("edit", size=13, fg=t["muted"], cut=t["surface_alt"]), resize=True)
        self.st_help_btn.set_icon(ic("help", size=14, fg=t["muted"], cut=t["surface_alt"]), ic("help", size=14, fg=t["text"], cut=t["hover"]), resize=True)

        # Accent soft buttons
        for btn in (self.q_edit_btn, self.s_add_btn, self.st_api_btn, self.st_radial_test_btn, self.st_qo_test_btn):
            btn.config_colors(t["surface"], t["accent_soft"], t["accent"], t["accent"], t["accent_fg"])

        self.q_edit_btn.set_icon(ic("edit", size=13, fg=t["accent"], cut=t["accent_soft"]), ic("edit", size=13, acc=t["accent_fg"], fg=t["accent_fg"], cut=t["accent"]), resize=True)
        self.s_add_btn.set_icon(ic("plus", size=13, acc=t["accent"]), ic("plus", size=13, acc=t["accent_fg"]), resize=True)
        self._refresh_sfx_delete_btn()
        self.st_api_btn.set_icon(ic("key", size=14, fg=t["accent"], cut=t["accent_soft"]), ic("key", size=14, acc=t["accent_fg"], fg=t["accent_fg"], cut=t["accent"]), resize=True)
        self.st_radial_test_btn.set_icon(ic("phrases", size=14, acc=t["accent"], fg=t["accent"], cut=t["accent_soft"]), ic("phrases", size=14, acc=t["accent_fg"], fg=t["accent_fg"], cut=t["accent"]), resize=True)
        self.st_qo_test_btn.set_icon(ic("speak", size=14, acc=t["accent"], fg=t["accent"], cut=t["accent_soft"]), ic("speak", size=14, acc=t["accent_fg"], fg=t["accent_fg"], cut=t["accent"]), resize=True)

        self.history_card.set_theme_colors(t["surface"], t["surface_alt"], t["border"])
        self.history_scroll.set_theme(
            t["surface_alt"],
            lerp_color(t["surface_alt"], t["muted"], 0.42),
            lerp_color(t["surface_alt"], t["muted"], 0.72),
            t["accent"],
            lerp_color(t["surface_alt"], t["border"], 0.45),
        )
        self._rebuild_history_list()

        # Composer Card
        self.composer_outer.config(bg=t["bg"])
        self.composer_card.set_theme_colors(t["bg"], t["surface"], t["border"])
        self.text_box.config(bg=t["surface"], fg=t["text"], insertbackground=t["accent"])
        self.composer_actions.config(bg=t["surface"])
        self.speak_btn.set_icon(ic("speak", size=15, acc=t["accent_fg"], fg=t["accent_fg"], cut=t["accent"]), resize=True)
        self.speak_btn.config_colors(t["surface"], t["accent"], t["accent_hover"], t["accent_fg"])
        self._refresh_dictate_btn()
        self.stop_btn.set_icon(
            ic("stop", size=13, acc=t["danger"], fg=t["danger"], cut=t["danger_soft"]),
            ic("stop", size=13, acc="#FFFFFF", fg="#FFFFFF", cut=t["danger"]),
            resize=True,
        )
        self.stop_btn.config_colors(t["surface"], t["danger_soft"], t["danger"], t["danger"], "#FFFFFF")
        self.hint_label.config(bg=t["surface"], fg=t["muted"])
        self.resize_grip.config(bg=t["bg"], fg=t["muted"])

        # Re-theme dynamic grids
        self._rebuild_quick_phrases()
        self._refresh_soundboard()
        self._sync_transparent_controls_visibility()

        # Sync Windows 11 DWM border, dark mode, and synchronized glass backdrop stack
        apply_win32_window_chrome(
            self.root,
            t,
            is_frameless=True,
            init_taskbar=False,
            blur_pct=self.transparent_blur,
            opacity_pct=self.transparent_opacity,
        )
        self._refresh_backdrop_stack()
        self.radial_overlay.refresh_style()
        self.quick_speak_overlay.refresh_style()

        if save:
            self.config["theme"] = self.theme_id
            self.config["transparent_blur"] = self.transparent_blur
            self.config["transparent_opacity"] = self.transparent_opacity
            save_config(self.config)

    def _sync_transparent_controls_visibility(self):
        """Show Blur & Opacity sliders in Ajustes ONLY when the Transparent theme is selected."""
        if self.theme_id == "glass":
            if not self.st_trans_row.winfo_manager():
                self.st_trans_row.pack(fill="x", pady=(0, 10), before=self.st_sec3_lbl)
        else:
            self.st_trans_row.pack_forget()

    def _refresh_dictate_btn(self):
        t = self.theme
        if self.is_dictating:
            self.dictate_btn.set_icon(
                get_icon("stop", size=13, accent="#FFFFFF", fg="#FFFFFF", cutout=t["danger"], danger="#FFFFFF"),
                resize=False,
            )
            self.dictate_btn.set_text("Parar mic", resize=True)
            self.dictate_btn.config_colors(t["surface"], t["danger"], t["danger_hover"], "#FFFFFF")
        else:
            self.dictate_btn.set_icon(
                get_icon("mic", size=14, accent=t["accent"], fg=t["text"], cutout=t["surface_alt"]),
                get_icon("mic", size=14, accent=t["accent"], fg=t["text"], cutout=t["hover"]),
                resize=False,
            )
            self.dictate_btn.set_text("Ditar (Mic)", resize=True)
            self.dictate_btn.config_colors(t["surface"], t["surface_alt"], t["hover"], t["text"])

    def _apply_status_colors(self):
        t = self.theme
        kind = self._status_kind
        if kind == "success":
            bg, fg = t["success_soft"], t["success"]
        elif kind == "accent":
            bg, fg = t["accent_soft"], t["accent"]
        elif kind == "warning":
            bg, fg = t["warning_bg"], t["warning"]
        elif kind == "danger":
            bg, fg = t["danger_soft"], t["danger"]
        else:
            bg, fg = t["surface_alt"], t["muted"]
        self.status_pill.update_status(self._status_text, t["titlebar"], bg, fg, pulsing=self._status_pulsing)

    def _refresh_header_pills(self):
        t = self.theme
        tb_btn_bg = t["surface"] if t.get("is_glass") == "1" else t["titlebar"]
        pinned = bool(self.config.get("always_on_top", False))
        self.topmost_btn.set_icon(
            get_icon("pin", size=14, accent=t["accent"] if pinned else t["muted"], fg=t["text"] if pinned else t["muted"], cutout=t["accent_soft"] if pinned else tb_btn_bg),
            get_icon("pin", size=14, accent=t["accent"], fg=t["text"], cutout=t["hover"]),
        )
        self.topmost_btn.config_colors(
            t["titlebar"],
            t["accent_soft"] if pinned else tb_btn_bg,
            t["hover"],
            t["accent"] if pinned else t["muted"],
            t["accent"] if pinned else t["text"],
        )
        comp_icon = "expand" if self.is_compact else "compact"
        self.compact_btn.set_icon(
            get_icon(comp_icon, size=14, accent=t["accent"], fg=t["accent"] if self.is_compact else t["muted"], cutout=t["accent_soft"] if self.is_compact else tb_btn_bg),
            get_icon(comp_icon, size=14, accent=t["accent"], fg=t["text"], cutout=t["hover"]),
        )
        self.compact_btn.config_colors(
            t["titlebar"],
            t["accent_soft"] if self.is_compact else tb_btn_bg,
            t["hover"],
            t["accent"] if self.is_compact else t["muted"],
            t["accent"] if self.is_compact else t["text"],
        )

    def _refresh_voice_toggles(self):
        t = self.theme
        mon = bool(self.monitor_enabled.get())
        self.monitor_pill.set_icon(
            get_icon("headphones", size=14, accent=t["accent"] if mon else t["muted"], fg=t["text"] if mon else t["muted"], cutout=t["surface"]),
            resize=True,
        )
        self.monitor_pill.config_colors(
            t["surface"],
            t["accent_soft"] if mon else t["surface_alt"],
            t["hover"],
            t["accent"] if mon else t["muted"],
            t["accent"] if mon else t["text"],
        )
        intr = bool(self.interrupt_var.get())
        self.interrupt_pill.set_icon(
            get_icon("cut", size=14, accent=t["accent"] if intr else t["muted"], fg=t["text"] if intr else t["muted"], cutout=t["surface"]),
            resize=True,
        )
        self.interrupt_pill.config_colors(
            t["surface"],
            t["accent_soft"] if intr else t["surface_alt"],
            t["hover"],
            t["accent"] if intr else t["muted"],
            t["accent"] if intr else t["text"],
        )

    def _set_composer_focus(self, focused: bool):
        t = self.theme
        self.composer_card.animate_border(t["accent"] if focused else t["border"], duration_ms=170)

    # =========================================================================
    # ANIMATED TAB SWITCHING (Sliding pill + subtle content glide)
    # =========================================================================
    def _select_tab(self, tab_id: str, animate: bool = True):
        old_idx = TAB_ORDER.index(self.active_tab) if self.active_tab in TAB_ORDER else 0
        new_idx = TAB_ORDER.index(tab_id) if tab_id in TAB_ORDER else 0
        self.active_tab = tab_id
        self.tab_bar.set_active(tab_id, animate=animate)

        if self._tab_anim_id:
            try:
                self.root.after_cancel(self._tab_anim_id)
            except Exception:
                pass
            self._tab_anim_id = None

        for tid, frame in self.tab_frames.items():
            frame.pack_forget()
            frame.place_forget()

        target = self.tab_frames[tab_id]
        if not animate or old_idx == new_idx:
            target.pack(fill="both", expand=True)
            return

        # Subtle directional slide-in animation (18px -> 0px over 140ms)
        direction = 1 if new_idx > old_idx else -1
        start_x = 18 * direction
        t0 = time.perf_counter()
        dur = 0.14
        target.place(x=start_x, y=0, relwidth=1.0, relheight=1.0)

        def _step():
            if not target.winfo_exists() or self.active_tab != tab_id:
                return
            p = min(1.0, (time.perf_counter() - t0) / dur)
            cur_x = int(round(start_x * (1.0 - ease_out_cubic(p))))
            if p < 1.0:
                target.place_configure(x=cur_x)
                self._tab_anim_id = self.root.after(14, _step)
            else:
                self._tab_anim_id = None
                target.place_forget()
                target.pack(fill="both", expand=True)

        _step()

    # =========================================================================
    # RESPONSIVE MARGINS & SYNCHRONIZED MULTI-PASS GLASS BACKDROP
    # =========================================================================
    def _get_min_window_size(self):
        try:
            tb_min = self.tb_left.winfo_reqwidth() + self.tb_right.winfo_reqwidth() + 26
        except Exception:
            tb_min = 714
        if self.is_compact:
            return max(720, tb_min), 198
        return max(750, tb_min), 590

    def _update_tab_bar_badge_visibility(self, event=None):
        try:
            avail_w = event.width if event is not None else self.tab_bar_row.winfo_width()
            if avail_w <= 1:
                return
            need_w = self.tab_bar.winfo_reqwidth() + self.active_dev_wrap.winfo_reqwidth() + 20
            if avail_w >= need_w:
                if not self.active_dev_wrap.winfo_manager():
                    self.active_dev_wrap.pack(side="right", padx=(8, 4))
            elif self.active_dev_wrap.winfo_manager():
                self.active_dev_wrap.pack_forget()
        except Exception:
            pass

    def _update_phrases_bar_visibility(self, event=None):
        try:
            avail_w = event.width if event is not None else self.q_bar.winfo_width()
            if avail_w <= 1:
                return
            need_w = (
                self.q_hk_lbl.winfo_reqwidth()
                + self.quick_hotkey_select.winfo_reqwidth()
                + self.cache_lbl.winfo_reqwidth()
                + self.q_edit_btn.winfo_reqwidth()
                + self.q_clear_cache_btn.winfo_reqwidth()
                + 40
            )
            if avail_w >= need_w:
                if not self.cache_lbl.winfo_manager():
                    self.cache_lbl.pack(side="left", after=self.quick_hotkey_select)
            elif self.cache_lbl.winfo_manager():
                self.cache_lbl.pack_forget()
        except Exception:
            pass

    def _update_sounds_bar_visibility(self, event=None):
        try:
            avail_w = event.width if event is not None else self.s_bar.winfo_width()
            if avail_w <= 1:
                return
            need_w = (
                self.s_vol_label.winfo_reqwidth()
                + self.sfx_vol_slider.winfo_reqwidth()
                + self.s_overlay_lbl.winfo_reqwidth()
                + self.s_add_btn.winfo_reqwidth()
                + self.s_del_btn.winfo_reqwidth()
                + self.s_folder_btn.winfo_reqwidth()
                + self.s_refresh_btn.winfo_reqwidth()
                + 50
            )
            if avail_w >= need_w:
                if not self.s_overlay_lbl.winfo_manager():
                    self.s_overlay_lbl.pack(side="left", after=self.sfx_vol_slider)
            elif self.s_overlay_lbl.winfo_manager():
                self.s_overlay_lbl.pack_forget()
        except Exception:
            pass

    def _on_phrases_scroll_configure(self, event):
        w = event.width
        if w < 100:
            return
        new_cols = 5 if w >= 690 else (4 if w >= 530 else 3)
        if new_cols != self._phrases_cols:
            self._phrases_cols = new_cols
            self._rebuild_quick_phrases()

    def _on_sounds_scroll_configure(self, event):
        w = event.width
        if w < 100:
            return
        new_cols = 5 if w >= 770 else (4 if w >= 580 else 3)
        if new_cols != self._sounds_cols:
            self._sounds_cols = new_cols
        self._layout_sfx_tiles(animate=False)

    def _refresh_all_responsive_bars(self):
        self._update_composer_hint_visibility()
        self._update_tab_bar_badge_visibility()
        self._update_phrases_bar_visibility()
        self._update_sounds_bar_visibility()
        self._layout_sfx_tiles(animate=False)

    def _update_composer_hint_visibility(self, event=None):
        if self.is_compact:
            if self.hint_label.winfo_manager():
                self.hint_label.pack_forget()
            return
        try:
            avail_w = event.width if event is not None else self.composer_actions.winfo_width()
            if avail_w <= 1:
                return
            btns_w = sum(w.winfo_reqwidth() for w in (self.speak_btn, self.dictate_btn, self.stop_btn, self.clear_btn)) + 44
            need_w = btns_w + self.hint_label.winfo_reqwidth()
            if avail_w >= need_w:
                if not self.hint_label.winfo_manager():
                    self.hint_label.pack(side="right", padx=(0, 10))
            else:
                if self.hint_label.winfo_manager():
                    self.hint_label.pack_forget()
        except Exception:
            pass

    def _update_responsive_margins(self, event=None):
        """Limit container width to MAX_CONTENT_WIDTH using centered place() so containers glide smoothly."""
        stage_w = event.width if event is not None else self.content_stage.winfo_width()
        if stage_w <= 1:
            stage_w = self.full_size[0]
        if self.is_compact:
            target_w = max(200, stage_w - 32)
        else:
            target_w = max(200, min(MAX_CONTENT_WIDTH, stage_w - 32))
        self._last_margin_px = max(16, (stage_w - target_w) // 2)
        if target_w != self._last_content_w:
            self._last_content_w = target_w
            self.content_shell.place_configure(width=target_w)

    def _ensure_backdrop_stack(self):
        if self.backdrop_win is not None and self.backdrop_win.winfo_exists():
            return

        def _make_layer():
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.geometry("1x1+-32000+-32000")
            win.configure(bg="#000000")
            return win

        self.backdrop_win = _make_layer()
        self._blur_layers = [_make_layer(), _make_layer(), _make_layer()]

        # Backdrop catches 100% of clicks on transparent background/titlebar/margins (0% click-through!)
        self.backdrop_win.bind("<Motion>", self._on_backdrop_motion)
        self.backdrop_win.bind("<ButtonPress-1>", self._on_backdrop_press)
        self.backdrop_win.bind("<B1-Motion>", self._on_backdrop_drag)
        self.backdrop_win.bind("<ButtonRelease-1>", self._on_backdrop_release)
        self.backdrop_win.bind("<Double-Button-1>", self._on_backdrop_dblclick)

    def _backdrop_hit_edge(self, x: int, y: int) -> str:
        if self.is_maximized or self.backdrop_win is None:
            return ""
        w = self.backdrop_win.winfo_width()
        h = self.backdrop_win.winfo_height()
        edge = 7
        vert = "n" if y <= edge else ("s" if y >= h - edge else "")
        horiz = "w" if x <= edge else ("e" if x >= w - edge else "")
        return vert + horiz

    def _on_backdrop_motion(self, event):
        if self.backdrop_win is None:
            return
        d = self._backdrop_hit_edge(event.x, event.y)
        cursor_map = {
            "n": "size_ns",
            "s": "size_ns",
            "w": "size_we",
            "e": "size_we",
            "nw": "size_nw_se",
            "se": "size_nw_se",
            "ne": "size_ne_sw",
            "sw": "size_ne_sw",
        }
        cur = cursor_map.get(d, "arrow")
        if self.backdrop_win.cget("cursor") != cur:
            self.backdrop_win.configure(cursor=cur)

    def _on_backdrop_press(self, event):
        self._sync_backdrop()
        d = self._backdrop_hit_edge(event.x, event.y)
        if d:
            self._backdrop_drag_mode = d
            self._start_edge_resize(d)
        elif event.y <= 46:
            self._backdrop_drag_mode = "move"
            self._start_move(event)
        else:
            self._backdrop_drag_mode = None

    def _on_backdrop_drag(self, event):
        mode = self._backdrop_drag_mode
        if not mode:
            return
        if mode == "move":
            self._do_move(event)
        else:
            self._do_edge_resize(mode)

    def _on_backdrop_release(self, event):
        mode = self._backdrop_drag_mode
        self._backdrop_drag_mode = None
        if mode == "move":
            self._end_move(event)
        elif mode:
            self._end_edge_resize()

    def _on_backdrop_dblclick(self, event):
        if event.y <= 46:
            self.toggle_maximize()

    def _hide_all_backdrops(self):
        for w in ([self.backdrop_win] + list(self._blur_layers)):
            if w is not None:
                try:
                    if w.winfo_exists():
                        w.withdraw()
                except Exception:
                    pass

    def _refresh_backdrop_stack(self):
        if self.theme_id != "glass":
            self._hide_all_backdrops()
            self._active_backdrops = []
            return

        self._ensure_backdrop_stack()
        self._active_backdrops = apply_backdrop_stack(
            self.backdrop_win,
            self._blur_layers,
            blur_pct=self.transparent_blur,
            opacity_pct=self.transparent_opacity,
            border_hex=self.theme["border"],
        )
        topmost = bool(self.root.attributes("-topmost"))
        for w in self._active_backdrops:
            try:
                w.attributes("-topmost", topmost)
            except Exception:
                pass
        if self.root.state() == "normal":
            self._sync_backdrop()
        else:
            self._hide_all_backdrops()

    def _sync_backdrop(self, x=None, y=None, w=None, h=None, exact_outer: bool = False):
        if self.theme_id != "glass" or not self._active_backdrops:
            return
        try:
            if self.root.state() != "normal":
                return
        except Exception:
            return
        if not exact_outer or x is None:
            x, y, w, h = get_window_rect(self.root)
        sync_backdrop_stack(self._active_backdrops, self.root, x, y, w, h)

    def _on_root_map(self, event):
        if event.widget is self.root and self.theme_id == "glass":
            self.root.after(10, self._sync_backdrop)

    def _on_root_unmap(self, event):
        if event.widget is self.root and self.theme_id == "glass":
            self._hide_all_backdrops()

    def _on_root_focus_in(self, event):
        if event.widget is self.root and self.theme_id == "glass":
            self._sync_backdrop()

    # =========================================================================
    # FRAMELESS MOVE + 8-EDGE/CORNER RESIZING (64-bit Win32 SetWindowPos)
    # =========================================================================
    def _start_move(self, _event):
        cx, cy = get_cursor_pos()
        wx, wy, ww, wh = get_window_rect(self.root)
        self._drag_state = (cx, cy, wx, wy, ww, wh)

    def _do_move(self, _event):
        if self._drag_state is None:
            return
        cx, cy = get_cursor_pos()
        start_cx, start_cy, start_wx, start_wy, ww, wh = self._drag_state

        if self.is_maximized:
            if abs(cx - start_cx) < 4 and abs(cy - start_cy) < 4:
                return
            self.toggle_maximize(animate=False)
            _, _, ww, wh = get_window_rect(self.root)
            start_wx = cx - ww // 2
            start_wy = max(0, cy - 20)
            start_cx, start_cy = cx, cy
            self._drag_state = (start_cx, start_cy, start_wx, start_wy, ww, wh)

        nx = start_wx + (cx - start_cx)
        ny = start_wy + (cy - start_cy)
        move_window_native(self.root, nx, ny)
        self._sync_backdrop(nx, ny, ww, wh, exact_outer=True)

    def _end_move(self, _event):
        self._drag_state = None
        self._sync_backdrop()

    def _start_edge_resize(self, direction: str):
        if self.is_maximized:
            return
        cx, cy = get_cursor_pos()
        wx, wy, ww, wh = get_window_rect(self.root)
        self._edge_resize_state = (direction, cx, cy, wx, wy, ww, wh)
        setattr(self.root, "_is_animating_rect", True)

    def _do_edge_resize(self, direction: str):
        if self._edge_resize_state is None or self.is_maximized:
            return
        # Throttle to ~60fps so 1000Hz gaming mice never flood Tk with redundant reflows
        now = time.perf_counter()
        if now - self._last_resize_ts < 0.016:
            return
        self._last_resize_ts = now

        d, scx, scy, wx, wy, ww, wh = self._edge_resize_state
        cx, cy = get_cursor_pos()
        dx = cx - scx
        dy = cy - scy

        min_w, min_h = self._get_min_window_size()
        nx, ny, nw, nh = wx, wy, ww, wh

        if "e" in d:
            nw = max(min_w, ww + dx)
        if "s" in d:
            nh = max(min_h, wh + dy)
        if "w" in d:
            new_w = max(min_w, ww - dx)
            nx = wx + (ww - new_w)
            nw = new_w
        if "n" in d:
            new_h = max(min_h, wh - dy)
            ny = wy + (wh - new_h)
            nh = new_h

        self.root.geometry(f"{nw}x{nh}+{nx}+{ny}")
        self.root.update_idletasks()
        self._sync_backdrop(nx, ny, nw, nh)

    def _end_edge_resize(self):
        self._edge_resize_state = None
        setattr(self.root, "_is_animating_rect", False)
        self._sync_backdrop()
        self.root.after(20, self._refresh_all_responsive_bars)

    def minimize_window(self):
        self._close_theme_menu()
        self._hide_all_backdrops()
        minimize_frameless_window(self.root)

    def toggle_maximize(self, animate: bool = True):
        if self.is_compact:
            self.toggle_compact_mode()
            return
        t = self.theme
        tb_btn_bg = t["surface"] if t.get("is_glass") == "1" else t["titlebar"]
        if not self.is_maximized:
            self._pre_max_rect = get_window_rect(self.root)
            wx, wy, ww, wh = get_monitor_work_area(self.root)
            self.is_maximized = True
            self.btn_max.set_icon(
                get_icon("restore", size=13, fg=t["muted"], cutout=tb_btn_bg),
                get_icon("restore", size=13, fg=t["text"], cutout=t["hover"]),
            )
            if animate:
                animate_window_rect(self.root, wx, wy, ww, wh, duration_ms=160, on_done=self._refresh_all_responsive_bars, on_frame=self._sync_backdrop)
            else:
                self.root.geometry(f"{ww}x{wh}+{wx}+{wy}")
                self.root.update_idletasks()
                self._sync_backdrop(wx, wy, ww, wh)
                self._refresh_all_responsive_bars()
        else:
            rx, ry, rw, rh = self._pre_max_rect
            self.is_maximized = False
            self.btn_max.set_icon(
                get_icon("max", size=13, fg=t["muted"], cutout=tb_btn_bg),
                get_icon("max", size=13, fg=t["text"], cutout=t["hover"]),
            )
            if animate:
                animate_window_rect(self.root, rx, ry, rw, rh, duration_ms=160, on_done=self._refresh_all_responsive_bars, on_frame=self._sync_backdrop)
            else:
                self.root.geometry(f"{rw}x{rh}+{rx}+{ry}")
                self.root.update_idletasks()
                self._sync_backdrop(rx, ry, rw, rh)
                self._refresh_all_responsive_bars()

    def toggle_always_on_top(self):
        current = bool(self.root.attributes("-topmost"))
        self._apply_always_on_top(not current, save=True)

    def _apply_always_on_top(self, enabled: bool, save: bool = True):
        self.root.attributes("-topmost", enabled)
        for w in self._active_backdrops:
            try:
                w.attributes("-topmost", enabled)
            except Exception:
                pass
        self._sync_backdrop()
        self.config["always_on_top"] = enabled
        self._refresh_header_pills()
        if save:
            save_config(self.config)

    def toggle_compact_mode(self):
        self._close_theme_menu()
        if self.is_maximized:
            self.toggle_maximize(animate=False)

        if not self.is_compact:
            _, _, cw, ch = get_window_rect(self.root)
            self.full_size = (cw, ch)
            self.is_compact = True
            self.warning_card.pack_forget()
            self.full_body.pack_forget()
            self.hint_label.pack_forget()
            self.text_box.config(height=2)
            self.composer_outer.pack_configure(pady=(10, 12))
            self._update_responsive_margins()
            self._refresh_header_pills()
            self.root.update_idletasks()
            min_cw, min_ch = self._get_min_window_size()
            target_w = max(min_cw, self.compact_size[0])
            target_h = max(min_ch, self.compact_size[1])
            animate_geometry(self.root, target_w, target_h, duration_ms=180, on_frame=self._sync_backdrop)
        else:
            _, _, cw, ch = get_window_rect(self.root)
            min_cw, min_ch = self._get_min_window_size()
            self.compact_size = (max(min_cw, cw), max(min_ch, ch))
            self.is_compact = False
            self._refresh_header_pills()

            def _restore_body():
                self.full_body.pack(fill="both", expand=True, padx=0, pady=(12, 8))
                self.composer_outer.pack_configure(pady=(0, 12))
                self.text_box.config(height=3)
                self._update_warning_banner()
                self._update_responsive_margins()
                self._refresh_all_responsive_bars()
                self._sync_backdrop()

            animate_geometry(
                self.root,
                self.full_size[0],
                self.full_size[1],
                duration_ms=180,
                on_done=_restore_body,
                on_frame=self._sync_backdrop,
            )

    # =========================================================================
    # SPEECH-TO-TTS (VOICE DICTATION -> AI VOICE)
    # =========================================================================
    def _on_dictate_shortcut(self, _event=None):
        self.toggle_dictation()
        return "break"

    def toggle_dictation(self):
        if self.is_dictating:
            self.dictate_stop_event.set()
            return

        in_name = self.input_select.get()
        dev_info = self.input_by_name.get(in_name)
        if not dev_info:
            self._refresh_devices(initial=False)
            in_name = self.input_select.get()
            dev_info = self.input_by_name.get(in_name)
        if not dev_info:
            self._set_status("Nenhum microfone", "danger", pulsing=False)
            return

        try:
            self.is_dictating = True
            self.dictate_stop_event.clear()
            self._refresh_dictate_btn()
            self._set_status("Ouvindo mic...", "danger", pulsing=True)

            auto_sil = bool(self.stt_auto_silence_var.get())

            def _worker():
                try:
                    text = record_and_transcribe_mic(
                        dev_info=dev_info,
                        stop_event=self.dictate_stop_event,
                        auto_silence=auto_sil,
                        on_level=self._set_vu_mic,
                        on_transcribing=lambda: self._set_status("Transcrevendo...", "warning", pulsing=True),
                        language="pt-BR",
                    )
                    self.root.after(0, lambda: self._on_dictation_done(text, None))
                except Exception as exc:
                    self.root.after(0, lambda err_msg=str(exc): self._on_dictation_done("", err_msg))

            threading.Thread(target=_worker, daemon=True).start()
        except Exception as exc:
            self.is_dictating = False
            self._vu_mic = 0.0
            self._refresh_dictate_btn()
            self._set_status(f"Erro mic: {str(exc)[:28]}", "danger", pulsing=False)

    def _on_dictation_done(self, text: str, err):
        self.is_dictating = False
        self._vu_mic = 0.0
        self._refresh_dictate_btn()

        if err:
            self._set_status(f"Erro mic: {err[:28]}", "danger", pulsing=False)
            return
        if not text:
            self._set_status("Nada reconhecido", "muted", pulsing=False)
            return

        # Speak what the user just said using the active AI TTS voice!
        self.enqueue_speech(text, is_quick=False)

    # =========================================================================
    # TOGGLES & GLOBAL HOTKEYS
    # =========================================================================
    def _toggle_monitor_pill(self):
        self.monitor_enabled.set(not self.monitor_enabled.get())
        self._refresh_voice_toggles()
        self._save_current_config()

    def _toggle_interrupt_pill(self):
        self.interrupt_var.set(not self.interrupt_var.get())
        self._refresh_voice_toggles()
        self._save_current_config()

    def _pause_global_hotkeys(self):
        self.hotkey_manager.stop()

    def _resume_global_hotkeys(self):
        self._apply_global_hotkeys(save=False)

    def _apply_quick_prefix_preset(self, prefix_name: str):
        self.config["quick_hotkey_mode"] = prefix_name
        self.config["quick_hotkeys"] = build_quick_hotkeys_from_prefix(prefix_name)
        self._apply_global_hotkeys(save=True)
        self._rebuild_quick_phrases()

    def _sync_local_hotkey_bindings(self, dictate_hk: str, stop_hk: str):
        for seq in self._local_hotkey_seqs:
            try:
                self.root.unbind(seq)
                self.text_box.unbind(seq)
            except Exception:
                pass
        self._local_hotkey_seqs.clear()

        d_seq = hotkey_to_tk_bind(dictate_hk) or "<Control-Key-m>"
        for seq in {d_seq, d_seq.upper() if len(d_seq) == 15 else d_seq}:
            self.root.bind(seq, self._on_dictate_shortcut)
            self.text_box.bind(seq, self._on_dictate_shortcut)
            self._local_hotkey_seqs.append(seq)

        s_seq = hotkey_to_tk_bind(stop_hk)
        if s_seq and s_seq != "<Escape>":
            self.root.bind(s_seq, lambda _e: (self.stop_all(), "break")[1])
            self.text_box.bind(s_seq, lambda _e: (self.stop_all(), "break")[1])
            self._local_hotkey_seqs.append(s_seq)

    def _apply_global_hotkeys(self, save: bool = True):
        focus_hk = self.focus_hotkey_btn.get()
        radial_hk = self.radial_hotkey_btn.get()
        dictate_hk = self.dictate_hotkey_btn.get()
        stop_hk = self.stop_hotkey_btn.get()
        qo_hk = self.quick_overlay_hotkey_btn.get()
        quick_hks = list(self.config.get("quick_hotkeys", []))

        res = self.hotkey_manager.configure(focus_hk, quick_hks, radial_hk, dictate_hk, stop_hk, qo_hk)
        self._sync_local_hotkey_bindings(dictate_hk, stop_hk)

        if focus_hk != "Desativado" and not res.get("focus_ok", True):
            self._set_status(f"Atalho {focus_hk} em uso", "warning")
        elif radial_hk != "Desativado" and not res.get("radial_ok", True):
            self._set_status(f"Atalho {radial_hk} em uso", "warning")
        elif dictate_hk != "Desativado" and not res.get("dictate_ok", True):
            self._set_status(f"Atalho {dictate_hk} em uso", "warning")
        elif qo_hk != "Desativado" and not res.get("quick_overlay_ok", True):
            self._set_status(f"Atalho {qo_hk} em uso", "warning")
        elif stop_hk not in ("Desativado", "Esc") and not res.get("stop_ok", True):
            self._set_status(f"Atalho {stop_hk} em uso", "warning")
        elif res.get("quick_total", 0) > 0 and res.get("quick_ok", 0) == 0:
            self._set_status("Atalhos rápidos em uso", "warning")

        self._update_hint_label()
        self.quick_speak_overlay.refresh_style()
        if save:
            self.config["global_hotkey"] = focus_hk
            self.config["quick_hotkey_mode"] = self.quick_hotkey_select.get()
            self.config["quick_hotkeys"] = quick_hks
            self.config["radial_hotkey"] = radial_hk
            self.config["quick_overlay_hotkey"] = qo_hk
            self.config["dictate_hotkey"] = dictate_hk
            self.config["stop_hotkey"] = stop_hk
            save_config(self.config)

    def _update_hint_label(self):
        rad = self.radial_hotkey_btn.get()
        dic = self.dictate_hotkey_btn.get()
        stp = self.stop_hotkey_btn.get()
        qo = self.quick_overlay_hotkey_btn.get()
        parts = ["Enter falar"]
        if dic and dic != "Desativado":
            parts.append(f"{dic} ditar")
        if stp and stp != "Desativado":
            parts.append(f"{stp} parar")
        if rad and rad != "Desativado":
            parts.append(f"Radial {rad}")
        if qo and qo != "Desativado":
            parts.append(f"Caixa {qo}")
        self.hint_var.set(" · ".join(parts))

    def _on_global_hotkey(self):
        self.root.after(0, self._focus_from_hotkey)

    def _focus_from_hotkey(self):
        bring_tk_window_to_front(self.root)
        self._sync_backdrop()
        self.text_box.focus_set()

    def _on_global_quick_phrase(self, idx: int):
        self.root.after(0, lambda: self._trigger_quick_phrase_index(idx))

    def _toggle_radial_overlay(self):
        if self.quick_speak_overlay.is_open():
            self.quick_speak_overlay.close(restore_focus=False)
        self.radial_overlay.toggle()

    def _toggle_quick_speak_overlay(self):
        if self.radial_overlay.is_open():
            self.radial_overlay.close()
        self.quick_speak_overlay.toggle()

    def _on_global_radial(self):
        self.root.after(0, self._toggle_radial_overlay)

    def _on_global_quick_overlay(self):
        self.root.after(0, self._toggle_quick_speak_overlay)

    def _set_quick_overlay_auto_hide(self, val: bool):
        bval = bool(val)
        self.config["quick_overlay_auto_hide"] = bval
        if hasattr(self, "quick_overlay_auto_hide_var"):
            self.quick_overlay_auto_hide_var.set(bval)
        save_config(self.config)

    def _on_quick_overlay_auto_hide_change(self):
        self._set_quick_overlay_auto_hide(bool(self.quick_overlay_auto_hide_var.get()))
        self.quick_speak_overlay.refresh_style()

    def _on_global_dictate(self):
        self.root.after(0, self.toggle_dictation)

    def _on_global_stop(self):
        self.root.after(0, self.stop_all)

    def _get_radial_items(self, mode: str):
        phrases = [
            {"kind": "phrase", "label": p, "text": p, "index": i}
            for i, p in enumerate(self.config.get("quick_phrases", []))
        ]
        sounds = [
            {"kind": "sound", "label": os.path.splitext(f)[0], "path": os.path.join(SOUNDS_DIR, f)}
            for f in self.sound_files
        ]
        if mode == "phrases":
            return phrases[:12]
        if mode == "sounds":
            return sounds[:12]
        # Mixed mode: show both saved phrases and saved sounds side-by-side
        p_cap = max(4, 12 - min(6, len(sounds)))
        s_cap = max(4, 12 - min(p_cap, len(phrases)))
        return phrases[:p_cap] + sounds[:s_cap]

    def _get_active_voice_badge_text(self) -> str:
        eng_id = self._get_engine_id()
        eng_short = {
            "edge": "Edge",
            "kokoro": "Kokoro",
            "clone": "Clonada",
            "openai": "OpenAI",
            "elevenlabs": "ElevenLabs",
            "offline": "Offline",
        }.get(eng_id, eng_id)
        v_raw = self.voice_select.get().strip() if hasattr(self, "voice_select") else ""
        v_short = v_raw.split("(")[0].strip() if v_raw else ""
        return f"{v_short} · {eng_short}" if v_short else eng_short

    def _on_radial_trigger(self, item: dict):
        if item.get("kind") == "sound":
            self._trigger_sound(item["path"], item["label"])
        else:
            idx = item.get("index", -1)
            if 0 <= idx < len(self.config.get("quick_phrases", [])):
                self._trigger_quick_phrase_index(idx)
            else:
                self.enqueue_speech(item.get("text", ""), is_quick=True)

    # =========================================================================
    # ROUNDED VU METER (COMBINED TTS + SFX + MIC)
    # =========================================================================
    def _set_vu_tts(self, level: float):
        self._vu_tts = max(0.0, min(1.0, float(level)))

    def _set_vu_sfx(self, level: float):
        self._vu_sfx = max(0.0, min(1.0, float(level)))

    def _set_vu_mic(self, level: float):
        self._vu_mic = max(0.0, min(1.0, float(level)))

    def _animate_vu(self):
        # Skip VU canvas redraws mid-window-resize so animation frames stay 100% locked
        if getattr(self.root, "_is_animating_rect", False) or self._edge_resize_state is not None:
            self._vu_after_id = self.root.after(40, self._animate_vu)
            return

        target = max(self._vu_tts, self._vu_sfx, self._vu_mic)
        if target > self._vu_display:
            self._vu_display = self._vu_display * 0.3 + target * 0.7
        else:
            self._vu_display = max(0.0, self._vu_display * 0.75 - 0.014)

        if self._vu_display >= self._vu_peak:
            self._vu_peak = self._vu_display
        else:
            self._vu_peak = max(0.0, self._vu_peak - 0.022)

        t = self.theme
        c = self.vu_canvas
        c.delete("bar")
        segments = 12
        w, h = 88, 14
        gap = 2.5
        seg_w = (w - (segments - 1) * gap) / segments
        lit = int(round(self._vu_display * segments))
        peak_idx = int(round(self._vu_peak * segments)) - 1

        for i in range(segments):
            x0 = i * (seg_w + gap)
            x1 = x0 + seg_w
            is_peak = i == peak_idx and peak_idx >= lit and self._vu_peak > 0.08
            if i < lit or is_peak:
                if self.is_dictating:
                    color = t["danger"] if i >= 8 else t["accent"]
                elif i >= 10:
                    color = t["danger"]
                elif i >= 7:
                    color = t["warning"]
                else:
                    color = t["success"]
            else:
                color = t["surface_alt"]
            pts = rounded_rect_points(x0, 2, x1, h - 2, radius=2.2, steps=4)
            c.create_polygon(pts, fill=color, outline="", tags="bar")

        self._vu_after_id = self.root.after(30, self._animate_vu)

    # =========================================================================
    # DEVICES, ENGINES & CONFIG
    # =========================================================================
    def _get_engine_id(self) -> str:
        lbl = self.engine_select.get()
        for label, eid in ENGINES:
            if label == lbl:
                return eid
        return "edge"

    def _on_engine_change(self):
        self._sync_voice_options()
        self._save_current_config()
        if self._get_engine_id() == "elevenlabs" and self.config.get("elevenlabs_api_key", "").strip():
            self._refresh_elevenlabs_voices_async()

    def _refresh_elevenlabs_voices_async(self):
        api_key = self.config.get("elevenlabs_api_key", "").strip()
        if not api_key or self._eleven_loading:
            return
        self._eleven_loading = True

        def _worker():
            try:
                voices = asyncio.run(fetch_elevenlabs_voices(api_key))

                def _rank(item):
                    lbl = item[0].lower()
                    if "(generated)" in lbl or "(cloned)" in lbl:
                        return 0
                    if "(premade)" in lbl:
                        return 1
                    return 2

                voices.sort(key=_rank)
                try:
                    self.root.after(0, lambda: self._on_elevenlabs_voices_loaded(voices))
                except Exception:
                    pass
            except Exception:
                try:
                    self.root.after(0, self._on_elevenlabs_voices_failed)
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    def _on_elevenlabs_voices_failed(self):
        self._eleven_loading = False

    def _on_elevenlabs_voices_loaded(self, voices):
        self._eleven_loading = False
        if not voices:
            return
        self.eleven_voices_list = list(voices)
        self.eleven_voices_map = {lbl: vid for lbl, vid in voices}
        self.config["elevenlabs_voices_cache"] = [[lbl, vid] for lbl, vid in voices]

        # If current voice_id matches one of the loaded voices, ensure its display name is synced
        cur_vid = self.config.get("elevenlabs_voice_id", "").strip()
        matched_lbl = next((lbl for lbl, vid in voices if vid == cur_vid), None)
        if matched_lbl:
            self.config["elevenlabs_voice_name"] = matched_lbl
        elif not cur_vid and voices:
            self.config["elevenlabs_voice_name"] = voices[0][0]
            self.config["elevenlabs_voice_id"] = voices[0][1]

        save_config(self.config)
        if self._get_engine_id() == "elevenlabs":
            self._sync_voice_options()

    def _sync_voice_options(self):
        eng = self._get_engine_id()
        if eng == "edge":
            labels = [lbl for lbl, _ in EDGE_VOICES]
            saved = self.config.get("voice", EDGE_VOICES[0][1])
            cur = next((lbl for lbl, vid in EDGE_VOICES if vid == saved), labels[0])
            self.voice_select.set_values(labels)
            self.voice_select.set(cur, notify=False)
        elif eng == "kokoro":
            labels = [lbl for lbl, _ in KOKORO_VOICES]
            saved = self.config.get("kokoro_voice", KOKORO_VOICES[0][1])
            cur = next((lbl for lbl, vid in KOKORO_VOICES if vid == saved), labels[0])
            self.voice_select.set_values(labels)
            self.voice_select.set(cur, notify=False)
        elif eng == "clone":
            self.cloned_voices_list = list_cloned_voices()
            self.cloned_voices_map = {lbl: path for lbl, path in self.cloned_voices_list}
            if self.cloned_voices_list:
                labels = [lbl for lbl, _ in self.cloned_voices_list]
                saved = self.config.get("clone_voice", "").strip()
                cur = saved if saved in self.cloned_voices_map else labels[0]
                self.config["clone_voice"] = cur
                self.voice_select.set_values(labels)
                self.voice_select.set(cur, notify=False)
            else:
                placeholder = "(Importe um áudio ou clone do ElevenLabs)"
                self.voice_select.set_values([placeholder])
                self.voice_select.set(placeholder, notify=False)
        elif eng == "openai":
            labels = [lbl for lbl, _ in OPENAI_VOICES]
            saved = self.config.get("openai_voice", "coral")
            cur = next((lbl for lbl, vid in OPENAI_VOICES if vid == saved), labels[0])
            self.voice_select.set_values(labels)
            self.voice_select.set(cur, notify=False)
        elif eng == "elevenlabs":
            if self.eleven_voices_list:
                labels = [lbl for lbl, _ in self.eleven_voices_list]
                saved_vid = self.config.get("elevenlabs_voice_id", "").strip()
                saved_name = self.config.get("elevenlabs_voice_name", "").strip()
                cur = next((lbl for lbl, vid in self.eleven_voices_list if vid == saved_vid), None)
                if cur is None and saved_name in self.eleven_voices_map:
                    cur = saved_name
                if cur is None:
                    cur = labels[0]
                    self.config["elevenlabs_voice_name"] = cur
                    self.config["elevenlabs_voice_id"] = self.eleven_voices_map[cur]
                self.voice_select.set_values(labels)
                self.voice_select.set(cur, notify=False)
            else:
                has_key = bool(self.config.get("elevenlabs_api_key", "").strip())
                placeholder = (
                    self.config.get("elevenlabs_voice_name")
                    or ("Carregando vozes ElevenLabs..." if has_key else "(Configure em Ajustes → APIs)")
                )
                self.voice_select.set_values([placeholder])
                self.voice_select.set(placeholder, notify=False)
        else:
            self.voice_select.set_values(["Voz padrão PT-BR do Windows"])
            self.voice_select.set("Voz padrão PT-BR do Windows", notify=False)
        self._sync_elevenlabs_credits_visibility()
        self._sync_clone_tools_visibility()

    def _is_elevenlabs_voice_selected(self) -> bool:
        if self._get_engine_id() != "elevenlabs":
            return False
        cur = self.voice_select.get().strip()
        if not cur or cur in ("(Configure em Ajustes → APIs)", "Carregando vozes ElevenLabs..."):
            return False
        return (cur in self.eleven_voices_map) or bool(self.config.get("elevenlabs_voice_id", "").strip())

    def _on_voice_change(self):
        self._save_current_config()
        self._sync_elevenlabs_credits_visibility()

    def _sync_elevenlabs_credits_visibility(self):
        if self._is_elevenlabs_voice_selected():
            if not self.el_credits_bar.winfo_ismapped():
                self.el_credits_bar.pack(fill="x", pady=(8, 0))
            self._render_elevenlabs_credits()
            if (
                self._el_credits is None
                and not self._el_credits_loading
                and self.config.get("elevenlabs_api_key", "").strip()
            ):
                self._refresh_elevenlabs_credits_async()
        else:
            if self.el_credits_bar.winfo_ismapped():
                self.el_credits_bar.pack_forget()

    def _sync_clone_tools_visibility(self):
        if self._get_engine_id() == "clone":
            if not self.clone_tools_bar.winfo_ismapped():
                self.clone_tools_bar.pack(fill="x", pady=(8, 0))
            has_el = bool(
                self.config.get("elevenlabs_api_key", "").strip()
                and self.config.get("elevenlabs_voice_id", "").strip()
            )
            if has_el:
                if not self.clone_from_el_btn.winfo_ismapped():
                    self.clone_from_el_btn.pack(side="right", padx=(0, 6), before=self.clone_import_btn)
            else:
                if self.clone_from_el_btn.winfo_ismapped():
                    self.clone_from_el_btn.pack_forget()
            self._render_clone_status_pill()
            if self.cloned_voices_list and clone_runtime_available() and not is_voice_clone_loaded():
                self._warmup_clone_worker_async()
        else:
            if self.clone_tools_bar.winfo_ismapped():
                self.clone_tools_bar.pack_forget()

    def _warmup_clone_worker_async(self):
        if self._clone_warming or is_voice_clone_loaded() or not clone_runtime_available():
            return
        cur_name = self.voice_select.get().strip()
        speaker_path = self.cloned_voices_map.get(cur_name, "")
        self._clone_warming = True
        self._render_clone_status_pill()

        def _worker():
            needs_license = False
            try:
                warmup_voice_clone_worker(speaker_path or None)
                st = get_voicestudio_license_status()
                needs_license = st.get("state") not in ("accepted", "not_required")
            except Exception:
                pass
            finally:
                try:
                    self.root.after(0, lambda nl=needs_license: self._on_clone_warmup_done(nl))
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    def _on_clone_warmup_done(self, needs_license: bool = False):
        self._clone_warming = False
        self._render_clone_status_pill()
        if needs_license and not getattr(self, "_license_prompted", False):
            self._prompt_voicestudio_license()

    def _prompt_voicestudio_license(self):
        self._license_prompted = True
        ok = messagebox.askyesno(
            "Licença do Modelo OmniVoice (VoiceStudio)",
            "O VoiceStudio (AGPL-3.0) usa o modelo local k2-fsa/OmniVoice "
            "(pesos Apache-2.0, com termos do tokenizer Higgs Audio 2 / Llama).\n\n"
            "Deseja aceitar os termos do modelo para ativar a síntese e clonagem local?",
            parent=self.root,
        )
        if not ok:
            self._set_status("Licença OmniVoice pendente", "warning", pulsing=False)
            return
        self._set_status("Ativando modelo...", "warning", pulsing=True)

        def _accept():
            try:
                accept_voicestudio_license()
                self.root.after(0, lambda: (self._render_clone_status_pill(), self._set_status("VoiceStudio pronto!", "success", pulsing=False)))
            except Exception as exc:
                self.root.after(0, lambda m=str(exc): self._set_status(f"Erro licença: {m[:24]}", "danger", pulsing=False))

        threading.Thread(target=_accept, daemon=True).start()

    def _render_clone_status_pill(self):
        t = self.theme
        if self._cloning_busy:
            self.clone_status_pill.update_status(
                "Clonando voz...", t["surface"], t["warning_bg"], t["warning"], pulsing=True
            )
        elif self._clone_warming:
            self.clone_status_pill.update_status(
                "Iniciando VoiceStudio...", t["surface"], t["warning_bg"], t["warning"], pulsing=True
            )
        elif not clone_runtime_available():
            self.clone_status_pill.update_status(
                "VoiceStudio ausente", t["surface"], t["danger_soft"], t["danger"], pulsing=False
            )
        elif self.cloned_voices_list:
            n = len(self.cloned_voices_list)
            s = "voz" if n == 1 else "vozes"
            if is_voice_clone_loaded():
                self.clone_status_pill.update_status(
                    f"VoiceStudio GPU · {n} {s}", t["surface"], t["success_soft"], t["success"], pulsing=False
                )
            else:
                self.clone_status_pill.update_status(
                    f"VoiceStudio · {n} {s} · Grátis", t["surface"], t["success_soft"], t["success"], pulsing=False
                )
        else:
            self.clone_status_pill.update_status(
                "Importe áudio (6–20s)", t["surface"], t["surface_alt"], t["muted"], pulsing=False
            )

    def _refresh_cloned_voices(self, select_name: str = None):
        self.cloned_voices_list = list_cloned_voices()
        self.cloned_voices_map = {lbl: path for lbl, path in self.cloned_voices_list}
        if select_name and select_name in self.cloned_voices_map:
            self.config["clone_voice"] = select_name
        if self._get_engine_id() == "clone":
            self._sync_voice_options()
        else:
            self._render_clone_status_pill()

    def _import_cloned_voice_dialog(self):
        if self._cloning_busy:
            return
        exts = " ".join(f"*{e}" for e in SUPPORTED_CLONE_EXTS)
        path = filedialog.askopenfilename(
            title="Selecionar áudio de referência da voz (6–25s limpos)",
            filetypes=[("Áudio e Vídeo", exts), ("Todos os arquivos", "*.*")],
        )
        if not path:
            return

        self._cloning_busy = True
        self._render_clone_status_pill()
        self._set_status("Importando voz...", "warning", pulsing=True)

        def _worker():
            try:
                name, _dst = import_cloned_voice(path)
                self.root.after(0, lambda n=name: self._on_clone_import_done(n, None))
            except Exception as exc:
                self.root.after(0, lambda err=str(exc): self._on_clone_import_done("", err))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_clone_import_done(self, voice_name: str, err):
        self._cloning_busy = False
        if err:
            self._render_clone_status_pill()
            self._set_status(f"Erro voz: {err[:28]}", "danger", pulsing=False)
            return
        self.config["clone_voice"] = voice_name
        save_config(self.config)
        self._refresh_cloned_voices(select_name=voice_name)
        self._set_status(f"Voz '{voice_name[:16]}' pronta!", "success", pulsing=False)

    def _clone_current_elevenlabs_to_local(self):
        if self._cloning_busy:
            return
        api_key = self.config.get("elevenlabs_api_key", "").strip()
        voice_id = self.config.get("elevenlabs_voice_id", "").strip()
        voice_name = self.config.get("elevenlabs_voice_name", "").strip() or "Voz ElevenLabs"
        model_id = self.config.get("elevenlabs_model", "eleven_multilingual_v2")

        if not api_key or not voice_id:
            self._set_status("Configure ElevenLabs primeiro", "warning", pulsing=False)
            return

        self._cloning_busy = True
        self._render_clone_status_pill()
        self._set_status("Capturando voz...", "warning", pulsing=True)

        def _worker():
            try:
                saved_name, _dst = asyncio.run(
                    clone_from_elevenlabs_voice(api_key, voice_id, voice_name, model_id=model_id)
                )
                self.root.after(0, lambda n=saved_name: self._on_elevenlabs_cloned_done(n, None))
            except Exception as exc:
                self.root.after(0, lambda err=str(exc): self._on_elevenlabs_cloned_done("", err))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_elevenlabs_cloned_done(self, saved_name: str, err):
        self._cloning_busy = False
        if err:
            self._render_clone_status_pill()
            self._set_status(f"Erro clonar: {err[:26]}", "danger", pulsing=False)
            return

        self.config["clone_voice"] = saved_name
        self.config["engine"] = "clone"
        clone_lbl = next((lbl for lbl, eid in ENGINES if eid == "clone"), None)
        if clone_lbl:
            self.engine_select.set(clone_lbl, notify=False)
        self._refresh_cloned_voices(select_name=saved_name)
        save_config(self.config)
        self._refresh_elevenlabs_credits_async()
        self._set_status(f"Voz '{saved_name[:15]}' salva p/ VoiceStudio!", "success", pulsing=False)

    def _refresh_elevenlabs_credits_async(self):
        api_key = self.config.get("elevenlabs_api_key", "").strip()
        if not api_key:
            self._el_credits = None
            self._el_credits_err = "Sem chave API"
            self._render_elevenlabs_credits()
            return
        if self._el_credits_loading:
            return
        self._el_credits_loading = True
        self._el_credits_err = None
        self._render_elevenlabs_credits()

        def _worker():
            try:
                info = asyncio.run(fetch_elevenlabs_subscription(api_key))
                try:
                    self.root.after(0, lambda i=info: self._on_elevenlabs_credits_loaded(i, None))
                except Exception:
                    pass
            except Exception as exc:
                msg = str(exc)
                try:
                    self.root.after(0, lambda m=msg: self._on_elevenlabs_credits_loaded(None, m))
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    def _on_elevenlabs_credits_loaded(self, info, err):
        self._el_credits_loading = False
        if info is not None:
            self._el_credits = info
            self._el_credits_err = None
        elif err:
            self._el_credits_err = err
        self._render_elevenlabs_credits()

    def _get_elevenlabs_credits_colors(self, ratio: float):
        t = self.theme
        if ratio > 0.30:
            return t["success"], t["success_soft"], t["success"]
        if ratio > 0.10:
            return t["warning"], t["warning_bg"], t["warning"]
        return t["danger"], t["danger_soft"], t["danger"]

    def _render_elevenlabs_credits(self):
        t = self.theme
        info = self._el_credits
        if self._el_credits_loading and info is None:
            self.el_credits_pill.update_status(
                "ElevenLabs: consultando...", t["surface"], t["surface_alt"], t["muted"], pulsing=True
            )
            self.el_credits_pct_lbl.config(text="")
        elif info is not None:
            limit = max(0, int(info.get("limit", 0) or 0))
            remaining = max(0, int(info.get("remaining", 0) or 0))
            ratio = (remaining / limit) if limit > 0 else 0.0
            fg, bg, _ = self._get_elevenlabs_credits_colors(ratio)
            rem_s = f"{remaining:,}".replace(",", ".")
            lim_s = f"{limit:,}".replace(",", ".")
            self.el_credits_pill.update_status(
                f"{rem_s} / {lim_s} créditos", t["surface"], bg, fg, pulsing=False
            )
            pct = int(round(ratio * 100)) if limit > 0 else 0
            reset_unix = int(info.get("next_reset_unix", 0) or 0)
            if reset_unix > 0:
                reset_str = datetime.fromtimestamp(reset_unix).strftime("%d/%m")
                self.el_credits_pct_lbl.config(text=f"{pct}% · ren. {reset_str}")
            else:
                self.el_credits_pct_lbl.config(text=f"{pct}%")
        elif self._el_credits_err:
            self.el_credits_pill.update_status(
                "Créditos indisponíveis", t["surface"], t["danger_soft"], t["danger"], pulsing=False
            )
            self.el_credits_pct_lbl.config(text="")
        else:
            self.el_credits_pill.update_status(
                "ElevenLabs: —", t["surface"], t["surface_alt"], t["muted"], pulsing=False
            )
            self.el_credits_pct_lbl.config(text="")
        self._draw_elevenlabs_credits_bar()

    def _draw_elevenlabs_credits_bar(self):
        c = self.el_credits_canvas
        c.delete("all")
        w = max(24, c.winfo_width())
        h = max(6, c.winfo_height())
        t = self.theme
        c.create_polygon(
            rounded_rect_points(1, 1, w - 1, h - 1, min(4, (h - 2) // 2)),
            smooth=True,
            fill=t["surface_alt"],
            outline=t["border"],
            width=1,
        )
        info = self._el_credits
        if info is None:
            return
        limit = max(0, int(info.get("limit", 0) or 0))
        remaining = max(0, int(info.get("remaining", 0) or 0))
        if limit <= 0 or remaining <= 0:
            return
        ratio = max(0.0, min(1.0, remaining / limit))
        fill_w = max(6, int(round((w - 2) * ratio)))
        _, _, bar_fg = self._get_elevenlabs_credits_colors(ratio)
        c.create_polygon(
            rounded_rect_points(1, 1, min(w - 1, 1 + fill_w), h - 1, min(4, (h - 2) // 2)),
            smooth=True,
            fill=bar_fg,
            outline="",
        )

    def _update_warning_banner(self):
        if self.is_compact:
            self.warning_card.pack_forget()
            return
        has_virtual = any(any(k in d["name"].lower() for k in VIRTUAL_KEYWORDS) for d in self.devices)
        if has_virtual:
            self.warning_card.pack_forget()
        else:
            self.warning_card.pack(fill="x", padx=0, pady=(8, 0), before=self.full_body)

    def _update_active_dev_badge(self):
        out = self.output_select.get()
        short = out.split("(")[0].strip() if out else "Sem saída"
        self.active_dev_lbl.config(text=short[:28])

    def _on_device_selected(self):
        self._update_active_dev_badge()
        self._save_current_config()

    def _refresh_devices(self, initial=False):
        refresh_audio_backend()
        self.devices = get_output_devices()
        self.device_by_name = {d["name"]: d for d in self.devices}
        names = [d["name"] for d in self.devices]

        self.output_select.set_values(names)
        self.monitor_select.set_values(names)
        self._update_warning_banner()

        virtual_dev = next(
            (d["name"] for d in self.devices if any(k in d["name"].lower() for k in VIRTUAL_KEYWORDS)),
            None,
        )

        saved_out = self.config.get("output_device") if initial else self.output_select.get()
        if saved_out in self.device_by_name:
            self.output_select.set(saved_out, notify=False)
        elif virtual_dev:
            self.output_select.set(virtual_dev, notify=False)
        elif names:
            self.output_select.set(names[0], notify=False)

        saved_mon = self.config.get("monitor_device") if initial else self.monitor_select.get()
        if saved_mon in self.device_by_name:
            self.monitor_select.set(saved_mon, notify=False)
        else:
            default_out_name = None
            try:
                default_id = sd.default.device[1]
                if default_id is not None and default_id >= 0:
                    raw_name = sd.query_devices(default_id)["name"].strip()
                    if raw_name in self.device_by_name and not any(k in raw_name.lower() for k in VIRTUAL_KEYWORDS):
                        default_out_name = raw_name
            except Exception:
                pass
            if not default_out_name:
                default_out_name = next(
                    (n for n in names if not any(k in n.lower() for k in VIRTUAL_KEYWORDS)),
                    names[0] if names else "",
                )
            self.monitor_select.set(default_out_name, notify=False)

        # Input microphones (for Speech-to-TTS)
        self.input_devices = get_input_devices()
        self.input_by_name = {d["name"]: d for d in self.input_devices}
        in_names = [d["name"] for d in self.input_devices]
        self.input_select.set_values(in_names)

        saved_in = self.config.get("input_device") if initial else self.input_select.get()
        if saved_in in self.input_by_name:
            self.input_select.set(saved_in, notify=False)
        else:
            real_mic = next((d["name"] for d in self.input_devices if not d["is_virtual"]), in_names[0] if in_names else "")
            self.input_select.set(real_mic, notify=False)

        self._update_active_dev_badge()

    def _update_slider_labels(self):
        rate = int(round(self.rate_var.get()))
        pitch = int(round(self.pitch_var.get()))
        vol = int(round(self.volume_var.get()))
        self.rate_label_var.set(f"Velocidade: {rate:+d}%")
        self.pitch_label_var.set(f"Tom: {pitch:+d}Hz")
        self.volume_label_var.set(f"Volume: {vol}%")

    def _update_transparent_labels(self):
        b = int(round(self.blur_var.get()))
        o = int(round(self.opacity_var.get()))
        if b <= 0:
            mode = "Off"
        elif b <= 25:
            mode = "Leve"
        elif b <= 55:
            mode = "Médio"
        elif b <= 80:
            mode = "Forte"
        else:
            mode = "Máximo"
        self.blur_label_var.set(f"Blur: {b}% ({mode})")
        self.opacity_label_var.set(f"Opacidade fundo: {o}%")

    def _on_transparent_slider_change(self, _value=None):
        self.transparent_blur = int(round(self.blur_var.get()))
        self.transparent_opacity = int(round(self.opacity_var.get()))
        self._update_transparent_labels()
        # Keep settings tab sliders synced if dragged from theme popup
        if self.blur_slider.get() != self.transparent_blur:
            self.blur_slider.set(self.transparent_blur, notify=False)
        if self.opacity_slider.get() != self.transparent_opacity:
            self.opacity_slider.set(self.transparent_opacity, notify=False)

        if self.theme_id != "glass":
            self.apply_theme("glass", save=True)
        else:
            self._refresh_backdrop_stack()
            self.radial_overlay.refresh_style()
            self.quick_speak_overlay.refresh_style()
            self.config["transparent_blur"] = self.transparent_blur
            self.config["transparent_opacity"] = self.transparent_opacity
            self._schedule_save_config()

    def _schedule_save_config(self, delay_ms: int = 250):
        if self._save_cfg_after_id is not None:
            try:
                self.root.after_cancel(self._save_cfg_after_id)
            except Exception:
                pass
        self._save_cfg_after_id = self.root.after(delay_ms, self._flush_scheduled_save)

    def _flush_scheduled_save(self):
        self._save_cfg_after_id = None
        save_config(self.config)

    def _on_slider_change(self, _value=None):
        self._update_slider_labels()
        self._live_rate = int(round(self.rate_var.get()))
        self._live_pitch = int(round(self.pitch_var.get()))
        self._live_volume = max(0.2, min(1.5, int(round(self.volume_var.get())) / 100.0))
        self.config["rate"] = self._live_rate
        self.config["pitch"] = self._live_pitch
        self.config["volume"] = int(round(self.volume_var.get()))
        self._schedule_save_config()

    def _on_sfx_vol_change(self, _value=None):
        v = int(round(self.sfx_vol_var.get()))
        self._live_sfx_volume = max(0.1, min(1.5, v / 100.0))
        self.sfx_vol_lbl.set(f"Volume SFX: {v}%")
        self.config["soundboard_volume"] = v
        self._schedule_save_config()

    def _save_current_config(self):
        eng = self._get_engine_id()
        self.config["engine"] = eng
        self.config["output_device"] = self.output_select.get()
        self.config["monitor_device"] = self.monitor_select.get()
        self.config["input_device"] = self.input_select.get()
        self.config["monitor_enabled"] = bool(self.monitor_enabled.get())
        self.config["rate"] = int(round(self.rate_var.get()))
        self.config["pitch"] = int(round(self.pitch_var.get()))
        self.config["volume"] = int(round(self.volume_var.get()))
        self.config["interrupt_mode"] = bool(self.interrupt_var.get())
        self.config["slang_enabled"] = bool(self.slang_var.get())
        self.config["offline_fallback"] = bool(self.fallback_var.get())
        self.config["stt_auto_silence"] = bool(self.stt_auto_silence_var.get())
        self.config["quick_overlay_auto_hide"] = bool(self.quick_overlay_auto_hide_var.get())
        self.config["theme"] = self.theme_id

        v_lbl = self.voice_select.get()
        if eng == "edge":
            self.config["voice"] = next((vid for lbl, vid in EDGE_VOICES if lbl == v_lbl), self.config.get("voice", EDGE_VOICES[0][1]))
        elif eng == "kokoro":
            self.config["kokoro_voice"] = next((vid for lbl, vid in KOKORO_VOICES if lbl == v_lbl), self.config.get("kokoro_voice", KOKORO_VOICES[0][1]))
        elif eng == "clone" and v_lbl in self.cloned_voices_map:
            self.config["clone_voice"] = v_lbl
        elif eng == "openai":
            self.config["openai_voice"] = next((vid for lbl, vid in OPENAI_VOICES if lbl == v_lbl), "coral")
        elif eng == "elevenlabs" and v_lbl in self.eleven_voices_map:
            self.config["elevenlabs_voice_name"] = v_lbl
            self.config["elevenlabs_voice_id"] = self.eleven_voices_map[v_lbl]

        save_config(self.config)

    # =========================================================================
    # QUICK PHRASES & POLYPHONIC SOUNDBOARD GRIDS
    # =========================================================================
    def _rebuild_quick_phrases(self):
        for w in self.quick_grid_frame.winfo_children():
            w.destroy()
        self.quick_phrase_buttons = []

        t = self.theme
        phrases = self.config.get("quick_phrases", [])
        quick_hks = self.config.get("quick_hotkeys", [])
        cols = max(3, self._phrases_cols)
        max_chars = 18 if cols >= 5 else (22 if cols == 4 else 28)
        total_slots = max(10, len(phrases))
        for i in range(total_slots):
            if i < len(phrases):
                phrase = phrases[i]
                short = phrase if len(phrase) <= max_chars else phrase[: max_chars - 2] + "…"
                if i < 10:
                    hk = quick_hks[i] if i < len(quick_hks) else "Desativado"
                    if hk.lower() == "desativado":
                        tag = "•"
                    else:
                        last_tok = hk.split("+")[-1].strip()
                        tag = last_tok if len(last_tok) <= 4 else hk
                    label = f"[{tag}]  {short}"
                else:
                    label = short
                btn = RoundedButton(
                    self.quick_grid_frame,
                    text=label,
                    command=lambda idx=i: self._trigger_quick_phrase_index(idx),
                    radius=10,
                    padx=8,
                    pady=9,
                    font=FONTS["regular"],
                    parent_bg=t["surface"],
                    bg=t["surface_alt"],
                    hover_bg=t["hover"],
                    fg=t["text"],
                    border=t["border"],
                )
            else:
                btn = RoundedButton(
                    self.quick_grid_frame,
                    text=f"[{i + 1}]  + Vazio",
                    command=self.open_quick_phrases_editor,
                    radius=10,
                    padx=8,
                    pady=9,
                    font=FONTS["small"],
                    parent_bg=t["surface"],
                    bg=t["surface"],
                    hover_bg=t["hover"],
                    fg=t["muted"],
                    border=t["border"],
                )
            btn.grid(row=i // cols, column=i % cols, padx=4, pady=4, sticky="ew")
            self.quick_phrase_buttons.append(btn)
        for c in range(cols):
            self.quick_grid_frame.columnconfigure(c, weight=1)

    def _trigger_quick_phrase_index(self, idx: int):
        phrases = self.config.get("quick_phrases", [])
        if 0 <= idx < len(phrases):
            if idx < len(self.quick_phrase_buttons):
                self.quick_phrase_buttons[idx].flash(self.theme["accent"], self.theme["accent_fg"])
            self.enqueue_speech(phrases[idx], is_quick=True)

    def open_quick_phrases_editor(self):
        def on_save(new_phrases, new_hotkeys):
            self.config["quick_phrases"] = new_phrases
            self.config["quick_hotkeys"] = new_hotkeys
            save_config(self.config)
            self._apply_global_hotkeys(save=True)
            self._rebuild_quick_phrases()

        QuickPhrasesDialog(
            self.root,
            self.config.get("quick_phrases", []),
            self.config.get("quick_hotkeys", []),
            on_save,
            theme_id=self.theme_id,
            blur_pct=self.transparent_blur,
            opacity_pct=self.transparent_opacity,
            on_record_start=self._pause_global_hotkeys,
            on_record_end=self._resume_global_hotkeys,
        )

    def _update_cache_label(self):
        count, mb = self.cache.stats()
        self.cache_lbl.config(text=f"Cache: {count} ({mb:.1f} MB)")

    def _clear_cache(self):
        removed = self.cache.clear()
        self._update_cache_label()
        self._set_status(f"Cache limpo ({removed})", "muted")

    def _refresh_sfx_delete_btn(self):
        t = self.theme
        if not hasattr(self, "s_del_btn"):
            return
        if self._sfx_delete_mode:
            self.s_del_btn.set_text("Concluir", resize=True)
            self.s_del_btn.set_icon(
                get_icon("trash", size=13, fg="#FFFFFF", cutout=t["danger"]),
                resize=True,
            )
            self.s_del_btn.config_colors(t["surface"], t["danger"], t["danger_hover"], "#FFFFFF")
        else:
            self.s_del_btn.set_text("Remover", resize=True)
            self.s_del_btn.set_icon(
                get_icon("trash", size=13, fg=t["muted"], cutout=t["surface_alt"]),
                get_icon("trash", size=13, fg="#FFFFFF", cutout=t["danger"]),
                resize=True,
            )
            self.s_del_btn.config_colors(t["surface"], t["surface_alt"], t["danger"], t["muted"], "#FFFFFF")

    def _toggle_sfx_delete_mode(self):
        self._sfx_delete_mode = not self._sfx_delete_mode
        self._refresh_sfx_delete_btn()
        self._refresh_soundboard()

    def _delete_soundboard_file(self, path: str, title: str):
        if not messagebox.askyesno("Remover som", f"Deseja remover o som '{title}'?", parent=self.root):
            return
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError as exc:
            messagebox.showerror("Erro", f"Não foi possível remover '{title}':\n{exc}", parent=self.root)
            return
        self._sfx_audio_cache.pop(path, None)
        self._refresh_soundboard()
        if self.radial_overlay.is_open():
            self.radial_overlay.refresh_style()
        self._set_status(f"Som '{title}' removido", "muted")

    @staticmethod
    def _sort_sound_files(files: list, order: list) -> list:
        rank = {name: idx for idx, name in enumerate(order)}
        return sorted(files, key=lambda fn: (0, rank[fn]) if fn in rank else (1, fn.lower()))

    def _sfx_grid_metrics(self):
        avail_w = self.sounds_scroll.canvas.winfo_width() if hasattr(self, "sounds_scroll") else 0
        if avail_w < 120:
            avail_w = max(480, self.sfx_grid_frame.winfo_width() or 620)
        cols = max(3, self._sounds_cols)
        gap = 8
        cell_w = max(110, (avail_w - gap * (cols + 1)) // cols)
        cell_h = 40
        return cols, gap, cell_w, cell_h

    def _compute_sfx_slot_rect(self, idx: int, cols: int, gap: int, cell_w: int, cell_h: int):
        row = idx // cols
        col = idx % cols
        x = gap + col * (cell_w + gap)
        y = gap + row * (cell_h + gap)
        return float(x), float(y)

    def _layout_sfx_tiles(self, animate: bool = False):
        if not self._sfx_tiles or not self.sfx_grid_frame.winfo_exists():
            return
        cols, gap, cell_w, cell_h = self._sfx_grid_metrics()
        n = len(self._sfx_tiles)
        rows = (n + cols - 1) // cols
        total_h = max(60, gap + rows * (cell_h + gap))
        self.sfx_grid_frame.configure(height=total_h)
        drag_tile = self._sfx_drag["tile"] if self._sfx_drag else None

        for idx, tile in enumerate(self._sfx_tiles):
            tx, ty = self._compute_sfx_slot_rect(idx, cols, gap, cell_w, cell_h)
            tile["tx"] = tx
            tile["ty"] = ty
            tile["w"] = cell_w
            tile["h"] = cell_h
            if tile is drag_tile:
                continue
            if not animate:
                tile["cx"] = tx
                tile["cy"] = ty
                tile["btn"].place(x=int(round(tx)), y=int(round(ty)), width=cell_w, height=cell_h)
        if animate:
            self._animate_sfx_tiles()
        self.sounds_scroll._sync_scroll()

    def _animate_sfx_tiles(self):
        if self._sfx_anim_id is not None:
            return

        def _step():
            self._sfx_anim_id = None
            if not self.sfx_grid_frame.winfo_exists():
                return
            drag_tile = self._sfx_drag["tile"] if self._sfx_drag else None
            moving = False
            for tile in self._sfx_tiles:
                if tile is drag_tile:
                    continue
                dx = tile["tx"] - tile["cx"]
                dy = tile["ty"] - tile["cy"]
                if abs(dx) < 0.7 and abs(dy) < 0.7:
                    tile["cx"] = tile["tx"]
                    tile["cy"] = tile["ty"]
                else:
                    tile["cx"] += dx * 0.34
                    tile["cy"] += dy * 0.34
                    moving = True
                tile["btn"].place(
                    x=int(round(tile["cx"])),
                    y=int(round(tile["cy"])),
                    width=int(tile["w"]),
                    height=int(tile["h"]),
                )
            if moving:
                self._sfx_anim_id = self.root.after(16, _step)

        self._sfx_anim_id = self.root.after(16, _step)

    def _on_sfx_tile_press(self, event, tile: dict):
        if self._sfx_delete_mode:
            return
        self._sfx_drag = {
            "tile": tile,
            "start_rx": event.x_root,
            "start_ry": event.y_root,
            "orig_x": tile["cx"],
            "orig_y": tile["cy"],
            "active": False,
        }

    def _on_sfx_tile_motion(self, event, tile: dict):
        drag = self._sfx_drag
        if not drag or drag["tile"] is not tile or self._sfx_delete_mode:
            return
        dx = event.x_root - drag["start_rx"]
        dy = event.y_root - drag["start_ry"]
        if not drag["active"]:
            if abs(dx) + abs(dy) < 8:
                return
            drag["active"] = True
            tile["btn"].suppress_next_click()
            tile["btn"].lift()
            t = self.theme
            tile["btn"].config_colors(
                t["surface"], t["accent_soft"], t["accent_soft"], t["text"], border=t["accent"]
            )

        nx = drag["orig_x"] + dx
        ny = drag["orig_y"] + dy
        tile["cx"] = nx
        tile["cy"] = ny
        tile["btn"].place(x=int(round(nx)), y=int(round(ny)), width=int(tile["w"]), height=int(tile["h"]))

        cols, gap, cell_w, cell_h = self._sfx_grid_metrics()
        center_x = nx + tile["w"] / 2.0
        center_y = ny + tile["h"] / 2.0
        col = max(0, min(cols - 1, int((center_x - gap) // (cell_w + gap))))
        row = max(0, int((center_y - gap) // (cell_h + gap)))
        target_idx = max(0, min(len(self._sfx_tiles) - 1, row * cols + col))
        cur_idx = self._sfx_tiles.index(tile)
        if target_idx != cur_idx:
            self._sfx_tiles.pop(cur_idx)
            self._sfx_tiles.insert(target_idx, tile)
            self._layout_sfx_tiles(animate=True)

    def _on_sfx_tile_release(self, _event, tile: dict):
        drag = self._sfx_drag
        if not drag or drag["tile"] is not tile:
            return
        was_active = drag["active"]
        self._sfx_drag = None
        if not was_active:
            return
        t = self.theme
        tile["btn"].config_colors(
            t["surface"], t["surface_alt"], t["hover"], t["text"], border=t["border"]
        )
        self._layout_sfx_tiles(animate=True)
        new_order = [it["fname"] for it in self._sfx_tiles]
        self.sound_files = list(new_order)
        self.config["sound_order"] = new_order
        self._schedule_save_config(150)
        if self.radial_overlay.is_open():
            self.radial_overlay.refresh_style()

    def _refresh_soundboard(self):
        os.makedirs(SOUNDS_DIR, exist_ok=True)
        if self._sfx_anim_id is not None:
            try:
                self.root.after_cancel(self._sfx_anim_id)
            except Exception:
                pass
            self._sfx_anim_id = None
        self._sfx_drag = None
        for w in self.sfx_grid_frame.winfo_children():
            w.destroy()
        self.sound_buttons = {}
        self._sfx_tiles = []

        t = self.theme
        raw_files = [
            f
            for f in os.listdir(SOUNDS_DIR)
            if os.path.splitext(f)[1].lower() in SUPPORTED_AUDIO_EXTS
        ]
        files = self._sort_sound_files(raw_files, self.config.get("sound_order", []))
        self.sound_files = files

        if not files:
            self._sfx_delete_mode = False
            self._refresh_sfx_delete_btn()
            self.sfx_grid_frame.configure(height=90)
            tk.Label(
                self.sfx_grid_frame,
                text="Nenhum som na pasta 'sounds/'. Clique em 'Adicionar som' para importar .mp3 ou .wav.",
                bg=t["surface"],
                fg=t["muted"],
                font=FONTS["regular"],
            ).pack(pady=24)
            return

        if self._sfx_delete_mode:
            del_icon = get_icon("trash", size=14, fg=t["danger"], cutout=t["danger_soft"])
            del_hover_icon = get_icon("trash", size=14, fg="#FFFFFF", cutout=t["danger"])
        else:
            sfx_icon = get_icon("speak", size=14, accent=t["accent"], fg=t["text"], cutout=t["surface_alt"])
        for fname in files:
            title = os.path.splitext(fname)[0]
            fpath = os.path.join(SOUNDS_DIR, fname)
            if self._sfx_delete_mode:
                btn = RoundedButton(
                    self.sfx_grid_frame,
                    text=title,
                    command=lambda p=fpath, ti=title: self._delete_soundboard_file(p, ti),
                    radius=10,
                    padx=10,
                    pady=8,
                    font=FONTS["regular"],
                    parent_bg=t["surface"],
                    bg=t["danger_soft"],
                    hover_bg=t["danger"],
                    fg=t["danger"],
                    hover_fg="#FFFFFF",
                    border=t["danger"],
                    icon=del_icon,
                    hover_icon=del_hover_icon,
                )
            else:
                btn = RoundedButton(
                    self.sfx_grid_frame,
                    text=title,
                    command=lambda p=fpath, ti=title: self._trigger_sound(p, ti),
                    radius=10,
                    padx=10,
                    pady=8,
                    font=FONTS["regular"],
                    parent_bg=t["surface"],
                    bg=t["surface_alt"],
                    hover_bg=t["hover"],
                    fg=t["text"],
                    border=t["border"],
                    icon=sfx_icon,
                )
                btn.bind("<Button-3>", lambda _e, p=fpath, ti=title: self._delete_soundboard_file(p, ti))
            tile = {"fname": fname, "title": title, "path": fpath, "btn": btn, "cx": 0.0, "cy": 0.0, "tx": 0.0, "ty": 0.0, "w": 140, "h": 40}
            if not self._sfx_delete_mode:
                btn.bind("<ButtonPress-1>", lambda e, tl=tile: self._on_sfx_tile_press(e, tl), add="+")
                btn.bind("<B1-Motion>", lambda e, tl=tile: self._on_sfx_tile_motion(e, tl), add="+")
                btn.bind("<ButtonRelease-1>", lambda e, tl=tile: self._on_sfx_tile_release(e, tl), add="+")
            self._sfx_tiles.append(tile)
            self.sound_buttons[title] = btn
        self._layout_sfx_tiles(animate=False)

    def _trigger_sound(self, path: str, title: str):
        if title in self.sound_buttons:
            self.sound_buttons[title].flash(self.theme["success"], "#FFFFFF")
        self.play_sound_overlay(path, title)

    def _add_soundboard_file(self):
        paths = filedialog.askopenfilenames(
            title="Selecionar áudios para o Soundboard",
            filetypes=[("Arquivos de Áudio", "*.mp3 *.wav *.ogg *.flac"), ("Todos os arquivos", "*.*")],
        )
        if not paths:
            return
        os.makedirs(SOUNDS_DIR, exist_ok=True)
        for src in paths:
            dst = os.path.join(SOUNDS_DIR, os.path.basename(src))
            try:
                if os.path.abspath(src) != os.path.abspath(dst):
                    shutil.copy2(src, dst)
            except Exception as exc:
                messagebox.showerror("Erro", f"Não foi possível copiar {os.path.basename(src)}:\n{exc}", parent=self.root)
        self._refresh_soundboard()

    # =========================================================================
    # AI VOICE SINGING TAB (UPLOAD / LINK -> VOCAL COVER + INSTRUMENTAL MIX)
    # =========================================================================
    def _pick_song_file(self):
        exts = " ".join(f"*{e}" for e in SUPPORTED_MEDIA_EXTS)
        path = filedialog.askopenfilename(
            title="Selecionar música ou vídeo",
            filetypes=[("Áudio e Vídeo", exts), ("Todos os arquivos", "*.*")],
        )
        if path:
            self.sing_file_var.set(path)
            self._sing_last_source = "file"

    def _pick_song_dir(self):
        dpath = filedialog.askdirectory(title="Selecionar pasta com música ou vídeo")
        if dpath:
            self.sing_dir_var.set(dpath)
            self._sing_last_source = "dir"

    def _clear_sing_field(self, which: str):
        if which == "file":
            self.sing_file_var.set("")
        elif which == "dir":
            self.sing_dir_var.set("")
        elif which == "link":
            self.sing_link_var.set("")

    def _get_sing_mode_id(self) -> str:
        lbl = self.sing_mode_select.get()
        return next((mid for m_lbl, mid in SING_MODES if m_lbl == lbl), "melody_tts")

    def _sync_sing_mode_ui(self):
        if self._get_sing_mode_id() == "melody_tts":
            if not self.sing_lyrics_frame.winfo_manager():
                self.sing_lyrics_frame.pack(fill="x", pady=(0, 8), before=self.sg_act_row)
        else:
            self.sing_lyrics_frame.pack_forget()

    def _update_sing_mix_labels(self):
        v = int(round(self.sing_vocal_vol_var.get()))
        i = int(round(self.sing_inst_vol_var.get()))
        self.sing_vocal_lbl_var.set(f"Vol. Voz IA: {v}%")
        self.sing_inst_lbl_var.set(f"Vol. Instrumental: {i}%")

    def _set_sing_status(self, msg: str):
        self.root.after(0, lambda m=msg: self.sing_status_var.set(m))

    def _start_sing_song(self):
        if self._song_busy:
            return
        src = resolve_song_inputs(
            self.sing_file_var.get(),
            self.sing_dir_var.get(),
            self.sing_link_var.get(),
            self._sing_last_source,
        )
        if not src:
            self.sing_status_var.set("Informe um arquivo, diretório ou link primeiro.")
            return

        try:
            start_s = max(0.0, float(self.sing_start_var.get().strip() or "0"))
        except ValueError:
            start_s = 0.0
        try:
            dur_s = max(0.0, float(self.sing_dur_var.get().strip() or "30"))
        except ValueError:
            dur_s = 30.0

        mode_id = self._get_sing_mode_id()
        lyrics = self.sing_lyrics_box.get("1.0", "end").strip()
        self._save_current_config()
        cfg_snap = dict(self.config)
        devices = self._get_target_devices()

        self._song_busy = True
        self._song_stop_event.clear()
        self.sg_play_btn.flash(self.theme["accent_hover"], self.theme["accent_fg"])
        self._set_status("Preparando música...", "warning", pulsing=True)
        self.sing_status_var.set("Preparando áudio...")

        def _worker():
            try:
                stereo, sr, title = acquire_song_audio(
                    src, start_sec=start_s, duration_sec=dur_s, stop_event=self._song_stop_event, on_status=self._set_sing_status
                )
                if self._song_stop_event.is_set() or len(stereo) == 0:
                    self._set_sing_status("Cancelado.")
                    self._set_status("Pronto", "success", pulsing=False)
                    return

                self._set_sing_status("Separando voz e instrumental...")
                vocal_mono, inst_stereo = separate_vocals_instrumental(stereo, sr)
                if self._song_stop_event.is_set():
                    return

                if mode_id == "elevenlabs_sts":
                    ai_vocal, v_sr = convert_vocal_elevenlabs_sts(
                        vocal_mono,
                        sr,
                        cfg_snap.get("elevenlabs_api_key", ""),
                        cfg_snap.get("elevenlabs_voice_id", ""),
                        stop_event=self._song_stop_event,
                        on_status=self._set_sing_status,
                    )
                else:
                    ai_vocal, v_sr = synthesize_melody_tts_cover(
                        vocal_mono,
                        sr,
                        lyrics,
                        cfg_snap,
                        self.cache,
                        stop_event=self._song_stop_event,
                        on_status=self._set_sing_status,
                    )

                if self._song_stop_event.is_set() or len(ai_vocal) == 0:
                    self._set_sing_status("Cancelado.")
                    self._set_status("Pronto", "success", pulsing=False)
                    return

                self._last_song_stems = (ai_vocal, inst_stereo, v_sr, title)
                self._play_song_stems(ai_vocal, inst_stereo, v_sr, title, devices)
            except Exception as exc:
                self._set_sing_status(f"Erro: {str(exc)[:68]}")
                self._set_status("Erro música", "danger", pulsing=False)
            finally:
                self._song_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _play_song_stems(self, ai_vocal, inst_stereo, sr: int, title: str, devices):
        v_vol = int(round(self.sing_vocal_vol_var.get())) / 100.0
        i_vol = int(round(self.sing_inst_vol_var.get())) / 100.0
        mixed = mix_vocal_and_instrumental(ai_vocal, inst_stereo, sr, vocal_vol=v_vol, inst_vol=i_vol)
        self._set_sing_status(f"Cantando: {title[:38]}")
        self._set_status("Cantando", "accent", pulsing=True)
        errs = play_audio_to_devices(
            mixed,
            sr,
            devices,
            1.0,
            self._song_stop_event,
            on_level=self._set_vu_tts,
            get_live_params=self._get_live_tts_params,
        )
        self._set_vu_tts(0.0)
        if errs:
            self._set_sing_status(f"Erro áudio: {errs[0][:40]}")
            self._set_status("Erro áudio", "danger", pulsing=False)
        else:
            self._set_sing_status(f"Pronto ({title[:34]})")
            self._set_status("Pronto", "success", pulsing=False)

    def _replay_last_song(self):
        if not self._last_song_stems or self._song_busy:
            if not self._last_song_stems:
                self.sing_status_var.set("Gere uma música primeiro para tocar de novo.")
            return
        ai_vocal, inst_stereo, sr, title = self._last_song_stems
        devices = self._get_target_devices()
        self._song_stop_event.clear()
        threading.Thread(
            target=self._play_song_stems, args=(ai_vocal, inst_stereo, sr, title, devices), daemon=True
        ).start()

    def _save_last_song_to_soundboard(self):
        if not self._last_song_stems:
            self.sing_status_var.set("Gere uma música primeiro para salvar nos Sons.")
            return
        ai_vocal, inst_stereo, sr, title = self._last_song_stems
        v_vol = int(round(self.sing_vocal_vol_var.get())) / 100.0
        i_vol = int(round(self.sing_inst_vol_var.get())) / 100.0
        mixed = mix_vocal_and_instrumental(ai_vocal, inst_stereo, sr, vocal_vol=v_vol, inst_vol=i_vol)
        dst = save_song_to_soundboard(mixed, sr, title)
        self._refresh_soundboard()
        self.sing_status_var.set(f"Salvo em Sons: {os.path.basename(dst)}")

    # =========================================================================
    # DIALOGS
    # =========================================================================
    def open_slang_editor(self):
        def on_save(new_slang):
            self.config["slang_dict"] = new_slang
            save_config(self.config)

        SlangDictionaryDialog(
            self.root,
            self.config.get("slang_dict", {}),
            on_save,
            theme_id=self.theme_id,
            blur_pct=self.transparent_blur,
            opacity_pct=self.transparent_opacity,
        )

    def open_api_settings(self):
        def on_save(updated):
            self.config.update(updated)
            cached = updated.get("elevenlabs_voices_cache", [])
            if cached:
                self.eleven_voices_list = [tuple(item) for item in cached if len(item) == 2]
                self.eleven_voices_map = {lbl: vid for lbl, vid in self.eleven_voices_list}
            save_config(self.config)
            self._sync_voice_options()
            if self.config.get("elevenlabs_api_key", "").strip():
                self._refresh_elevenlabs_voices_async()
                self._el_credits = None
                if self._is_elevenlabs_voice_selected():
                    self._refresh_elevenlabs_credits_async()

        ApiSettingsDialog(
            self.root,
            self.config,
            on_save,
            theme_id=self.theme_id,
            blur_pct=self.transparent_blur,
            opacity_pct=self.transparent_opacity,
        )

    # =========================================================================
    # INPUT, TTS QUEUE & INDEPENDENT POLYPHONIC SOUNDBOARD OVERLAY
    # =========================================================================
    def _on_enter_key(self, event):
        if event.state & 0x1:
            return None
        self.speak_from_box()
        return "break"

    def _rebuild_history_list(self):
        if not hasattr(self, "history_scroll"):
            return
        inner = self.history_scroll.inner
        for w in inner.winfo_children():
            w.destroy()
        self._history_rows = []

        t = self.theme
        if not self.history:
            tk.Label(
                inner,
                text="Nenhuma frase falada ainda. Digite abaixo ou use as frases rápidas.",
                bg=t["surface_alt"],
                fg=t["muted"],
                font=FONTS["regular"],
            ).pack(pady=24)
            self.history_scroll._sync_scroll()
            return

        play_ic = get_icon("speak", size=13, accent=t["accent"], fg=t["accent"], cutout=t["accent_soft"])
        play_hov_ic = get_icon("speak", size=13, accent=t["accent_fg"], fg=t["accent_fg"], cutout=t["accent"])

        for phrase in self.history:
            row_card = RoundedCard(
                inner,
                radius=10,
                padx=10,
                pady=6,
                parent_bg=t["surface_alt"],
                surface_bg=t["surface"],
                border_color=t["border"],
            )
            row_card.pack(fill="x", padx=2, pady=(0, 6))
            rc = row_card.inner

            lbl = tk.Label(
                rc,
                text=phrase,
                bg=t["surface"],
                fg=t["text"],
                font=FONTS["regular"],
                anchor="w",
                justify="left",
                cursor="hand2",
            )
            lbl.pack(side="left", fill="x", expand=True, padx=(0, 10))
            lbl.bind("<Double-Button-1>", lambda _e, txt=phrase: self.enqueue_speech(txt, is_quick=False))
            row_card.bind("<Enter>", lambda _e, c=row_card: c.animate_border(self.theme["accent"]), add="+")
            row_card.bind("<Leave>", lambda _e, c=row_card: c.animate_border(self.theme["border"]), add="+")

            play_btn = RoundedButton(
                rc,
                text="Tocar",
                command=lambda txt=phrase: self.enqueue_speech(txt, is_quick=False),
                radius=8,
                padx=10,
                pady=4,
                font=FONTS["semibold_sm"],
                parent_bg=t["surface"],
                bg=t["accent_soft"],
                hover_bg=t["accent"],
                fg=t["accent"],
                hover_fg=t["accent_fg"],
                icon=play_ic,
                hover_icon=play_hov_ic,
            )
            play_btn.pack(side="right")
            self._history_rows.append((row_card, lbl, play_btn))

        self.history_scroll._sync_scroll()

    def _clear_history(self):
        self.history.clear()
        self._rebuild_history_list()

    def speak_from_box(self):
        text = self.text_box.get("1.0", "end").strip()
        if not text:
            return
        self.text_box.delete("1.0", "end")
        self.speak_btn.flash(self.theme["accent_hover"], self.theme["accent_fg"], duration_ms=220)
        self.enqueue_speech(text, is_quick=False)

    def _prepare_interrupt_if_needed(self) -> threading.Event:
        with self.stop_lock:
            if self.interrupt_var.get():
                self.current_stop_event.set()
                while not self.job_queue.empty():
                    try:
                        self.job_queue.get_nowait()
                        self.job_queue.task_done()
                    except queue.Empty:
                        break
            return threading.Event()

    def _get_target_devices(self):
        targets = []
        out_name = self.output_select.get()
        if out_name in self.device_by_name:
            targets.append(self.device_by_name[out_name])
        if self.monitor_enabled.get():
            mon_name = self.monitor_select.get()
            if mon_name in self.device_by_name and mon_name != out_name:
                targets.append(self.device_by_name[mon_name])
        return targets

    def enqueue_speech(self, text: str, is_quick: bool = False):
        text = text.strip()
        if not text:
            return

        if not self.history or self.history[0] != text:
            self.history.insert(0, text)
            self.history = self.history[:40]
            self._rebuild_history_list()

        spoken_text = expand_slang(text, self.config.get("slang_dict", {})) if self.slang_var.get() else text
        self._save_current_config()
        stop_ev = self._prepare_interrupt_if_needed()
        base_rate = int(round(self.rate_var.get()))
        base_pitch = int(round(self.pitch_var.get()))

        self.job_queue.put(
            {
                "text": spoken_text,
                "config_snapshot": dict(self.config),
                "volume": int(round(self.volume_var.get())) / 100.0,
                "base_rate": base_rate,
                "base_pitch": base_pitch,
                "devices": self._get_target_devices(),
                "stop_event": stop_ev,
                "is_quick": is_quick,
            }
        )

    def _get_live_tts_params(self, base_rate: Optional[int] = None, base_pitch: Optional[int] = None):
        vol = self._live_volume
        if base_rate is None or base_pitch is None:
            return vol, 1.0, 1.0
        base_speed = max(0.5, 1.0 + base_rate / 100.0)
        cur_speed = max(0.5, 1.0 + self._live_rate / 100.0)
        rel_speed = max(0.5, min(2.0, cur_speed / base_speed))
        # Map relative pitch slider delta (-15..+15 Hz) into smooth pitch ratio
        delta_pitch = self._live_pitch - base_pitch
        rel_pitch = max(0.55, min(1.85, 2.0 ** (delta_pitch / 24.0)))
        return vol, rel_speed, rel_pitch

    def _get_live_sfx_params(self):
        rel_speed = max(0.5, min(2.0, 1.0 + self._live_rate / 100.0))
        rel_pitch = max(0.55, min(1.85, 2.0 ** (self._live_pitch / 24.0)))
        return self._live_sfx_volume, rel_speed, rel_pitch

    def play_sound_overlay(self, path: str, title: str):
        """
        Play a Soundboard effect while temporarily MUTING (never pausing!) any ongoing TTS speech.
        TTS time keeps advancing silently in parallel and immediately becomes audible again the
        instant all active Soundboard effects finish.
        """
        stop_ev = threading.Event()
        devices = self._get_target_devices()
        vol = self._live_sfx_volume

        def _sfx_worker():
            registered = False
            try:
                mtime = os.path.getmtime(path)
                cached = self._sfx_audio_cache.get(path)
                if cached is not None and cached[0] == mtime:
                    data, sr = cached[1], cached[2]
                else:
                    data, sr = load_audio_file(path)
                    if len(self._sfx_audio_cache) >= 24:
                        self._sfx_audio_cache.pop(next(iter(self._sfx_audio_cache)), None)
                    self._sfx_audio_cache[path] = (mtime, data, sr)
                if stop_ev.is_set():
                    return
                with self.stop_lock:
                    self.active_sfx_stops.add(stop_ev)
                    registered = True
                    # Mute TTS immediately without pausing its timeline
                    self.tts_mute_event.set()

                errs = play_audio_to_devices(
                    data,
                    sr,
                    devices,
                    vol,
                    stop_ev,
                    on_level=self._set_vu_sfx,
                    get_live_params=self._get_live_sfx_params,
                )
                if errs:
                    self._set_status(f"Erro SFX: {errs[0][:24]}", "danger", pulsing=False)
            except Exception as exc:
                self._set_status(f"Erro SFX: {str(exc)[:24]}", "danger", pulsing=False)
            finally:
                self._set_vu_sfx(0.0)
                if registered:
                    with self.stop_lock:
                        self.active_sfx_stops.discard(stop_ev)
                        if not self.active_sfx_stops:
                            # Unmute TTS IMMEDIATELY right where the sentence already is
                            self.tts_mute_event.clear()

        threading.Thread(target=_sfx_worker, daemon=True).start()

    def stop_all(self):
        if self.is_dictating:
            self.dictate_stop_event.set()
        self._song_stop_event.set()
        with self.stop_lock:
            self.current_stop_event.set()
            for sfx_ev in list(self.active_sfx_stops):
                sfx_ev.set()
            self.active_sfx_stops.clear()
            self.tts_mute_event.clear()
            while not self.job_queue.empty():
                try:
                    self.job_queue.get_nowait()
                    self.job_queue.task_done()
                except queue.Empty:
                    break
        self._vu_tts = 0.0
        self._vu_sfx = 0.0
        self._vu_mic = 0.0
        self._set_status("Parado", "muted", pulsing=False)

    def _set_status(self, text: str, kind: str = "success", pulsing: bool = False):
        def _apply():
            self._status_text = text
            self._status_kind = kind
            self._status_pulsing = pulsing
            self._apply_status_colors()

        self.root.after(0, _apply)

    def _worker_loop(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        while True:
            job = self.job_queue.get()
            if job is None:
                break

            stop_ev: threading.Event = job["stop_event"]
            with self.stop_lock:
                self.current_stop_event = stop_ev

            if stop_ev.is_set():
                self.job_queue.task_done()
                continue

            try:
                if job["config_snapshot"].get("engine") == "clone" and not is_voice_clone_loaded():
                    self._set_status("Iniciando VoiceStudio...", "warning", pulsing=True)
                else:
                    self._set_status("Gerando...", "warning", pulsing=True)
                data, sr, eng_used, from_cache = loop.run_until_complete(
                    synthesize_speech(
                        job["text"],
                        job["config_snapshot"],
                        self.cache,
                        stop_ev,
                        use_cache=True,
                    )
                )
                if stop_ev.is_set() or len(data) == 0:
                    self._set_status("Pronto", "success", pulsing=False)
                    self.job_queue.task_done()
                    continue

                if not from_cache:
                    self.root.after(0, self._update_cache_label)
                    if eng_used == "elevenlabs":
                        self.root.after(0, self._refresh_elevenlabs_credits_async)

                if eng_used == "kokoro-fallback":
                    self._set_status("Kokoro (local)", "warning", pulsing=True)
                elif eng_used == "offline-fallback":
                    self._set_status("Offline", "warning", pulsing=True)
                elif from_cache:
                    self._set_status("Falando (cache)", "accent", pulsing=True)
                elif eng_used == "kokoro":
                    self._set_status("Kokoro IA", "accent", pulsing=True)
                elif eng_used == "clone":
                    self.root.after(0, self._render_clone_status_pill)
                    self._set_status("VoiceStudio (GPU)", "accent", pulsing=True)
                else:
                    self._set_status("Falando", "accent", pulsing=True)

                b_rate = job.get("base_rate", 0)
                b_pitch = job.get("base_pitch", 0)
                errs = play_audio_to_devices(
                    data,
                    sr,
                    job["devices"],
                    job["volume"],
                    stop_ev,
                    on_level=self._set_vu_tts,
                    mute_event=self.tts_mute_event,
                    get_live_params=lambda br=b_rate, bp=b_pitch: self._get_live_tts_params(br, bp),
                )
                if errs:
                    self._set_status(f"Erro áudio: {errs[0][:26]}", "danger", pulsing=False)
                else:
                    self._set_status("Pronto", "success", pulsing=False)
            except ModelLicenseRequiredError:
                self._set_status("Aceite a licença OmniVoice", "warning", pulsing=False)
                self.root.after(0, self._prompt_voicestudio_license)
            except Exception as exc:
                self._set_status(f"Erro: {str(exc)[:32]}", "danger", pulsing=False)
            finally:
                self._set_vu_tts(0.0)
                self.job_queue.task_done()

    def show_discord_help(self):
        DiscordHelpDialog(
            self.root,
            theme_id=self.theme_id,
            blur_pct=self.transparent_blur,
            opacity_pct=self.transparent_opacity,
        )

    def _on_close(self):
        self._close_theme_menu()
        self.radial_overlay.close()
        self.quick_speak_overlay.close(restore_focus=False)
        for w in ([self.backdrop_win] + list(self._blur_layers)):
            if w is not None:
                try:
                    if w.winfo_exists():
                        w.destroy()
                except Exception:
                    pass
        self._save_current_config()
        self.hotkey_manager.stop()
        if self._vu_after_id:
            try:
                self.root.after_cancel(self._vu_after_id)
            except Exception:
                pass
        self.stop_all()
        shutdown_voice_clone_worker()
        self.job_queue.put(None)
        self.root.destroy()


def main():
    enable_high_dpi_antialiasing()
    set_app_user_model_id("DiscordAIMic.App.1")
    root = tk.Tk()
    DiscordTTSApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
