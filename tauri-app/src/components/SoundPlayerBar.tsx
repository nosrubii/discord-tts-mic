import React, { useEffect, useState } from 'react';
import { seekSound, setSoundVolume } from '../lib/api';
import type { SoundPlaybackStatus } from '../lib/types';
import { IconMusic, IconStop, IconVolume } from './Icons';

interface SoundPlayerBarProps {
  status: SoundPlaybackStatus;
  onStop: () => void;
  onVolumeChange: (volume: number) => void;
  onSeeked?: (positionSec: number) => void;
}

function formatMMSS(sec: number): string {
  const s = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
}

export const SoundPlayerBar: React.FC<SoundPlayerBarProps> = ({
  status,
  onStop,
  onVolumeChange,
  onSeeked,
}) => {
  const [draggingPos, setDraggingPos] = useState<number | null>(null);
  const [localVol, setLocalVol] = useState<number>(status.volume ?? 85);

  useEffect(() => {
    setLocalVol(Math.max(0, Math.min(150, Math.round(status.volume ?? 85))));
  }, [status.volume]);

  if (!status.playing) return null;

  const duration = Math.max(0, Number(status.duration_sec || 0));
  const currentPos =
    draggingPos !== null ? draggingPos : Math.max(0, Math.min(duration, Number(status.position_sec || 0)));

  const commitSeek = async (pos: number) => {
    setDraggingPos(null);
    const clamped = Math.max(0, Math.min(duration, pos));
    try {
      await seekSound(clamped);
      onSeeked?.(clamped);
    } catch {
      // ignore seek error if sound already finished
    }
  };

  const handleVolumeInput = (val: number) => {
    const clamped = Math.max(0, Math.min(150, val));
    setLocalVol(clamped);
    void setSoundVolume(clamped).catch(() => undefined);
    onVolumeChange(clamped);
  };

  return (
    <div className="sound-player-bar" role="region" aria-label="Reprodutor do Soundboard">
      <div className="sound-player-meta" title={status.name || 'Som'}>
        <span className="sound-player-icon" aria-hidden="true">
          <IconMusic size={13} />
        </span>
        <span className="sound-player-name">{status.name || 'Reproduzindo som...'}</span>
      </div>

      <div className="sound-player-seek">
        <span className="sound-player-time">{formatMMSS(currentPos)}</span>
        <input
          type="range"
          className="slider sound-player-slider"
          min={0}
          max={Math.max(0.1, duration)}
          step={0.1}
          value={Math.min(currentPos, Math.max(0.1, duration))}
          onChange={(e) => setDraggingPos(Number(e.target.value))}
          onMouseUp={(e) => void commitSeek(Number((e.target as HTMLInputElement).value))}
          onTouchEnd={(e) => void commitSeek(Number((e.target as HTMLInputElement).value))}
          onKeyUp={(e) => void commitSeek(Number((e.target as HTMLInputElement).value))}
          aria-label="Posição da reprodução"
        />
        <span className="sound-player-time">{formatMMSS(duration)}</span>
      </div>

      <div className="sound-player-vol" title={`Volume do Soundboard: ${localVol}%`}>
        <IconVolume size={13} />
        <input
          type="range"
          className="slider sound-player-vol-slider"
          min={0}
          max={150}
          value={localVol}
          onChange={(e) => handleVolumeInput(Number(e.target.value))}
          aria-label="Volume do Soundboard"
        />
        <span className="sound-player-vol-label">{localVol}%</span>
      </div>

      <button
        type="button"
        className="btn btn-danger btn-sm"
        onClick={onStop}
        title="Parar som atual"
      >
        <IconStop size={12} />
        <span>Parar</span>
      </button>
    </div>
  );
};
