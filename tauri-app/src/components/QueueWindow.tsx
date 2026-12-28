import React, { useCallback, useEffect, useState } from 'react';
import { clearQueue, getQueueStatus, removeQueueItem } from '../lib/api';
import type { QueueItem, QueueStatusResponse } from '../lib/types';
import {
  IconChevronDown,
  IconChevronUp,
  IconClose,
  IconStop,
  IconTrash,
} from './Icons';

interface QueueWindowProps {
  onStopAll: () => Promise<void>;
}

function statusMeta(item: QueueItem): { label: string; className: string } {
  switch (item.status) {
    case 'synthesizing':
      return { label: 'Gerando...', className: 'badge warning' };
    case 'playing':
      return { label: item.kind === 'sound' ? 'Tocando' : 'Falando', className: 'badge success' };
    case 'queued':
      return { label: 'Na fila', className: 'badge' };
    case 'done':
      return { label: 'Concluído', className: 'badge success' };
    case 'cancelled':
      return { label: 'Cancelado', className: 'badge warning' };
    case 'error':
      return { label: 'Erro', className: 'badge danger' };
    default:
      return { label: item.status, className: 'badge' };
  }
}

export const QueueWindow: React.FC<QueueWindowProps> = ({
  onStopAll,
}) => {
  const [expanded, setExpanded] = useState(false);
  const [queue, setQueue] = useState<QueueStatusResponse | null>(null);

  const poll = useCallback(async () => {
    try {
      const res = await getQueueStatus();
      setQueue(res);
    } catch {
      // ignore transient errors while bridge starts/stops
    }
  }, []);

  useEffect(() => {
    void poll();
    const interval = window.setInterval(() => {
      void poll();
    }, expanded ? 350 : 900);
    return () => window.clearInterval(interval);
  }, [expanded, poll]);

  const handleRemove = async (id: string) => {
    try {
      await removeQueueItem(id);
      await poll();
    } catch {
      // ignore
    }
  };

  const handleClearRecent = async () => {
    try {
      await clearQueue({ clear_recent: true });
      await poll();
    } catch {
      // ignore
    }
  };

  const pendingCount = queue?.pending_count ?? 0;
  const activeSound = queue?.active_sound ?? null;
  const activeTts = queue?.active_tts ?? null;
  const queuedTts = queue?.queued_tts ?? [];
  const recent = queue?.recent ?? [];

  const isPlaying =
    activeSound?.status === 'playing' || activeTts?.status === 'playing';
  const isSynth = activeTts?.status === 'synthesizing';
  const dotClass = isPlaying ? 'playing' : isSynth ? 'synth' : 'idle';

  const hasActiveOrQueued = Boolean(activeSound || activeTts || queuedTts.length > 0);
  const soundPct =
    activeSound && activeSound.duration_sec && activeSound.duration_sec > 0
      ? Math.max(
          0,
          Math.min(
            100,
            ((activeSound.position_sec || 0) / activeSound.duration_sec) * 100,
          ),
        )
      : 0;

  return (
    <div className="queue-anchor">
      <button
        type="button"
        className={`queue-pill ${pendingCount > 0 ? 'has-items' : ''} ${expanded ? 'is-hidden' : ''}`}
        onClick={() => setExpanded(true)}
        tabIndex={expanded ? -1 : 0}
        aria-hidden={expanded}
        title="Abrir janela de Fila em Tempo Real"
      >
        <span className={`queue-dot ${dotClass}`} aria-hidden="true" />
        <span>{pendingCount > 0 ? `Fila · ${pendingCount}` : 'Fila'}</span>
        <IconChevronDown size={13} />
      </button>

      <section
        className={`queue-window ${expanded ? 'is-open' : ''}`}
        aria-label="Fila em Tempo Real"
        aria-hidden={!expanded}
      >
      <div className="queue-window-header">
        <div className="row" style={{ gap: 7, minWidth: 0 }}>
          <span className={`queue-dot ${dotClass}`} aria-hidden="true" />
          <span className="queue-window-title">Fila em Tempo Real</span>
          {pendingCount > 0 && <span className="badge">{pendingCount}</span>}
        </div>
        <div className="row" style={{ gap: 4, flexShrink: 0 }}>
          <button
            type="button"
            className="btn btn-danger btn-sm"
            style={{ height: 24, padding: '0 8px', fontSize: 11 }}
            onClick={() => void onStopAll()}
            title="Parar TTS e sons ativos"
          >
            <IconStop size={11} />
            <span>Parar</span>
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            style={{ width: 24, height: 24 }}
            onClick={() => setExpanded(false)}
            title="Minimizar fila"
          >
            <IconChevronUp size={14} />
          </button>
        </div>
      </div>

      <div className="queue-window-body">
        <div className="queue-section-label">Ativos e na fila</div>
        {!hasActiveOrQueued ? (
          <div className="queue-empty">Nenhuma frase ou som em reprodução.</div>
        ) : (
          <div className="queue-list">
            {activeSound && (
              <div className="queue-row active">
                <span className="kbd">SOM</span>
                <div className="queue-row-main">
                  <div className="queue-row-label" title={activeSound.label}>
                    {activeSound.label}
                  </div>
                  <div className="queue-mini-progress" aria-hidden="true">
                    <div
                      className="queue-mini-progress-fill"
                      style={{ width: `${soundPct}%` }}
                    />
                  </div>
                </div>
                <span className={statusMeta(activeSound).className}>
                  {statusMeta(activeSound).label}
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  style={{ width: 22, height: 22 }}
                  onClick={() => void handleRemove(activeSound.id)}
                  title="Parar som"
                >
                  <IconClose size={12} />
                </button>
              </div>
            )}

            {activeTts && (
              <div className="queue-row active">
                <span className="kbd">TTS</span>
                <div className="queue-row-main">
                  <div className="queue-row-label" title={activeTts.label}>
                    {activeTts.label}
                  </div>
                </div>
                <span className={statusMeta(activeTts).className}>
                  {statusMeta(activeTts).label}
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  style={{ width: 22, height: 22 }}
                  onClick={() => void handleRemove(activeTts.id)}
                  title="Cancelar fala"
                >
                  <IconClose size={12} />
                </button>
              </div>
            )}

            {queuedTts.map((item, idx) => (
              <div key={item.id} className="queue-row">
                <span className="kbd">#{idx + 1}</span>
                <div className="queue-row-main">
                  <div className="queue-row-label" title={item.label}>
                    {item.label}
                  </div>
                </div>
                <span className={statusMeta(item).className}>
                  {statusMeta(item).label}
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  style={{ width: 22, height: 22 }}
                  onClick={() => void handleRemove(item.id)}
                  title="Remover da fila"
                >
                  <IconClose size={12} />
                </button>
              </div>
            ))}
          </div>
        )}

        {recent.length > 0 && (
          <>
            <div className="queue-section-header">
              <span className="queue-section-label">Recentes</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                style={{ height: 22, padding: '0 6px', fontSize: 11 }}
                onClick={() => void handleClearRecent()}
              >
                <IconTrash size={11} />
                <span>Limpar</span>
              </button>
            </div>
            <div className="queue-list">
              {recent.slice(0, 6).map((item, idx) => {
                const st = statusMeta(item);
                return (
                  <div key={`${item.id}-${idx}`} className="queue-row recent">
                    <span className="kbd">{item.kind === 'sound' ? 'SOM' : 'TTS'}</span>
                    <div className="queue-row-main">
                      <div className="queue-row-label" title={item.error || item.label}>
                        {item.label}
                      </div>
                    </div>
                    <span className={st.className}>{st.label}</span>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>
    </section>
    </div>
  );
};
