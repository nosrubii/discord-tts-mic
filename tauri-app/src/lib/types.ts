export type ThemeId = 'dark' | 'light' | 'midnight' | 'glass';

export type VoiceEffectId =
  | 'none'
  | 'radio'
  | 'reverb'
  | 'robot'
  | 'megaphone'
  | 'phone';

export interface VoicePreset {
  id: string;
  name: string;
  engine: string;
  voice: string;
  rate: number;
  pitch: number;
  volume: number;
  voice_effect?: VoiceEffectId;
  hotkey?: string;
}

export interface UpdateCheckResponse {
  ok?: boolean;
  current_version: string;
  latest_version: string;
  update_available: boolean;
  release_url: string;
  message: string;
}

export type ProviderId =
  | 'edge'
  | 'kokoro'
  | 'windows'
  | 'openai'
  | 'elevenlabs'
  | 'cloned';

export interface AppConfig {
  output_device: string;
  monitor_device: string;
  input_device: string;
  monitor_enabled: boolean;
  stt_auto_silence: boolean;
  stt_realtime?: boolean;
  engine: ProviderId | string;
  voice: string;
  kokoro_voice: string;
  clone_voice: string;
  clone_language?: string;
  clone_num_steps?: number;
  clone_ptbr_accents?: boolean;
  openai_voice: string;
  openai_model: string;
  openai_api_key: string;
  elevenlabs_api_key: string;
  elevenlabs_voice_id: string;
  elevenlabs_voice_name: string;
  elevenlabs_model: string;
  elevenlabs_voices_cache: ElevenLabsVoice[];
  rate: number;
  pitch: number;
  volume: number;
  link_rate_pitch?: boolean;
  soundboard_volume: number;
  interrupt_mode: boolean;
  slang_enabled: boolean;
  offline_fallback: boolean;
  always_on_top: boolean;
  theme: ThemeId;
  transparent_blur: number;
  transparent_opacity: number;
  global_hotkey: string;
  quick_hotkey_mode: string;
  quick_hotkeys: string[];
  radial_hotkey: string;
  radial_confirm_button?: 'left' | 'right' | 'middle' | 'enter' | 'space' | string;
  radial_selection_mode?: 'cursor' | 'analog' | string;
  radial_auto_game_mode?: boolean;
  radial_items?: RadialItemConfig[];
  quick_overlay_hotkey: string;
  quick_overlay_auto_hide: boolean;
  starter_sounds_seeded: boolean;
  dictate_hotkey: string;
  stop_hotkey: string;
  quick_phrases: string[];
  sound_order: string[];
  sound_categories?: Record<string, SoundCategory>;
  sound_hotkeys?: Record<string, string>;
  sound_favorites?: string[];
  sound_tags?: Record<string, string[]>;
  slang_dict: Record<string, string>;
  minimize_to_tray?: boolean;
  autostart_enabled?: boolean;
  voice_effect?: VoiceEffectId;
  auto_normalize_lufs?: boolean;
  stt_push_to_talk?: boolean;
  clone_prewarm?: boolean;
  onboarding_done?: boolean;
  voice_presets?: VoicePreset[];
}

export interface AudioDevice {
  index?: number;
  id?: string | number;
  name: string;
  is_default?: boolean;
  is_cable?: boolean;
}

export interface DevicesResponse {
  ok?: boolean;
  output_devices?: string[];
  input_devices?: string[];
  outputs?: AudioDevice[] | string[];
  inputs?: AudioDevice[] | string[];
  has_virtual_cable?: boolean;
  default_output?: string;
  default_input?: string;
}

export interface VoiceOption {
  id: string;
  name?: string;
  label?: string;
  lang?: string;
  language?: string;
  gender?: string;
  description?: string;
}

export interface TtsVoicesResponse {
  ok?: boolean;
  engines?: { label: string; id: string }[];
  kokoro_available?: boolean;
  clone_runtime_available?: boolean;
  openai_models?: string[];
  providers?: Record<string, (VoiceOption | string)[]>;
  edge?: (VoiceOption | string)[];
  kokoro?: (VoiceOption | string)[];
  windows?: (VoiceOption | string)[];
  openai?: (VoiceOption | string)[];
  elevenlabs?: (VoiceOption | string)[];
  cloned?: (VoiceOption | string)[];
  voices?: Record<string, (VoiceOption | string)[]>;
}

