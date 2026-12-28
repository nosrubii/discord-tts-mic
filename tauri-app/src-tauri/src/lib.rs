use std::collections::HashMap;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::str::FromStr;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::menu::{MenuBuilder, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, RunEvent, WebviewWindow, WindowEvent};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState as GsState};

mod win_game_input;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

const BACKEND_PORT: u16 = 18765;
const BACKEND_URL: &str = "http://127.0.0.1:18765";
const DEFAULT_QUICK_SPEAK_SHORTCUT: &str = "Alt+Shift+Q";
const DEFAULT_RADIAL_SHORTCUT: &str = "Alt+Shift+R";
const DEFAULT_DICTATE_SHORTCUT: &str = "Ctrl+M";
const DEFAULT_FOCUS_SHORTCUT: &str = "Ctrl+Shift+Space";

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct BackendProcess(Mutex<Option<Child>>);

struct OverlayOpenedAt(Mutex<HashMap<String, Instant>>);

struct RadialAnalogState(Mutex<Option<win_game_input::AnalogInputSession>>);

struct QuickSpeakInputState(Mutex<Option<win_game_input::QuickSpeakInputSession>>);

struct WindowThemeState(Mutex<(String, u8, u8)>);

struct MainWindowMaxState(AtomicBool);

struct MinimizeToTrayState(AtomicBool);

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct RadialOpenedPayload {
    mode: String,
    in_game: bool,
    auto_mode: bool,
}

#[derive(Default)]
struct RegisteredShortcuts {
    quick_speak: Option<Shortcut>,
    radial: Option<Shortcut>,
    dictate: Option<Shortcut>,
    stop_all: Option<Shortcut>,
    focus_app: Option<Shortcut>,
    quick_phrases: Vec<(usize, Shortcut)>,
    sound_hotkeys: Vec<(String, Shortcut)>,
    preset_hotkeys: Vec<(String, Shortcut)>,
}

struct ShortcutRegistry(Mutex<RegisteredShortcuts>);

#[derive(Debug, Clone, Default, Deserialize)]
#[serde(rename_all = "camelCase")]
struct ShortcutsPayload {
    quick_speak: Option<String>,
    radial: Option<String>,
    dictate: Option<String>,
    stop_all: Option<String>,
    focus_app: Option<String>,
    quick_phrases: Option<Vec<String>>,
    sound_hotkeys: Option<Vec<(String, String)>>,
    preset_hotkeys: Option<Vec<(String, String)>>,
}

#[derive(Debug, Clone, Serialize)]
struct RegisterResult {
    ok: bool,
    warnings: Vec<String>,
}

fn is_port_open(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(150)).is_ok()
}

fn find_project_root() -> Option<PathBuf> {
    let candidates = [
        std::env::current_dir().ok(),
        std::env::current_exe()
            .ok()
            .and_then(|p| p.parent().map(PathBuf::from)),
    ];

    for start in candidates.into_iter().flatten() {
        let mut dir = Some(start.as_path());
        for _ in 0..8 {
            if let Some(current) = dir {
                if current.join("backend_bridge.py").is_file() {
                    return Some(current.to_path_buf());
                }
                dir = current.parent();
            } else {
                break;
            }
        }
    }

    None
}

fn normalize_shortcut(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return None;
    }
    let lower = trimmed.to_lowercase();
    if lower == "desativado" || lower == "none" || lower == "off" || lower == "disabled" {
        return None;
    }

    let mut parts: Vec<String> = Vec::new();
    for part in trimmed.split('+') {
        let p = part.trim();
        if p.is_empty() {
            continue;
        }
        let pl = p.to_lowercase();
        let mapped = match pl.as_str() {
            "ctrl" | "control" => "Control".to_string(),
            "shift" => "Shift".to_string(),
            "alt" => "Alt".to_string(),
            "meta" | "win" | "super" | "cmd" => "Super".to_string(),
            "espaço" | "espaco" | "space" | "spacebar" => "Space".to_string(),
            "esc" | "escape" => "Escape".to_string(),
            "enter" | "return" => "Enter".to_string(),
            "tab" => "Tab".to_string(),
            "backspace" => "Backspace".to_string(),
            "del" | "delete" => "Delete".to_string(),
            "ins" | "insert" => "Insert".to_string(),
            "up" | "arrowup" => "ArrowUp".to_string(),
            "down" | "arrowdown" => "ArrowDown".to_string(),
            "left" | "arrowleft" => "ArrowLeft".to_string(),
            "right" | "arrowright" => "ArrowRight".to_string(),
            _ if pl.starts_with("num") && pl.len() == 4 => {
                format!("Numpad{}", &p[3..])
            }
            _ => p.to_string(),
        };
        parts.push(mapped);
    }

    if parts.is_empty() {
        None
    } else {
        Some(parts.join("+"))
    }
}

