import { invoke } from '@tauri-apps/api/core';
import { emit, listen } from '@tauri-apps/api/event';
import { getCurrentWebview } from '@tauri-apps/api/webview';
import type { ThemeId } from './types';

export interface ShortcutsPayload {
  quickSpeak?: string | null;
  radial?: string | null;
  dictate?: string | null;
  stopAll?: string | null;
  focusApp?: string | null;
  quickPhrases?: string[] | null;
  soundHotkeys?: [string, string][] | null;
  presetHotkeys?: [string, string][] | null;
}

export interface RegisterShortcutsResult {
  ok: boolean;
  warnings: string[];
}

export function isTauri(): boolean {
  return (
    typeof window !== 'undefined' &&
    ('__TAURI_INTERNALS__' in window || '__TAURI__' in window)
  );
}

async function safeInvoke<T>(
  cmd: string,
  args?: Record<string, unknown>,
  fallback?: T,
): Promise<T> {
  if (!isTauri()) {
    return fallback as T;
  }
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    console.warn(`[tauri] invoke("${cmd}") failed:`, err);
    return fallback as T;
  }
}

export async function emitTauriEvent<T>(
  event: string,
  payload: T,
): Promise<void> {
  if (!isTauri()) {
    return;
  }
  try {
    await emit(event, payload);
  } catch (err) {
    console.warn(`[tauri] emit("${event}") failed:`, err);
  }
}

export async function listenTauriEvent<T>(
  event: string,
  handler: (payload: T) => void,
): Promise<() => void> {
  if (!isTauri()) {
    return () => {};
  }
  try {
    return await listen<T>(event, (ev) => handler(ev.payload));
  } catch (err) {
    console.warn(`[tauri] listen("${event}") failed:`, err);
    return () => {};
  }
}

export async function getBackendUrl(): Promise<string> {
  const url = await safeInvoke<string>(
    'get_backend_url',
    undefined,
    'http://127.0.0.1:18765',
  );
  return url && typeof url === 'string'
    ? url.replace(/\/+$/, '')
    : 'http://127.0.0.1:18765';
}

export async function setWindowTheme(
  themeId: ThemeId,
  opacity?: number,
  blur?: number,
): Promise<void> {
  await safeInvoke<void>('set_window_theme', {
    themeId,
    opacity: typeof opacity === 'number' ? Math.round(opacity) : null,
    blur: typeof blur === 'number' ? Math.round(blur) : null,
  });
}

export async function setAlwaysOnTop(enabled: boolean): Promise<void> {
  await safeInvoke<void>('set_always_on_top', { enabled });
}

export async function toggleQuickSpeak(): Promise<void> {
  await safeInvoke<void>('toggle_quick_speak');
}

export async function toggleRadial(): Promise<void> {
  await safeInvoke<void>('toggle_radial');
}

export async function hideOverlay(label: 'quick-speak' | 'radial' | string): Promise<void> {
  await safeInvoke<void>('hide_overlay', { label });
}

export async function setClipboardText(text: string): Promise<void> {
  if (!isTauri()) {
    try {
      await navigator.clipboard?.writeText(text);
    } catch {
      // ignore clipboard errors in browser fallback
    }
    return;
  }
  await safeInvoke<void>('set_clipboard_text', { text });
}

export async function registerShortcuts(
  payload: ShortcutsPayload,
): Promise<RegisterShortcutsResult> {
  return safeInvoke<RegisterShortcutsResult>(
    'register_shortcuts',
    { payload },
    { ok: true, warnings: [] },
  );
}

export async function windowMinimize(): Promise<void> {
  await safeInvoke<void>('window_minimize');
}

export async function windowToggleMaximize(): Promise<void> {
  await safeInvoke<void>('window_toggle_maximize');
}

export async function windowClose(): Promise<void> {
  await safeInvoke<void>('window_close');
}

export async function openSoundsDir(): Promise<void> {
  await safeInvoke<void>('open_sounds_dir');
}

export async function setMinimizeToTray(enabled: boolean): Promise<void> {
  await safeInvoke<void>('set_minimize_to_tray', { enabled });
}

export async function setAutostart(enabled: boolean): Promise<void> {
  await safeInvoke<void>('set_autostart', { enabled });
}

export async function getAutostart(): Promise<boolean> {
  return safeInvoke<boolean>('get_autostart', undefined, false);
}

export async function pickSaveZipFile(): Promise<string | null> {
  if (!isTauri()) return null;
  try {
    const result = await invoke<string | null>('pick_save_zip_file');
    return result ?? null;
  } catch (err) {
    console.warn('[tauri] pick_save_zip_file failed:', err);
    return null;
  }
}

export async function pickOpenZipFile(): Promise<string | null> {
  if (!isTauri()) return null;
  try {
    const result = await invoke<string | null>('pick_open_zip_file');
    return result ?? null;
  } catch (err) {
    console.warn('[tauri] pick_open_zip_file failed:', err);
    return null;
  }
}

export async function listenFileDrop(
  onHover: (active: boolean) => void,
  onDrop: (paths: string[]) => void,
): Promise<() => void> {
  if (!isTauri()) {
    return () => {};
  }
  try {
    const unlisten = await getCurrentWebview().onDragDropEvent((event) => {
      if (event.payload.type === 'enter' || event.payload.type === 'over') {
        onHover(true);
      } else if (event.payload.type === 'leave') {
        onHover(false);
      } else if (event.payload.type === 'drop') {
        onHover(false);
        const paths = event.payload.paths || [];
        if (paths.length > 0) {
          onDrop(paths);
        }
      }
    });
    return unlisten;
  } catch (err) {
    console.warn('[tauri] onDragDropEvent failed:', err);
    return () => {};
  }
}

export async function pickAudioFile(): Promise<string | null> {
  if (!isTauri()) {
    return null;
  }
  try {
    const result = await invoke<string | null>('pick_audio_file');
    return result ?? null;
  } catch (err) {
    console.warn('[tauri] pick_audio_file failed:', err);
    return null;
  }
}
