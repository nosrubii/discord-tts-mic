import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  cancelSong,
  getClonedLicense,
  getClonedVoices,
  getConfig,
  getDevices,
  getHealth,
  getSounds,
  getSoundStatus,
  getSongStatus,
  getTtsVoices,
  importClonedVoice,
  importSound,
  playSound,
  setLiveAudioParams,
  speakTts,
  startPttMic,
  startRealtimeMic,
  stopPttMic,
  stopRealtimeMic,
  stopSounds,
  stopTts,
  transcribeMic,
  updateConfig,
} from './lib/api';
import {
  listenFileDrop,
  listenTauriEvent,
  registerShortcuts,
  setAlwaysOnTop,
  setMinimizeToTray,
  setWindowTheme,
} from './lib/tauri';
import type {
  AppConfig,
  ClonedLicenseStatus,
  ClonedVoice,
  ConfirmOptions,
  DevicesResponse,
  HistoryEntry,
  SongJobStatus,
  SoundItem,
  SoundPlaybackStatus,
  TabId,
  ThemeId,
  TtsVoicesResponse,
  VoiceOption,
  VoicePreset,
} from './lib/types';
import { ConfirmModal } from './components/ConfirmModal';
import { CoverProgressBanner } from './components/CoverProgressBanner';
import { GlobalSpeakBar } from './components/GlobalSpeakBar';
import { OnboardingModal } from './components/OnboardingModal';
import { QueueWindow } from './components/QueueWindow';
import {
  IconBook,
  IconGrid,
  IconMic,
  IconMusic,
  IconRadial,
  IconSettings,
  IconWave,
  IconZap,
} from './components/Icons';
import { QuickSpeakOverlay } from './components/QuickSpeakOverlay';
import { RadialOverlay } from './components/RadialOverlay';
import { SoundPlayerBar } from './components/SoundPlayerBar';
import { StatusBar } from './components/StatusBar';
import { Titlebar } from './components/Titlebar';
import { ClonedVoicesTab } from './components/tabs/ClonedVoicesTab';
import { PhrasesTab } from './components/tabs/PhrasesTab';
import { RadialTab } from './components/tabs/RadialTab';
import { SettingsTab } from './components/tabs/SettingsTab';
import { SlangTab } from './components/tabs/SlangTab';
import { SongCoverTab } from './components/tabs/SongCoverTab';
import { SoundboardTab } from './components/tabs/SoundboardTab';
import {
  getProviderLabel,
  normalizeProvider,
  SpeakTab,
} from './components/tabs/SpeakTab';

const HISTORY_STORAGE_KEY = 'discord_ai_mic_history_v1';
const SIDEBAR_STORAGE_KEY = 'discord_ai_mic_sidebar_collapsed_v1';
const MAX_HISTORY_ITEMS = 30;

const DEFAULT_CONFIG: AppConfig = {
  output_device: '',
  monitor_device: '',
  input_device: '',
  monitor_enabled: true,
  stt_auto_silence: true,
  engine: 'edge',
  voice: 'pt-BR-AntonioNeural',
  kokoro_voice: 'pm_alex',
  clone_voice: '',
  clone_language: 'auto',
  clone_num_steps: 16,
  clone_ptbr_accents: true,
  openai_voice: 'coral',
  openai_model: 'gpt-4o-mini-tts',
  openai_api_key: '',
  elevenlabs_api_key: '',
  elevenlabs_voice_id: '',
  elevenlabs_voice_name: '',
  elevenlabs_model: 'eleven_multilingual_v2',
  elevenlabs_voices_cache: [],
  rate: 5,
  pitch: 0,
  volume: 100,
  soundboard_volume: 85,
  interrupt_mode: true,
  slang_enabled: true,
  offline_fallback: true,
  always_on_top: false,
  theme: 'dark',
  transparent_blur: 45,
  transparent_opacity: 82,
  global_hotkey: 'Ctrl+Shift+Space',
  quick_hotkey_mode: 'Ctrl+Alt+1..0',
  quick_hotkeys: [],
  radial_hotkey: 'Alt+Shift+R',
  radial_confirm_button: 'left',
  radial_selection_mode: 'cursor',
  radial_auto_game_mode: true,
  radial_items: [],
  quick_overlay_hotkey: 'Alt+Shift+Q',
  quick_overlay_auto_hide: true,
  starter_sounds_seeded: false,
  dictate_hotkey: 'Ctrl+M',
  stop_hotkey: '',
  quick_phrases: [],
  sound_order: [],
  slang_dict: {},
  minimize_to_tray: true,
  autostart_enabled: false,
  voice_effect: 'none',
  auto_normalize_lufs: false,
  stt_push_to_talk: false,
  clone_prewarm: false,
  onboarding_done: true,
  voice_presets: [],
  sound_hotkeys: {},
  sound_favorites: [],
  sound_tags: {},
};

const NAV_ITEMS: { id: TabId; label: string; icon: React.ReactNode }[] = [
  { id: 'speak', label: 'Falar (TTS)', icon: <IconMic size={16} /> },
  { id: 'phrases', label: 'Frases Rápidas', icon: <IconZap size={16} /> },
  { id: 'soundboard', label: 'Soundboard', icon: <IconGrid size={16} /> },
  { id: 'radial', label: 'Menu Radial', icon: <IconRadial size={16} /> },
  { id: 'cloned', label: 'Vozes Clonadas', icon: <IconWave size={16} /> },
  { id: 'songs', label: 'AI Cover / Músicas', icon: <IconMusic size={16} /> },
  { id: 'slang', label: 'Dicionário de Gírias', icon: <IconBook size={16} /> },
  { id: 'settings', label: 'Configurações', icon: <IconSettings size={16} /> },
];