fn load_shortcuts_from_config() -> ShortcutsPayload {
    let mut payload = ShortcutsPayload {
        quick_speak: Some(DEFAULT_QUICK_SPEAK_SHORTCUT.to_string()),
        radial: Some(DEFAULT_RADIAL_SHORTCUT.to_string()),
        dictate: Some(DEFAULT_DICTATE_SHORTCUT.to_string()),
        stop_all: None,
        focus_app: Some(DEFAULT_FOCUS_SHORTCUT.to_string()),
        quick_phrases: Some(Vec::new()),
        sound_hotkeys: Some(Vec::new()),
        preset_hotkeys: Some(Vec::new()),
    };

    let Some(root) = find_project_root() else {
        return payload;
    };
    let cfg_path = root.join("config.json");
    let Ok(content) = std::fs::read_to_string(cfg_path) else {
        return payload;
    };
    let Ok(json) = serde_json::from_str::<serde_json::Value>(&content) else {
        return payload;
    };

    if let Some(v) = json.get("quick_overlay_hotkey").and_then(|v| v.as_str()) {
        payload.quick_speak = Some(v.to_string());
    }
    if let Some(v) = json.get("radial_hotkey").and_then(|v| v.as_str()) {
        payload.radial = Some(v.to_string());
    }
    if let Some(v) = json.get("dictate_hotkey").and_then(|v| v.as_str()) {
        payload.dictate = Some(v.to_string());
    }
    if let Some(v) = json.get("stop_hotkey").and_then(|v| v.as_str()) {
        payload.stop_all = Some(v.to_string());
    }
    if let Some(v) = json.get("global_hotkey").and_then(|v| v.as_str()) {
        payload.focus_app = Some(v.to_string());
    }
    if let Some(arr) = json.get("quick_hotkeys").and_then(|v| v.as_array()) {
        let list = arr
            .iter()
            .take(10)
            .map(|v| v.as_str().unwrap_or("").to_string())
            .collect();
        payload.quick_phrases = Some(list);
    }
    if let Some(obj) = json.get("sound_hotkeys").and_then(|v| v.as_object()) {
        let list = obj
            .iter()
            .filter_map(|(name, val)| {
                let hk = val.as_str()?.trim();
                if hk.is_empty() {
                    None
                } else {
                    Some((name.clone(), hk.to_string()))
                }
            })
            .collect();
        payload.sound_hotkeys = Some(list);
    }
    if let Some(arr) = json.get("voice_presets").and_then(|v| v.as_array()) {
        let list = arr
            .iter()
            .filter_map(|item| {
                let id = item.get("id")?.as_str()?.trim();
                let hk = item.get("hotkey")?.as_str()?.trim();
                if id.is_empty() || hk.is_empty() {
                    None
                } else {
                    Some((id.to_string(), hk.to_string()))
                }
            })
            .collect();
        payload.preset_hotkeys = Some(list);
    }

    payload
}

fn load_minimize_to_tray_from_config() -> bool {
    let Some(root) = find_project_root() else {
        return true;
    };
    let cfg_path = root.join("config.json");
    let Ok(content) = std::fs::read_to_string(cfg_path) else {
        return true;
    };
    let Ok(json) = serde_json::from_str::<serde_json::Value>(&content) else {
        return true;
    };
    json.get("minimize_to_tray")
        .and_then(|v| v.as_bool())
        .unwrap_or(true)
}

fn load_radial_config() -> (bool, String, String) {
    let mut auto_mode = true;
    let mut selection_mode = "cursor".to_string();
    let mut confirm_button = "left".to_string();

    let Some(root) = find_project_root() else {
        return (auto_mode, selection_mode, confirm_button);
    };
    let cfg_path = root.join("config.json");
    let Ok(content) = std::fs::read_to_string(cfg_path) else {
        return (auto_mode, selection_mode, confirm_button);
    };
    let Ok(json) = serde_json::from_str::<serde_json::Value>(&content) else {
        return (auto_mode, selection_mode, confirm_button);
    };

    if let Some(v) = json.get("radial_auto_game_mode").and_then(|v| v.as_bool()) {
        auto_mode = v;
    }
    if let Some(v) = json.get("radial_selection_mode").and_then(|v| v.as_str()) {
        let m = v.trim().to_lowercase();
        if m == "analog" || m == "cursor" {
            selection_mode = m;
        }
    }
    if let Some(v) = json.get("radial_confirm_button").and_then(|v| v.as_str()) {
        let b = v.trim().to_lowercase();
        if !b.is_empty() {
            confirm_button = b;
        }
    }

    (auto_mode, selection_mode, confirm_button)
}

fn stop_radial_analog(app: &AppHandle) {
    let session = app
        .try_state::<RadialAnalogState>()
        .and_then(|s| s.0.lock().ok().and_then(|mut g| g.take()));
    if let Some(s) = session {
        s.stop();
    }
}

pub(crate) fn hide_radial_window(app: &AppHandle) {
    stop_radial_analog(app);
    if let Some(window) = app.get_webview_window("radial") {
        #[cfg(windows)]
        if let Ok(h) = window.hwnd() {
            let hwnd = h.0 as isize;
            win_game_input::hide_window_native(hwnd);
            win_game_input::set_window_analog_style(hwnd, false);
        }
        let _ = window.set_focusable(true);
        let _ = window.hide();
    }
}

fn stop_quick_speak_input(app: &AppHandle) {
    let session = app
        .try_state::<QuickSpeakInputState>()
        .and_then(|s| s.0.lock().ok().and_then(|mut g| g.take()));
    if let Some(s) = session {
        s.stop();
    }
}

