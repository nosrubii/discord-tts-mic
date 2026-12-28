import React, { useState } from 'react';
import type { SongJobStatus } from '../lib/types';
import {
  IconAlert,
  IconCheck,
  IconChevronDown,
  IconChevronUp,
  IconClose,
  IconMusic,
  IconPlay,
  IconStop,
} from './Icons';

interface CoverProgressBannerProps {
  status: SongJobStatus;
  onOpenTab: () => void;
  onCancel: () => void;
  onPlayResult: () => void;
  onDismiss: () => void;
}

export const CoverProgressBanner: React.FC<CoverProgressBannerProps> = ({
  status,
  onOpenTab,
  onCancel,
  onPlayResult,
  onDismiss,
}) => {
  const [collapsed, setCollapsed] = useState(false);

  const pct = Math.max(0, Math.min(100, Math.round(Number(status.progress ?? status.percent ?? 0))));
  const isError = Boolean(status.error);
  const isDone = Boolean(status.done && !isError);
  const isRunning = !status.done && !isError;

  const badgeClass = isError ? 'error' : isDone ? 'success' : 'running';
  const shortLabel = isError
    ? 'Cover: erro'
    : isDone
      ? 'Cover pronto'
      : `Cover: ${pct}%`;

  if (collapsed) {
    return (
      <div className={`cover-progress-banner collapsed ${badgeClass}`} role="status">
        <button
          type="button"
          className="cover-progress-pill-btn"
          onClick={() => setCollapsed(false)}
          title="Expandir progresso do AI Cover"
        >
          {isError ? (
            <IconAlert size={13} />
          ) : isDone ? (
            <IconCheck size={13} />
          ) : (
            <IconMusic size={13} />
          )}
          <span>{shortLabel}</span>
          <IconChevronUp size={13} />
        </button>
      </div>
    );
  }

  return (
    <div className={`cover-progress-banner expanded ${badgeClass}`} role="status">
      <div className="cover-progress-header">
        <div className="cover-progress-title">
          {isError ? (
            <IconAlert size={14} />
          ) : isDone ? (
            <IconCheck size={14} />
          ) : (
            <IconMusic size={14} />
          )}
          <span className="cover-progress-label">
            {isError
              ? 'Erro no AI Cover'
              : isDone
                ? 'AI Cover concluído'
                : status.step || status.message || 'Gerando AI Cover...'}
          </span>
        </div>

        <div className="row" style={{ gap: 4, flexShrink: 0 }}>
          <span className="badge">{pct}%</span>
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            style={{ width: 24, height: 24 }}
            onClick={() => setCollapsed(true)}
            title="Recolher notificação"
          >
            <IconChevronDown size={13} />
          </button>
          {(isDone || isError) && (
            <button
              type="button"
              className="btn btn-ghost btn-icon"
              style={{ width: 24, height: 24 }}
              onClick={onDismiss}
              title="Fechar notificação"
            >
              <IconClose size={13} />
            </button>
          )}
        </div>
      </div>

      <div className="progress-track" style={{ height: 6 }}>
        <div className="progress-fill" style={{ width: `${pct}%` }} />
      </div>

      {isError && (
        <div style={{ fontSize: 11.5, color: 'var(--danger)' }}>{status.error}</div>
      )}

      {isDone && (status.result?.sound_name || status.result?.name) && (
        <div style={{ fontSize: 11.5, color: 'var(--success)' }}>
          Salvo: {status.result.sound_name || status.result.name}
        </div>
      )}

      <div className="cover-progress-actions">
        <button type="button" className="btn btn-secondary btn-sm" onClick={onOpenTab}>
          <span>Abrir AI Cover</span>
        </button>

        {isRunning && (
          <button type="button" className="btn btn-danger btn-sm" onClick={onCancel}>
            <IconStop size={12} />
            <span>Cancelar</span>
          </button>
        )}

        {isDone && status.result && (
          <button type="button" className="btn btn-primary btn-sm" onClick={onPlayResult}>
            <IconPlay size={12} />
            <span>Tocar</span>
          </button>
        )}

        {(isDone || isError) && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={onDismiss}>
            <span>Fechar</span>
          </button>
        )}
      </div>
    </div>
  );
};
