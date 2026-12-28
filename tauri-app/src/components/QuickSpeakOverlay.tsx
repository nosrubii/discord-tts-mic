import React, { useCallback, useEffect, useRef, useState } from 'react';
import { getConfig, speakTts } from '../lib/api';
import {
  emitTauriEvent,
  hideOverlay,
  isTauri,
  listenTauriEvent,
  setClipboardText,
} from '../lib/tauri';
import type { AppConfig, ThemeId } from '../lib/types';
import { IconMic, IconPlay } from './Icons';
import { getActiveVoiceId } from './tabs/SpeakTab';

interface QuickSpeakKeyPayload {
  kind:
    | 'backspace'
    | 'delete'
    | 'left'
    | 'right'
    | 'home'
    | 'end'
    | 'select_all'
    | 'copy'
    | 'cut'
    | 'undo'
    | 'redo';
  ctrl?: boolean;
  shift?: boolean;
}

interface QuickSpeakTextPayload {
  text: string;
}

interface QuickSpeakSubmitPayload {
  forceInterrupt: boolean;
}

interface QuickSpeakOpenedPayload {
  capturing?: boolean;
}

const HISTORY_STORAGE_KEY = 'discord_ai_mic_history_v1';
const MAX_HISTORY_ITEMS = 30;

function recordHistoryEntry(text: string, provider: string): void {
  try {
    const raw = window.localStorage.getItem(HISTORY_STORAGE_KEY);
    const prev = raw ? (JSON.parse(raw) as unknown[]) : [];
    const list = Array.isArray(prev)
      ? prev.filter(
          (item): item is { id: string; text: string; provider: string; timestamp: number } =>
            Boolean(item && typeof item === 'object' && 'text' in item),
        )
      : [];
    const entry = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      text,
      provider,
      timestamp: Date.now(),
    };
    const deduped = list.filter((item) => item.text !== text);
    window.localStorage.setItem(
      HISTORY_STORAGE_KEY,
      JSON.stringify([entry, ...deduped].slice(0, MAX_HISTORY_ITEMS)),
    );
  } catch {
    // ignore storage quota errors
  }
}

interface TextSnapshot {
  text: string;
  anchor: number;
  caret: number;
}

const MAX_UNDO_HISTORY = 40;