pub(crate) fn hide_quick_speak_window(app: &AppHandle) {
    stop_quick_speak_input(app);
    if let Some(window) = app.get_webview_window("quick-speak") {
        #[cfg(windows)]
        if let Ok(h) = window.hwnd() {
            let hwnd = h.0 as isize;
            win_game_input::hide_window_native(hwnd);
            win_game_input::set_window_no_activate_style(hwnd, false);
        }
        let _ = window.set_focusable(true);
        let _ = window.hide();
    }
}

fn spawn_backend() -> Option<Child> {
    if is_port_open(BACKEND_PORT) {
        eprintln!(
            "[tauri-core] Backend bridge already listening on 127.0.0.1:{BACKEND_PORT}; reusing."
        );
        return None;
    }

    let root = match find_project_root() {
        Some(path) => path,
        None => {
            eprintln!("[tauri-core] Could not locate backend_bridge.py from cwd or exe path.");
            return None;
        }
    };

    let venv_python = root.join(".venv").join("Scripts").join("python.exe");
    let python_exe = if venv_python.is_file() {
        venv_python
    } else {
        eprintln!(
            "[tauri-core] .venv python not found at {}; falling back to 'python'.",
            venv_python.display()
        );
        PathBuf::from("python")
    };

    let mut cmd = Command::new(&python_exe);
    cmd.current_dir(&root)
        .arg("backend_bridge.py")
        .arg("--port")
        .arg(BACKEND_PORT.to_string())
        .stdin(Stdio::null())
        .stdout(Stdio::null());

    #[cfg(debug_assertions)]
    cmd.stderr(Stdio::inherit());
    #[cfg(not(debug_assertions))]
    cmd.stderr(Stdio::null());

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    match cmd.spawn() {
        Ok(child) => {
            eprintln!(
                "[tauri-core] Spawned backend bridge (pid={}) from {}",
                child.id(),
                root.display()
            );
            Some(child)
        }
        Err(err) => {
            eprintln!("[tauri-core] Failed to spawn backend bridge: {err}");
            None
        }
    }
}

fn stop_backend(app: &AppHandle) {
    if let Some(state) = app.try_state::<BackendProcess>() {
        if let Ok(mut guard) = state.0.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
                eprintln!("[tauri-core] Backend bridge stopped cleanly.");
            }
        }
    }
}

fn position_overlay_at_cursor(app: &AppHandle, window: &WebviewWindow, label: &str) {
    let cursor = match app.cursor_position() {
        Ok(pos) => pos,
        Err(_) => {
            let _ = window.center();
            return;
        }
    };

    let (logical_w, logical_h) = match label {
        "quick-speak" => (560.0_f64, 92.0_f64),
        "radial" => (460.0_f64, 460.0_f64),
        _ => (460.0_f64, 460.0_f64),
    };

    let target_monitor = window
        .available_monitors()
        .ok()
        .and_then(|monitors| {
            monitors.into_iter().find(|m| {
                let mp = m.position();
                let ms = m.size();
                cursor.x >= mp.x as f64
                    && cursor.x < (mp.x as f64 + ms.width as f64)
                    && cursor.y >= mp.y as f64
                    && cursor.y < (mp.y as f64 + ms.height as f64)
            })
        })
        .or_else(|| window.current_monitor().ok().flatten());

    let (w, h) = if let Some(ref m) = target_monitor {
        let scale = m.scale_factor();
        let current_scale = window.scale_factor().unwrap_or(scale);
        if (current_scale - scale).abs() > 0.01 {
            (logical_w * scale, logical_h * scale)
        } else if let Ok(size) = window.outer_size() {
            (size.width as f64, size.height as f64)
        } else {
            (logical_w * scale, logical_h * scale)
        }
    } else if let Ok(size) = window.outer_size() {
        (size.width as f64, size.height as f64)
    } else {
        (logical_w, logical_h)
    };

    let mut x = cursor.x - w / 2.0;
    let mut y = cursor.y - h / 2.0;

    if let Some(m) = target_monitor {
        let wa = m.work_area();
        let min_x = wa.position.x as f64 + 8.0;
        let min_y = wa.position.y as f64 + 8.0;
        let max_x = (wa.position.x as f64 + wa.size.width as f64 - w - 8.0).max(min_x);
        let max_y = (wa.position.y as f64 + wa.size.height as f64 - h - 8.0).max(min_y);
        x = x.clamp(min_x, max_x);
        y = y.clamp(min_y, max_y);
    }

    let _ = window.set_position(PhysicalPosition::new(x.round() as i32, y.round() as i32));
}

