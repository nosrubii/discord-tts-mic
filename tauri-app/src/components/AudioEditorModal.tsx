import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  editSound,
  getSoundStatus,
  getSoundWaveform,
  previewSoundEdit,
  stopSounds,
} from '../lib/api';
import type { AppConfig, SoundItem } from '../lib/types';
import {
  IconClose,
  IconPlay,
  IconRefresh,
  IconScissors,
  IconStop,
} from './Icons';

interface AudioEditorModalProps {
  sound: SoundItem | null;
  config: AppConfig;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

const EDITOR_DRAFTS_STORAGE_KEY = 'discord_ai_mic_audio_editor_drafts_v1';
const MAX_EDITOR_DRAFTS = 20;

interface AudioEditorDraft {
  startSec: number;
  endSec: number;
  gainDb: number;
  fadeInSec: number;
  fadeOutSec: number;
  normalize: boolean;
  saveAsCopy: boolean;
  updatedAt: number;
}

function loadEditorDrafts(): Record<string, AudioEditorDraft> {
  try {
    const raw = window.localStorage.getItem(EDITOR_DRAFTS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object'
      ? (parsed as Record<string, AudioEditorDraft>)
      : {};
  } catch {
    return {};
  }
}

function saveEditorDraft(key: string, draft: AudioEditorDraft): void {
  try {
    const all = loadEditorDrafts();
    all[key] = draft;
    const entries = Object.entries(all)
      .sort((a, b) => (b[1].updatedAt || 0) - (a[1].updatedAt || 0))
      .slice(0, MAX_EDITOR_DRAFTS);
    window.localStorage.setItem(
      EDITOR_DRAFTS_STORAGE_KEY,
      JSON.stringify(Object.fromEntries(entries)),
    );
  } catch {
    // ignore storage quota errors
  }
}

function clearEditorDraft(key: string): void {
  try {
    const all = loadEditorDrafts();
    if (key in all) {
      delete all[key];
      window.localStorage.setItem(EDITOR_DRAFTS_STORAGE_KEY, JSON.stringify(all));
    }
  } catch {
    // ignore storage quota errors
  }
}

function formatTime(sec: number): string {
  const s = Math.max(0, sec || 0);
  const m = Math.floor(s / 60);
  const rem = s - m * 60;
  return `${m}:${rem.toFixed(1).padStart(4, '0')}`;
}

export const AudioEditorModal: React.FC<AudioEditorModalProps> = ({
  sound,
  config,
  onClose,
  onSaved,
  onToast,
}) => {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [duration, setDuration] = useState(0);
  const [peaks, setPeaks] = useState<number[]>([]);
  const [startSec, setStartSec] = useState(0);
  const [endSec, setEndSec] = useState(0);
  const [gainDb, setGainDb] = useState(0);
  const [fadeInSec, setFadeInSec] = useState(0);
  const [fadeOutSec, setFadeOutSec] = useState(0);
  const [normalize, setNormalize] = useState(false);
  const [saveAsCopy, setSaveAsCopy] = useState(false);
  const [copyName, setCopyName] = useState('');
  const [previewing, setPreviewing] = useState(false);
  const [playheadSec, setPlayheadSec] = useState<number | null>(null);

  const waveRef = useRef<HTMLDivElement | null>(null);
  const dragModeRef = useRef<'start' | 'end' | null>(null);
  const rafRef = useRef<number | null>(null);
  const pollRef = useRef<number | null>(null);
  const draftLoadedForRef = useRef<string | null>(null);
  const draftKey = sound ? sound.path || sound.name : '';

  const stopPlayhead = useCallback(() => {
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
    setPreviewing(false);
    setPlayheadSec(null);
  }, []);

  useEffect(() => {
    return () => {
      stopPlayhead();
    };
  }, [stopPlayhead]);

  useEffect(() => {
    if (!sound) return;
    stopPlayhead();
    draftLoadedForRef.current = null;
    let alive = true;
    setLoading(true);
    setPeaks([]);
    setDuration(0);
    setStartSec(0);
    setEndSec(0);
    setGainDb(0);
    setFadeInSec(0);
    setFadeOutSec(0);
    setNormalize(false);
    setSaveAsCopy(false);
    setCopyName(`${sound.name} (Editado)`);

    void getSoundWaveform({
      id: sound.id,
      name: sound.name,
      path: sound.path,
      bins: 120,
    })
      .then((res) => {
        if (!alive) return;
        const dur = Math.max(0.05, Number(res.duration_sec || 0));
        setDuration(dur);
        setPeaks(Array.isArray(res.peaks) ? res.peaks : []);
        const key = sound.path || sound.name;
        const draft = loadEditorDrafts()[key];
        if (draft) {
          const dStart = Math.max(0, Math.min(dur - 0.05, Number(draft.startSec || 0)));
          const dEnd = Math.max(dStart + 0.05, Math.min(dur, Number(draft.endSec || dur)));
          setStartSec(dStart);
          setEndSec(dEnd);
          setGainDb(Number.isFinite(draft.gainDb) ? draft.gainDb : 0);
          setFadeInSec(Number.isFinite(draft.fadeInSec) ? draft.fadeInSec : 0);
          setFadeOutSec(Number.isFinite(draft.fadeOutSec) ? draft.fadeOutSec : 0);
          setNormalize(Boolean(draft.normalize));
          setSaveAsCopy(Boolean(draft.saveAsCopy));
        } else {
          setStartSec(0);
          setEndSec(dur);
        }
        draftLoadedForRef.current = key;
      })
      .catch((err) => {
        if (!alive) return;
        onToast(
          err instanceof Error ? err.message : 'Erro ao carregar forma de onda.',
          'error',
        );
      })
      .finally(() => {
        if (alive) setLoading(false);
      });

    return () => {
      alive = false;
      stopPlayhead();
    };
  }, [sound, onToast, stopPlayhead]);

  useEffect(() => {
    if (!sound || !draftKey || draftLoadedForRef.current !== draftKey || duration <= 0) {
      return;
    }
    saveEditorDraft(draftKey, {
      startSec,
      endSec,
      gainDb,
      fadeInSec,
      fadeOutSec,
      normalize,
      saveAsCopy,
      updatedAt: Date.now(),
    });
  }, [
    sound,
    draftKey,
    duration,
    startSec,
    endSec,
    gainDb,
    fadeInSec,
    fadeOutSec,
    normalize,
    saveAsCopy,
  ]);

  useEffect(() => {
    if (!sound) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        stopPlayhead();
        void stopSounds().catch(() => undefined);
        onClose();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [sound, onClose, stopPlayhead]);

  if (!sound) return null;

  const minSpan = Math.min(0.05, duration || 0.05);
  const startPct = duration > 0 ? Math.max(0, Math.min(100, (startSec / duration) * 100)) : 0;
  const endPct = duration > 0 ? Math.max(startPct, Math.min(100, (endSec / duration) * 100)) : 100;
  const selectedDur = Math.max(0, endSec - startSec);

  const clientXToSec = (clientX: number): number => {
    const el = waveRef.current;
    if (!el || duration <= 0) return 0;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return 0;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return Number((ratio * duration).toFixed(2));
  };

  const handleWavePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (duration <= 0) return;
    const sec = clientXToSec(e.clientX);
    const distStart = Math.abs(sec - startSec);
    const distEnd = Math.abs(sec - endSec);
    const mode: 'start' | 'end' = distStart <= distEnd ? 'start' : 'end';
    dragModeRef.current = mode;
    e.currentTarget.setPointerCapture(e.pointerId);
    if (mode === 'start') {
      setStartSec(Math.min(sec, Math.max(0, endSec - minSpan)));
    } else {
      setEndSec(Math.max(sec, Math.min(duration, startSec + minSpan)));
    }
  };

  const handleWavePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragModeRef.current || duration <= 0) return;
    const sec = clientXToSec(e.clientX);
    if (dragModeRef.current === 'start') {
      setStartSec(Math.min(sec, Math.max(0, endSec - minSpan)));
    } else {
      setEndSec(Math.max(sec, Math.min(duration, startSec + minSpan)));
    }
  };