function loadInitialHistory(): HistoryEntry[] {
  try {
    const raw = window.localStorage.getItem(HISTORY_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.slice(0, MAX_HISTORY_ITEMS);
  } catch {
    return [];
  }
}

export const App: React.FC = () => {
  const [hash, setHash] = useState(() => window.location.hash);

  useEffect(() => {
    const onHash = () => setHash(window.location.hash);
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  if (hash === '#quick-speak') {
    return <QuickSpeakOverlay />;
  }
  if (hash === '#radial') {
    return <RadialOverlay />;
  }
  return <MainWindow />;
};

const MainWindow: React.FC = () => {
  const [activeTab, setActiveTab] = useState<TabId>('speak');
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === '1';
    } catch {
      return false;
    }
  });
  const [backendStatus, setBackendStatus] = useState<'connecting' | 'online' | 'offline'>(
    'connecting',
  );
  const [config, setConfig] = useState<AppConfig>(DEFAULT_CONFIG);
  const [devices, setDevices] = useState<DevicesResponse>({
    output_devices: [],
    input_devices: [],
  });
  const [voicesData, setVoicesData] = useState<TtsVoicesResponse>({});
  const [sounds, setSounds] = useState<SoundItem[]>([]);
  const [soundStatus, setSoundStatus] = useState<SoundPlaybackStatus | null>(null);
  const [clonedVoices, setClonedVoices] = useState<ClonedVoice[]>([]);
  const [cloneRuntimeAvailable, setCloneRuntimeAvailable] = useState(false);
  const [cloneLicense, setCloneLicense] = useState<ClonedLicenseStatus | null>(null);
  const [history, setHistory] = useState<HistoryEntry[]>(loadInitialHistory);
  const [speaking, setSpeaking] = useState(false);
  const [recording, setRecording] = useState(false);
  const [realtimeActive, setRealtimeActive] = useState(false);
  const [dragHover, setDragHover] = useState(false);
  const [droppedSongFile, setDroppedSongFile] = useState<{ path: string; nonce: number } | null>(
    null,
  );
  const [songJobId, setSongJobId] = useState<string | null>(null);
  const [songStatus, setSongStatus] = useState<SongJobStatus | null>(null);
  const songPollRef = useRef<number | null>(null);
  const [confirmState, setConfirmState] = useState<ConfirmOptions | null>(null);
  const [onboardingOpen, setOnboardingOpen] = useState(false);
  const pttActiveRef = useRef(false);
  const soundsRef = useRef<SoundItem[]>([]);
  const [isMaximized, setIsMaximized] = useState(false);
  const [toast, setToast] = useState<{
    message: string;
    kind: 'info' | 'success' | 'error';
  } | null>(null);

  const toastTimer = useRef<number | null>(null);
  const bottomDockRef = useRef<HTMLDivElement | null>(null);
  const [dockBottomOffset, setDockBottomOffset] = useState(74);
  const retryTimer = useRef<number | null>(null);
  const patchTimer = useRef<number | null>(null);
  const pendingPatchRef = useRef<Partial<AppConfig>>({});
  const patchSeqRef = useRef(0);
  const configRef = useRef<AppConfig>(DEFAULT_CONFIG);
  const recordingRef = useRef(false);
  const realtimeRef = useRef(false);
  const activeTabRef = useRef<TabId>('speak');

  useEffect(() => {
    configRef.current = config;
  }, [config]);

  useEffect(() => {
    recordingRef.current = recording;
  }, [recording]);

  useEffect(() => {
    realtimeRef.current = realtimeActive;
  }, [realtimeActive]);

  useEffect(() => {
    activeTabRef.current = activeTab;
  }, [activeTab]);

  useEffect(() => {
    soundsRef.current = sounds;
  }, [sounds]);

  useEffect(() => {
    const el = bottomDockRef.current;
    if (!el) return;
    const updateOffset = () => {
      const h = Math.round(el.getBoundingClientRect().height);
      setDockBottomOffset(h > 0 ? h + 10 : 74);
    };
    updateOffset();
    const ro = new ResizeObserver(updateOffset);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const showToast = useCallback(
    (message: string, kind: 'info' | 'success' | 'error' = 'info') => {
      setToast({ message, kind });
      if (toastTimer.current !== null) window.clearTimeout(toastTimer.current);
      toastTimer.current = window.setTimeout(() => setToast(null), 3200);
    },
    [],
  );

  const pushHistory = useCallback((text: string, provider: string) => {
    setHistory((prev) => {
      const entry: HistoryEntry = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        text,
        provider,
        timestamp: Date.now(),
      };
      const deduped = prev.filter((item) => item.text !== text);
      const next = [entry, ...deduped].slice(0, MAX_HISTORY_ITEMS);
      try {
        window.localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // ignore storage quota errors
      }
      return next;
    });
  }, []);

  const requestConfirm = useCallback((opts: ConfirmOptions) => {
    setConfirmState(opts);
  }, []);

  const clearHistory = useCallback(() => {
    if (history.length === 0) return;
    requestConfirm({
      title: 'Limpar histórico',
      message: `Remover todas as ${history.length} frases do histórico desta sessão?`,
      confirmLabel: 'Limpar',
      danger: true,
      onConfirm: () => {
        setHistory([]);
        try {
          window.localStorage.removeItem(HISTORY_STORAGE_KEY);
        } catch {
          // ignore
        }
        showToast('Histórico limpo.', 'info');
      },
    });
  }, [history.length, requestConfirm, showToast]);

  const applyTheme = useCallback(async (theme: ThemeId, opacity?: number, blur?: number) => {
    document.documentElement.setAttribute('data-theme', theme);
    const op = typeof opacity === 'number' ? opacity : 82;
    const bl = typeof blur === 'number' ? blur : 45;
    document.documentElement.style.setProperty(
      '--glass-bg-alpha',
      String(Math.max(0.2, Math.min(1, op / 100))),
    );
    document.documentElement.style.setProperty(
      '--glass-blur',
      `${Math.max(0, Math.round((bl / 100) * 32))}px`,
    );
    document.documentElement.style.setProperty(
      '--glass-frost',
      ((bl / 100) * 0.26).toFixed(3),
    );
    document.documentElement.style.setProperty(
      '--glass-sat',
      `${Math.round(100 + (bl / 100) * 80)}%`,
    );
    await setWindowTheme(theme, op, bl);
  }, []);

  const refreshSounds = useCallback(async () => {
    const list = await getSounds();
    setSounds(list);
  }, []);

  const refreshVoices = useCallback(async () => {
    const data = await getTtsVoices();
    setVoicesData(data);
  }, []);

  const refreshCloned = useCallback(async () => {
    const [res, lic, voices] = await Promise.all([
      getClonedVoices().catch(() => ({ voices: [] as ClonedVoice[], runtime_available: false })),
      getClonedLicense().catch(() => null),
      getTtsVoices().catch(() => null),
    ]);
    setClonedVoices(res.voices);
    setCloneRuntimeAvailable(Boolean(res.runtime_available));
    setCloneLicense(lic);
    if (voices) {
      setVoicesData(voices);
    }
  }, []);

  const loadAll = useCallback(async () => {
    const [cfg, devs, voices, snds] = await Promise.all([
      getConfig(),
      getDevices().catch(() => ({ output_devices: [], input_devices: [] })),
      getTtsVoices().catch(() => ({})),
      getSounds().catch(() => [] as SoundItem[]),
    ]);
    const merged: AppConfig = { ...DEFAULT_CONFIG, ...cfg };
    setConfig(merged);
    configRef.current = merged;
    setDevices(devs);
    setVoicesData(voices);
    setSounds(snds);
    void setLiveAudioParams({
      volume: merged.volume,
      rate: merged.rate,
      pitch: merged.pitch,
    });
    await applyTheme(
      (merged.theme || 'dark') as ThemeId,
      merged.transparent_opacity,
      merged.transparent_blur,
    );
    await setAlwaysOnTop(Boolean(merged.always_on_top));
    await setMinimizeToTray(merged.minimize_to_tray !== false);
    const soundHotkeys: [string, string][] = Object.entries(merged.sound_hotkeys || {}).filter(
      ([, hk]) => Boolean(hk && hk.trim()),
    );
    const presetHotkeys: [string, string][] = (merged.voice_presets || [])
      .filter((p) => Boolean(p.hotkey && p.hotkey.trim()))
      .map((p) => [p.id, p.hotkey as string]);
    await registerShortcuts({
      quickSpeak: merged.quick_overlay_hotkey || null,
      radial: merged.radial_hotkey || null,
      dictate: merged.dictate_hotkey || null,
      stopAll: merged.stop_hotkey || null,
      focusApp: merged.global_hotkey || null,
      quickPhrases: Array.isArray(merged.quick_hotkeys) ? merged.quick_hotkeys : [],
      soundHotkeys,
      presetHotkeys,
    });
    if (merged.onboarding_done === false) {
      setOnboardingOpen(true);
    }
    void refreshCloned();
  }, [applyTheme, refreshCloned]);

  const checkBackend = useCallback(async () => {
    try {
      await getHealth();
      setBackendStatus('online');
      await loadAll();
    } catch {
      setBackendStatus((prev) => (prev === 'online' ? 'offline' : 'connecting'));
      if (retryTimer.current !== null) window.clearTimeout(retryTimer.current);
      retryTimer.current = window.setTimeout(() => {
        void checkBackend();
      }, 2000);
    }
  }, [loadAll]);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', 'dark');
    void checkBackend();
    return () => {
      if (retryTimer.current !== null) window.clearTimeout(retryTimer.current);
      if (toastTimer.current !== null) window.clearTimeout(toastTimer.current);
    };
  }, [checkBackend]);

  const handlePatchConfig = useCallback(
    async (patch: Partial<AppConfig>) => {
      const next = { ...configRef.current, ...patch };
      configRef.current = next;
      setConfig(next);
      if (
        patch.theme !== undefined ||
        patch.transparent_opacity !== undefined ||
        patch.transparent_blur !== undefined
      ) {
        await applyTheme(
          (next.theme || 'dark') as ThemeId,
          next.transparent_opacity,
          next.transparent_blur,
        );
      }
      if (patch.always_on_top !== undefined) {
        await setAlwaysOnTop(Boolean(patch.always_on_top));
      }
      if (patch.minimize_to_tray !== undefined) {
        await setMinimizeToTray(Boolean(patch.minimize_to_tray));
      }

      pendingPatchRef.current = { ...pendingPatchRef.current, ...patch };
      const mySeq = ++patchSeqRef.current;

      const sliderKeys = new Set([
        'rate',
        'pitch',
        'volume',
        'soundboard_volume',
        'transparent_opacity',
        'transparent_blur',
      ]);
      const isSliderOnly =
        Object.keys(patch).length > 0 &&
        Object.keys(patch).every((k) => sliderKeys.has(k));

      if (patchTimer.current !== null) {
        window.clearTimeout(patchTimer.current);
        patchTimer.current = null;
      }

      const flush = () => {
        const toSend = pendingPatchRef.current;
        pendingPatchRef.current = {};
        if (Object.keys(toSend).length === 0) return;

        void updateConfig(toSend)
          .then((updated) => {
            if (patchSeqRef.current === mySeq && Object.keys(pendingPatchRef.current).length === 0) {
              setConfig((prev) => ({ ...prev, ...updated }));
            }
          })
          .catch((err) => {
            showToast(
              err instanceof Error ? err.message : 'Falha ao salvar configuração.',
              'error',
            );
          });
      };

      if (isSliderOnly) {
        patchTimer.current = window.setTimeout(() => {
          patchTimer.current = null;
          flush();
        }, 120);
      } else {
        flush();
      }
    },
    [applyTheme, showToast],
  );

  const handleSpeakText = useCallback(
    async (rawText: string, forceInterrupt?: boolean) => {
      const trimmed = rawText.trim();
      if (!trimmed) return;
      const cfg = configRef.current;
      const provider = normalizeProvider(cfg.engine);
      let voice: string | undefined;
      switch (provider) {
        case 'kokoro':
          voice = cfg.kokoro_voice || undefined;
          break;
        case 'openai':
          voice = cfg.openai_voice || undefined;
          break;
        case 'elevenlabs':
          voice = cfg.elevenlabs_voice_id || undefined;
          break;
        case 'cloned':
          voice = cfg.clone_voice || undefined;
          break;
        default:
          voice = cfg.voice || undefined;
          break;
      }

      setSpeaking(true);
      try {
        await speakTts({
          text: trimmed,
          provider,
          voice,
          rate: cfg.rate,
          pitch: cfg.pitch,
          volume: cfg.volume,
          output_device: cfg.output_device || undefined,
          monitor_device: cfg.monitor_device || undefined,
          play_monitor: cfg.monitor_enabled,
          interrupt: forceInterrupt ? true : Boolean(cfg.interrupt_mode),
        });
        pushHistory(trimmed, provider);
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Erro ao falar texto.', 'error');
      } finally {
        setSpeaking(false);
      }
    },
    [pushHistory, showToast],
  );

  const handleDictate = useCallback(async () => {
    const cfg = configRef.current;
    if (cfg.stt_realtime) {
      if (realtimeRef.current) {
        await stopRealtimeMic().catch(() => undefined);
        setRealtimeActive(false);
        showToast('Ditado ao vivo encerrado.', 'info');
        return;
      }
      try {
        await startRealtimeMic({
          input_device: cfg.input_device || undefined,
          language: 'pt-BR',
        });
        setRealtimeActive(true);
        showToast('Ditado quase em tempo real ativo! Pode falar.', 'success');
      } catch (err) {
        showToast(err instanceof Error ? err.message : 'Erro ao iniciar ditado ao vivo.', 'error');
      }
      return;
    }

    if (recordingRef.current) return;
    setRecording(true);
    showToast('Ouvindo seu microfone...', 'info');
    try {
      const res = await transcribeMic({
        input_device: cfg.input_device || undefined,
        auto_silence: cfg.stt_auto_silence,
      });
      if (res.ok && res.text) {
        showToast(`Falando: "${res.text}"`, 'success');
        await handleSpeakText(res.text);
      } else {
        showToast(res.error || 'Nenhuma fala reconhecida.', 'error');
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Erro no reconhecimento de voz.', 'error');
    } finally {
      setRecording(false);
    }
  }, [handleSpeakText, showToast]);

  const refreshSoundStatus = useCallback(async () => {
    try {
      const st = await getSoundStatus();
      setSoundStatus(st);
    } catch {
      // ignore transient poll errors
    }
  }, []);

  const stopSongPolling = useCallback(() => {
    if (songPollRef.current !== null) {
      window.clearInterval(songPollRef.current);
      songPollRef.current = null;
    }
  }, []);

  const startSongPolling = useCallback(
    (id: string | null) => {
      stopSongPolling();
      const tick = async () => {
        try {
          const res = await getSongStatus(id || undefined);
          setSongStatus(res);
          if (res.done || res.error) {
            stopSongPolling();
            if (res.error) {
              showToast(res.error, 'error');
            } else {
              await refreshSounds();
              showToast('AI Cover gerado e salvo no Soundboard!', 'success');
            }
          }
        } catch {
          // ignore transient poll errors
        }
      };
      void tick();
      songPollRef.current = window.setInterval(() => void tick(), 1200);
    },
    [refreshSounds, showToast, stopSongPolling],
  );

  const handleStartSongJob = useCallback(
    (id: string | null) => {
      setSongJobId(id);
      setSongStatus({
        ok: true,
        job_id: id || undefined,
        progress: 2,
        step: 'Iniciando processamento neural...',
        done: false,
      });
      startSongPolling(id);
    },
    [startSongPolling],
  );

  const handleCancelSongJob = useCallback(async () => {
    try {
      await cancelSong(songJobId || undefined);
      stopSongPolling();
      setSongStatus((prev) => ({
        ...(prev || {}),
        done: true,
        error: 'Geração cancelada pelo usuário.',
      }));
      showToast('Geração cancelada.', 'info');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Não foi possível cancelar.', 'error');
    }
  }, [showToast, songJobId, stopSongPolling]);

  const handleDismissSongStatus = useCallback(() => {
    stopSongPolling();
    setSongJobId(null);
    setSongStatus(null);
  }, [stopSongPolling]);

  const handlePlaySongResult = useCallback(async () => {
    const res = songStatus?.result;
    if (!res) return;
    const cfg = configRef.current;
    const soundName =
      (typeof res.sound_name === 'string' && res.sound_name) ||
      (typeof res.name === 'string' && res.name) ||
      undefined;
    const soundPath = typeof res.path === 'string' ? res.path : undefined;
    try {
      await playSound({
        name: soundName,
        path: soundPath,
        volume: cfg.soundboard_volume,
        output_device: cfg.output_device || undefined,
        monitor_device: cfg.monitor_device || undefined,
        play_monitor: cfg.monitor_enabled,
      });
      window.setTimeout(() => void refreshSoundStatus(), 60);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Erro ao tocar resultado.', 'error');
    }
  }, [refreshSoundStatus, showToast, songStatus]);

  useEffect(() => () => stopSongPolling(), [stopSongPolling]);

  useEffect(() => {
    if (backendStatus !== 'online') return;
    void refreshSoundStatus();
  }, [backendStatus, refreshSoundStatus]);

  useEffect(() => {
    if (!soundStatus?.playing) return;
    const id = window.setInterval(() => {
      void refreshSoundStatus();
    }, 250);
    return () => window.clearInterval(id);
  }, [soundStatus?.playing, refreshSoundStatus]);

  const handleStopAll = useCallback(async () => {
    try {
      setRealtimeActive(false);
      setSoundStatus((prev) => (prev ? { ...prev, playing: false } : null));
      await Promise.allSettled([stopRealtimeMic(), stopTts(), stopSounds()]);
      showToast('Reprodução interrompida.', 'info');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Erro ao parar áudio.', 'error');
    }
  }, [showToast]);

  const handleSavePhrase = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) return;
      const existing = configRef.current.quick_phrases || [];
      if (existing.includes(trimmed)) {
        showToast('Essa frase já está em Frases Rápidas.', 'info');
        return;
      }
      await handlePatchConfig({ quick_phrases: [...existing, trimmed] });
      showToast('Frase salva em Frases Rápidas.', 'success');
    },
    [handlePatchConfig, showToast],
  );

  const syncShortcutsFromConfig = useCallback(async (cfg: AppConfig) => {
    const soundHotkeys: [string, string][] = Object.entries(cfg.sound_hotkeys || {}).filter(
      ([, hk]) => Boolean(hk && hk.trim()),
    );
    const presetHotkeys: [string, string][] = (cfg.voice_presets || [])
      .filter((p) => Boolean(p.hotkey && p.hotkey.trim()))
      .map((p) => [p.id, p.hotkey as string]);
    await registerShortcuts({
      quickSpeak: cfg.quick_overlay_hotkey || null,
      radial: cfg.radial_hotkey || null,
      dictate: cfg.dictate_hotkey || null,
      stopAll: cfg.stop_hotkey || null,
      focusApp: cfg.global_hotkey || null,
      quickPhrases: Array.isArray(cfg.quick_hotkeys) ? cfg.quick_hotkeys : [],
      soundHotkeys,
      presetHotkeys,
    });
  }, []);

  const handleApplyPreset = useCallback(
    (preset: VoicePreset) => {
      const p = normalizeProvider(preset.engine);
      const patch: Partial<AppConfig> = {
        engine: p,
        rate: preset.rate,
        pitch: preset.pitch,
        volume: preset.volume,
        voice_effect: preset.voice_effect || 'none',
      };
      if (p === 'kokoro') patch.kokoro_voice = preset.voice;
      else if (p === 'openai') patch.openai_voice = preset.voice;
      else if (p === 'elevenlabs') patch.elevenlabs_voice_id = preset.voice;
      else if (p === 'cloned') patch.clone_voice = preset.voice;
      else patch.voice = preset.voice;

      void setLiveAudioParams({
        rate: preset.rate,
        pitch: preset.pitch,
        volume: preset.volume,
      });
      void handlePatchConfig(patch);
      showToast(`Perfil aplicado: "${preset.name}".`, 'success');
    },
    [handlePatchConfig, showToast],
  );

  const handleSavePresetHotkey = useCallback(
    (presetId: string, hotkey: string) => {
      const nextPresets = (configRef.current.voice_presets || []).map((p) =>
        p.id === presetId ? { ...p, hotkey } : p,
      );
      const nextCfg = { ...configRef.current, voice_presets: nextPresets };
      void handlePatchConfig({ voice_presets: nextPresets });
      void syncShortcutsFromConfig(nextCfg);
    },
    [handlePatchConfig, syncShortcutsFromConfig],
  );

  // Listen to global shortcuts & tray events emitted from Rust
  useEffect(() => {
    const cleanups: (() => void)[] = [];
    void listenTauriEvent('shortcut:dictate', () => {
      if (configRef.current.stt_push_to_talk) return;
      void handleDictate();
    }).then((fn) => cleanups.push(fn));
    void listenTauriEvent('shortcut:dictate-down', () => {
      if (!configRef.current.stt_push_to_talk || pttActiveRef.current) return;
      pttActiveRef.current = true;
      setRecording(true);
      void startPttMic({ input_device: configRef.current.input_device || undefined }).catch(
        (err) => {
          pttActiveRef.current = false;
          setRecording(false);
          showToast(err instanceof Error ? err.message : 'Erro ao iniciar PTT.', 'error');
        },
      );
    }).then((fn) => cleanups.push(fn));
    void listenTauriEvent('shortcut:dictate-up', () => {
      if (!pttActiveRef.current) return;
      pttActiveRef.current = false;
      void stopPttMic({ language: 'pt-BR' })
        .then((res) => {
          if (res.text && res.text.trim()) {
            showToast(`PTT: "${res.text.trim()}"`, 'success');
            void handleSpeakText(res.text.trim());
          }
        })
        .catch((err) => {
          showToast(err instanceof Error ? err.message : 'Erro no PTT.', 'error');
        })
        .finally(() => setRecording(false));
    }).then((fn) => cleanups.push(fn));
    void listenTauriEvent('tray:toggle-monitor', () => {
      const next = !configRef.current.monitor_enabled;
      void handlePatchConfig({ monitor_enabled: next });
      showToast(next ? 'Monitor de retorno ativado.' : 'Monitor de retorno desativado.', 'info');
    }).then((fn) => cleanups.push(fn));
    void listenTauriEvent<string>('shortcut:play-sound', (soundName) => {
      const match = soundsRef.current.find(
        (s) => s.name === soundName || s.filename === soundName || s.id === soundName,
      );
      if (match) {
        void playSound({
          id: match.id,
          name: match.name,
          path: match.path,
          volume: configRef.current.soundboard_volume,
          output_device: configRef.current.output_device || undefined,
          monitor_device: configRef.current.monitor_device || undefined,
          play_monitor: configRef.current.monitor_enabled,
        }).then(() => {
          window.setTimeout(() => void refreshSoundStatus(), 60);
        });
      }
    }).then((fn) => cleanups.push(fn));
    void listenTauriEvent<string>('shortcut:apply-preset', (presetId) => {
      const match = (configRef.current.voice_presets || []).find((p) => p.id === presetId);
      if (match) handleApplyPreset(match);
    }).then((fn) => cleanups.push(fn));
    void listenTauriEvent('shortcut:stop-all', () => {
      void handleStopAll();
    }).then((fn) => cleanups.push(fn));
    void listenTauriEvent<number>('shortcut:quick-phrase', (idx) => {
      const phrase = configRef.current.quick_phrases?.[idx];
      if (phrase) {
        void handleSpeakText(phrase);
      }
    }).then((fn) => cleanups.push(fn));
    return () => {
      for (const fn of cleanups) fn();
    };
  }, [handleDictate, handleSpeakText, handleStopAll]);

  // Native Drag & Drop import directly from Windows Explorer
  useEffect(() => {
    let cleanup: (() => void) | null = null;
    void listenFileDrop(
      (active) => setDragHover(active),
      (paths) => {
        const audioPaths = paths.filter((p) =>
          /\.(wav|mp3|ogg|flac|m4a|aac|mp4|mkv|webm|mov|avi)$/i.test(p),
        );
        if (audioPaths.length === 0) {
          showToast('Nenhum arquivo de áudio/vídeo suportado.', 'error');
          return;
        }
        const tab = activeTabRef.current;
        if (tab === 'cloned') {
          void (async () => {
            for (const p of audioPaths) {
              try {
                await importClonedVoice({ path: p });
              } catch (err) {
                showToast(
                  err instanceof Error ? err.message : 'Erro ao importar voz clonada.',
                  'error',
                );
              }
            }
            await refreshCloned();
            showToast(`${audioPaths.length} voz(es) importada(s)!`, 'success');
          })();
        } else if (tab === 'songs') {
          setDroppedSongFile({ path: audioPaths[0], nonce: Date.now() });
          showToast('Arquivo carregado no AI Cover!', 'success');
        } else {
          void (async () => {
            for (const p of audioPaths) {
              try {
                await importSound({ path: p });
              } catch (err) {
                showToast(
                  err instanceof Error ? err.message : 'Erro ao importar som.',
                  'error',
                );
              }
            }
            await refreshSounds();
            setActiveTab('soundboard');
            showToast(`${audioPaths.length} som(ns) adicionado(s) ao Soundboard!`, 'success');
          })();
        }
      },
    ).then((fn) => {
      cleanup = fn;
    });
    return () => {
      if (cleanup) cleanup();
    };
  }, [refreshCloned, refreshSounds, showToast]);

  useEffect(() => {
    let cleanup: (() => void) | null = null;
    void listenTauriEvent<{ text: string; provider?: string }>(
      'history:added',
      (payload) => {
        if (payload?.text) {
          pushHistory(payload.text, payload.provider || 'edge');
        }
      },
    ).then((fn) => {
      cleanup = fn;
    });
    return () => {
      if (cleanup) cleanup();
    };
  }, [pushHistory]);

  const activeVoiceOptions = useMemo(() => {
    const provider = normalizeProvider(config.engine);
    const map = voicesData.providers || voicesData.voices || {};
    const list =
      map[provider] ||
      (provider === 'windows' ? map.offline : undefined) ||
      (provider === 'cloned' ? map.clone : undefined) ||
      (voicesData as Record<string, (VoiceOption | string)[] | undefined>)[provider] ||
      [];
    return (Array.isArray(list) ? list : [])
      .map((item) =>
        typeof item === 'string'
          ? { id: item, label: item }
          : { id: item.id, label: item.label || item.name || item.id },
      )
      .filter((v) => v.id);
  }, [config.engine, voicesData]);

  const activeVoiceId = useMemo(() => {
    const p = normalizeProvider(config.engine);
    switch (p) {
      case 'kokoro':
        return config.kokoro_voice || activeVoiceOptions[0]?.id || '';
      case 'openai':
        return config.openai_voice || activeVoiceOptions[0]?.id || '';
      case 'elevenlabs':
        return config.elevenlabs_voice_id || activeVoiceOptions[0]?.id || '';
      case 'cloned':
        return config.clone_voice || activeVoiceOptions[0]?.id || '';
      default:
        return config.voice || activeVoiceOptions[0]?.id || '';
    }
  }, [config, activeVoiceOptions]);

  const handleQuickVoiceChange = useCallback(
    (voiceId: string) => {
      const p = normalizeProvider(configRef.current.engine);
      switch (p) {
        case 'kokoro':
          void handlePatchConfig({ kokoro_voice: voiceId });
          break;
        case 'openai':
          void handlePatchConfig({ openai_voice: voiceId });
          break;
        case 'elevenlabs': {
          const match = activeVoiceOptions.find((v) => v.id === voiceId);
          void handlePatchConfig({
            elevenlabs_voice_id: voiceId,
            elevenlabs_voice_name: match?.label || voiceId,
          });
          break;
        }
        case 'cloned':
          void handlePatchConfig({ clone_voice: voiceId });
          break;
        default:
          void handlePatchConfig({ voice: voiceId });
          break;
      }
    },
    [activeVoiceOptions, handlePatchConfig],
  );

  const toggleSidebar = useCallback(() => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, next ? '1' : '0');
      } catch {
        // ignore
      }
      return next;
    });
  }, []);

  useEffect(() => {
    let cleanup: (() => void) | null = null;
    void listenTauriEvent<boolean>('window:maximized', (val) => {
      setIsMaximized(Boolean(val));
    }).then((fn) => {
      cleanup = fn;
    });
    return () => {
      if (cleanup) cleanup();
    };
  }, []);

  return (
    <div className={`app-shell ${isMaximized ? 'is-maximized' : ''}`}>
      <Titlebar
        theme={config.theme || 'dark'}
        onThemeChange={(theme) => void handlePatchConfig({ theme })}
        backendStatus={backendStatus}
        sidebarCollapsed={sidebarCollapsed}
        onToggleSidebar={toggleSidebar}
        isMaximized={isMaximized}
      />

      <StatusBar
        status={backendStatus}
        onRetry={() => {
          setBackendStatus('connecting');
          void checkBackend();
        }}
      />

      <div className="workspace">
        <nav
          className={`sidebar ${sidebarCollapsed ? 'collapsed' : ''}`}
          aria-label="Navegação principal"
        >
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${activeTab === item.id ? 'active' : ''}`}
              onClick={() => setActiveTab(item.id)}
              title={item.label}
            >
              {item.icon}
              <span className="nav-label">{item.label}</span>
              {item.id === 'soundboard' && sounds.length > 0 && (
                <span className="nav-badge">{sounds.length}</span>
              )}
              {item.id === 'phrases' && config.quick_phrases.length > 0 && (
                <span className="nav-badge">{config.quick_phrases.length}</span>
              )}
            </button>
          ))}

          <div className="sidebar-footer">
            <div className="sidebar-hotkey-row">
              <span>Rápido</span>
              <span className="kbd">{config.quick_overlay_hotkey || 'Off'}</span>
            </div>
            <div className="sidebar-hotkey-row">
              <span>Radial</span>
              <span className="kbd">{config.radial_hotkey || 'Off'}</span>
            </div>
          </div>
        </nav>

        <div className="content-column">
          <main className="content-pane">
            {activeTab === 'speak' && (
              <SpeakTab
                config={config}
                devices={devices}
                voicesData={voicesData}
                history={history}
                onPatchConfig={handlePatchConfig}
                onDevicesUpdated={setDevices}
                onSpeakText={handleSpeakText}
                onSavePhrase={handleSavePhrase}
                onClearHistory={clearHistory}
                onApplyPreset={handleApplyPreset}
                onSavePresetHotkey={handleSavePresetHotkey}
                onConfirm={requestConfirm}
                onToast={showToast}
              />
            )}
            {activeTab === 'phrases' && (
              <PhrasesTab
                config={config}
                onPatchConfig={handlePatchConfig}
                onConfirm={requestConfirm}
                onToast={showToast}
              />
            )}
            {activeTab === 'soundboard' && (
              <SoundboardTab
                config={config}
                sounds={sounds}
                onRefreshSounds={refreshSounds}
                onPatchConfig={handlePatchConfig}
                onSoundHotkeysChanged={(nextHotkeys) => {
                  const nextCfg = { ...configRef.current, sound_hotkeys: nextHotkeys };
                  void handlePatchConfig({ sound_hotkeys: nextHotkeys });
                  void syncShortcutsFromConfig(nextCfg);
                }}
                onSoundStarted={() => {
                  window.setTimeout(() => void refreshSoundStatus(), 60);
                }}
                onConfirm={requestConfirm}
                onToast={showToast}
              />
            )}
            {activeTab === 'radial' && (
              <RadialTab
                config={config}
                sounds={sounds}
                onPatchConfig={handlePatchConfig}
                onPlaySound={async (sound) => {
                  try {
                    await playSound({
                      id: sound.id,
                      name: sound.name,
                      path: sound.path,
                      volume: configRef.current.soundboard_volume,
                      output_device: configRef.current.output_device || undefined,
                      monitor_device: configRef.current.monitor_device || undefined,
                      play_monitor: configRef.current.monitor_enabled,
                    });
                    window.setTimeout(() => void refreshSoundStatus(), 60);
                  } catch (err) {
                    showToast(
                      err instanceof Error ? err.message : 'Erro ao tocar som.',
                      'error',
                    );
                  }
                }}
                onSpeakPhrase={handleSpeakText}
                onRequestConfirm={requestConfirm}
                onToast={showToast}
              />
            )}
            {activeTab === 'cloned' && (
              <ClonedVoicesTab
                config={config}
                voices={clonedVoices}
                sounds={sounds}
                runtimeAvailable={cloneRuntimeAvailable}
                license={cloneLicense}
                onPatchConfig={handlePatchConfig}
                onPlaySound={async (sound) => {
                  try {
                    await playSound({
                      id: sound.id,
                      name: sound.name,
                      path: sound.path,
                      volume: configRef.current.soundboard_volume,
                      output_device: configRef.current.output_device || undefined,
                      monitor_device: configRef.current.monitor_device || undefined,
                      play_monitor: configRef.current.monitor_enabled,
                    });
                    window.setTimeout(() => void refreshSoundStatus(), 60);
                  } catch (err) {
                    showToast(
                      err instanceof Error ? err.message : 'Erro ao tocar gravação.',
                      'error',
                    );
                  }
                }}
                onRefreshCloned={refreshCloned}
                onConfirm={requestConfirm}
                onToast={showToast}
              />
            )}
            {activeTab === 'songs' && (
              <SongCoverTab
                config={config}
                clonedVoices={clonedVoices}
                droppedFile={droppedSongFile}
                songJobId={songJobId}
                songStatus={songStatus}
                onStartSongJob={handleStartSongJob}
                onCancelSongJob={handleCancelSongJob}
                onPlayResult={handlePlaySongResult}
                onToast={showToast}
              />
            )}
            {activeTab === 'slang' && (
              <SlangTab
                config={config}
                onPatchConfig={handlePatchConfig}
                onConfirm={requestConfirm}
                onToast={showToast}
              />
            )}
            {activeTab === 'settings' && (
              <SettingsTab
                config={config}
                devices={devices}
                onPatchConfig={handlePatchConfig}
                onConfigReplaced={(cfg) => {
                  const merged = { ...DEFAULT_CONFIG, ...cfg };
                  configRef.current = merged;
                  setConfig(merged);
                  void syncShortcutsFromConfig(merged);
                  void applyTheme(
                    (merged.theme || 'dark') as ThemeId,
                    merged.transparent_opacity,
                    merged.transparent_blur,
                  );
                }}
                onDevicesUpdated={setDevices}
                onRefreshVoices={refreshVoices}
                onOpenOnboarding={() => setOnboardingOpen(true)}
                onToast={showToast}
              />
            )}
          </main>

          <div ref={bottomDockRef} className="bottom-dock">
            {activeTab !== 'songs' && songStatus && (
              <CoverProgressBanner
                status={songStatus}
                onOpenTab={() => setActiveTab('songs')}
                onCancel={() => void handleCancelSongJob()}
                onPlayResult={() => void handlePlaySongResult()}
                onDismiss={handleDismissSongStatus}
              />
            )}

            {soundStatus?.playing && (
              <SoundPlayerBar
                status={soundStatus}
                onStop={() => {
                  setSoundStatus((prev) => (prev ? { ...prev, playing: false } : null));
                  void stopSounds().catch(() => undefined);
                }}
                onVolumeChange={(volume) => {
                  setSoundStatus((prev) => (prev ? { ...prev, volume } : prev));
                  void handlePatchConfig({ soundboard_volume: volume });
                }}
                onSeeked={(position_sec) => {
                  setSoundStatus((prev) => (prev ? { ...prev, position_sec } : prev));
                }}
              />
            )}

            <GlobalSpeakBar
              providerLabel={getProviderLabel(config.engine)}
              voiceOptions={activeVoiceOptions}
              currentVoice={activeVoiceId}
              onVoiceChange={handleQuickVoiceChange}
              voicePresets={config.voice_presets || []}
              onApplyPreset={handleApplyPreset}
              recording={recording}
              realtimeActive={realtimeActive}
              realtimeEnabled={Boolean(config.stt_realtime)}
              pttEnabled={Boolean(config.stt_push_to_talk)}
              soundPlaying={Boolean(soundStatus?.playing)}
              interruptMode={config.interrupt_mode !== false}
              speaking={speaking}
              inputDevice={config.input_device}
              monitorDevice={config.monitor_device}
              onSpeak={handleSpeakText}
              onDictate={handleDictate}
              onStopAll={handleStopAll}
              onRecordingSaved={refreshSounds}
              onToast={showToast}
            />
          </div>
        </div>
      </div>

      {dragHover && (
        <div className="drop-overlay" aria-hidden="true">
          <div className="drop-overlay-card">
            <div className="drop-overlay-title">Solte o arquivo para importar</div>
            <div className="drop-overlay-sub">
              {activeTab === 'cloned'
                ? 'Destino: Vozes Clonadas'
                : activeTab === 'songs'
                  ? 'Destino: AI Cover / Músicas'
                  : 'Destino: Soundboard'}
            </div>
          </div>
        </div>
      )}

      <OnboardingModal
        open={onboardingOpen}
        config={config}
        devices={devices}
        onComplete={async (patch) => {
          setOnboardingOpen(false);
          await handlePatchConfig(patch);
          showToast('Configuração inicial concluída!', 'success');
        }}
        onSkip={async () => {
          setOnboardingOpen(false);
          await handlePatchConfig({ onboarding_done: true });
        }}
      />

      <ConfirmModal
        open={Boolean(confirmState)}
        title={confirmState?.title || 'Confirmar'}
        message={confirmState?.message || ''}
        confirmLabel={confirmState?.confirmLabel || 'Excluir'}
        danger={confirmState?.danger ?? true}
        onCancel={() => setConfirmState(null)}
        onConfirm={() => {
          const action = confirmState?.onConfirm;
          setConfirmState(null);
          if (action) void action();
        }}
      />

      <QueueWindow onStopAll={handleStopAll} />

      {toast && (
        <div
          className={`toast ${toast.kind}`}
          role="status"
          style={{ bottom: `${dockBottomOffset}px` }}
        >
          {toast.message}
        </div>
      )}
    </div>
  );
};