fn toggle_window_by_label(app: &AppHandle, label: &str) -> Result<(), String> {
    let window = app
        .get_webview_window(label)
        .ok_or_else(|| format!("Window '{label}' not found"))?;

    let is_visible = if label == "radial" || label == "quick-speak" {
        #[cfg(windows)]
        let native_vis = window
            .hwnd()
            .ok()
            .map(|h| win_game_input::is_window_visible_native(h.0 as isize))
            .unwrap_or(false);
        #[cfg(not(windows))]
        let native_vis = false;
        native_vis || window.is_visible().unwrap_or(false)
    } else {
        window.is_visible().map_err(|e| e.to_string())?
    };
    if is_visible {
        if label == "radial" {
            hide_radial_window(app);
        } else if label == "quick-speak" {
            hide_quick_speak_window(app);
        } else {
            window.hide().map_err(|e| e.to_string())?;
        }
        return Ok(());
    }

    let _ = window.set_shadow(false);

    if label == "quick-speak" {
        let own_app_fg = win_game_input::is_own_process_foreground();
        stop_quick_speak_input(app);

        #[cfg(windows)]
        let hwnd_raw = window.hwnd().ok().map(|h| h.0 as isize);
        #[cfg(not(windows))]
        let hwnd_raw: Option<isize> = None;

        if own_app_fg {
            // Own app is focused — open in native interactive mode so typing works directly
            let _ = window.set_focusable(true);
            if let Some(hwnd) = hwnd_raw {
                win_game_input::set_window_no_activate_style(hwnd, false);
            }
            position_overlay_at_cursor(app, &window, label);
            if let Some(state) = app.try_state::<OverlayOpenedAt>() {
                if let Ok(mut guard) = state.0.lock() {
                    guard.insert(label.to_string(), Instant::now());
                }
            }
            window.show().map_err(|e| e.to_string())?;
            let _ = window.set_focus();
            let _ = app.emit_to(
                "quick-speak",
                "quick-speak:opened",
                serde_json::json!({ "capturing": false }),
            );
            return Ok(());
        }

        let (in_game, _exe) = win_game_input::detect_foreground_game();

        if in_game {
            if let Some((cx, cy)) = win_game_input::get_foreground_monitor_center() {
                let size = window.outer_size().unwrap_or(tauri::PhysicalSize {
                    width: 560,
                    height: 92,
                });
                let x = cx - (size.width as i32) / 2;
                let y = cy - (size.height as i32) / 2;
                let _ = window.set_position(PhysicalPosition::new(x, y));
            } else {
                let _ = window.center();
            }
        } else {
            position_overlay_at_cursor(app, &window, label);
        }

        let _ = window.set_focusable(false);
        if let Some(hwnd) = hwnd_raw {
            win_game_input::set_window_no_activate_style(hwnd, true);
        }
        // Must call window.show() so WebView2 sets ICoreWebView2Controller::put_IsVisible(TRUE)
        let _ = window.show();
        if let Some(hwnd) = hwnd_raw {
            win_game_input::set_window_no_activate_style(hwnd, true);
            win_game_input::show_window_no_activate(hwnd);
        }

        let session =
            win_game_input::QuickSpeakInputSession::start(app.clone(), hwnd_raw.unwrap_or(0));
        if let Some(state) = app.try_state::<QuickSpeakInputState>() {
            if let Ok(mut guard) = state.0.lock() {
                *guard = Some(session);
            }
        }
        let _ = app.emit_to(
            "quick-speak",
            "quick-speak:opened",
            serde_json::json!({ "capturing": true }),
        );
        return Ok(());
    }

    if label == "radial" {
        let (in_game, _exe) = win_game_input::detect_foreground_game();
        let (auto_mode, manual_mode, confirm_btn) = load_radial_config();
        let effective_mode = if auto_mode {
            if in_game {
                "analog"
            } else {
                "cursor"
            }
        } else if manual_mode == "analog" {
            "analog"
        } else {
            "cursor"
        };

        #[cfg(windows)]
        let hwnd_raw = window.hwnd().ok().map(|h| h.0 as isize);
        #[cfg(not(windows))]
        let hwnd_raw: Option<isize> = None;

        if effective_mode == "analog" {
            stop_radial_analog(app);
            if in_game {
                if let Some((cx, cy)) = win_game_input::get_foreground_monitor_center() {
                    let size = window.outer_size().unwrap_or(tauri::PhysicalSize {
                        width: 460,
                        height: 460,
                    });
                    let x = cx - (size.width as i32) / 2;
                    let y = cy - (size.height as i32) / 2;
                    let _ = window.set_position(PhysicalPosition::new(x, y));
                } else {
                    let _ = window.center();
                }
            } else {
                position_overlay_at_cursor(app, &window, label);
            }

            let _ = window.set_focusable(false);
            if let Some(hwnd) = hwnd_raw {
                win_game_input::set_window_analog_style(hwnd, true);
            }
            // Must call window.show() so WebView2 sets ICoreWebView2Controller::put_IsVisible(TRUE)
            let _ = window.show();
            if let Some(hwnd) = hwnd_raw {
                win_game_input::set_window_analog_style(hwnd, true);
                win_game_input::show_window_no_activate(hwnd);
            }

            let session = win_game_input::AnalogInputSession::start(app.clone(), confirm_btn);
            if let Some(state) = app.try_state::<RadialAnalogState>() {
                if let Ok(mut guard) = state.0.lock() {
                    *guard = Some(session);
                }
            }
        } else {
            stop_radial_analog(app);
            let _ = window.set_focusable(true);
            if let Some(hwnd) = hwnd_raw {
                win_game_input::set_window_analog_style(hwnd, false);
            }
            position_overlay_at_cursor(app, &window, label);
            if let Some(state) = app.try_state::<OverlayOpenedAt>() {
                if let Ok(mut guard) = state.0.lock() {
                    guard.insert(label.to_string(), Instant::now());
                }
            }
            window.show().map_err(|e| e.to_string())?;
            let _ = window.set_focus();
        }

        let _ = app.emit_to(
            "radial",
            "radial:opened",
            RadialOpenedPayload {
                mode: effective_mode.to_string(),
                in_game,
                auto_mode,
            },
        );
        return Ok(());
    }

    position_overlay_at_cursor(app, &window, label);
    if let Some(state) = app.try_state::<OverlayOpenedAt>() {
        if let Ok(mut guard) = state.0.lock() {
            guard.insert(label.to_string(), Instant::now());
        }
    }
    window.show().map_err(|e| e.to_string())?;
    let _ = window.set_focus();
    Ok(())
}

