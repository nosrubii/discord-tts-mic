import React, { useEffect, useState } from 'react';
import { getAudioLevel } from '../lib/api';
import type { VoicePreset } from '../lib/types';
import { IconMic, IconPlay, IconStop } from './Icons';

export interface VoiceChoice {
  id: string;
  label: string;
}

interface GlobalSpeakBarProps {
  providerLabel: string;
  voiceOptions: VoiceChoice[];
  currentVoice: string;
  onVoiceChange: (voiceId: string) => void;
  voicePresets?: VoicePreset[];
  onApplyPreset?: (preset: VoicePreset) => void;
  recording: boolean;
  realtimeActive: boolean;
  realtimeEnabled: boolean;
  pttEnabled?: boolean;
  soundPlaying?: boolean;
  interruptMode?: boolean;
  speaking: boolean;
  inputDevice?: string;
  monitorDevice?: string;
  onSpeak: (text: string, forceInterrupt?: boolean) => Promise<void>;
  onDictate: () => Promise<void>;
  onStopAll: () => Promise<void>;
  onRecordingSaved?: () => Promise<void>;
  onToast?: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

export const GlobalSpeakBar: React.FC<GlobalSpeakBarProps> = ({
  providerLabel,
  voiceOptions,
  currentVoice,
  onVoiceChange,
  voicePresets = [],
  onApplyPreset,
  recording,
  realtimeActive,
  realtimeEnabled,
  pttEnabled = false,
  soundPlaying = false,
  interruptMode = true,
  speaking,
  onSpeak,
  onDictate,
  onStopAll,
}) => {
  const [text, setText] = useState('');
  const [level, setLevel] = useState(0);

  const isAudioActive = speaking || recording || realtimeActive || soundPlaying;

  useEffect(() => {
    if (!isAudioActive) {
      const decay = window.setTimeout(() => setLevel(0), 180);
      return () => window.clearTimeout(decay);
    }
    let alive = true;
    const poll = () => {
      void getAudioLevel()
        .then((res) => {
          if (alive) setLevel(Math.max(0, Math.min(1, Number(res.level || 0))));
        })
        .catch(() => undefined);
    };
    poll();
    const id = window.setInterval(poll, 90);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [isAudioActive]);

  const handleSend = async (forceInterrupt = false) => {
    const trimmed = text.trim();
    if (!trimmed) return;
    setText('');
    await onSpeak(trimmed, forceInterrupt);
  };

  const isListening = recording || realtimeActive;
  const dictateLabel = realtimeActive
    ? 'Parar ao vivo'
    : recording
      ? 'Ouvindo...'
      : realtimeEnabled
        ? 'Ditar (Vivo)'
        : 'Ditar';

  const vuPct = Math.round(Math.max(0, Math.min(100, level * 100)));

  return (
    <footer className="global-speak-bar" aria-label="Barra fixa de fala">
      <div className="global-speak-meta" title={providerLabel}>
        <div className="row" style={{ gap: 5 }}>
          <span className="global-speak-provider">{providerLabel}</span>
          {pttEnabled && <span className="badge" style={{ padding: '0 5px', fontSize: 9.5 }}>PTT</span>}
        </div>
        <select
          className="global-speak-voice-select"
          value={currentVoice}
          onChange={(e) => onVoiceChange(e.target.value)}
          aria-label="Trocar voz selecionada"
          title="Trocar voz rapidamente"
        >
          {voiceOptions.length === 0 ? (
            <option value={currentVoice}>{currentVoice || 'Sem voz'}</option>
          ) : (
            <>
              {currentVoice && !voiceOptions.some((v) => v.id === currentVoice) && (
                <option value={currentVoice}>{currentVoice}</option>
              )}
              {voiceOptions.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label}
                </option>
              ))}
            </>
          )}
        </select>
      </div>

      {voicePresets.length > 0 && onApplyPreset && (
        <select
          className="select"
          style={{ width: 122, height: 30, fontSize: 11.5, padding: '0 6px', flexShrink: 0 }}
          defaultValue=""
          aria-label="Aplicar preset de voz"
          title="Trocar rapidamente para um perfil de voz"
          onChange={(e) => {
            const found = voicePresets.find((p) => p.id === e.target.value);
            if (found) onApplyPreset(found);
            e.target.value = '';
          }}
        >
          <option value="">Presets...</option>
          {voicePresets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      )}

      <input
        type="text"
        className="input global-speak-input"
        placeholder={
          interruptMode
            ? 'Digite para falar de qualquer aba... (Enter envia)'
            : 'Enter: fila · Shift+Enter: cortar e falar'
        }
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            void handleSend(e.shiftKey);
          }
        }}
      />

      <div className="vu-meter" title={`Nível de saída: ${vuPct}%`} aria-label="Medidor de volume">
        <div
          className={`vu-meter-fill ${vuPct > 85 ? 'hot' : ''}`}
          style={{ width: `${vuPct}%` }}
        />
      </div>

      <div className="global-speak-actions">
        <button
          type="button"
          className="btn btn-primary btn-sm"
          onClick={() => void handleSend(false)}
          disabled={!text.trim()}
          title={
            interruptMode
              ? 'Falar texto'
              : 'Enviar para a fila (Shift+Enter para cortar e falar agora)'
          }
        >
          <IconPlay size={13} />
          <span>{speaking ? (interruptMode ? 'Falando...' : 'Na fila') : 'Falar'}</span>
        </button>

        <button
          type="button"
          className={`btn btn-secondary btn-sm ${isListening ? 'is-recording' : ''}`}
          onClick={() => void onDictate()}
          disabled={recording && !realtimeActive}
          title={
            pttEnabled
              ? 'Push-to-Talk ativo (segure o atalho de Ditar)'
              : realtimeEnabled
                ? 'Ativar/desativar ditado contínuo quase em tempo real'
                : 'Ditar pelo microfone (STT)'
          }
        >
          <IconMic size={13} />
          <span>{dictateLabel}</span>
        </button>

        <button
          type="button"
          className="btn btn-danger btn-sm"
          onClick={() => void onStopAll()}
          title="Parar TTS, ditado e Soundboard"
        >
          <IconStop size={13} />
          <span>Parar</span>
        </button>
      </div>
    </footer>
  );
};