export const QuickSpeakOverlay: React.FC = () => {
  const [text, setText] = useState('');
  const [anchor, setAnchor] = useState(0);
  const [caret, setCaret] = useState(0);
  const [busy, setBusy] = useState(false);
  const [capturing, setCapturing] = useState(() => isTauri());
  const [config, setConfig] = useState<AppConfig | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);
  const textRef = useRef('');
  const anchorRef = useRef(0);
  const caretRef = useRef(0);
  const busyRef = useRef(false);
  const configRef = useRef<AppConfig | null>(null);
  const undoStackRef = useRef<TextSnapshot[]>([]);
  const redoStackRef = useRef<TextSnapshot[]>([]);

  useEffect(() => {
    textRef.current = text;
  }, [text]);

  useEffect(() => {
    anchorRef.current = anchor;
  }, [anchor]);

  useEffect(() => {
    caretRef.current = caret;
  }, [caret]);

  useEffect(() => {
    busyRef.current = busy;
  }, [busy]);

  useEffect(() => {
    configRef.current = config;
  }, [config]);

  const setEditorState = useCallback(
    (nextText: string, nextAnchor: number, nextCaret: number) => {
      const clampedAnchor = Math.max(0, Math.min(nextText.length, nextAnchor));
      const clampedCaret = Math.max(0, Math.min(nextText.length, nextCaret));
      textRef.current = nextText;
      anchorRef.current = clampedAnchor;
      caretRef.current = clampedCaret;
      setText(nextText);
      setAnchor(clampedAnchor);
      setCaret(clampedCaret);
      window.requestAnimationFrame(() => {
        if (inputRef.current && document.activeElement === inputRef.current) {
          try {
            const s = Math.min(clampedAnchor, clampedCaret);
            const e = Math.max(clampedAnchor, clampedCaret);
            inputRef.current.setSelectionRange(
              s,
              e,
              clampedCaret < clampedAnchor ? 'backward' : 'forward',
            );
          } catch {
            // ignore
          }
        }
      });
    },
    [],
  );

  const pushUndoSnapshot = useCallback(() => {
    const snap: TextSnapshot = {
      text: textRef.current,
      anchor: anchorRef.current,
      caret: caretRef.current,
    };
    const stack = undoStackRef.current;
    stack.push(snap);
    if (stack.length > MAX_UNDO_HISTORY) {
      stack.splice(0, stack.length - MAX_UNDO_HISTORY);
    }
    redoStackRef.current = [];
  }, []);

  const resetHistory = useCallback(() => {
    undoStackRef.current = [];
    redoStackRef.current = [];
  }, []);

  const syncConfig = useCallback(async () => {
    try {
      const cfg = await getConfig();
      configRef.current = cfg;
      setConfig(cfg);
      const theme: ThemeId = cfg.theme || 'dark';
      document.documentElement.setAttribute('data-theme', theme);
      const opacity = typeof cfg.transparent_opacity === 'number' ? cfg.transparent_opacity : 82;
      const blur = typeof cfg.transparent_blur === 'number' ? cfg.transparent_blur : 45;
      document.documentElement.style.setProperty(
        '--glass-bg-alpha',
        String(Math.max(0.2, Math.min(1, opacity / 100))),
      );
      document.documentElement.style.setProperty(
        '--glass-blur',
        `${Math.max(0, Math.round((blur / 100) * 32))}px`,
      );
    } catch {
      document.documentElement.setAttribute('data-theme', 'dark');
    }
  }, []);

  const handleSubmit = useCallback(
    async (forceInterrupt = false) => {
      const msg = textRef.current.trim();
      if (!msg || busyRef.current) return;
      busyRef.current = true;
      setBusy(true);
      const cfg = configRef.current;
      try {
        const autoHide = cfg?.quick_overlay_auto_hide !== false;
        await speakTts({
          text: msg,
          provider: cfg?.engine,
          voice: cfg ? getActiveVoiceId(cfg) : undefined,
          output_device: cfg?.output_device,
          monitor_device: cfg?.monitor_device,
          play_monitor: cfg?.monitor_enabled,
          rate: cfg?.rate,
          pitch: cfg?.pitch,
          volume: cfg?.volume,
          interrupt: forceInterrupt ? true : (cfg?.interrupt_mode ?? true),
        });
        const usedProvider = cfg?.engine || 'edge';
        recordHistoryEntry(msg, usedProvider);
        void emitTauriEvent('history:added', { text: msg, provider: usedProvider });
        resetHistory();
        setEditorState('', 0, 0);
        if (autoHide) {
          setCapturing(false);
          await hideOverlay('quick-speak');
        } else {
          window.setTimeout(() => inputRef.current?.focus(), 20);
        }
      } catch (err) {
        console.error('QuickSpeak error:', err);
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    },
    [resetHistory, setEditorState],
  );

  const applyInsertText = useCallback(
    (chunk: string) => {
      if (!chunk || busyRef.current) return;
      const cur = textRef.current;
      const selStart = Math.max(0, Math.min(cur.length, Math.min(anchorRef.current, caretRef.current)));
      const selEnd = Math.max(0, Math.min(cur.length, Math.max(anchorRef.current, caretRef.current)));
      pushUndoSnapshot();
      const next = cur.slice(0, selStart) + chunk + cur.slice(selEnd);
      const nextPos = selStart + chunk.length;
      setEditorState(next, nextPos, nextPos);
    },
    [pushUndoSnapshot, setEditorState],
  );

  const applyKey = useCallback(
    (payload: QuickSpeakKeyPayload) => {
      if (busyRef.current) return;
      const cur = textRef.current;
      const anc = Math.max(0, Math.min(cur.length, anchorRef.current));
      const pos = Math.max(0, Math.min(cur.length, caretRef.current));
      const selStart = Math.min(anc, pos);
      const selEnd = Math.max(anc, pos);
      const hasSelection = selStart !== selEnd;
      const ctrl = Boolean(payload.ctrl);
      const shift = Boolean(payload.shift);

      switch (payload.kind) {
        case 'select_all':
          setEditorState(cur, 0, cur.length);
          break;

        case 'copy': {
          const slice = hasSelection ? cur.slice(selStart, selEnd) : cur;
          if (slice) void setClipboardText(slice);
          break;
        }

        case 'cut': {
          const slice = hasSelection ? cur.slice(selStart, selEnd) : cur;
          if (!slice) break;
          void setClipboardText(slice);
          pushUndoSnapshot();
          if (hasSelection) {
            setEditorState(cur.slice(0, selStart) + cur.slice(selEnd), selStart, selStart);
          } else {
            setEditorState('', 0, 0);
          }
          break;
        }

        case 'undo': {
          const prev = undoStackRef.current.pop();
          if (!prev) break;
          redoStackRef.current.push({ text: cur, anchor: anc, caret: pos });
          setEditorState(prev.text, prev.anchor, prev.caret);
          break;
        }

        case 'redo': {
          const next = redoStackRef.current.pop();
          if (!next) break;
          undoStackRef.current.push({ text: cur, anchor: anc, caret: pos });
          setEditorState(next.text, next.anchor, next.caret);
          break;
        }

        case 'backspace': {
          if (hasSelection) {
            pushUndoSnapshot();
            setEditorState(cur.slice(0, selStart) + cur.slice(selEnd), selStart, selStart);
            return;
          }
          if (pos === 0) return;
          pushUndoSnapshot();
          if (ctrl) {
            const before = cur.slice(0, pos);
            const trimmed = before.replace(/\S+\s*$/, '');
            const next = trimmed + cur.slice(pos);
            setEditorState(next, trimmed.length, trimmed.length);
          } else {
            const next = cur.slice(0, pos - 1) + cur.slice(pos);
            setEditorState(next, pos - 1, pos - 1);
          }
          break;
        }

        case 'delete': {
          if (hasSelection) {
            pushUndoSnapshot();
            setEditorState(cur.slice(0, selStart) + cur.slice(selEnd), selStart, selStart);
            return;
          }
          if (pos >= cur.length) return;
          pushUndoSnapshot();
          if (ctrl) {
            const after = cur.slice(pos).replace(/^\s*\S+/, '');
            setEditorState(cur.slice(0, pos) + after, pos, pos);
          } else {
            const next = cur.slice(0, pos) + cur.slice(pos + 1);
            setEditorState(next, pos, pos);
          }
          break;
        }

        case 'left': {
          if (!shift && hasSelection) {
            setEditorState(cur, selStart, selStart);
            return;
          }
          let target = pos;
          if (pos > 0) {
            if (ctrl) {
              target = cur.slice(0, pos).replace(/\S+\s*$/, '').length;
            } else {
              target = pos - 1;
            }
          }
          setEditorState(cur, shift ? anc : target, target);
          break;
        }

        case 'right': {
          if (!shift && hasSelection) {
            setEditorState(cur, selEnd, selEnd);
            return;
          }
          let target = pos;
          if (pos < cur.length) {
            if (ctrl) {
              const match = cur.slice(pos).match(/^\s*\S+/);
              target = pos + (match ? match[0].length : 1);
            } else {
              target = pos + 1;
            }
          }
          setEditorState(cur, shift ? anc : target, target);
          break;
        }

        case 'home':
          setEditorState(cur, shift ? anc : 0, 0);
          break;

        case 'end':
          setEditorState(cur, shift ? anc : cur.length, cur.length);
          break;
      }
    },
    [pushUndoSnapshot, setEditorState],
  );

  useEffect(() => {
    void syncConfig().then(() => {
      if (!isTauri()) {
        window.setTimeout(() => inputRef.current?.focus(), 30);
      }
    });

    const onFocus = () => {
      void syncConfig();
    };
    window.addEventListener('focus', onFocus);

    const cleanups: (() => void)[] = [];
    void listenTauriEvent<QuickSpeakOpenedPayload>('quick-speak:opened', (payload) => {
      const shouldCapture = payload?.capturing !== false;
      setCapturing(shouldCapture);
      resetHistory();
      setEditorState('', 0, 0);
      void syncConfig();
      if (!shouldCapture) {
        window.setTimeout(() => inputRef.current?.focus(), 20);
      }
    }).then((fn) => cleanups.push(fn));

    void listenTauriEvent<QuickSpeakTextPayload>('quick-speak:text', (payload) => {
      if (payload?.text) {
        setCapturing(true);
        applyInsertText(payload.text);
      }
    }).then((fn) => cleanups.push(fn));

    void listenTauriEvent<QuickSpeakKeyPayload>('quick-speak:key', (payload) => {
      if (payload?.kind) {
        setCapturing(true);
        applyKey(payload);
      }
    }).then((fn) => cleanups.push(fn));

    void listenTauriEvent<QuickSpeakSubmitPayload>('quick-speak:submit', (payload) => {
      void handleSubmit(Boolean(payload?.forceInterrupt));
    }).then((fn) => cleanups.push(fn));

    return () => {
      window.removeEventListener('focus', onFocus);
      for (const fn of cleanups) fn();
    };
  }, [applyInsertText, applyKey, handleSubmit, resetHistory, setEditorState, syncConfig]);

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      setCapturing(false);
      void hideOverlay('quick-speak');
    } else if (e.key === 'Enter') {
      e.preventDefault();
      void handleSubmit(e.shiftKey);
    }
  };

  const placeholderText =
    config?.interrupt_mode === false
      ? 'Enter: fila · Shift+Enter: cortar e falar · Esc fecha'
      : config?.quick_overlay_auto_hide === false
        ? 'Digite para falar... (Enter envia, Esc fecha)'
        : 'Digite para falar no Discord... (Enter envia e fecha)';

  const selStart = Math.min(anchor, caret);
  const selEnd = Math.max(anchor, caret);
  const hasSelection = selStart !== selEnd;
  const beforeSel = text.slice(0, selStart);
  const selectedText = text.slice(selStart, selEnd);
  const afterSel = text.slice(selEnd);
  const showVirtualDisplay = isTauri() && capturing;

  return (
    <div className="quick-overlay-root">
      <div className={`quick-overlay-bar ${capturing ? 'capturing' : ''}`}>
        <span className="brand-mark" aria-hidden="true">
          <IconMic size={15} />
        </span>

        {showVirtualDisplay ? (
          <div
            className="quick-caret-display"
            aria-live="polite"
            title="Captura ativa sem tirar o foco do jogo"
          >
            {text.length === 0 ? (
              <>
                <span className="quick-caret-bar" aria-hidden="true" />
                <span className="quick-caret-placeholder">{placeholderText}</span>
              </>
            ) : hasSelection ? (
              <>
                <span>{beforeSel}</span>
                {caret <= anchor && (
                  <span className="quick-caret-bar" aria-hidden="true" />
                )}
                <span className="quick-caret-selected">{selectedText}</span>
                {caret > anchor && (
                  <span className="quick-caret-bar" aria-hidden="true" />
                )}
                <span>{afterSel}</span>
              </>
            ) : (
              <>
                <span>{beforeSel}</span>
                <span className="quick-caret-bar" aria-hidden="true" />
                <span>{afterSel}</span>
              </>
            )}
          </div>
        ) : (
          <input
            ref={inputRef}
            type="text"
            className="quick-overlay-input"
            placeholder={placeholderText}
            value={text}
            onChange={(e) => {
              const nextVal = e.target.value;
              const nextPos = e.target.selectionStart ?? nextVal.length;
              textRef.current = nextVal;
              anchorRef.current = nextPos;
              caretRef.current = nextPos;
              setText(nextVal);
              setAnchor(nextPos);
              setCaret(nextPos);
            }}
            onSelect={(e) => {
              const el = e.target as HTMLInputElement;
              if (
                typeof el.selectionStart === 'number' &&
                typeof el.selectionEnd === 'number'
              ) {
                anchorRef.current = el.selectionStart;
                caretRef.current = el.selectionEnd;
                setAnchor(el.selectionStart);
                setCaret(el.selectionEnd);
              }
            }}
            onKeyDown={onKeyDown}
            disabled={busy}
            autoFocus={!isTauri()}
          />
        )}

        <span className="kbd">Enter</span>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          onClick={() => void handleSubmit(false)}
          disabled={busy || !text.trim()}
          title="Falar agora"
        >
          <IconPlay size={12} />
          <span>Falar</span>
        </button>
      </div>
    </div>
  );
};
