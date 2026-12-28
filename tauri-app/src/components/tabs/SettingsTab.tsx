import React, { useEffect, useMemo, useState } from 'react';
import {
  checkForUpdates,
  exportConfigZip,
  fetchElevenLabsVoices,
  importConfigZip,
  prewarmClonedEngine,
  refreshDevices,
} from '../../lib/api';
import {
  getAutostart,
  pickOpenZipFile,
  pickSaveZipFile,
  registerShortcuts,
  setAutostart,
  setMinimizeToTray,
  toggleQuickSpeak,
  toggleRadial,
} from '../../lib/tauri';
import type {
  AppConfig,
  DevicesResponse,
  SettingsCategoryId,
  ThemeId,
  UpdateCheckResponse,
} from '../../lib/types';
import { HotkeyRecorder } from '../HotkeyRecorder';
import {
  IconCheck,
  IconMic,
  IconRefresh,
  IconSettings,
  IconSpark,
  IconZap,
} from '../Icons';

interface SettingsTabProps {
  config: AppConfig;
  devices: DevicesResponse;
  onPatchConfig: (patch: Partial<AppConfig>) => Promise<void>;
  onConfigReplaced?: (cfg: AppConfig) => void;
  onDevicesUpdated: (devices: DevicesResponse) => void;
  onRefreshVoices: () => Promise<void>;
  onOpenOnboarding?: () => void;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

const CATEGORIES: { id: SettingsCategoryId; label: string; icon: React.ReactNode }[] = [
  { id: 'appearance', label: 'Aparência', icon: <IconSpark size={14} /> },
  { id: 'devices', label: 'Dispositivos', icon: <IconMic size={14} /> },
  { id: 'shortcuts', label: 'Atalhos', icon: <IconZap size={14} /> },
  { id: 'apis', label: 'APIs', icon: <IconSettings size={14} /> },
  { id: 'about', label: 'Sobre', icon: <IconCheck size={14} /> },
];

const THEME_OPTIONS: { id: ThemeId; label: string; desc: string; swatch: string }[] = [
  { id: 'dark', label: 'Escuro', desc: 'Contraste equilibrado padrão', swatch: '#1c1e24' },
  { id: 'light', label: 'Claro', desc: 'Visual limpo para ambientes claros', swatch: '#f4f6fa' },
  { id: 'midnight', label: 'Midnight', desc: 'Preto profundo azulado', swatch: '#0d111e' },
  { id: 'glass', label: 'Glass', desc: 'Acrílico translúcido Windows 11', swatch: '#283044' },
];

const PREFIX_PRESETS: { label: string; prefix: string | null }[] = [
  { label: 'Ctrl+Alt+1..0', prefix: 'Ctrl+Alt' },
  { label: 'Alt+1..0', prefix: 'Alt' },
  { label: 'Ctrl+Shift+1..0', prefix: 'Ctrl+Shift' },
  { label: 'Ctrl+1..0', prefix: 'Ctrl' },
  { label: 'Desativado', prefix: null },
];

const OPENAI_MODELS = ['gpt-4o-mini-tts', 'tts-1', 'tts-1-hd'];

function normalizeDeviceList(
  primary?: string[],
  fallback?: ({ name: string } | string)[],
): string[] {
  const source = Array.isArray(primary) && primary.length > 0 ? primary : fallback || [];
  return source
    .map((item) => (typeof item === 'string' ? item : item.name))
    .filter(Boolean);
}

function buildQuickHotkeys(prefix: string | null): string[] {
  const digits = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0'];
  if (!prefix) return digits.map(() => '');
  return digits.map((d) => `${prefix}+${d}`);
}

export const SettingsTab: React.FC<SettingsTabProps> = ({
  config,
  devices,
  onPatchConfig,
  onConfigReplaced,
  onDevicesUpdated,
  onRefreshVoices,
  onOpenOnboarding,
  onToast,
}) => {
  const [category, setCategory] = useState<SettingsCategoryId>('appearance');
  const [showOpenAi, setShowOpenAi] = useState(false);
  const [showEleven, setShowEleven] = useState(false);
  const [openaiKey, setOpenaiKey] = useState(config.openai_api_key || '');
  const [elevenKey, setElevenKey] = useState(config.elevenlabs_api_key || '');
  const [loadingEleven, setLoadingEleven] = useState(false);
  const [refreshingDevices, setRefreshingDevices] = useState(false);
  const [autostartOn, setAutostartOn] = useState(Boolean(config.autostart_enabled));
  const [prewarming, setPrewarming] = useState(false);
  const [backupBusy, setBackupBusy] = useState(false);
  const [updateChecking, setUpdateChecking] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<UpdateCheckResponse | null>(null);

  useEffect(() => {
    void getAutostart().then((val) => setAutostartOn(Boolean(val)));
  }, []);

  useEffect(() => {
    setOpenaiKey(config.openai_api_key || '');
  }, [config.openai_api_key]);

  useEffect(() => {
    setElevenKey(config.elevenlabs_api_key || '');
  }, [config.elevenlabs_api_key]);

  const outputDevices = useMemo(() => {
    const base = normalizeDeviceList(devices.output_devices, devices.outputs);
    const out = [...base];
    if (config.output_device && !out.includes(config.output_device)) {
      out.unshift(config.output_device);
    }
    if (config.monitor_device && !out.includes(config.monitor_device)) {
      out.unshift(config.monitor_device);
    }
    return out;
  }, [devices, config.output_device, config.monitor_device]);
  const inputDevices = useMemo(() => {
    const base = normalizeDeviceList(devices.input_devices, devices.inputs);
    if (config.input_device && !base.includes(config.input_device)) {
      return [config.input_device, ...base];
    }
    return base;
  }, [devices, config.input_device]);

  const quickHotkeys = useMemo(() => {
    const arr = Array.isArray(config.quick_hotkeys) ? config.quick_hotkeys.slice(0, 10) : [];
    while (arr.length < 10) arr.push('');
    return arr;
  }, [config.quick_hotkeys]);

  const applyAndRegisterShortcuts = async (patch: Partial<AppConfig>) => {
    const next = { ...config, ...patch };
    await onPatchConfig(patch);
    const soundHotkeys: [string, string][] = Object.entries(next.sound_hotkeys || {}).filter(
      ([, hk]) => Boolean(hk && hk.trim()),
    );
    const presetHotkeys: [string, string][] = (next.voice_presets || [])
      .filter((p) => Boolean(p.hotkey && p.hotkey.trim()))
      .map((p) => [p.id, p.hotkey as string]);
    const res = await registerShortcuts({
      quickSpeak: next.quick_overlay_hotkey || null,
      radial: next.radial_hotkey || null,
      dictate: next.dictate_hotkey || null,
      stopAll: next.stop_hotkey || null,
      focusApp: next.global_hotkey || null,
      quickPhrases: Array.isArray(next.quick_hotkeys) ? next.quick_hotkeys : [],
      soundHotkeys,
      presetHotkeys,
    });
    if (res.warnings && res.warnings.length > 0) {
      onToast(`Alguns atalhos não puderam ser registrados: ${res.warnings[0]}`, 'error');
    } else {
      onToast('Atalho atualizado e ativo.', 'success');
    }
  };

  const handleSaveKeys = async () => {
    await onPatchConfig({
      openai_api_key: openaiKey.trim(),
      elevenlabs_api_key: elevenKey.trim(),
    });
    onToast('Chaves de API salvas.', 'success');
  };

  const handleLoadElevenVoices = async () => {
    setLoadingEleven(true);
    try {
      const key = elevenKey.trim() || config.elevenlabs_api_key;
      const voices = await fetchElevenLabsVoices(key);
      await onPatchConfig({ elevenlabs_api_key: key });
      await onRefreshVoices();
      onToast(`${voices.length} vozes ElevenLabs carregadas.`, 'success');
    } catch (err) {
      onToast(
        err instanceof Error ? err.message : 'Erro ao carregar vozes ElevenLabs.',
        'error',
      );
    } finally {
      setLoadingEleven(false);
    }
  };

  const handleRefreshDevices = async () => {
    setRefreshingDevices(true);
    try {
      const next = await refreshDevices();
      onDevicesUpdated(next);
      onToast('Dispositivos atualizados.', 'success');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao atualizar dispositivos.', 'error');
    } finally {
      setRefreshingDevices(false);
    }
  };

  const handlePrefixPreset = (label: string, prefix: string | null) => {
    const updated = buildQuickHotkeys(prefix);
    void applyAndRegisterShortcuts({
      quick_hotkey_mode: label,
      quick_hotkeys: updated,
    });
  };

  const handleQuickSlotChange = (index: number, value: string) => {
    const next = [...quickHotkeys];
    next[index] = value;
    void applyAndRegisterShortcuts({
      quick_hotkey_mode: 'Personalizado',
      quick_hotkeys: next,
    });
  };

  return (
    <section className="tab-panel">
      <div className="page-header">
        <div>
          <h1 className="page-title">Configurações</h1>
          <p className="page-subtitle">
            Personalize aparência, dispositivos de áudio, atalhos globais e integrações de API.
          </p>
        </div>
      </div>

      {/* Category Submenu */}
      <div className="settings-subnav" role="tablist" aria-label="Categorias de configurações">
        {CATEGORIES.map((cat) => (
          <button
            key={cat.id}
            type="button"
            role="tab"
            aria-selected={category === cat.id}
            className={`settings-subnav-btn ${category === cat.id ? 'active' : ''}`}
            onClick={() => setCategory(cat.id)}
          >
            {cat.icon}
            <span>{cat.label}</span>
          </button>
        ))}
      </div>

      {/* APPEARANCE */}
      {category === 'appearance' && (
        <>
          <div className="card">
            <div className="card-title">Tema</div>
            <div className="theme-card-grid">
              {THEME_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  className={`theme-card ${config.theme === opt.id ? 'active' : ''}`}
                  onClick={() => void onPatchConfig({ theme: opt.id })}
                >
                  <span
                    className="theme-card-swatch"
                    style={{ background: opt.swatch }}
                    aria-hidden="true"
                  />
                  <div style={{ textAlign: 'left' }}>
                    <div style={{ fontSize: 12.5, fontWeight: 600 }}>{opt.label}</div>
                    <div style={{ fontSize: 11, color: 'var(--muted)' }}>{opt.desc}</div>
                  </div>
                </button>
              ))}
            </div>

            {config.theme === 'glass' && (
              <div className="grid-2" style={{ marginTop: 6 }}>
                <label className="field">
                  <span className="field-label">
                    <span>Opacidade do Glass</span>
                    <span>{config.transparent_opacity ?? 82}%</span>
                  </span>
                  <input
                    type="range"
                    className="slider"
                    min={25}
                    max={100}
                    value={config.transparent_opacity ?? 82}
                    onChange={(e) =>
                      void onPatchConfig({ transparent_opacity: Number(e.target.value) })
                    }
                  />
                </label>

                <label className="field">
                  <span className="field-label">
                    <span>Desfoque (Blur)</span>
                    <span>{config.transparent_blur ?? 45}%</span>
                  </span>
                  <input
                    type="range"
                    className="slider"
                    min={0}
                    max={100}
                    value={config.transparent_blur ?? 45}
                    onChange={(e) =>
                      void onPatchConfig({ transparent_blur: Number(e.target.value) })
                    }
                  />
                </label>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-title">Comportamento</div>
            <div className="toggle-row">
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>Manter janela sempre no topo</div>
                <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                  Útil para deixar o Discord AI Mic visível sobre jogos
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={config.always_on_top}
                className={`toggle ${config.always_on_top ? 'on' : ''}`}
                onClick={() => void onPatchConfig({ always_on_top: !config.always_on_top })}
              >
                <span className="toggle-thumb" />
              </button>
            </div>

            <div className="toggle-row">
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>Modo Interrupção</div>
                <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                  Corta a fala anterior imediatamente ao enviar uma nova frase
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={config.interrupt_mode}
                className={`toggle ${config.interrupt_mode ? 'on' : ''}`}
                onClick={() => void onPatchConfig({ interrupt_mode: !config.interrupt_mode })}
              >
                <span className="toggle-thumb" />
              </button>
            </div>

            <div className="toggle-row">
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>Expandir gírias automaticamente</div>
                <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                  Aplica o Dicionário de Gírias antes de sintetizar o áudio
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={config.slang_enabled}
                className={`toggle ${config.slang_enabled ? 'on' : ''}`}
                onClick={() => void onPatchConfig({ slang_enabled: !config.slang_enabled })}
              >
                <span className="toggle-thumb" />
              </button>
            </div>

            <div className="toggle-row">
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>Fallback Offline (Windows SAPI)</div>
                <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                  Usa voz local se Edge TTS ou APIs externas falharem
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={config.offline_fallback}
                className={`toggle ${config.offline_fallback ? 'on' : ''}`}
                onClick={() =>
                  void onPatchConfig({ offline_fallback: !config.offline_fallback })
                }
              >
                <span className="toggle-thumb" />
              </button>
            </div>

            <div className="toggle-row">
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                  Minimizar para a bandeja ao fechar
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                  Mantém atalhos e voz ativos em segundo plano no ícone do relógio
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={config.minimize_to_tray !== false}
                className={`toggle ${config.minimize_to_tray !== false ? 'on' : ''}`}
                onClick={() => {
                  const next = !(config.minimize_to_tray !== false);
                  void setMinimizeToTray(next);
                  void onPatchConfig({ minimize_to_tray: next });
                }}
              >
                <span className="toggle-thumb" />
              </button>
            </div>

            <div className="toggle-row">
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>Iniciar com o Windows</div>
                <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                  Inicia automaticamente minimizado na bandeja ao ligar o PC
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={autostartOn}
                className={`toggle ${autostartOn ? 'on' : ''}`}
                onClick={() => {
                  const next = !autostartOn;
                  setAutostartOn(next);
                  void setAutostart(next);
                  void onPatchConfig({ autostart_enabled: next });
                  onToast(
                    next ? 'Inicialização com o Windows ativada.' : 'Inicialização automática desativada.',
                    'success',
                  );
                }}
              >
                <span className="toggle-thumb" />
              </button>
            </div>

            {onOpenOnboarding && (
              <div className="row" style={{ marginTop: 4 }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={onOpenOnboarding}
                >
                  Reabrir assistente inicial
                </button>
              </div>
            )}
          </div>
        </>
      )}

      {/* DEVICES */}
      {category === 'devices' && (
        <div className="card">
          <div className="row-between">
            <div className="card-title" style={{ marginBottom: 0 }}>
              <IconMic size={15} />
              <span>Dispositivos de Áudio</span>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => void handleRefreshDevices()}
              disabled={refreshingDevices}
            >
              <IconRefresh size={14} />
              <span>Atualizar</span>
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
                  <option key={`set-out-${name}`} value={name}>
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
                  <option key={`set-mon-${name}`} value={name}>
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
                  <option key={`set-in-${name}`} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </label>

            <label className="field">
              <span className="field-label">
                <span>Volume do Soundboard</span>
                <span>{config.soundboard_volume ?? 85}%</span>
              </span>
              <input
                type="range"
                className="slider"
                min={0}
                max={150}
                value={config.soundboard_volume ?? 85}
                onChange={(e) =>
                  void onPatchConfig({ soundboard_volume: Number(e.target.value) })
                }
              />
            </label>
          </div>

          <div className="toggle-row">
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

          <div className="toggle-row">
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>Auto-silêncio no Ditado (STT)</div>
              <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                Encerra a gravação automaticamente quando você parar de falar
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={config.stt_auto_silence}
              className={`toggle ${config.stt_auto_silence ? 'on' : ''}`}
              onClick={() =>
                void onPatchConfig({ stt_auto_silence: !config.stt_auto_silence })
              }
            >
              <span className="toggle-thumb" />
            </button>
          </div>

          <div className="toggle-row">
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                Ditado quase em tempo real (Ao vivo)
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                Reproduz cada trecho enquanto você ainda está falando (envio por pausa curta)
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={Boolean(config.stt_realtime)}
              className={`toggle ${config.stt_realtime ? 'on' : ''}`}
              onClick={() =>
                void onPatchConfig({ stt_realtime: !config.stt_realtime })
              }
            >
              <span className="toggle-thumb" />
            </button>
          </div>

          <div className="toggle-row">
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                Push-to-Talk (Segurar atalho de Ditar)
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                Grava enquanto você segura o atalho de Ditar e fala ao soltar
              </div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={Boolean(config.stt_push_to_talk)}
              className={`toggle ${config.stt_push_to_talk ? 'on' : ''}`}
              onClick={() =>
                void onPatchConfig({ stt_push_to_talk: !config.stt_push_to_talk })
              }
            >
              <span className="toggle-thumb" />
            </button>
          </div>

          <div className="toggle-row">
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                Normalização automática (LUFS)
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                Equaliza automaticamente o volume de saída entre diferentes vozes e sons
              </div>
            </div>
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
          </div>

          <div className="toggle-row">
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                Pré-aquecer voz clonada em segundo plano
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                Inicia o motor de clonagem ao abrir o app para reduzir latência na primeira fala
              </div>
            </div>
            <div className="row" style={{ gap: 8 }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={prewarming}
                onClick={() => {
                  setPrewarming(true);
                  void prewarmClonedEngine()
                    .then((res) =>
                      onToast(res.message || 'Pré-aquecimento iniciado.', 'success'),
                    )
                    .catch((err) =>
                      onToast(
                        err instanceof Error ? err.message : 'Erro ao pré-aquecer.',
                        'error',
                      ),
                    )
                    .finally(() => setPrewarming(false));
                }}
              >
                {prewarming ? 'Aquecendo...' : 'Pré-aquecer agora'}
              </button>
              <button
                type="button"
                role="switch"
                aria-checked={Boolean(config.clone_prewarm)}
                className={`toggle ${config.clone_prewarm ? 'on' : ''}`}
                onClick={() =>
                  void onPatchConfig({ clone_prewarm: !config.clone_prewarm })
                }
              >
                <span className="toggle-thumb" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* SHORTCUTS */}
      {category === 'shortcuts' && (
        <>
          <div className="card">
            <div className="card-title">
              <IconZap size={15} />
              <span>Atalhos Globais</span>
            </div>
            <p style={{ fontSize: 12, color: 'var(--muted)' }}>
              Clique em um campo e pressione a combinação desejada. Pressione{' '}
              <span className="kbd">Esc</span> durante a captura para limpar o atalho.
            </p>

            <div className="grid-2">
              <div className="field">
                <span className="field-label">Barra de Fala Rápida</span>
                <HotkeyRecorder
                  value={config.quick_overlay_hotkey || ''}
                  onChange={(val) =>
                    void applyAndRegisterShortcuts({ quick_overlay_hotkey: val })
                  }
                />
              </div>

              <div className="field">
                <span className="field-label">Roda Radial de Favoritos</span>
                <HotkeyRecorder
                  value={config.radial_hotkey || ''}
                  onChange={(val) => void applyAndRegisterShortcuts({ radial_hotkey: val })}
                />
              </div>

              <div className="field">
                <span className="field-label">Ditar (STT)</span>
                <HotkeyRecorder
                  value={config.dictate_hotkey || ''}
                  onChange={(val) => void applyAndRegisterShortcuts({ dictate_hotkey: val })}
                />
              </div>

              <div className="field">
                <span className="field-label">Parar Tudo (TTS + Sons)</span>
                <HotkeyRecorder
                  value={config.stop_hotkey || ''}
                  onChange={(val) => void applyAndRegisterShortcuts({ stop_hotkey: val })}
                />
              </div>

              <div className="field">
                <span className="field-label">Focar App</span>
                <HotkeyRecorder
                  value={config.global_hotkey || ''}
                  onChange={(val) => void applyAndRegisterShortcuts({ global_hotkey: val })}
                />
              </div>

              <label className="field">
                <span className="field-label">Botão de confirmação do Menu Radial</span>
                <select
                  className="select"
                  value={config.radial_confirm_button || 'left'}
                  onChange={(e) =>
                    void onPatchConfig({ radial_confirm_button: e.target.value })
                  }
                >
                  <option value="left">Botão Esquerdo do Mouse (Padrão)</option>
                  <option value="right">Botão Direito do Mouse</option>
                  <option value="middle">Botão do Meio (Scroll)</option>
                  <option value="enter">Tecla Enter</option>
                  <option value="space">Tecla Espaço</option>
                </select>
              </label>

              <label className="field">
                <span className="field-label">Modo de seleção do Menu Radial</span>
                <select
                  className="select"
                  value={config.radial_selection_mode || 'cursor'}
                  disabled={config.radial_auto_game_mode !== false}
                  onChange={(e) =>
                    void onPatchConfig({ radial_selection_mode: e.target.value })
                  }
                >
                  <option value="cursor">Posição do Cursor</option>
                  <option value="analog">Analógico Virtual (sem forçar cursor)</option>
                </select>
                {config.radial_auto_game_mode !== false && (
                  <span style={{ fontSize: 11, color: 'var(--muted)' }}>
                    Automático ativo: alterna entre Analógico Virtual (em jogos) e Cursor (fora de jogos).
                  </span>
                )}
              </label>
            </div>

            <div className="toggle-row" style={{ marginTop: 4 }}>
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                  Detecção automática de jogos (Menu Radial)
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                  Usa Analógico Virtual automaticamente ao jogar (sem forçar o cursor) e Posição do Cursor fora de jogos
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={config.radial_auto_game_mode !== false}
                className={`toggle ${config.radial_auto_game_mode !== false ? 'on' : ''}`}
                onClick={() =>
                  void onPatchConfig({
                    radial_auto_game_mode: !(config.radial_auto_game_mode !== false),
                  })
                }
              >
                <span className="toggle-thumb" />
              </button>
            </div>

            <div className="toggle-row" style={{ marginTop: 4 }}>
              <div>
                <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                  Fechar Fala Rápida ao enviar
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                  Desative para manter a barra flutuante aberta entre várias frases
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={config.quick_overlay_auto_hide !== false}
                className={`toggle ${config.quick_overlay_auto_hide !== false ? 'on' : ''}`}
                onClick={() =>
                  void onPatchConfig({
                    quick_overlay_auto_hide: !(config.quick_overlay_auto_hide !== false),
                  })
                }
              >
                <span className="toggle-thumb" />
              </button>
            </div>
          </div>

          <div className="card">
            <div className="row-between">
              <div className="card-title" style={{ marginBottom: 0 }}>
                Atalhos das Frases Rápidas (1–10)
              </div>
              <span style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                Modo: {config.quick_hotkey_mode || 'Personalizado'}
              </span>
            </div>

            <div className="row-wrap">
              {PREFIX_PRESETS.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  className={`btn btn-sm ${
                    config.quick_hotkey_mode === preset.label ? 'btn-primary' : 'btn-secondary'
                  }`}
                  onClick={() => handlePrefixPreset(preset.label, preset.prefix)}
                >
                  {preset.label}
                </button>
              ))}
            </div>

            <div className="quick-hotkeys-grid">
              {quickHotkeys.map((hk, idx) => {
                const phrase = config.quick_phrases?.[idx] || `Frase ${idx + 1}`;
                return (
                  <div key={`qh-${idx}`} className="quick-hotkey-slot">
                    <div className="quick-hotkey-slot-label" title={phrase}>
                      <strong>{idx === 9 ? '0' : idx + 1}</strong>
                      <span>{phrase}</span>
                    </div>
                    <HotkeyRecorder
                      compact
                      value={hk}
                      placeholder="Desativado"
                      onChange={(val) => handleQuickSlotChange(idx, val)}
                    />
                  </div>
                );
              })}
            </div>
          </div>
        </>
      )}

      {/* APIs */}
      {category === 'apis' && (
        <div className="card">
          <div className="card-title">
            <IconSettings size={15} />
            <span>Chaves de API &amp; Modelos</span>
          </div>

          <label className="field">
            <span className="field-label">OpenAI API Key</span>
            <div className="row">
              <input
                type={showOpenAi ? 'text' : 'password'}
                className="input flex-1"
                placeholder="sk-..."
                value={openaiKey}
                onChange={(e) => setOpenaiKey(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setShowOpenAi((v) => !v)}
              >
                {showOpenAi ? 'Ocultar' : 'Ver'}
              </button>
            </div>
          </label>

          <label className="field">
            <span className="field-label">Modelo OpenAI TTS</span>
            <select
              className="select"
              value={config.openai_model || 'gpt-4o-mini-tts'}
              onChange={(e) => void onPatchConfig({ openai_model: e.target.value })}
            >
              {OPENAI_MODELS.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span className="field-label">ElevenLabs API Key</span>
            <div className="row">
              <input
                type={showEleven ? 'text' : 'password'}
                className="input flex-1"
                placeholder="xi-..."
                value={elevenKey}
                onChange={(e) => setElevenKey(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setShowEleven((v) => !v)}
              >
                {showEleven ? 'Ocultar' : 'Ver'}
              </button>
            </div>
          </label>

          <div className="row-wrap">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => void handleSaveKeys()}
            >
              <IconCheck size={14} />
              <span>Salvar chaves</span>
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => void handleLoadElevenVoices()}
              disabled={loadingEleven}
            >
              <IconRefresh size={14} />
              <span>{loadingEleven ? 'Carregando...' : 'Carregar vozes ElevenLabs'}</span>
            </button>
          </div>
        </div>
      )}

      {/* ABOUT */}
      {category === 'about' && (
        <>
          <div className="card">
            <div className="card-title">Discord AI Mic — v2.0.0 (Tauri v2)</div>
            <p style={{ fontSize: 12.5, color: 'var(--muted)' }}>
              Interface nativa GPU-acelerada construída com Tauri v2 + React + TypeScript,
              conectada ao motor de áudio e IA em Python local.
            </p>
            <div className="row-wrap">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void toggleQuickSpeak()}
              >
                Testar Fala Rápida
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void toggleRadial()}
              >
                Testar Roda Radial
              </button>
            </div>
          </div>

          <div className="card">
            <div className="card-title">Backup &amp; Atualizações</div>
            <div className="row-wrap">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={backupBusy}
                onClick={() => {
                  setBackupBusy(true);
                  void (async () => {
                    try {
                      const path = await pickSaveZipFile();
                      if (!path) return;
                      await exportConfigZip(path);
                      onToast('Backup exportado com sucesso!', 'success');
                    } catch (err) {
                      onToast(
                        err instanceof Error ? err.message : 'Erro ao exportar backup.',
                        'error',
                      );
                    } finally {
                      setBackupBusy(false);
                    }
                  })();
                }}
              >
                Exportar Backup (.zip)
              </button>

              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={backupBusy}
                onClick={() => {
                  setBackupBusy(true);
                  void (async () => {
                    try {
                      const path = await pickOpenZipFile();
                      if (!path) return;
                      const res = await importConfigZip(path);
                      if (res.config) onConfigReplaced?.(res.config);
                      onToast('Backup restaurado com sucesso!', 'success');
                    } catch (err) {
                      onToast(
                        err instanceof Error ? err.message : 'Erro ao importar backup.',
                        'error',
                      );
                    } finally {
                      setBackupBusy(false);
                    }
                  })();
                }}
              >
                Importar Backup (.zip)
              </button>

              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={updateChecking}
                onClick={() => {
                  setUpdateChecking(true);
                  void checkForUpdates()
                    .then((info) => {
                      setUpdateInfo(info);
                      onToast(
                        info.update_available
                          ? `Nova versão disponível: v${info.latest_version}`
                          : info.message || 'Você já está na versão mais recente.',
                        info.update_available ? 'info' : 'success',
                      );
                    })
                    .catch((err) =>
                      onToast(
                        err instanceof Error ? err.message : 'Erro ao verificar atualizações.',
                        'error',
                      ),
                    )
                    .finally(() => setUpdateChecking(false));
                }}
              >
                {updateChecking ? 'Verificando...' : 'Verificar atualizações'}
              </button>
            </div>

            {updateInfo && (
              <div
                className={`inline-note ${updateInfo.update_available ? 'accent' : 'success'}`}
              >
                <div className="row-between">
                  <span>
                    Versão atual: <strong>v{updateInfo.current_version}</strong>
                    {updateInfo.latest_version
                      ? ` · Mais recente: v${updateInfo.latest_version}`
                      : ''}
                    {updateInfo.message ? ` — ${updateInfo.message}` : ''}
                  </span>
                  {updateInfo.update_available && updateInfo.release_url && (
                    <a
                      href={updateInfo.release_url}
                      target="_blank"
                      rel="noreferrer"
                      className="btn btn-primary btn-sm"
                    >
                      Abrir download
                    </a>
                  )}
                </div>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-title">Guia rápido: Discord + VB-Cable</div>
            <ol
              style={{
                paddingLeft: 18,
                fontSize: 12.5,
                color: 'var(--muted)',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
              }}
            >
              <li>
                Instale o <strong>VB-Cable</strong> e reinicie o Windows se necessário.
              </li>
              <li>
                Em <strong>Configurações &gt; Dispositivos</strong> (ou na aba{' '}
                <strong>Falar</strong>), selecione{' '}
                <strong>CABLE Input (VB-Audio Virtual Cable)</strong> como{' '}
                <em>Saída Virtual</em>.
              </li>
              <li>
                No <strong>Monitor</strong>, escolha seu fone/caixa de som e ative{' '}
                <em>Ouvir retorno</em> para escutar o que sai no Discord.
              </li>
              <li>
                No <strong>Discord</strong>, vá em <em>Configurações &gt; Voz e Vídeo</em> e
                defina o <strong>Dispositivo de Entrada</strong> como{' '}
                <strong>CABLE Output (VB-Audio Virtual Cable)</strong>.
              </li>
            </ol>
          </div>
        </>
      )}
    </section>
  );
};
