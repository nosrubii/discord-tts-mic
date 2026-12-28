import React, { useMemo, useState } from 'react';
import { refreshDevices, setLiveAudioParams } from '../../lib/api';
import type {
  AppConfig,
  ConfirmOptions,
  DevicesResponse,
  HistoryEntry,
  ProviderId,
  TtsVoicesResponse,
  VoiceEffectId,
  VoiceOption,
  VoicePreset,
} from '../../lib/types';
import { HotkeyRecorder } from '../HotkeyRecorder';
import {
  IconCheck,
  IconMic,
  IconPlay,
  IconPlus,
  IconRefresh,
  IconSpark,
  IconTrash,
  IconVolume,
} from '../Icons';

interface SpeakTabProps {
  config: AppConfig;
  devices: DevicesResponse;
  voicesData: TtsVoicesResponse;
  history: HistoryEntry[];
  onPatchConfig: (patch: Partial<AppConfig>) => Promise<void>;
  onDevicesUpdated: (devices: DevicesResponse) => void;
  onSpeakText: (text: string) => Promise<void>;
  onSavePhrase: (text: string) => Promise<void>;
  onClearHistory: () => void;
  onApplyPreset?: (preset: VoicePreset) => void;
  onSavePresetHotkey?: (presetId: string, hotkey: string) => void;
  onConfirm?: (opts: ConfirmOptions) => void;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

const VOICE_EFFECTS: { id: VoiceEffectId; label: string }[] = [
  { id: 'none', label: 'Nenhum' },
  { id: 'radio', label: 'Rádio' },
  { id: 'reverb', label: 'Eco / Reverb' },
  { id: 'robot', label: 'Robô' },
  { id: 'megaphone', label: 'Megafone' },
  { id: 'phone', label: 'Telefone' },
];

const PROVIDERS: { id: ProviderId; label: string }[] = [
  { id: 'edge', label: 'Edge TTS' },
  { id: 'kokoro', label: 'Kokoro ONNX' },
  { id: 'windows', label: 'Windows SAPI' },
  { id: 'openai', label: 'OpenAI TTS' },
  { id: 'elevenlabs', label: 'ElevenLabs' },
  { id: 'cloned', label: 'Voz Clonada' },
];

export function normalizeProvider(engine: string): ProviderId {
  if (engine === 'offline' || engine === 'windows') return 'windows';
  if (engine === 'clone' || engine === 'cloned') return 'cloned';
  if (
    engine === 'edge' ||
    engine === 'kokoro' ||
    engine === 'openai' ||
    engine === 'elevenlabs'
  ) {
    return engine;
  }
  return 'edge';
}

export function getProviderLabel(engine: string): string {
  const id = normalizeProvider(engine);
  return PROVIDERS.find((p) => p.id === id)?.label || id;
}

export function getActiveVoiceId(config: Pick<
  AppConfig,
  'engine' | 'voice' | 'kokoro_voice' | 'openai_voice' | 'elevenlabs_voice_id' | 'clone_voice'
>): string | undefined {
  const provider = normalizeProvider(config.engine);
  switch (provider) {
    case 'kokoro':
      return config.kokoro_voice || undefined;
    case 'openai':
      return config.openai_voice || undefined;
    case 'elevenlabs':
      return config.elevenlabs_voice_id || undefined;
    case 'cloned':
      return config.clone_voice || undefined;
    default:
      return config.voice || undefined;
  }
}

function normalizeDeviceList(
  primary?: string[],
  fallback?: ({ name: string } | string)[],
): string[] {
  const source = Array.isArray(primary) && primary.length > 0 ? primary : fallback || [];
  return source
    .map((item) => (typeof item === 'string' ? item : item.name))
    .filter(Boolean);
}

function normalizeVoices(items?: (VoiceOption | string)[]): { id: string; label: string }[] {
  if (!Array.isArray(items)) return [];
  return items
    .map((item) => {
      if (typeof item === 'string') return { id: item, label: item };
      return {
        id: item.id,
        label: item.label || item.name || item.id,
      };
    })
    .filter((v) => v.id);
}

function formatTime(ts: number): string {
  try {
    return new Date(ts).toLocaleTimeString('pt-BR', {
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return '';
  }
}

export const SpeakTab: React.FC<SpeakTabProps> = ({
  config,
  devices,
  voicesData,
  history,
  onPatchConfig,
  onDevicesUpdated,
  onSpeakText,
  onSavePhrase,
  onClearHistory,
  onApplyPreset,
  onSavePresetHotkey,
  onConfirm,
  onToast,
}) => {
  const [refreshing, setRefreshing] = useState(false);
  const [presetName, setPresetName] = useState('');

  const provider = normalizeProvider(config.engine);

  const voiceOptions = useMemo(() => {
    const map = voicesData.providers || voicesData.voices || {};
    const list =
      map[provider] ||
      (provider === 'windows' ? map.offline : undefined) ||
      (provider === 'cloned' ? map.clone : undefined) ||
      (voicesData as Record<string, (VoiceOption | string)[] | undefined>)[provider] ||
      [];
    return normalizeVoices(list);
  }, [voicesData, provider]);

  const currentVoice = useMemo(() => {
    switch (provider) {
      case 'kokoro':
        return config.kokoro_voice || voiceOptions[0]?.id || '';
      case 'openai':
        return config.openai_voice || voiceOptions[0]?.id || '';
      case 'elevenlabs':
        return config.elevenlabs_voice_id || voiceOptions[0]?.id || '';
      case 'cloned':
        return config.clone_voice || voiceOptions[0]?.id || '';
      default:
        return config.voice || voiceOptions[0]?.id || '';
    }
  }, [provider, config, voiceOptions]);

  const outputDevices = useMemo(() => {
    const base = normalizeDeviceList(devices.output_devices, devices.outputs);
    const set = new Set(base);
    if (config.output_device && !set.has(config.output_device)) {
      return [config.output_device, ...base];
    }
    if (config.monitor_device && !set.has(config.monitor_device)) {
      return [config.monitor_device, ...base];
    }
    return base;
  }, [devices, config.output_device, config.monitor_device]);
  const inputDevices = useMemo(() => {
    const base = normalizeDeviceList(devices.input_devices, devices.inputs);
    if (config.input_device && !base.includes(config.input_device)) {
      return [config.input_device, ...base];
    }
    return base;
  }, [devices, config.input_device]);

  const handleVoiceChange = (voiceId: string) => {
    switch (provider) {
      case 'kokoro':
        void onPatchConfig({ kokoro_voice: voiceId });
        break;
      case 'openai':
        void onPatchConfig({ openai_voice: voiceId });
        break;
      case 'elevenlabs': {
        const match = voiceOptions.find((v) => v.id === voiceId);
        void onPatchConfig({
          elevenlabs_voice_id: voiceId,
          elevenlabs_voice_name: match?.label || voiceId,
        });
        break;
      }
      case 'cloned':
        void onPatchConfig({ clone_voice: voiceId });
        break;
      default:
        void onPatchConfig({ voice: voiceId });
        break;
    }
  };

  const handleRefreshDevices = async () => {
    setRefreshing(true);
    try {
      const next = await refreshDevices();
      onDevicesUpdated(next);
      onToast('Dispositivos de áudio atualizados.', 'success');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao atualizar dispositivos.', 'error');
    } finally {
      setRefreshing(false);
    }
  };

  const handleRateChange = (nextRate: number) => {
    const clampedRate = Math.max(-70, Math.min(120, nextRate));
    if (config.link_rate_pitch) {
      const delta = clampedRate - config.rate;
      const nextPitch = Math.max(-100, Math.min(100, config.pitch + delta));
      void setLiveAudioParams({ rate: clampedRate, pitch: nextPitch });
      void onPatchConfig({ rate: clampedRate, pitch: nextPitch });
    } else {
      void setLiveAudioParams({ rate: clampedRate });
      void onPatchConfig({ rate: clampedRate });
    }
  };

  const handlePitchChange = (nextPitch: number) => {
    const clampedPitch = Math.max(-100, Math.min(100, nextPitch));
    if (config.link_rate_pitch) {
      const delta = clampedPitch - config.pitch;
      const nextRate = Math.max(-70, Math.min(120, config.rate + delta));
      void setLiveAudioParams({ rate: nextRate, pitch: clampedPitch });
      void onPatchConfig({ rate: nextRate, pitch: clampedPitch });
    } else {
      void setLiveAudioParams({ pitch: clampedPitch });
      void onPatchConfig({ pitch: clampedPitch });
    }
  };

  const handleVolumeChange = (nextVol: number) => {
    const clampedVol = Math.max(0, Math.min(200, nextVol));
    void setLiveAudioParams({ volume: clampedVol });
    void onPatchConfig({ volume: clampedVol });
  };

  const handleResetAudioParams = () => {
    void setLiveAudioParams({ rate: 0, pitch: 0, volume: 100 });
    void onPatchConfig({ rate: 0, pitch: 0, volume: 100 });
  };

  const speedFactor = (1 + config.rate / 100).toFixed(2);
  const pitchSemitones = ((config.pitch / 100) * 12).toFixed(1);
  const activeEffect: VoiceEffectId = config.voice_effect || 'none';
  const presets = config.voice_presets || [];

  const handleSavePreset = async () => {
    const clean = presetName.trim();
    if (!clean) {
      onToast('Digite um nome para o perfil de voz.', 'error');
      return;
    }
    const newPreset: VoicePreset = {
      id: `preset_${Date.now()}`,
      name: clean,
      engine: provider,
      voice: currentVoice,
      rate: config.rate,
      pitch: config.pitch,
      volume: config.volume,
      voice_effect: activeEffect,
      hotkey: '',
    };
    await onPatchConfig({ voice_presets: [...presets, newPreset] });
    setPresetName('');
    onToast(`Perfil "${clean}" salvo.`, 'success');
  };

  const handleDeletePreset = (preset: VoicePreset) => {
    const doDelete = async () => {
      const next = presets.filter((p) => p.id !== preset.id);
      await onPatchConfig({ voice_presets: next });
      onToast(`Perfil "${preset.name}" removido.`, 'info');
    };
    if (onConfirm) {
      onConfirm({
        title: 'Excluir perfil de voz',
        message: `Remover o perfil "${preset.name}"?`,
        confirmLabel: 'Excluir',
        danger: true,
        onConfirm: doDelete,
      });
    } else {
      void doDelete();
    }
  };

  return (
    <section className="tab-panel">
      <div className="page-header">
        <div>
          <h1 className="page-title">Falar (TTS)</h1>
          <p className="page-subtitle">
            Ajuste motor, voz, roteamento e repita rapidamente pelo histórico. Use a barra fixa abaixo para falar de qualquer aba.
          </p>
        </div>
      </div>

      {/* Engine & Voice */}
      <div className="card">
        <div className="card-title">
          <IconVolume size={15} />
          <span>Motor e Voz</span>
        </div>
        <div className="grid-2">
          <label className="field">
            <span className="field-label">Provedor de voz</span>
            <select
              className="select"
              value={provider}
              onChange={(e) => void onPatchConfig({ engine: e.target.value })}
            >
              {PROVIDERS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span className="field-label">Voz selecionada</span>
            <select
              className="select"
              value={currentVoice}
              onChange={(e) => handleVoiceChange(e.target.value)}
            >
              {voiceOptions.length === 0 ? (
                <option value={currentVoice}>{currentVoice || 'Nenhuma voz disponível'}</option>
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
          </label>
        </div>

        <div className="grid-3">
          <label className="field">
            <span className="field-label">
              <span>Velocidade</span>
              <span>{speedFactor}x ({config.rate >= 0 ? `+${config.rate}%` : `${config.rate}%`})</span>
            </span>
            <input
              type="range"
              className="slider"
              min={-70}
              max={120}
              value={Math.max(-70, Math.min(120, config.rate))}
              onChange={(e) => handleRateChange(Number(e.target.value))}
            />
          </label>

          <label className="field">
            <span className="field-label">
              <span>Tom (Pitch)</span>
              <span>
                {Number(pitchSemitones) >= 0 ? `+${pitchSemitones}` : pitchSemitones} st
              </span>
            </span>
            <input
              type="range"
              className="slider"
              min={-100}
              max={100}
              value={Math.max(-100, Math.min(100, config.pitch))}
              onChange={(e) => handlePitchChange(Number(e.target.value))}
            />
          </label>

          <label className="field">
            <span className="field-label">
              <span>Volume</span>
              <span>{config.volume}%</span>
            </span>
            <input
              type="range"
              className="slider"
              min={0}
              max={200}
              value={Math.max(0, Math.min(200, config.volume))}
              onChange={(e) => handleVolumeChange(Number(e.target.value))}
            />
          </label>
        </div>

        <div className="field" style={{ marginTop: 2 }}>
          <span className="field-label">Efeito de Voz (DSP)</span>
          <div className="effect-pills" role="group" aria-label="Efeito de voz">
            {VOICE_EFFECTS.map((fx) => (
              <button
                key={fx.id}
                type="button"
                className={`btn btn-sm ${activeEffect === fx.id ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => void onPatchConfig({ voice_effect: fx.id })}
              >
                {fx.label}
              </button>
            ))}
          </div>
        </div>

        <div className="row-between" style={{ marginTop: 4, flexWrap: 'wrap', gap: 12 }}>
          <div className="row" style={{ gap: 10 }}>
            <button
              type="button"
              role="switch"
              aria-checked={Boolean(config.link_rate_pitch)}
              className={`toggle ${config.link_rate_pitch ? 'on' : ''}`}
              onClick={() =>
                void onPatchConfig({ link_rate_pitch: !config.link_rate_pitch })
              }
            >
              <span className="toggle-thumb" />
            </button>
            <div>
              <div style={{ fontSize: 12, fontWeight: 600 }}>Vincular Velocidade + Tom</div>
              <div style={{ fontSize: 11, color: 'var(--muted)' }}>
                Aumentar velocidade também aumenta o tom em tempo real
              </div>
            </div>
          </div>

          <div className="row" style={{ gap: 10 }}>
            <button
              type="button"
              role="switch"
              aria-checked={Boolean(config.auto_normalize_lufs)}
              className={`toggle ${config.auto_normalize_lufs ? 'on' : ''}`}
              onClick={() =>
                void onPatchConfig({ auto_normalize_lufs: !config.auto_normalize_lufs })
              }
            >
              <span className="toggle-thumb" />
            </button>
            <div>
              <div style={{ fontSize: 12, fontWeight: 600 }}>Normalizar Volume (LUFS)</div>
              <div style={{ fontSize: 11, color: 'var(--muted)' }}>
                Mantém volume consistente entre vozes
              </div>
            </div>
          </div>

          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleResetAudioParams}
            title="Restaurar velocidade, tom e volume para o padrão"
          >
            Resetar
          </button>
        </div>
      </div>

      {/* Voice Presets */}
      <div className="card">
        <div className="row-between">
          <div className="card-title" style={{ marginBottom: 0 }}>
            <IconSpark size={14} />
            <span>Perfis / Presets de Voz</span>
            {presets.length > 0 && <span className="nav-badge">{presets.length}</span>}
          </div>
        </div>

        <div className="row">
          <input
            type="text"
            className="input flex-1"
            placeholder="Ex: Narrador Épico, Rádio Policial, Voz Grave..."
            value={presetName}
            onChange={(e) => setPresetName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void handleSavePreset();
            }}
          />
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={!presetName.trim()}
            onClick={() => void handleSavePreset()}
          >
            <IconCheck size={13} />
            <span>Salvar perfil atual</span>
          </button>
        </div>

        {presets.length === 0 ? (
          <div style={{ fontSize: 12, color: 'var(--muted)' }}>
            Salve combinações de motor, voz, velocidade, tom e efeito para alternar com 1 clique ou atalho global.
          </div>
        ) : (
          <div className="preset-list">
            {presets.map((p) => (
              <div key={p.id} className="preset-row">
                <div className="flex-1" style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 12.5, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {p.name}
                  </div>
                  <div style={{ fontSize: 11, color: 'var(--muted)' }}>
                    {getProviderLabel(p.engine)} · {p.voice || 'padrão'} · vel {p.rate >= 0 ? `+${p.rate}` : p.rate}% · tom {p.pitch >= 0 ? `+${p.pitch}` : p.pitch}
                    {p.voice_effect && p.voice_effect !== 'none' ? ` · ${p.voice_effect}` : ''}
                  </div>
                </div>
                {onSavePresetHotkey && (
                  <div style={{ width: 132, flexShrink: 0 }}>
                    <HotkeyRecorder
                      compact
                      value={p.hotkey || ''}
                      placeholder="Atalho"
                      onChange={(val) => onSavePresetHotkey(p.id, val)}
                    />
                  </div>
                )}
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => onApplyPreset?.(p)}
                >
                  Aplicar
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  style={{ width: 28, height: 28 }}
                  onClick={() => handleDeletePreset(p)}
                  title="Excluir perfil"
                >
                  <IconTrash size={13} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* History */}
      <div className="card">
        <div className="row-between">
          <div className="card-title" style={{ marginBottom: 0 }}>
            <IconPlay size={14} />
            <span>Histórico de Frases</span>
            {history.length > 0 && <span className="nav-badge">{history.length}</span>}
          </div>
          {history.length > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onClearHistory}
            >
              <IconTrash size={13} />
              <span>Limpar</span>
            </button>
          )}
        </div>

        {history.length === 0 ? (
          <div className="empty-state" style={{ padding: '18px 12px' }}>
            Nenhuma frase falada nesta sessão ainda. Digite ou dite na barra fixa abaixo.
          </div>
        ) : (
          <div className="history-list">
            {history.map((entry) => (
              <div key={entry.id} className="history-item">
                <div className="history-item-main">
                  <div className="history-item-text">{entry.text}</div>
                  <div className="history-item-meta">
                    {getProviderLabel(entry.provider)} · {formatTime(entry.timestamp)}
                  </div>
                </div>
                <div className="row" style={{ gap: 6, flexShrink: 0 }}>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => void onSpeakText(entry.text)}
                    title="Falar novamente"
                  >
                    <IconPlay size={12} />
                    <span>Falar</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => void onSavePhrase(entry.text)}
                    title="Salvar em Frases Rápidas"
                  >
                    <IconPlus size={12} />
                    <span>Salvar</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Audio Routing Quick Card */}
      <div className="card">
        <div className="row-between">
          <div className="card-title" style={{ marginBottom: 0 }}>
            <IconMic size={15} />
            <span>Roteamento de Áudio</span>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void handleRefreshDevices()}
            disabled={refreshing}
          >
            <IconRefresh size={14} />
            <span>Atualizar dispositivos</span>
          </button>
        </div>
        <div className="grid-2">
          <label className="field">
            <span className="field-label">Saída Virtual (VB-Cable)</span>
            <select
              className="select"
              value={config.output_device}
              onChange={(e) => void onPatchConfig({ output_device: e.target.value })}
            >
              <option value="">Padrão do sistema</option>
              {outputDevices.map((name) => (
                <option key={`out-${name}`} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span className="field-label">Monitor (seu fone)</span>
            <select
              className="select"
              value={config.monitor_device}
              onChange={(e) => void onPatchConfig({ monitor_device: e.target.value })}
            >
              <option value="">Padrão do sistema</option>
              {outputDevices.map((name) => (
                <option key={`mon-${name}`} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="grid-2">
          <label className="field">
            <span className="field-label">Microfone para Ditado (STT)</span>
            <select
              className="select"
              value={config.input_device}
              onChange={(e) => void onPatchConfig({ input_device: e.target.value })}
            >
              <option value="">Padrão do sistema</option>
              {inputDevices.map((name) => (
                <option key={`in-${name}`} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>

          <div className="toggle-row" style={{ alignSelf: 'end' }}>
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>Ouvir retorno (Monitor)</div>
              <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                Reproduz no seu fone junto com o VB-Cable
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={config.monitor_enabled}
              className={`toggle ${config.monitor_enabled ? 'on' : ''}`}
              onClick={() => void onPatchConfig({ monitor_enabled: !config.monitor_enabled })}
            >
              <span className="toggle-thumb" />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
};
