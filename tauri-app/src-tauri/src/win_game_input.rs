use serde::Serialize;

#[derive(Debug, Clone, Serialize)]
pub struct DeltaPayload {
    pub dx: i32,
    pub dy: i32,
}

#[derive(Debug, Clone, Serialize)]
pub struct QuickSpeakTextPayload {
    pub text: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct QuickSpeakKeyPayload {
    pub kind: &'static str,
    pub ctrl: bool,
    pub shift: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct QuickSpeakSubmitPayload {
    pub force_interrupt: bool,
}

#[cfg(windows)]
mod imp {
    use std::cell::Cell;
    use std::ffi::OsString;
    use std::mem::{size_of, zeroed};
    use std::os::windows::ffi::OsStringExt;
    use std::path::Path;
    use std::sync::atomic::{AtomicBool, AtomicIsize, Ordering};
    use std::sync::{mpsc, Arc, Mutex, OnceLock};
    use std::thread;
    use std::time::{Duration, Instant};

    use tauri::{AppHandle, Emitter};

    use super::{
        DeltaPayload, QuickSpeakKeyPayload, QuickSpeakSubmitPayload, QuickSpeakTextPayload,
    };

    type HWND = isize;
    type HANDLE = isize;
    type HMONITOR = isize;
    type WPARAM = usize;
    type LPARAM = isize;
    type LRESULT = isize;
    type BOOL = i32;
    type DWORD = u32;
    type UINT = u32;

    type WndProc = unsafe extern "system" fn(HWND, UINT, WPARAM, LPARAM) -> LRESULT;

    const PROCESS_QUERY_LIMITED_INFORMATION: DWORD = 0x1000;
    const QUNS_RUNNING_D3D_FULL_SCREEN: i32 = 3;
    const CURSOR_SHOWING: DWORD = 0x0000_0001;
    const MONITOR_DEFAULTTONEAREST: DWORD = 2;
    const GWL_STYLE: i32 = -16;
    const GWL_EXSTYLE: i32 = -20;
    const GWLP_USERDATA: i32 = -21;
    const WS_CAPTION: u32 = 0x00C0_0000;
    const WS_EX_TRANSPARENT: isize = 0x0000_0020;
    const WS_EX_TOOLWINDOW: isize = 0x0000_0080;
    const WS_EX_TOPMOST: isize = 0x0000_0008;
    const WS_EX_NOACTIVATE: isize = 0x0800_0000;
    const HWND_TOPMOST: HWND = -1;
    const HWND_MESSAGE: HWND = -3;
    const SW_HIDE: i32 = 0;
    const SW_SHOWNOACTIVATE: i32 = 4;
    const SWP_NOSIZE: UINT = 0x0001;
    const SWP_NOMOVE: UINT = 0x0002;
    const SWP_NOACTIVATE: UINT = 0x0010;
    const SWP_FRAMECHANGED: UINT = 0x0020;
    const SWP_SHOWWINDOW: UINT = 0x0040;
    const DWMWA_WINDOW_CORNER_PREFERENCE: DWORD = 33;
    const DWMWCP_DONOTROUND: u32 = 1;
    const DWMWCP_ROUND: u32 = 2;

    const WM_DESTROY: UINT = 0x0002;
    const WM_CLOSE: UINT = 0x0010;
    const WM_QUIT: UINT = 0x0012;
    const WM_NCCREATE: UINT = 0x0081;
    const WM_INPUT: UINT = 0x00FF;
    const WM_KEYDOWN: UINT = 0x0100;
    const WM_SYSKEYDOWN: UINT = 0x0104;
    const WM_LBUTTONDOWN: UINT = 0x0201;
    const WM_RBUTTONDOWN: UINT = 0x0204;
    const WM_MBUTTONDOWN: UINT = 0x0207;

    const WH_KEYBOARD_LL: i32 = 13;
    const WH_MOUSE_LL: i32 = 14;
    const LLKHF_INJECTED: DWORD = 0x10;
    const LLKHF_ALTDOWN: DWORD = 0x20;

    const RIDEV_REMOVE: DWORD = 0x0000_0001;
    const RIDEV_INPUTSINK: DWORD = 0x0000_0100;
    const RID_INPUT: UINT = 0x1000_0003;
    const RIM_TYPEMOUSE: DWORD = 0;
    const RIM_TYPEKEYBOARD: DWORD = 1;
    const MOUSE_MOVE_ABSOLUTE: u16 = 0x0001;
    const RI_MOUSE_LEFT_BUTTON_DOWN: u16 = 0x0001;
    const RI_MOUSE_RIGHT_BUTTON_DOWN: u16 = 0x0004;
    const RI_MOUSE_MIDDLE_BUTTON_DOWN: u16 = 0x0010;

    const VK_BACK: u16 = 0x08;
    const VK_TAB: u16 = 0x09;
    const VK_RETURN: u16 = 0x0D;
    const VK_SHIFT: u16 = 0x10;
    const VK_CONTROL: u16 = 0x11;
    const VK_MENU: u16 = 0x12;
    const VK_CAPITAL: u16 = 0x14;
    const VK_ESCAPE: u16 = 0x1B;
    const VK_SPACE: u16 = 0x20;
    const VK_END: u16 = 0x23;
    const VK_HOME: u16 = 0x24;
    const VK_LEFT: u16 = 0x25;
    const VK_RIGHT: u16 = 0x27;
    const VK_DELETE: u16 = 0x2E;
    const VK_A: u16 = 0x41;
    const VK_C: u16 = 0x43;
    const VK_V: u16 = 0x56;
    const VK_X: u16 = 0x58;
    const VK_Y: u16 = 0x59;
    const VK_Z: u16 = 0x5A;
    const VK_LWIN: u16 = 0x5B;
    const VK_RWIN: u16 = 0x5C;
    const VK_F1: u16 = 0x70;
    const VK_F24: u16 = 0x87;
    const VK_LSHIFT: u16 = 0xA0;
    const VK_RSHIFT: u16 = 0xA1;
    const VK_LCONTROL: u16 = 0xA2;
    const VK_RCONTROL: u16 = 0xA3;
    const VK_LMENU: u16 = 0xA4;
    const VK_RMENU: u16 = 0xA5;
    const VK_PACKET: u16 = 0xE7;

    const CF_UNICODETEXT: UINT = 13;
    const GMEM_MOVEABLE: UINT = 0x0002;

    const EXCLUDED_EXES: &[&str] = &[
        "explorer.exe",
        "shellexperiencehost.exe",
        "searchhost.exe",
        "startmenuexperiencehost.exe",
        "applicationframehost.exe",
        "discord.exe",
        "discordptb.exe",
        "discordcanary.exe",
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "opera.exe",
        "operagx.exe",
        "brave.exe",
        "vivaldi.exe",
        "code.exe",
        "devenv.exe",
        "rider64.exe",
        "idea64.exe",
        "windowsterminal.exe",
        "powershell.exe",
        "pwsh.exe",
        "cmd.exe",
        "conhost.exe",
        "notepad.exe",
        "notepad++.exe",
        "spotify.exe",
        "vlc.exe",
        "mpv.exe",
        "mpc-hc64.exe",
        "obs64.exe",
        "telegram.exe",
        "whatsapp.exe",
        "slack.exe",
        "teams.exe",
        "steamwebhelper.exe",
        "epicgameslauncher.exe",
        "battle.net.exe",
        "discord-ai-mic.exe",
        "antigravity.exe",
        "cursor.exe",
        "dwm.exe",
        "taskmgr.exe",
        "lockapp.exe",
    ];

    const GAME_PATH_MARKERS: &[&str] = &[
        "\\steamapps\\common\\",
        "\\epic games\\",
        "\\riot games\\",
        "\\xboxgames\\",
        "\\ea games\\",
        "\\origin games\\",
        "\\ubisoft game launcher\\games\\",
        "\\gog galaxy\\games\\",
        "\\rockstar games\\",
        "\\blizzard\\",
        "\\minecraft\\",
        "\\hoyoverse\\",
        "\\genshin impact\\",
    ];

    const KNOWN_GAME_EXES: &[&str] = &[
        "cs2.exe",
        "gta5.exe",
        "fivem_gtaprocess.exe",
        "league of legends.exe",
        "overwatch.exe",
        "r5apex.exe",
        "eldenring.exe",
        "cyberpunk2077.exe",
        "bg3.exe",
        "robloxplayerbeta.exe",
    ];

    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct POINT {
        x: i32,
        y: i32,
    }

    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct RECT {
        left: i32,
        top: i32,
        right: i32,
        bottom: i32,
    }

    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct MONITORINFO {
        cb_size: DWORD,
        rc_monitor: RECT,
        rc_work: RECT,
        dw_flags: DWORD,
    }

    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct CURSORINFO {
        cb_size: DWORD,
        flags: DWORD,
        h_cursor: isize,
        pt_screen_pos: POINT,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct RAWINPUTDEVICE {
        us_usage_page: u16,
        us_usage: u16,
        dw_flags: DWORD,
        hwnd_target: HWND,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct RAWINPUTHEADER {
        dw_type: DWORD,
        dw_size: DWORD,
        h_device: HANDLE,
        w_param: WPARAM,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct RAWMOUSE {
        us_flags: u16,
        _pad: u16,
        us_button_flags: u16,
        us_button_data: u16,
        ul_raw_buttons: u32,
        l_last_x: i32,
        l_last_y: i32,
        ul_extra_information: u32,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct RAWKEYBOARD {
        make_code: u16,
        flags: u16,
        reserved: u16,
        v_key: u16,
        message: UINT,
        extra_information: u32,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct KBDLLHOOKSTRUCT {
        vk_code: DWORD,
        scan_code: DWORD,
        flags: DWORD,
        time: DWORD,
        dw_extra_info: usize,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    struct MSLLHOOKSTRUCT {
        pt: POINT,
        mouse_data: DWORD,
        flags: DWORD,
        time: DWORD,
        dw_extra_info: usize,
    }

    #[repr(C)]
    struct MSG {
        hwnd: HWND,
        message: UINT,
        w_param: WPARAM,
        l_param: LPARAM,
        time: DWORD,
        pt: POINT,
    }

    #[repr(C)]
    struct CREATESTRUCTW {
        lp_create_params: *mut core::ffi::c_void,
        h_instance: isize,
        h_menu: isize,
        hwnd_parent: HWND,
        cy: i32,
        cx: i32,
        y: i32,
        x: i32,
        style: i32,
        lpsz_name: *const u16,
        lpsz_class: *const u16,
        dw_ex_style: DWORD,
    }

    #[repr(C)]
    struct WNDCLASSW {
        style: UINT,
        lpfn_wnd_proc: WndProc,
        cb_cls_extra: i32,
        cb_wnd_extra: i32,
        h_instance: isize,
        h_icon: isize,
        h_cursor: isize,
        hbr_background: isize,
        lpsz_menu_name: *const u16,
        lpsz_class_name: *const u16,
    }

    #[link(name = "dwmapi")]
    extern "system" {
        fn DwmSetWindowAttribute(
            hwnd: HWND,
            dw_attribute: DWORD,
            pv_attribute: *const core::ffi::c_void,
            cb_attribute: DWORD,
        ) -> i32;
    }

    #[link(name = "user32")]
    extern "system" {
        fn GetForegroundWindow() -> HWND;
        fn GetDesktopWindow() -> HWND;
        fn GetShellWindow() -> HWND;
        fn GetWindowThreadProcessId(hwnd: HWND, lpdw_process_id: *mut DWORD) -> DWORD;
        fn GetCursorInfo(pci: *mut CURSORINFO) -> BOOL;
        fn GetClipCursor(lp_rect: *mut RECT) -> BOOL;
        fn GetWindowRect(hwnd: HWND, lp_rect: *mut RECT) -> BOOL;
        fn MonitorFromWindow(hwnd: HWND, dw_flags: DWORD) -> HMONITOR;
        fn GetMonitorInfoW(h_monitor: HMONITOR, lpmi: *mut MONITORINFO) -> BOOL;
        fn GetWindowLongPtrW(hwnd: HWND, n_index: i32) -> isize;
        fn SetWindowLongPtrW(hwnd: HWND, n_index: i32, dw_new_long: isize) -> isize;
        fn SetWindowPos(
            hwnd: HWND,
            hwnd_insert_after: HWND,
            x: i32,
            y: i32,
            cx: i32,
            cy: i32,
            u_flags: UINT,
        ) -> BOOL;
        fn ShowWindow(hwnd: HWND, n_cmd_show: i32) -> BOOL;
        fn IsWindowVisible(hwnd: HWND) -> BOOL;
        fn RegisterClassW(lp_wnd_class: *const WNDCLASSW) -> u16;
        fn CreateWindowExW(
            dw_ex_style: DWORD,
            lp_class_name: *const u16,
            lp_window_name: *const u16,
            dw_style: DWORD,
            x: i32,
            y: i32,
            n_width: i32,
            n_height: i32,
            hwnd_parent: HWND,
            h_menu: isize,
            h_instance: isize,
            lp_param: *mut core::ffi::c_void,
        ) -> HWND;
        fn DestroyWindow(hwnd: HWND) -> BOOL;
        fn DefWindowProcW(hwnd: HWND, msg: UINT, w_param: WPARAM, l_param: LPARAM) -> LRESULT;
        fn GetMessageW(
            lp_msg: *mut MSG,
            hwnd: HWND,
            w_msg_filter_min: UINT,
            w_msg_filter_max: UINT,
        ) -> BOOL;
        fn TranslateMessage(lp_msg: *const MSG) -> BOOL;
        fn DispatchMessageW(lp_msg: *const MSG) -> LRESULT;
        fn PostMessageW(hwnd: HWND, msg: UINT, w_param: WPARAM, l_param: LPARAM) -> BOOL;
        fn PostThreadMessageW(
            id_thread: DWORD,
            msg: UINT,
            w_param: WPARAM,
            l_param: LPARAM,
        ) -> BOOL;
        fn PostQuitMessage(n_exit_code: i32);
        fn SetWindowsHookExW(
            id_hook: i32,
            lpfn: unsafe extern "system" fn(i32, WPARAM, LPARAM) -> LRESULT,
            hmod: isize,
            dw_thread_id: DWORD,
        ) -> isize;
        fn UnhookWindowsHookEx(hhk: isize) -> BOOL;
        fn CallNextHookEx(hhk: isize, n_code: i32, w_param: WPARAM, l_param: LPARAM) -> LRESULT;
        fn GetAsyncKeyState(v_key: i32) -> i16;
        fn GetKeyState(n_virt_key: i32) -> i16;
        fn GetKeyboardLayout(id_thread: DWORD) -> isize;
        fn ToUnicodeEx(
            w_virt_key: UINT,
            w_scan_code: UINT,
            lp_key_state: *const u8,
            pwsz_buff: *mut u16,
            cch_buff: i32,
            w_flags: UINT,
            dwhkl: isize,
        ) -> i32;
        fn RegisterRawInputDevices(
            p_raw_input_devices: *const RAWINPUTDEVICE,
            ui_num_devices: UINT,
            cb_size: UINT,
        ) -> BOOL;
        fn GetRawInputData(
            h_raw_input: isize,
            ui_command: UINT,
            p_data: *mut core::ffi::c_void,
            pcb_size: *mut UINT,
            cb_size_header: UINT,
        ) -> UINT;
        fn OpenClipboard(hwnd_new_owner: HWND) -> BOOL;
        fn CloseClipboard() -> BOOL;
        fn EmptyClipboard() -> BOOL;
        fn GetClipboardData(u_format: UINT) -> HANDLE;
        fn SetClipboardData(u_format: UINT, h_mem: HANDLE) -> HANDLE;
        fn WindowFromPoint(point: POINT) -> HWND;
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn OpenProcess(dw_desired_access: DWORD, b_inherit_handle: BOOL, dw_process_id: DWORD)
            -> HANDLE;
        fn CloseHandle(h_object: HANDLE) -> BOOL;
        fn QueryFullProcessImageNameW(
            h_process: HANDLE,
            dw_flags: DWORD,
            lp_exe_name: *mut u16,
            lpdw_size: *mut DWORD,
        ) -> BOOL;
        fn GetModuleHandleW(lp_module_name: *const u16) -> isize;
        fn GetCurrentThreadId() -> DWORD;
        fn GlobalAlloc(u_flags: UINT, dw_bytes: usize) -> HANDLE;
        fn GlobalLock(h_mem: HANDLE) -> *mut core::ffi::c_void;
        fn GlobalUnlock(h_mem: HANDLE) -> BOOL;
        fn GlobalFree(h_mem: HANDLE) -> HANDLE;
    }

    #[link(name = "shell32")]
    extern "system" {
        fn SHQueryUserNotificationState(pquns: *mut i32) -> i32;
    }

    fn query_process_exe_path(hwnd: HWND) -> Option<String> {
        let mut pid: DWORD = 0;
        unsafe {
            GetWindowThreadProcessId(hwnd, &mut pid);
        }
        if pid == 0 {
            return None;
        }
        let handle = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid) };
        if handle == 0 {
            return None;
        }
        let mut buf = vec![0u16; 1024];
        let mut size = buf.len() as DWORD;
        let ok = unsafe { QueryFullProcessImageNameW(handle, 0, buf.as_mut_ptr(), &mut size) };
        unsafe {
            CloseHandle(handle);
        }
        if ok == 0 || size == 0 {
            return None;
        }
        let path = OsString::from_wide(&buf[..size as usize]);
        Some(path.to_string_lossy().into_owned())
    }

    fn get_monitor_rect_for_hwnd(hwnd: HWND) -> Option<RECT> {
        let hmon = unsafe { MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) };
        if hmon == 0 {
            return None;
        }
        let mut mi = MONITORINFO {
            cb_size: size_of::<MONITORINFO>() as DWORD,
            ..Default::default()
        };
        let ok = unsafe { GetMonitorInfoW(hmon, &mut mi) };
        if ok == 0 {
            None
        } else {
            Some(mi.rc_monitor)
        }
    }

    pub fn detect_foreground_game() -> (bool, Option<String>) {
        let hwnd = unsafe { GetForegroundWindow() };
        if hwnd == 0 {
            return (false, None);
        }
        let desktop = unsafe { GetDesktopWindow() };
        let shell = unsafe { GetShellWindow() };
        if hwnd == desktop || hwnd == shell {
            return (false, None);
        }

        let full_path_raw = query_process_exe_path(hwnd);
        let full_path_lower = full_path_raw
            .as_deref()
            .map(|p| p.to_lowercase())
            .unwrap_or_default();
        let exe_name = full_path_raw
            .as_deref()
            .and_then(|p| Path::new(p).file_name())
            .map(|n| n.to_string_lossy().to_lowercase());

        if let Some(ref exe) = exe_name {
            if EXCLUDED_EXES.contains(&exe.as_str()) {
                return (false, Some(exe.clone()));
            }
        }

        // Signal 1: Direct3D Exclusive Fullscreen
        let mut quns: i32 = 0;
        let hr = unsafe { SHQueryUserNotificationState(&mut quns) };
        if hr == 0 && quns == QUNS_RUNNING_D3D_FULL_SCREEN {
            return (true, exe_name);
        }

        let mon_rect = get_monitor_rect_for_hwnd(hwnd);

        // Signal 2: Hidden or Clipped Cursor (FPS/TPS)
        let mut ci = CURSORINFO {
            cb_size: size_of::<CURSORINFO>() as DWORD,
            ..Default::default()
        };
        let cursor_hidden = unsafe { GetCursorInfo(&mut ci) } != 0 && (ci.flags & CURSOR_SHOWING) == 0;

        let mut clip = RECT::default();
        let cursor_clipped = if unsafe { GetClipCursor(&mut clip) } != 0 {
            if let Some(mr) = mon_rect {
                let clip_w = clip.right - clip.left;
                let clip_h = clip.bottom - clip.top;
                let mon_w = mr.right - mr.left;
                let mon_h = mr.bottom - mr.top;
                clip_w > 0 && clip_h > 0 && (clip_w < mon_w - 4 || clip_h < mon_h - 4)
            } else {
                false
            }
        } else {
            false
        };

        if cursor_hidden || cursor_clipped {
            return (true, exe_name);
        }

        // Compute window rect coverage for Signal 3 (javaw.exe) and Signal 4 (borderless fullscreen)
        let mut win_rect = RECT::default();
        let has_win_rect = unsafe { GetWindowRect(hwnd, &mut win_rect) } != 0;
        let covers_screen = if has_win_rect {
            if let Some(mr) = mon_rect {
                let win_w = (win_rect.right - win_rect.left) as f64;
                let win_h = (win_rect.bottom - win_rect.top) as f64;
                let mon_w = (mr.right - mr.left).max(1) as f64;
                let mon_h = (mr.bottom - mr.top).max(1) as f64;
                win_w >= mon_w * 0.98 && win_h >= mon_h * 0.98
            } else {
                false
            }
        } else {
            false
        };

        // Signal 3: Known game library path or executable
        if GAME_PATH_MARKERS.iter().any(|m| full_path_lower.contains(m)) {
            return (true, exe_name);
        }
        if let Some(ref exe) = exe_name {
            if exe.ends_with("-win64-shipping.exe")
                || exe.ends_with("-win64-test.exe")
                || KNOWN_GAME_EXES.contains(&exe.as_str())
                || (exe == "javaw.exe" && covers_screen)
            {
                return (true, exe_name);
            }
        }

        // Signal 4: Borderless Fullscreen (no caption bar, >= 98% monitor area)
        if covers_screen {
            let style = unsafe { GetWindowLongPtrW(hwnd, GWL_STYLE) } as u32;
            if (style & WS_CAPTION) == 0 {
                return (true, exe_name);
            }
        }

        (false, exe_name)
    }

    pub fn set_window_analog_style(hwnd_raw: isize, enabled: bool) {
        if hwnd_raw == 0 {
            return;
        }
        unsafe {
            let mut ex = GetWindowLongPtrW(hwnd_raw, GWL_EXSTYLE);
            if enabled {
                ex |= WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW;
            } else {
                ex &= !(WS_EX_NOACTIVATE | WS_EX_TRANSPARENT);
            }
            SetWindowLongPtrW(hwnd_raw, GWL_EXSTYLE, ex);
            SetWindowPos(
                hwnd_raw,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            );
        }
    }

    pub fn is_window_visible_native(hwnd_raw: isize) -> bool {
        if hwnd_raw == 0 {
            return false;
        }
        unsafe { IsWindowVisible(hwnd_raw) != 0 }
    }

    pub fn hide_window_native(hwnd_raw: isize) {
        if hwnd_raw == 0 {
            return;
        }
        unsafe {
            ShowWindow(hwnd_raw, SW_HIDE);
        }
    }

    pub fn show_window_no_activate(hwnd_raw: isize) {
        if hwnd_raw == 0 {
            return;
        }
        unsafe {
            ShowWindow(hwnd_raw, SW_SHOWNOACTIVATE);
            SetWindowPos(
                hwnd_raw,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            );
        }
    }

    pub fn set_window_no_activate_style(hwnd_raw: isize, enabled: bool) {
        if hwnd_raw == 0 {
            return;
        }
        unsafe {
            let mut ex = GetWindowLongPtrW(hwnd_raw, GWL_EXSTYLE);
            if enabled {
                ex |= WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW;
                ex &= !WS_EX_TRANSPARENT;
            } else {
                ex &= !WS_EX_NOACTIVATE;
            }
            SetWindowLongPtrW(hwnd_raw, GWL_EXSTYLE, ex);
            SetWindowPos(
                hwnd_raw,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            );
        }
    }

    pub fn set_window_rounded_corners(hwnd_raw: isize, rounded: bool) {
        if hwnd_raw == 0 {
            return;
        }
        let pref: u32 = if rounded {
            DWMWCP_ROUND
        } else {
            DWMWCP_DONOTROUND
        };
        unsafe {
            let _ = DwmSetWindowAttribute(
                hwnd_raw,
                DWMWA_WINDOW_CORNER_PREFERENCE,
                &pref as *const u32 as *const core::ffi::c_void,
                size_of::<u32>() as DWORD,
            );
        }
    }

    pub fn get_foreground_monitor_center() -> Option<(i32, i32)> {
        let hwnd = unsafe { GetForegroundWindow() };
        if hwnd == 0 {
            return None;
        }
        let mr = get_monitor_rect_for_hwnd(hwnd)?;
        Some(((mr.left + mr.right) / 2, (mr.top + mr.bottom) / 2))
    }

    pub fn is_own_process_foreground() -> bool {
        let hwnd = unsafe { GetForegroundWindow() };
        if hwnd == 0 {
            return false;
        }
        let mut pid: DWORD = 0;
        unsafe {
            GetWindowThreadProcessId(hwnd, &mut pid);
        }
        pid != 0 && pid == std::process::id()
    }

    pub fn get_clipboard_text() -> Option<String> {
        unsafe {
            if OpenClipboard(0) == 0 {
                return None;
            }
            let h_mem = GetClipboardData(CF_UNICODETEXT);
            if h_mem == 0 {
                CloseClipboard();
                return None;
            }
            let ptr = GlobalLock(h_mem) as *const u16;
            if ptr.is_null() {
                CloseClipboard();
                return None;
            }
            let mut len = 0usize;
            while len < 16_384 && *ptr.add(len) != 0 {
                len += 1;
            }
            let slice = std::slice::from_raw_parts(ptr, len);
            let text = String::from_utf16_lossy(slice);
            GlobalUnlock(h_mem);
            CloseClipboard();
            let normalized = text
                .replace("\r\n", " ")
                .replace('\r', " ")
                .replace('\n', " ");
            if normalized.is_empty() {
                None
            } else {
                Some(normalized)
            }
        }
    }

    pub fn set_clipboard_text(text: &str) -> Result<(), String> {
        let utf16: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
        let byte_len = utf16.len() * size_of::<u16>();
        unsafe {
            let h_mem = GlobalAlloc(GMEM_MOVEABLE, byte_len);
            if h_mem == 0 {
                return Err("Falha ao alocar memória para área de transferência.".to_string());
            }
            let dst = GlobalLock(h_mem) as *mut u16;
            if dst.is_null() {
                GlobalFree(h_mem);
                return Err("Falha ao travar memória da área de transferência.".to_string());
            }
            std::ptr::copy_nonoverlapping(utf16.as_ptr(), dst, utf16.len());
            GlobalUnlock(h_mem);

            if OpenClipboard(0) == 0 {
                GlobalFree(h_mem);
                return Err("Não foi possível abrir a área de transferência.".to_string());
            }
            EmptyClipboard();
            let res = SetClipboardData(CF_UNICODETEXT, h_mem);
            CloseClipboard();
            if res == 0 {
                GlobalFree(h_mem);
                return Err("Falha ao gravar texto na área de transferência.".to_string());
            }
        }
        Ok(())
    }

    fn is_windows_input_popup_hwnd(hwnd: HWND) -> bool {
        if hwnd == 0 {
            return false;
        }
        let Some(full_path) = query_process_exe_path(hwnd) else {
            return false;
        };
        let Some(exe) = Path::new(&full_path)
            .file_name()
            .map(|n| n.to_string_lossy().to_lowercase())
        else {
            return false;
        };
        matches!(
            exe.as_str(),
            "textinputhost.exe"
                | "windowsinternal.composableshell.experiences.textinput.inputapp.exe"
        )
    }

    struct RawInputContext {
        app: AppHandle,
        confirm_button: String,
        stopped: Arc<AtomicBool>,
        pending_dx: Cell<i32>,
        pending_dy: Cell<i32>,
        last_emit: Cell<Instant>,
    }

    fn flush_pending_delta(ctx: &RawInputContext) {
        let dx = ctx.pending_dx.replace(0);
        let dy = ctx.pending_dy.replace(0);
        if dx != 0 || dy != 0 {
            ctx.last_emit.set(Instant::now());
            let _ = ctx
                .app
                .emit_to("radial", "radial:analog-delta", DeltaPayload { dx, dy });
        }
    }

    fn trigger_cancel(hwnd: HWND, ctx: &RawInputContext) {
        if ctx.stopped.swap(true, Ordering::SeqCst) {
            return;
        }
        unsafe {
            PostMessageW(hwnd, WM_CLOSE, 0, 0);
        }
        let app_clone = ctx.app.clone();
        let _ = ctx.app.run_on_main_thread(move || {
            crate::hide_radial_window(&app_clone);
            let _ = app_clone.emit_to("radial", "radial:analog-cancel", ());
        });
    }

    fn to_wide_null(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    fn register_raw_devices(hwnd: HWND, remove: bool) {
        let flags = if remove { RIDEV_REMOVE } else { RIDEV_INPUTSINK };
        let target = if remove { 0 } else { hwnd };
        let devices = [
            RAWINPUTDEVICE {
                us_usage_page: 0x01,
                us_usage: 0x02, // Mouse
                dw_flags: flags,
                hwnd_target: target,
            },
            RAWINPUTDEVICE {
                us_usage_page: 0x01,
                us_usage: 0x06, // Keyboard
                dw_flags: flags,
                hwnd_target: target,
            },
        ];
        unsafe {
            RegisterRawInputDevices(
                devices.as_ptr(),
                devices.len() as UINT,
                size_of::<RAWINPUTDEVICE>() as UINT,
            );
        }
    }

    unsafe extern "system" fn raw_input_wnd_proc(
        hwnd: HWND,
        msg: UINT,
        w_param: WPARAM,
        l_param: LPARAM,
    ) -> LRESULT {
        match msg {
            WM_NCCREATE => {
                let cs = l_param as *const CREATESTRUCTW;
                if !cs.is_null() {
                    SetWindowLongPtrW(hwnd, GWLP_USERDATA, (*cs).lp_create_params as isize);
                }
                1
            }
            WM_INPUT => {
                let ctx_ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *const RawInputContext;
                if !ctx_ptr.is_null() {
                    let ctx = &*ctx_ptr;
                    if ctx.stopped.load(Ordering::Relaxed) {
                        return 0;
                    }
                    let header_size = size_of::<RAWINPUTHEADER>() as UINT;
                    let mut size: UINT = 0;
                    GetRawInputData(
                        l_param,
                        RID_INPUT,
                        std::ptr::null_mut(),
                        &mut size,
                        header_size,
                    );
                    if size >= header_size && size <= 1024 {
                        let mut buf = vec![0u8; size as usize];
                        let copied = GetRawInputData(
                            l_param,
                            RID_INPUT,
                            buf.as_mut_ptr() as *mut core::ffi::c_void,
                            &mut size,
                            header_size,
                        );
                        if copied != u32::MAX && (copied as usize) >= size_of::<RAWINPUTHEADER>() {
                            let header =
                                std::ptr::read_unaligned(buf.as_ptr() as *const RAWINPUTHEADER);
                            let data_offset = size_of::<RAWINPUTHEADER>();

                            if header.dw_type == RIM_TYPEMOUSE
                                && (copied as usize) >= data_offset + size_of::<RAWMOUSE>()
                            {
                                let mouse = std::ptr::read_unaligned(
                                    buf.as_ptr().add(data_offset) as *const RAWMOUSE,
                                );
                                if (mouse.us_flags & MOUSE_MOVE_ABSOLUTE) == 0
                                    && (mouse.l_last_x != 0 || mouse.l_last_y != 0)
                                {
                                    ctx.pending_dx
                                        .set(ctx.pending_dx.get().saturating_add(mouse.l_last_x));
                                    ctx.pending_dy
                                        .set(ctx.pending_dy.get().saturating_add(mouse.l_last_y));
                                    if ctx.last_emit.get().elapsed() >= Duration::from_millis(16) {
                                        flush_pending_delta(ctx);
                                    }
                                }
                                let bf = mouse.us_button_flags;
                                let confirm = ctx.confirm_button.as_str();
                                if (bf & RI_MOUSE_LEFT_BUTTON_DOWN) != 0 && confirm == "left" {
                                    flush_pending_delta(ctx);
                                    let _ = ctx.app.emit_to("radial", "radial:analog-confirm", ());
                                } else if (bf & RI_MOUSE_RIGHT_BUTTON_DOWN) != 0 {
                                    if confirm == "right" {
                                        flush_pending_delta(ctx);
                                        let _ =
                                            ctx.app.emit_to("radial", "radial:analog-confirm", ());
                                    } else {
                                        trigger_cancel(hwnd, ctx);
                                    }
                                } else if (bf & RI_MOUSE_MIDDLE_BUTTON_DOWN) != 0
                                    && confirm == "middle"
                                {
                                    flush_pending_delta(ctx);
                                    let _ = ctx.app.emit_to("radial", "radial:analog-confirm", ());
                                }
                            } else if header.dw_type == RIM_TYPEKEYBOARD
                                && (copied as usize) >= data_offset + size_of::<RAWKEYBOARD>()
                            {
                                let kb = std::ptr::read_unaligned(
                                    buf.as_ptr().add(data_offset) as *const RAWKEYBOARD,
                                );
                                if kb.message == WM_KEYDOWN || kb.message == WM_SYSKEYDOWN {
                                    let confirm = ctx.confirm_button.as_str();
                                    if kb.v_key == VK_ESCAPE {
                                        trigger_cancel(hwnd, ctx);
                                    } else if kb.v_key == VK_RETURN && confirm == "enter" {
                                        flush_pending_delta(ctx);
                                        let _ =
                                            ctx.app.emit_to("radial", "radial:analog-confirm", ());
                                    } else if kb.v_key == VK_SPACE && confirm == "space" {
                                        flush_pending_delta(ctx);
                                        let _ =
                                            ctx.app.emit_to("radial", "radial:analog-confirm", ());
                                    }
                                }
                            }
                        }
                    }
                }
                0
            }
            WM_CLOSE => {
                register_raw_devices(hwnd, true);
                DestroyWindow(hwnd);
                0
            }
            WM_DESTROY => {
                PostQuitMessage(0);
                0
            }
            _ => DefWindowProcW(hwnd, msg, w_param, l_param),
        }
    }

    pub struct AnalogInputSession {
        hwnd: Arc<AtomicIsize>,
        stopped: Arc<AtomicBool>,
    }

    impl AnalogInputSession {
        pub fn start(app: AppHandle, confirm_button: String) -> Self {
            let hwnd_ref = Arc::new(AtomicIsize::new(0));
            let hwnd_thread = Arc::clone(&hwnd_ref);
            let stopped_ref = Arc::new(AtomicBool::new(false));
            let stopped_thread = Arc::clone(&stopped_ref);
            let (ready_tx, ready_rx) = mpsc::channel::<()>();

            thread::spawn(move || {
                let class_name = to_wide_null("DiscordAiMicRadialRawInput");
                let win_name = to_wide_null("DiscordAiMicRawInputSink");
                let h_instance = unsafe { GetModuleHandleW(std::ptr::null()) };

                let wc = WNDCLASSW {
                    style: 0,
                    lpfn_wnd_proc: raw_input_wnd_proc,
                    cb_cls_extra: 0,
                    cb_wnd_extra: 0,
                    h_instance,
                    h_icon: 0,
                    h_cursor: 0,
                    hbr_background: 0,
                    lpsz_menu_name: std::ptr::null(),
                    lpsz_class_name: class_name.as_ptr(),
                };
                unsafe {
                    RegisterClassW(&wc);
                }

                let ctx = Box::new(RawInputContext {
                    app,
                    confirm_button: confirm_button.trim().to_lowercase(),
                    stopped: stopped_thread,
                    pending_dx: Cell::new(0),
                    pending_dy: Cell::new(0),
                    last_emit: Cell::new(Instant::now()),
                });
                let ctx_ptr = Box::into_raw(ctx);

                let hwnd = unsafe {
                    CreateWindowExW(
                        0,
                        class_name.as_ptr(),
                        win_name.as_ptr(),
                        0,
                        0,
                        0,
                        0,
                        0,
                        HWND_MESSAGE,
                        0,
                        h_instance,
                        ctx_ptr as *mut core::ffi::c_void,
                    )
                };

                if hwnd == 0 {
                    let _ = unsafe { Box::from_raw(ctx_ptr) };
                    let _ = ready_tx.send(());
                    return;
                }

                hwnd_thread.store(hwnd, Ordering::SeqCst);
                register_raw_devices(hwnd, false);
                let _ = ready_tx.send(());

                let mut msg: MSG = unsafe { zeroed() };
                while unsafe { GetMessageW(&mut msg, 0, 0, 0) } > 0 {
                    unsafe {
                        TranslateMessage(&msg);
                        DispatchMessageW(&msg);
                    }
                }

                hwnd_thread.store(0, Ordering::SeqCst);
                let _ = unsafe { Box::from_raw(ctx_ptr) };
            });

            let _ = ready_rx.recv();

            Self {
                hwnd: hwnd_ref,
                stopped: stopped_ref,
            }
        }

        fn shutdown(&mut self) {
            self.stopped.store(true, Ordering::SeqCst);
            let hwnd = self.hwnd.swap(0, Ordering::SeqCst);
            if hwnd != 0 {
                unsafe {
                    PostMessageW(hwnd, WM_CLOSE, 0, 0);
                }
            }
        }

        pub fn stop(mut self) {
            self.shutdown();
        }
    }

    impl Drop for AnalogInputSession {
        fn drop(&mut self) {
            self.shutdown();
        }
    }

    enum QuickHookEvent {
        Text(String),
        Key(&'static str, bool, bool),
        Paste,
        Submit(bool),
        Close,
    }

    #[derive(Clone)]
    struct QuickSpeakHookCtx {
        tx: mpsc::Sender<QuickHookEvent>,
        stopped: Arc<AtomicBool>,
        thread_id: u32,
        overlay_hwnd: HWND,
        opened_at: Instant,
    }

    static QUICK_HOOK_CTX: OnceLock<Mutex<Option<QuickSpeakHookCtx>>> = OnceLock::new();

    fn quick_hook_store() -> &'static Mutex<Option<QuickSpeakHookCtx>> {
        QUICK_HOOK_CTX.get_or_init(|| Mutex::new(None))
    }

    fn request_quick_close(ctx: &QuickSpeakHookCtx) {
        if ctx.stopped.swap(true, Ordering::SeqCst) {
            return;
        }
        unsafe {
            PostThreadMessageW(ctx.thread_id, WM_QUIT, 0, 0);
        }
        let _ = ctx.tx.send(QuickHookEvent::Close);
    }

    unsafe extern "system" fn ll_mouse_proc(
        n_code: i32,
        w_param: WPARAM,
        l_param: LPARAM,
    ) -> LRESULT {
        if n_code >= 0 && l_param != 0 {
            let msg = w_param as UINT;
            if msg == WM_LBUTTONDOWN || msg == WM_RBUTTONDOWN || msg == WM_MBUTTONDOWN {
                let ctx_opt = quick_hook_store().lock().ok().and_then(|g| {
                    g.as_ref()
                        .filter(|c| !c.stopped.load(Ordering::Relaxed))
                        .cloned()
                });
                if let Some(ctx) = ctx_opt {
                    if ctx.overlay_hwnd != 0
                        && ctx.opened_at.elapsed() >= Duration::from_millis(180)
                    {
                        let ms = *(l_param as *const MSLLHOOKSTRUCT);
                        let mut rect = RECT::default();
                        if GetWindowRect(ctx.overlay_hwnd, &mut rect) != 0 {
                            let inside = ms.pt.x >= rect.left
                                && ms.pt.x <= rect.right
                                && ms.pt.y >= rect.top
                                && ms.pt.y <= rect.bottom;
                            if !inside {
                                let clicked_hwnd = WindowFromPoint(ms.pt);
                                let fg_hwnd = GetForegroundWindow();
                                if !is_windows_input_popup_hwnd(clicked_hwnd)
                                    && !is_windows_input_popup_hwnd(fg_hwnd)
                                {
                                    request_quick_close(&ctx);
                                }
                            }
                        }
                    }
                }
            }
        }
        CallNextHookEx(0, n_code, w_param, l_param)
    }

    fn is_async_key_down(vk: u16) -> bool {
        unsafe { (GetAsyncKeyState(vk as i32) as u16 & 0x8000) != 0 }
    }

    fn is_pure_modifier_or_fn(vk: u16) -> bool {
        matches!(
            vk,
            VK_SHIFT
                | VK_CONTROL
                | VK_MENU
                | VK_LSHIFT
                | VK_RSHIFT
                | VK_LCONTROL
                | VK_RCONTROL
                | VK_LMENU
                | VK_RMENU
                | VK_LWIN
                | VK_RWIN
                | VK_CAPITAL
                | VK_TAB
                | VK_F1..=VK_F24
        )
    }

    unsafe extern "system" fn ll_keyboard_proc(
        n_code: i32,
        w_param: WPARAM,
        l_param: LPARAM,
    ) -> LRESULT {
        if n_code < 0 || l_param == 0 {
            return CallNextHookEx(0, n_code, w_param, l_param);
        }

        let ctx = {
            let Ok(guard) = quick_hook_store().lock() else {
                return CallNextHookEx(0, n_code, w_param, l_param);
            };
            match guard.as_ref() {
                Some(c) if !c.stopped.load(Ordering::Relaxed) => c.clone(),
                _ => return CallNextHookEx(0, n_code, w_param, l_param),
            }
        };

        let kb = *(l_param as *const KBDLLHOOKSTRUCT);
        let msg = w_param as UINT;
        if msg != WM_KEYDOWN && msg != WM_SYSKEYDOWN {
            // Always pass through WM_KEYUP / WM_SYSKEYUP so movement keys never stick
            return CallNextHookEx(0, n_code, w_param, l_param);
        }

        let vk = kb.vk_code as u16;
        let shift = is_async_key_down(VK_SHIFT)
            || is_async_key_down(VK_LSHIFT)
            || is_async_key_down(VK_RSHIFT);
        let ctrl = is_async_key_down(VK_CONTROL)
            || is_async_key_down(VK_LCONTROL)
            || is_async_key_down(VK_RCONTROL);

        if (kb.flags & LLKHF_INJECTED) != 0 {
            // Capture Win+V clipboard history paste (injected Ctrl+V)
            if vk == VK_V && ctrl {
                let _ = ctx.tx.send(QuickHookEvent::Paste);
                return 1;
            }
            // Capture Win+. emoji/symbol picker injection (VK_PACKET)
            if vk == VK_PACKET {
                if let Some(ch) = char::from_u32(kb.scan_code) {
                    if ch >= ' ' {
                        let _ = ctx.tx.send(QuickHookEvent::Text(ch.to_string()));
                        return 1;
                    }
                }
            }
            return CallNextHookEx(0, n_code, w_param, l_param);
        }

        // Let Win+V / Win+. popup handle arrows, Enter, Esc, etc. while focused
        if is_windows_input_popup_hwnd(GetForegroundWindow()) {
            return CallNextHookEx(0, n_code, w_param, l_param);
        }

        // Let Windows shortcuts (Win+V, Win+., Win+Tab, etc.) pass through
        if is_async_key_down(VK_LWIN) || is_async_key_down(VK_RWIN) {
            return CallNextHookEx(0, n_code, w_param, l_param);
        }

        if is_pure_modifier_or_fn(vk) {
            return CallNextHookEx(0, n_code, w_param, l_param);
        }

        // Use LLKHF_ALTDOWN instead of stale GetAsyncKeyState(VK_MENU) right after Alt+T
        let alt = (kb.flags & LLKHF_ALTDOWN) != 0;
        let caps = (GetKeyState(VK_CAPITAL as i32) & 1) != 0;

        if alt && !ctrl {
            return CallNextHookEx(0, n_code, w_param, l_param);
        }

        if ctrl && !alt {
            match vk {
                VK_A => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("select_all", true, shift));
                    return 1;
                }
                VK_C => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("copy", true, shift));
                    return 1;
                }
                VK_X => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("cut", true, shift));
                    return 1;
                }
                VK_V => {
                    let _ = ctx.tx.send(QuickHookEvent::Paste);
                    return 1;
                }
                VK_Z => {
                    let kind = if shift { "redo" } else { "undo" };
                    let _ = ctx.tx.send(QuickHookEvent::Key(kind, true, shift));
                    return 1;
                }
                VK_Y => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("redo", true, shift));
                    return 1;
                }
                VK_BACK => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("backspace", true, shift));
                    return 1;
                }
                VK_DELETE => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("delete", true, shift));
                    return 1;
                }
                VK_LEFT => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("left", true, shift));
                    return 1;
                }
                VK_RIGHT => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("right", true, shift));
                    return 1;
                }
                VK_HOME => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("home", true, shift));
                    return 1;
                }
                VK_END => {
                    let _ = ctx.tx.send(QuickHookEvent::Key("end", true, shift));
                    return 1;
                }
                _ => return CallNextHookEx(0, n_code, w_param, l_param),
            }
        }

        if vk == VK_ESCAPE {
            request_quick_close(&ctx);
            return 1;
        }

        if vk == VK_RETURN {
            let _ = ctx.tx.send(QuickHookEvent::Submit(shift));
            return 1;
        }

        let nav_kind = match vk {
            VK_BACK => Some("backspace"),
            VK_DELETE => Some("delete"),
            VK_LEFT => Some("left"),
            VK_RIGHT => Some("right"),
            VK_HOME => Some("home"),
            VK_END => Some("end"),
            _ => None,
        };
        if let Some(kind) = nav_kind {
            let _ = ctx.tx.send(QuickHookEvent::Key(kind, ctrl, shift));
            return 1;
        }

        let mut key_state = [0u8; 256];
        if shift {
            key_state[VK_SHIFT as usize] = 0x80;
        }
        if ctrl {
            key_state[VK_CONTROL as usize] = 0x80;
        }
        if alt {
            key_state[VK_MENU as usize] = 0x80;
        }
        if caps {
            key_state[VK_CAPITAL as usize] = 0x01;
        }

        let fg = GetForegroundWindow();
        let fg_thread = if fg != 0 {
            GetWindowThreadProcessId(fg, std::ptr::null_mut())
        } else {
            0
        };
        let mut hkl = GetKeyboardLayout(fg_thread);
        if hkl == 0 {
            hkl = GetKeyboardLayout(0);
        }
        let mut buf = [0u16; 8];
        let ret = ToUnicodeEx(
            vk as UINT,
            kb.scan_code,
            key_state.as_ptr(),
            buf.as_mut_ptr(),
            buf.len() as i32,
            0,
            hkl,
        );

        if ret == -1 {
            // Dead key (e.g. ABNT2 accents) — keep in hook buffer
            return 1;
        }
        if ret > 0 {
            let decoded = String::from_utf16_lossy(&buf[..ret as usize]);
            let cleaned: String = decoded.chars().filter(|&c| c >= ' ').collect();
            if !cleaned.is_empty() {
                let _ = ctx.tx.send(QuickHookEvent::Text(cleaned));
                return 1;
            }
        }

        CallNextHookEx(0, n_code, w_param, l_param)
    }

    pub struct QuickSpeakInputSession {
        stopped: Arc<AtomicBool>,
        thread_id: u32,
    }

    impl QuickSpeakInputSession {
        pub fn start(app: AppHandle, overlay_hwnd: isize) -> Self {
            let stopped = Arc::new(AtomicBool::new(false));
            let stopped_thread = Arc::clone(&stopped);
            let (ev_tx, ev_rx) = mpsc::channel::<QuickHookEvent>();
            let (ready_tx, ready_rx) = mpsc::channel::<u32>();

            // Dedicated event dispatcher thread keeps LL hook callbacks <1us (no LowLevelHooksTimeout)
            thread::spawn(move || {
                while let Ok(ev) = ev_rx.recv() {
                    match ev {
                        QuickHookEvent::Text(text) => {
                            let _ = app.emit_to(
                                "quick-speak",
                                "quick-speak:text",
                                QuickSpeakTextPayload { text },
                            );
                        }
                        QuickHookEvent::Key(kind, ctrl, shift) => {
                            let _ = app.emit_to(
                                "quick-speak",
                                "quick-speak:key",
                                QuickSpeakKeyPayload { kind, ctrl, shift },
                            );
                        }
                        QuickHookEvent::Paste => {
                            let mut text = get_clipboard_text();
                            if text.is_none() {
                                thread::sleep(Duration::from_millis(25));
                                text = get_clipboard_text();
                            }
                            if let Some(t) = text {
                                let _ = app.emit_to(
                                    "quick-speak",
                                    "quick-speak:text",
                                    QuickSpeakTextPayload { text: t },
                                );
                            }
                        }
                        QuickHookEvent::Submit(force_interrupt) => {
                            let _ = app.emit_to(
                                "quick-speak",
                                "quick-speak:submit",
                                QuickSpeakSubmitPayload { force_interrupt },
                            );
                        }
                        QuickHookEvent::Close => {
                            let app_clone = app.clone();
                            let _ = app.run_on_main_thread(move || {
                                crate::hide_quick_speak_window(&app_clone);
                            });
                            break;
                        }
                    }
                }
            });

            thread::spawn(move || {
                let thread_id = unsafe { GetCurrentThreadId() };
                if let Ok(mut guard) = quick_hook_store().lock() {
                    *guard = Some(QuickSpeakHookCtx {
                        tx: ev_tx,
                        stopped: Arc::clone(&stopped_thread),
                        thread_id,
                        overlay_hwnd,
                        opened_at: Instant::now(),
                    });
                }

                let h_mod = unsafe { GetModuleHandleW(std::ptr::null()) };
                let h_kb_hook =
                    unsafe { SetWindowsHookExW(WH_KEYBOARD_LL, ll_keyboard_proc, h_mod, 0) };
                let h_mouse_hook =
                    unsafe { SetWindowsHookExW(WH_MOUSE_LL, ll_mouse_proc, h_mod, 0) };
                let _ = ready_tx.send(thread_id);

                if h_kb_hook != 0 || h_mouse_hook != 0 {
                    let mut msg: MSG = unsafe { zeroed() };
                    while !stopped_thread.load(Ordering::SeqCst)
                        && unsafe { GetMessageW(&mut msg, 0, 0, 0) } > 0
                    {
                        unsafe {
                            TranslateMessage(&msg);
                            DispatchMessageW(&msg);
                        }
                    }
                    unsafe {
                        if h_kb_hook != 0 {
                            UnhookWindowsHookEx(h_kb_hook);
                        }
                        if h_mouse_hook != 0 {
                            UnhookWindowsHookEx(h_mouse_hook);
                        }
                    }
                }

                if let Ok(mut guard) = quick_hook_store().lock() {
                    if guard.as_ref().map(|c| c.thread_id) == Some(thread_id) {
                        *guard = None;
                    }
                }
            });

            let thread_id = ready_rx.recv().unwrap_or(0);
            Self { stopped, thread_id }
        }

        fn shutdown(&mut self) {
            if self.stopped.swap(true, Ordering::SeqCst) {
                return;
            }
            if let Ok(mut guard) = quick_hook_store().lock() {
                if guard.as_ref().map(|c| c.thread_id) == Some(self.thread_id) {
                    *guard = None;
                }
            }
            if self.thread_id != 0 {
                unsafe {
                    PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0);
                }
            }
        }

        pub fn stop(mut self) {
            self.shutdown();
        }
    }

    impl Drop for QuickSpeakInputSession {
        fn drop(&mut self) {
            self.shutdown();
        }
    }
}