export interface ElevenLabsVoice {
  voice_id?: string;
  id?: string;
  name?: string;
  label?: string;
  category?: string;
  labels?: Record<string, string>;
  preview_url?: string;
}

export type SoundCategory = 'imported' | 'ai_cover' | 'recording';

export interface SoundItem {
  id?: string;
  name: string;
  path?: string;
  filename?: string;
  duration?: number;
  size?: number;
  ext?: string;
  category?: SoundCategory;
  favorite?: boolean;
  tags?: string[];
  hotkey?: string;
}

export interface SoundRecordStatus {
  ok?: boolean;
  recording: boolean;
  source: 'mic' | 'system' | '';
  device?: string;
  elapsed_sec: number;
  level: number;
}

export interface SoundWaveformResponse {
  ok?: boolean;
  name: string;
  filename: string;
  path: string;
  duration_sec: number;
  samplerate: number;
  channels: number;
  peaks: number[];
}

export interface SoundEditPayload {
  id?: string;
  name?: string;
  path?: string;
  start_sec: number;
  end_sec: number;
  gain_db: number;
  fade_in_sec: number;
  fade_out_sec: number;
  normalize: boolean;
  save_as_copy?: boolean;
  new_name?: string;
}

export interface SoundPlaybackStatus {
  ok?: boolean;
  playing: boolean;
  id?: string;
  name?: string;
  path?: string;
  position_sec: number;
  duration_sec: number;
  volume: number;
}

export interface ClonedVoice {
  id?: string;
  name: string;
  path?: string;
  filename?: string;
  is_file?: boolean;
  duration?: number;
  sample_count?: number;
  language?: string;
}

export interface ClonedVoiceSample {
  id: string;
  filename: string;
  name: string;
  path: string;
  duration: number;
}

export interface ClonedVoiceSamplesResponse {
  ok?: boolean;
  voice_name: string;
  sample_count: number;
  total_duration: number;
  samples: ClonedVoiceSample[];
}

export interface ClonedVoicesResponse {
  ok?: boolean;
  voices: ClonedVoice[];
  runtime_available?: boolean;
  loaded?: boolean;
}

export interface ClonedLicenseStatus {
  ok?: boolean;
  license?: Record<string, unknown> | boolean | string | null;
  accepted?: boolean;
  license_accepted?: boolean;
  runtime_ready?: boolean;
  available?: boolean;
  engine?: string;
  message?: string;
  error?: string;
  terms?: string;
  url?: string;
}

export interface SongJobStatus {
  ok?: boolean;
  job_id?: string;
  id?: string;
  status?: string;
  progress?: number;
  percent?: number;
  step?: string;
  message?: string;
  done?: boolean;
  error?: string | null;
  result?: {
    sound_name?: string;
    path?: string;
    name?: string;
    [key: string]: unknown;
  } | null;
}

export interface HistoryEntry {
  id: string;
  text: string;
  provider: string;
  timestamp: number;
}

export interface SongProbeResult {
  ok?: boolean;
  title: string;
  author: string;
  duration_sec: number;
  thumbnail?: string;
  source_type?: 'url' | 'file' | string;
}

export interface SongRuntimeStatus {
  ok?: boolean;
  demucs_ready: boolean;
  seed_vc_ready: boolean;
  cuda_available: boolean;
}

export interface ConfirmOptions {
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  onConfirm: () => void | Promise<void>;
}

export type QueueItemStatus =
  | 'queued'
  | 'synthesizing'
  | 'playing'
  | 'done'
  | 'cancelled'
  | 'error';

export interface QueueItem {
  id: string;
  kind: 'tts' | 'sound';
  label: string;
  provider?: string;
  voice?: string;
  status: QueueItemStatus;
  error?: string;
  position_sec?: number;
  duration_sec?: number;
  timestamp?: number;
}

export interface QueueStatusResponse {
  ok?: boolean;
  active_tts: QueueItem | null;
  queued_tts: QueueItem[];
  active_sound: QueueItem | null;
  recent: QueueItem[];
  pending_count: number;
}

export type SettingsCategoryId =
  | 'appearance'
  | 'devices'
  | 'shortcuts'
  | 'apis'
  | 'about';

export interface RadialItemConfig {
  kind: 'sound' | 'phrase' | 'empty';
  sound_name?: string;
  phrase?: string;
  label?: string;
}

export type TabId =
  | 'speak'
  | 'phrases'
  | 'soundboard'
  | 'radial'
  | 'cloned'
  | 'songs'
  | 'slang'
  | 'settings';