fn focus_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn try_register_one(
    gs: &tauri_plugin_global_shortcut::GlobalShortcut<tauri::Wry>,
    label: &str,
    raw: Option<String>,
    warnings: &mut Vec<String>,
) -> Option<Shortcut> {
    let raw_str = raw?;
    let Some(norm) = normalize_shortcut(&raw_str) else {
        return None;
    };
    if matches!(
        norm.as_str(),
        "Escape" | "Enter" | "Space" | "Tab" | "Backspace"
    ) {
        let msg = format!(
            "{label} ({norm}): atalho global sem modificador ignorado para não bloquear o sistema"
        );
        eprintln!("[tauri-core] {msg}");
        warnings.push(msg);
        return None;
    }
    match Shortcut::from_str(&norm) {
        Ok(shortcut) => match gs.register(shortcut) {
            Ok(()) => Some(shortcut),
            Err(err) => {
                let msg = format!("{label} ({norm}): {err}");
                eprintln!("[tauri-core] Shortcut register failed — {msg}");
                warnings.push(msg);
                None
            }
        },
        Err(err) => {
            let msg = format!("{label} ({raw_str}): {err}");
            eprintln!("[tauri-core] Shortcut parse failed — {msg}");
            warnings.push(msg);
            None
        }
    }
}

fn apply_shortcuts(app: &AppHandle, payload: ShortcutsPayload) -> RegisterResult {
    let gs = app.global_shortcut();

    let prev = {
        let state = app.state::<ShortcutRegistry>();
        let lock_res = state.0.lock().map(|mut guard| std::mem::take(&mut *guard));
        match lock_res {
            Ok(old) => old,
            Err(_) => {
                return RegisterResult {
                    ok: false,
                    warnings: vec!["Failed to lock shortcut registry".to_string()],
                }
            }
        }
    };

    if let Some(s) = prev.quick_speak {
        let _ = gs.unregister(s);
    }
    if let Some(s) = prev.radial {
        let _ = gs.unregister(s);
    }
    if let Some(s) = prev.dictate {
        let _ = gs.unregister(s);
    }
    if let Some(s) = prev.stop_all {
        let _ = gs.unregister(s);
    }
    if let Some(s) = prev.focus_app {
        let _ = gs.unregister(s);
    }
    for (_, s) in prev.quick_phrases {
        let _ = gs.unregister(s);
    }
    for (_, s) in prev.sound_hotkeys {
        let _ = gs.unregister(s);
    }
    for (_, s) in prev.preset_hotkeys {
        let _ = gs.unregister(s);
    }

    let mut warnings = Vec::new();
    let mut next = RegisteredShortcuts::default();

    next.quick_speak = try_register_one(gs, "Fala Rápida", payload.quick_speak, &mut warnings);
    next.radial = try_register_one(gs, "Roda Radial", payload.radial, &mut warnings);
    next.dictate = try_register_one(gs, "Ditar", payload.dictate, &mut warnings);
    next.stop_all = try_register_one(gs, "Parar Tudo", payload.stop_all, &mut warnings);
    next.focus_app = try_register_one(gs, "Focar App", payload.focus_app, &mut warnings);

    if let Some(list) = payload.quick_phrases {
        for (idx, raw) in list.into_iter().take(10).enumerate() {
            let label = format!("Frase {}", idx + 1);
            if let Some(sc) = try_register_one(gs, &label, Some(raw), &mut warnings) {
                next.quick_phrases.push((idx, sc));
            }
        }
    }

    if let Some(list) = payload.sound_hotkeys {
        for (name, raw) in list {
            let label = format!("Som ({name})");
            if let Some(sc) = try_register_one(gs, &label, Some(raw), &mut warnings) {
                next.sound_hotkeys.push((name, sc));
            }
        }
    }

    if let Some(list) = payload.preset_hotkeys {
        for (id, raw) in list {
            let label = format!("Preset ({id})");
            if let Some(sc) = try_register_one(gs, &label, Some(raw), &mut warnings) {
                next.preset_hotkeys.push((id, sc));
            }
        }
    }

    if let Ok(mut guard) = app.state::<ShortcutRegistry>().0.lock() {
        *guard = next;
    }

    RegisterResult {
        ok: warnings.is_empty(),
        warnings,
    }
}

#[tauri::command]
fn get_backend_url() -> String {
    BACKEND_URL.to_string()
}