#[cfg(not(windows))]
mod imp {
    use tauri::AppHandle;

    pub fn detect_foreground_game() -> (bool, Option<String>) {
        (false, None)
    }

    pub fn set_window_analog_style(_hwnd_raw: isize, _enabled: bool) {}

    pub fn is_window_visible_native(_hwnd_raw: isize) -> bool {
        false
    }

    pub fn hide_window_native(_hwnd_raw: isize) {}

    pub fn show_window_no_activate(_hwnd_raw: isize) {}

    pub fn set_window_no_activate_style(_hwnd_raw: isize, _enabled: bool) {}

    pub fn set_window_rounded_corners(_hwnd_raw: isize, _rounded: bool) {}

    pub fn get_foreground_monitor_center() -> Option<(i32, i32)> {
        None
    }

    pub fn is_own_process_foreground() -> bool {
        false
    }

    pub fn get_clipboard_text() -> Option<String> {
        None
    }

    pub fn set_clipboard_text(_text: &str) -> Result<(), String> {
        Ok(())
    }

    pub struct AnalogInputSession;

    impl AnalogInputSession {
        pub fn start(_app: AppHandle, _confirm_button: String) -> Self {
            Self
        }

        pub fn stop(self) {}
    }

    pub struct QuickSpeakInputSession;

    impl QuickSpeakInputSession {
        pub fn start(_app: AppHandle, _overlay_hwnd: isize) -> Self {
            Self
        }

        pub fn stop(self) {}
    }
}

pub use imp::{
    detect_foreground_game, get_foreground_monitor_center, hide_window_native,
    is_own_process_foreground, is_window_visible_native, set_clipboard_text,
    set_window_analog_style, set_window_no_activate_style, set_window_rounded_corners,
    show_window_no_activate, AnalogInputSession, QuickSpeakInputSession,
};