  const handleWavePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (dragModeRef.current) {
      try {
        e.currentTarget.releasePointerCapture(e.pointerId);
      } catch {
        // ignore
      }
      dragModeRef.current = null;
    }
  };

  const handleReset = () => {
    stopPlayhead();
    void stopSounds().catch(() => undefined);
    setStartSec(0);
    setEndSec(duration);
    setGainDb(0);
    setFadeInSec(0);
    setFadeOutSec(0);
    setNormalize(false);
    if (draftKey) clearEditorDraft(draftKey);
  };

  const handleStopPreview = () => {
    stopPlayhead();
    void stopSounds().catch(() => undefined);
  };

  const handlePreview = async () => {
    stopPlayhead();
    const segStart = startSec;
    const segEnd = endSec;
    try {
      await previewSoundEdit({
        id: sound.id,
        name: sound.name,
        path: sound.path,
        start_sec: segStart,
        end_sec: segEnd,
        gain_db: gainDb,
        fade_in_sec: fadeInSec,
        fade_out_sec: fadeOutSec,
        normalize,
        volume: config.soundboard_volume,
        output_device: config.output_device || undefined,
        monitor_device: config.monitor_device || undefined,
        play_monitor: config.monitor_enabled,
      });

      let anchorPos = 0;
      let anchorTime = 0;
      let sawPlaying = false;
      setPreviewing(true);
      setPlayheadSec(segStart);

      const tick = () => {
        if (anchorTime > 0) {
          const drift = Math.min(0.08, Math.max(0, (performance.now() - anchorTime) / 1000));
          const cur = Math.min(segEnd, segStart + anchorPos + drift);
          setPlayheadSec(cur);
          if (cur >= segEnd) {
            stopPlayhead();
            return;
          }
        }
        rafRef.current = window.requestAnimationFrame(tick);
      };
      rafRef.current = window.requestAnimationFrame(tick);

      pollRef.current = window.setInterval(() => {
        void getSoundStatus()
          .then((st) => {
            if (st.playing) {
              sawPlaying = true;
              if (st.position_sec > 0) {
                anchorPos = st.position_sec;
                anchorTime = performance.now();
              }
            } else if (sawPlaying) {
              stopPlayhead();
            }
          })
          .catch(() => undefined);
      }, 50);
    } catch (err) {
      stopPlayhead();
      onToast(err instanceof Error ? err.message : 'Erro ao ouvir prévia.', 'error');
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const res = await editSound({
        id: sound.id,
        name: sound.name,
        path: sound.path,
        start_sec: startSec,
        end_sec: endSec,
        gain_db: gainDb,
        fade_in_sec: fadeInSec,
        fade_out_sec: fadeOutSec,
        normalize,
        save_as_copy: saveAsCopy,
        new_name: saveAsCopy ? copyName.trim() || undefined : undefined,
      });
      if (draftKey) clearEditorDraft(draftKey);
      await onSaved();
      onToast(
        saveAsCopy
          ? `Cópia salva: "${res.sound?.name || copyName.trim()}"`
          : `Áudio atualizado: "${res.sound?.name || sound.name}"`,
        'success',
      );
      onClose();
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao salvar edição.', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleClose = () => {
    stopPlayhead();
    void stopSounds().catch(() => undefined);
    onClose();
  };

  return (
    <div
      className="confirm-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="audio-editor-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <div className="audio-editor-modal">
        <div className="row-between">
          <div className="row" style={{ gap: 8, minWidth: 0 }}>
            <IconScissors size={16} style={{ color: 'var(--accent-text)' }} />
            <h2 id="audio-editor-title" className="confirm-title" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              Editar Áudio — {sound.name}
            </h2>
          </div>
          <div className="row" style={{ gap: 8, flexShrink: 0 }}>
            {duration > 0 && (
              <span className="badge">
                Seleção: {formatTime(selectedDur)} / {formatTime(duration)}
              </span>
            )}
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              onClick={handleClose}
              title="Fechar editor"
            >
              <IconClose size={15} />
            </button>
          </div>
        </div>

        {/* Waveform */}
        <div
          ref={waveRef}
          className="waveform-box"
          onPointerDown={handleWavePointerDown}
          onPointerMove={handleWavePointerMove}
          onPointerUp={handleWavePointerUp}
          onPointerCancel={handleWavePointerUp}
          title="Arraste para ajustar o início ou o fim do corte"
        >
          {loading ? (
            <div className="waveform-empty">Carregando forma de onda...</div>
          ) : peaks.length === 0 ? (
            <div className="waveform-empty">Sem dados de forma de onda</div>
          ) : (
            <>
              <div className="waveform-bars">
                {peaks.map((peak, i) => {
                  const pct = ((i + 0.5) / peaks.length) * 100;
                  const inside = pct >= startPct && pct <= endPct;
                  const hPct = Math.max(4, Math.min(100, peak * 100));
                  return (
                    <span
                      key={i}
                      className={`waveform-bar ${inside ? 'active' : ''}`}
                      style={{ height: `${hPct}%` }}
                    />
                  );
                })}
              </div>
              <div
                className="waveform-shade left"
                style={{ width: `${startPct}%` }}
              />
              <div
                className="waveform-shade right"
                style={{ left: `${endPct}%`, width: `${100 - endPct}%` }}
              />
              <div className="waveform-handle" style={{ left: `${startPct}%` }} />
              <div className="waveform-handle" style={{ left: `${endPct}%` }} />
              {playheadSec !== null && duration > 0 && (
                <div
                  className="waveform-playhead"
                  style={{
                    left: `${Math.max(0, Math.min(100, (playheadSec / duration) * 100))}%`,
                  }}
                >
                  <span className="waveform-playhead-tag">
                    {formatTime(playheadSec)}
                  </span>
                </div>
              )}
            </>
          )}
        </div>

        {/* Trim sliders */}
        <div className="grid-2">
          <label className="field">
            <span className="field-label">
              <span>Início do corte</span>
              <span>{formatTime(startSec)}</span>
            </span>
            <input
              type="range"
              className="slider"
              min={0}
              max={Math.max(0.05, duration)}
              step={0.01}
              value={startSec}
              disabled={duration <= 0}
              onChange={(e) => {
                const val = Number(e.target.value);
                setStartSec(Math.min(val, Math.max(0, endSec - minSpan)));
              }}
            />
          </label>

          <label className="field">
            <span className="field-label">
              <span>Fim do corte</span>
              <span>{formatTime(endSec)}</span>
            </span>
            <input
              type="range"
              className="slider"
              min={0}
              max={Math.max(0.05, duration)}
              step={0.01}
              value={endSec}
              disabled={duration <= 0}
              onChange={(e) => {
                const val = Number(e.target.value);
                setEndSec(Math.max(val, Math.min(duration, startSec + minSpan)));
              }}
            />
          </label>
        </div>

        {/* Gain & Fade sliders */}
        <div className="grid-3">
          <label className="field">
            <span className="field-label">
              <span>Ganho</span>
              <span>{gainDb > 0 ? `+${gainDb.toFixed(1)}` : gainDb.toFixed(1)} dB</span>
            </span>
            <input
              type="range"
              className="slider"
              min={-18}
              max={18}
              step={0.5}
              value={gainDb}
              onChange={(e) => setGainDb(Number(e.target.value))}
            />
          </label>

          <label className="field">
            <span className="field-label">
              <span>Fade In</span>
              <span>{fadeInSec.toFixed(1)}s</span>
            </span>
            <input
              type="range"
              className="slider"
              min={0}
              max={3}
              step={0.1}
              value={fadeInSec}
              onChange={(e) => setFadeInSec(Number(e.target.value))}
            />
          </label>

          <label className="field">
            <span className="field-label">
              <span>Fade Out</span>
              <span>{fadeOutSec.toFixed(1)}s</span>
            </span>
            <input
              type="range"
              className="slider"
              min={0}
              max={3}
              step={0.1}
              value={fadeOutSec}
              onChange={(e) => setFadeOutSec(Number(e.target.value))}
            />
          </label>
        </div>

        {/* Options */}
        <div className="grid-2" style={{ alignItems: 'center' }}>
          <div className="toggle-row">
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>Normalizar volume</div>
              <div style={{ fontSize: 11, color: 'var(--muted)' }}>
                Ajusta o pico para 95% sem distorcer
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={normalize}
              className={`toggle ${normalize ? 'on' : ''}`}
              onClick={() => setNormalize((v) => !v)}
            >
              <span className="toggle-thumb" />
            </button>
          </div>

          <div className="toggle-row">
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>Salvar como cópia</div>
              <div style={{ fontSize: 11, color: 'var(--muted)' }}>
                Mantém o áudio original intacto
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={saveAsCopy}
              className={`toggle ${saveAsCopy ? 'on' : ''}`}
              onClick={() => setSaveAsCopy((v) => !v)}
            >
              <span className="toggle-thumb" />
            </button>
          </div>
        </div>

        {saveAsCopy && (
          <label className="field">
            <span className="field-label">Nome da cópia</span>
            <input
              type="text"
              className="input"
              value={copyName}
              onChange={(e) => setCopyName(e.target.value)}
              placeholder="Ex: Som (Editado)"
            />
          </label>
        )}

        {/* Footer Actions */}
        <div className="row-between" style={{ paddingTop: 4 }}>
          <div className="row" style={{ gap: 6 }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={loading || duration <= 0}
              onClick={() => void handlePreview()}
            >
              <IconPlay size={12} />
              <span>Ouvir prévia</span>
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={!previewing}
              onClick={handleStopPreview}
            >
              <IconStop size={12} />
              <span>Parar</span>
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={loading}
              onClick={handleReset}
            >
              <IconRefresh size={12} />
              <span>Resetar</span>
            </button>
          </div>

          <div className="row" style={{ gap: 8 }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleClose}
              disabled={saving}
            >
              Cancelar
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => void handleSave()}
              disabled={saving || loading || duration <= 0}
            >
              {saving ? 'Salvando...' : 'Salvar alterações'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