fn apply_window_theme_native(window: &WebviewWindow, theme_id: &str, opacity: u8, blur: u8) {
    #[cfg(windows)]
    {
        let _ = window_vibrancy::clear_acrylic(window);
        let _ = window_vibrancy::clear_blur(window);

        if theme_id.eq_ignore_ascii_case("glass") {
            let op = opacity.clamp(20, 100);
            let bl = blur.min(100);
            // Smoothly scale frost density with blur level while honoring opacity
            let base_alpha = (op as f32 / 100.0) * 195.0;
            let frost_boost = (bl as f32 / 100.0) * 32.0;
            let alpha = (base_alpha + frost_boost).clamp(18.0, 235.0) as u8;

            if bl == 0 {
                // Crystal clear glass — no DWM blur
            } else if let Err(err) =
                window_vibrancy::apply_acrylic(window, Some((14, 16, 26, alpha)))
            {
                eprintln!("[tauri-core] Failed to apply Windows acrylic vibrancy: {err}");
            }
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (window, theme_id, opacity, blur);
    }
}

fn reapply_main_theme(app: &AppHandle, window: &WebviewWindow) {
    let (theme_id, op, bl) = app
        .try_state::<WindowThemeState>()
        .and_then(|s| s.0.lock().ok().map(|g| g.clone()))
        .unwrap_or_else(|| ("dark".to_string(), 82, 45));
    apply_window_theme_native(window, &theme_id, op, bl);
}

#[tauri::command]
fn set_window_theme(
    app: AppHandle,
    window: WebviewWindow,
    theme_id: String,
    opacity: Option<u8>,
    blur: Option<u8>,
) -> Result<(), String> {
    let op = opacity.unwrap_or(82).clamp(20, 100);
    let bl = blur.unwrap_or(45).min(100);
    if let Some(state) = app.try_state::<WindowThemeState>() {
        if let Ok(mut guard) = state.0.lock() {
            *guard = (theme_id.clone(), op, bl);
        }
    }
    apply_window_theme_native(&window, &theme_id, op, bl);
    Ok(())
}

#[tauri::command]
fn set_always_on_top(window: WebviewWindow, enabled: bool) -> Result<(), String> {
    window.set_always_on_top(enabled).map_err(|e| e.to_string())
}

#[tauri::command]
fn toggle_quick_speak(app: AppHandle) -> Result<(), String> {
    toggle_window_by_label(&app, "quick-speak")
}

#[tauri::command]
fn toggle_radial(app: AppHandle) -> Result<(), String> {
    toggle_window_by_label(&app, "radial")
}

#[tauri::command]
fn hide_overlay(app: AppHandle, label: String) -> Result<(), String> {
    if label == "quick-speak" {
        hide_quick_speak_window(&app);
        return Ok(());
    }
    if label == "radial" {
        hide_radial_window(&app);
        return Ok(());
    }
    if let Some(window) = app.get_webview_window(&label) {
        window.hide().map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[tauri::command]
fn register_shortcuts(app: AppHandle, payload: ShortcutsPayload) -> Result<RegisterResult, String> {
    Ok(apply_shortcuts(&app, payload))
}

#[tauri::command]
fn set_clipboard_text(text: String) -> Result<(), String> {
    win_game_input::set_clipboard_text(&text)
}

#[tauri::command]
fn set_minimize_to_tray(app: AppHandle, enabled: bool) {
    if let Some(state) = app.try_state::<MinimizeToTrayState>() {
        state.0.store(enabled, Ordering::SeqCst);
    }
}

#[tauri::command]
fn set_autostart(enabled: bool) -> Result<(), String> {
    #[cfg(windows)]
    {
        const RUN_KEY: &str = "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run";
        const VALUE_NAME: &str = "DiscordAIMic";

        let mut cmd = Command::new("reg.exe");
        cmd.creation_flags(CREATE_NO_WINDOW);

        if enabled {
            let exe = std::env::current_exe().map_err(|e| e.to_string())?;
            let value_data = format!("\"{}\" --minimized", exe.display());
            let output = cmd
                .args([
                    "add",
                    RUN_KEY,
                    "/v",
                    VALUE_NAME,
                    "/t",
                    "REG_SZ",
                    "/d",
                    &value_data,
                    "/f",
                ])
                .output()
                .map_err(|e| e.to_string())?;
            if !output.status.success() {
                return Err(String::from_utf8_lossy(&output.stderr).trim().to_string());
            }
        } else {
            let output = cmd
                .args(["delete", RUN_KEY, "/v", VALUE_NAME, "/f"])
                .output()
                .map_err(|e| e.to_string())?;
            // Treat "not found" as already disabled
            if !output.status.success() {
                let stderr = String::from_utf8_lossy(&output.stderr).to_lowercase();
                if !stderr.contains("unable to find") && !stderr.contains("não pôde localizar") {
                    return Err(stderr.trim().to_string());
                }
            }
        }
    }
    #[cfg(not(windows))]
    {
        let _ = enabled;
    }
    Ok(())
}

#[tauri::command]
fn get_autostart() -> bool {
    #[cfg(windows)]
    {
        const RUN_KEY: &str = "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run";
        const VALUE_NAME: &str = "DiscordAIMic";
        let mut cmd = Command::new("reg.exe");
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd.args(["query", RUN_KEY, "/v", VALUE_NAME])
            .output()
            .map(|o| o.status.success())
            .unwrap_or(false)
    }
    #[cfg(not(windows))]
    {
        false
    }
}

#[tauri::command]
async fn pick_save_zip_file(app: AppHandle) -> Result<Option<String>, String> {
    let result = tauri::async_runtime::spawn_blocking(move || {
        app.dialog()
            .file()
            .add_filter("Backup ZIP", &["zip"])
            .set_file_name("discord-ai-mic-backup.zip")
            .blocking_save_file()
    })
    .await
    .map_err(|e| e.to_string())?;

    Ok(result.map(|p| p.to_string()))
}

#[tauri::command]
async fn pick_open_zip_file(app: AppHandle) -> Result<Option<String>, String> {
    let result = tauri::async_runtime::spawn_blocking(move || {
        app.dialog()
            .file()
            .add_filter("Backup ZIP", &["zip"])
            .blocking_pick_file()
    })
    .await
    .map_err(|e| e.to_string())?;

    Ok(result.map(|p| p.to_string()))
}

#[tauri::command]
fn window_minimize(window: WebviewWindow) {
    let _ = window.minimize();
}

#[tauri::command]
fn window_toggle_maximize(window: WebviewWindow) {
    match window.is_maximized() {
        Ok(true) => {
            let _ = window.unmaximize();
        }
        Ok(false) => {
            let _ = window.maximize();
        }
        Err(_) => {}
    }
}

#[tauri::command]
fn window_close(window: WebviewWindow) {
    let _ = window.close();
}

#[tauri::command]
fn open_sounds_dir() -> Result<(), String> {
    let root = find_project_root()
        .ok_or_else(|| "Diretório do projeto não encontrado.".to_string())?;
    let sounds_dir = root.join("sounds");
    let _ = std::fs::create_dir_all(&sounds_dir);
    #[cfg(windows)]
    {
        Command::new("explorer")
            .arg(&sounds_dir)
            .spawn()
            .map_err(|e| e.to_string())?;
    }
    #[cfg(not(windows))]
    {
        let _ = sounds_dir;
    }
    Ok(())
}

#[tauri::command]
async fn pick_audio_file(app: AppHandle) -> Result<Option<String>, String> {
    let result = tauri::async_runtime::spawn_blocking(move || {
        app.dialog()
            .file()
            .add_filter(
                "Áudio",
                &["wav", "mp3", "ogg", "flac", "m4a", "aac", "wma", "opus"],
            )
            .blocking_pick_file()
    })
    .await
    .map_err(|e| e.to_string())?;

    Ok(result.map(|p| p.to_string()))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .manage(BackendProcess(Mutex::new(None)))
        .manage(OverlayOpenedAt(Mutex::new(HashMap::new())))
        .manage(RadialAnalogState(Mutex::new(None)))
        .manage(QuickSpeakInputState(Mutex::new(None)))
        .manage(WindowThemeState(Mutex::new(("dark".to_string(), 82, 45))))
        .manage(MainWindowMaxState(AtomicBool::new(false)))
        .manage(MinimizeToTrayState(AtomicBool::new(
            load_minimize_to_tray_from_config(),
        )))
        .manage(ShortcutRegistry(Mutex::new(RegisteredShortcuts::default())))
        .on_window_event(|window, event| {
            let label = window.label();
            if label == "main" {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    let minimize_to_tray = window
                        .app_handle()
                        .try_state::<MinimizeToTrayState>()
                        .map(|s| s.0.load(Ordering::SeqCst))
                        .unwrap_or(true);
                    if minimize_to_tray {
                        api.prevent_close();
                        let _ = window.hide();
                        return;
                    }
                }
                if let WindowEvent::Resized(_) = event {
                    let is_max = window.is_maximized().unwrap_or(false);
                    let app = window.app_handle();
                    let changed = app
                        .try_state::<MainWindowMaxState>()
                        .map(|s| s.0.swap(is_max, Ordering::SeqCst) != is_max)
                        .unwrap_or(false);
                    if changed {
                        let _ = app.emit("window:maximized", is_max);
                        #[cfg(windows)]
                        if let Ok(h) = window.hwnd() {
                            win_game_input::set_window_rounded_corners(h.0 as isize, !is_max);
                        }
                        if let Some(w) = app.get_webview_window("main") {
                            reapply_main_theme(app, &w);
                        }
                        let app_clone = app.clone();
                        std::thread::spawn(move || {
                            std::thread::sleep(Duration::from_millis(120));
                            let app_inner = app_clone.clone();
                            let _ = app_clone.run_on_main_thread(move || {
                                if let Some(w) = app_inner.get_webview_window("main") {
                                    reapply_main_theme(&app_inner, &w);
                                }
                            });
                        });
                    }
                }
                return;
            }
            if label != "quick-speak" && label != "radial" {
                return;
            }
            if let WindowEvent::Focused(false) = event {
                if label == "quick-speak" {
                    let qs_active = window
                        .app_handle()
                        .try_state::<QuickSpeakInputState>()
                        .and_then(|s| s.0.lock().ok().map(|g| g.is_some()))
                        .unwrap_or(false);
                    if qs_active {
                        return;
                    }
                }
                if label == "radial" {
                    let analog_active = window
                        .app_handle()
                        .try_state::<RadialAnalogState>()
                        .and_then(|s| s.0.lock().ok().map(|g| g.is_some()))
                        .unwrap_or(false);
                    if analog_active {
                        return;
                    }
                }
                let elapsed_ok = window
                    .app_handle()
                    .try_state::<OverlayOpenedAt>()
                    .and_then(|s| s.0.lock().ok().and_then(|g| g.get(label).copied()))
                    .map(|t| t.elapsed() >= Duration::from_millis(180))
                    .unwrap_or(true);
                if elapsed_ok {
                    let _ = window.hide();
                }
            }
        })
        .plugin(tauri_plugin_dialog::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, event| {
                    enum Action {
                        QuickSpeak,
                        Radial,
                        Dictate,
                        StopAll,
                        FocusApp,
                        QuickPhrase(usize),
                        PlaySound(String),
                        ApplyPreset(String),
                    }
                    let action = app.try_state::<ShortcutRegistry>().and_then(|state| {
                        let guard = state.0.lock().ok()?;
                        if guard.quick_speak.as_ref() == Some(shortcut) {
                            return Some(Action::QuickSpeak);
                        }
                        if guard.radial.as_ref() == Some(shortcut) {
                            return Some(Action::Radial);
                        }
                        if guard.dictate.as_ref() == Some(shortcut) {
                            return Some(Action::Dictate);
                        }
                        if guard.stop_all.as_ref() == Some(shortcut) {
                            return Some(Action::StopAll);
                        }
                        if guard.focus_app.as_ref() == Some(shortcut) {
                            return Some(Action::FocusApp);
                        }
                        for (idx, sc) in &guard.quick_phrases {
                            if sc == shortcut {
                                return Some(Action::QuickPhrase(*idx));
                            }
                        }
                        for (name, sc) in &guard.sound_hotkeys {
                            if sc == shortcut {
                                return Some(Action::PlaySound(name.clone()));
                            }
                        }
                        for (id, sc) in &guard.preset_hotkeys {
                            if sc == shortcut {
                                return Some(Action::ApplyPreset(id.clone()));
                            }
                        }
                        None
                    });

                    if let Some(act) = action {
                        if matches!(act, Action::Dictate) {
                            match event.state() {
                                GsState::Pressed => {
                                    let _ = app.emit("shortcut:dictate-down", ());
                                    let _ = app.emit("shortcut:dictate", ());
                                }
                                GsState::Released => {
                                    let _ = app.emit("shortcut:dictate-up", ());
                                }
                            }
                            return;
                        }

                        if event.state() != GsState::Pressed {
                            return;
                        }

                        match act {
                            Action::QuickSpeak => {
                                let _ = toggle_window_by_label(app, "quick-speak");
                            }
                            Action::Radial => {
                                let _ = toggle_window_by_label(app, "radial");
                            }
                            Action::Dictate => {}
                            Action::StopAll => {
                                let _ = app.emit("shortcut:stop-all", ());
                            }
                            Action::FocusApp => {
                                focus_main_window(app);
                            }
                            Action::QuickPhrase(idx) => {
                                let _ = app.emit("shortcut:quick-phrase", idx);
                            }
                            Action::PlaySound(name) => {
                                let _ = app.emit("shortcut:play-sound", name);
                            }
                            Action::ApplyPreset(id) => {
                                let _ = app.emit("shortcut:apply-preset", id);
                            }
                        }
                    }
                })
                .build(),
        )
        .setup(|app| {
            let child = spawn_backend();
            if let Ok(mut guard) = app.state::<BackendProcess>().0.lock() {
                *guard = child;
            }

            let initial_shortcuts = load_shortcuts_from_config();
            let _ = apply_shortcuts(app.handle(), initial_shortcuts);

            // System Tray icon + menu
            let open_item =
                MenuItem::with_id(app, "open", "Abrir Discord AI Mic", true, None::<&str>)?;
            let toggle_monitor_item = MenuItem::with_id(
                app,
                "toggle_monitor",
                "Alternar Monitor",
                true,
                None::<&str>,
            )?;
            let stop_all_item =
                MenuItem::with_id(app, "stop_all", "Parar Tudo", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "Sair", true, None::<&str>)?;
            let tray_menu = MenuBuilder::new(app)
                .items(&[&open_item, &toggle_monitor_item, &stop_all_item, &quit_item])
                .build()?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&tray_menu)
                .tooltip("Discord AI Mic")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => focus_main_window(app),
                    "toggle_monitor" => {
                        let _ = app.emit("tray:toggle-monitor", ());
                    }
                    "stop_all" => {
                        let _ = app.emit("shortcut:stop-all", ());
                    }
                    "quit" => {
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        focus_main_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon().cloned() {
                tray_builder = tray_builder.icon(icon);
            }
            let _ = tray_builder.build(app)?;

            if std::env::args().any(|a| a == "--minimized") {
                if let Some(win) = app.get_webview_window("main") {
                    let _ = win.hide();
                }
            }

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_backend_url,
            set_window_theme,
            set_always_on_top,
            toggle_quick_speak,
            toggle_radial,
            hide_overlay,
            register_shortcuts,
            set_clipboard_text,
            set_minimize_to_tray,
            set_autostart,
            get_autostart,
            pick_save_zip_file,
            pick_open_zip_file,
            window_minimize,
            window_toggle_maximize,
            window_close,
            open_sounds_dir,
            pick_audio_file,
        ])
        .build(tauri::generate_context!())
        .expect("error while building Discord AI Mic");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            stop_quick_speak_input(app_handle);
            stop_radial_analog(app_handle);
            stop_backend(app_handle);
        }
    });
}
