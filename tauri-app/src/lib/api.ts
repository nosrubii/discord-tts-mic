import { getBackendUrl } from './tauri';
import type {
  AppConfig,
  ClonedLicenseStatus,
  ClonedVoiceSamplesResponse,
  ClonedVoicesResponse,
  DevicesResponse,
  ElevenLabsVoice,
  QueueStatusResponse,
  SongJobStatus,
  SongProbeResult,
  SongRuntimeStatus,
  SoundEditPayload,
  SoundItem,
  SoundPlaybackStatus,
  SoundRecordStatus,
  SoundWaveformResponse,
  TtsVoicesResponse,
  UpdateCheckResponse,
} from './types';

let cachedBaseUrl: string | null = null;

export async function resolveBaseUrl(force = false): Promise<string> {
  if (!cachedBaseUrl || force) {
    cachedBaseUrl = await getBackendUrl();
  }
  return cachedBaseUrl;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  timeoutMs = 15000,
): Promise<T> {
  const baseUrl = await resolveBaseUrl();
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);

  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (options.body && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }

  try {
    const res = await fetch(`${baseUrl}${path}`, {
      ...options,
      headers,
      signal: controller.signal,
    });
    const text = await res.text();
    let data: unknown = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = { message: text };
      }
    }
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      if (data && typeof data === 'object') {
        const obj = data as Record<string, unknown>;
        if ('error' in obj && obj.error) msg = String(obj.error);
        else if ('message' in obj && obj.message) msg = String(obj.message);
      }
      throw new ApiError(msg, res.status);
    }
    return data as T;
  } finally {
    window.clearTimeout(timer);
  }
}

/* --------------------------------------------------------------------------
 * Health & Config
 * -------------------------------------------------------------------------- */
export function getHealth(): Promise<{ ok: boolean; version?: string }> {
  return request('/api/health', { method: 'GET' }, 3000);
}

export async function getConfig(): Promise<AppConfig> {
  const res = await request<AppConfig | { ok?: boolean; config?: AppConfig }>(
    '/api/config',
    { method: 'GET' },
  );
  if (res && typeof res === 'object' && 'config' in res && res.config) {
    return res.config;
  }
  return res as AppConfig;
}

export async function updateConfig(
  patch: Partial<AppConfig>,
): Promise<AppConfig> {
  const res = await request<AppConfig | { ok?: boolean; config?: AppConfig }>(
    '/api/config',
    {
      method: 'POST',
      body: JSON.stringify(patch),
    },
  );
  if (res && typeof res === 'object' && 'config' in res && res.config) {
    return res.config;
  }
  return res as AppConfig;
}

/* --------------------------------------------------------------------------
 * Audio Devices
 * -------------------------------------------------------------------------- */
export function getDevices(): Promise<DevicesResponse> {
  return request('/api/devices', { method: 'GET' });
}

export function refreshDevices(): Promise<DevicesResponse> {
  return request('/api/devices/refresh', { method: 'POST', body: '{}' });
}

/* --------------------------------------------------------------------------
 * TTS
 * -------------------------------------------------------------------------- */
export function getTtsVoices(): Promise<TtsVoicesResponse> {
  return request('/api/tts/voices', { method: 'GET' });
}

export interface SpeakPayload {
  text: string;
  provider?: string;
  voice?: string;
  rate?: number;
  pitch?: number;
  volume?: number;
  output_device?: string;
  monitor_device?: string;
  play_monitor?: boolean;
  interrupt?: boolean;
}

export function speakTts(
  payload: SpeakPayload,
): Promise<{ ok: boolean; status?: string; error?: string }> {
  return request('/api/tts/speak', {
    method: 'POST',
    body: JSON.stringify(payload),
  }, 60000);
}

export function stopTts(): Promise<{ ok: boolean }> {
  return request('/api/tts/stop', { method: 'POST', body: '{}' });
}

export function setLiveAudioParams(payload: {
  volume?: number;
  rate?: number;
  pitch?: number;
}): Promise<{ ok: boolean; volume: number; speed: number; pitch: number }> {
  return request(
    '/api/audio/live_params',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    3000,
  );
}

/* --------------------------------------------------------------------------
 * Mic -> STT
 * -------------------------------------------------------------------------- */
export function transcribeMic(payload?: {
  input_device?: string;
  auto_silence?: boolean;
}): Promise<{ ok: boolean; text?: string; error?: string }> {
  return request('/api/mic/transcribe', {
    method: 'POST',
    body: JSON.stringify(payload || {}),
  }, 60000);
}

/* --------------------------------------------------------------------------
 * Soundboard
 * -------------------------------------------------------------------------- */
export async function getSounds(): Promise<SoundItem[]> {
  const res = await request<SoundItem[] | { sounds?: SoundItem[] }>(
    '/api/sounds',
    { method: 'GET' },
  );
  if (Array.isArray(res)) return res;
  if (res && Array.isArray(res.sounds)) return res.sounds;
  return [];
}

export function playSound(payload: {
  id?: string;
  name?: string;
  path?: string;
  output_device?: string;
  monitor_device?: string;
  play_monitor?: boolean;
  volume?: number;
}): Promise<{ ok: boolean; error?: string }> {
  return request('/api/sounds/play', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function stopSounds(): Promise<{ ok: boolean }> {
  return request('/api/sounds/stop', { method: 'POST', body: '{}' });
}

export function getAudioLevel(): Promise<{ ok?: boolean; level: number }> {
  return request('/api/audio/level', { method: 'GET' }, 2000);
}

export function startPttMic(payload?: {
  input_device?: string;
}): Promise<{ ok?: boolean; error?: string }> {
  return request('/api/stt/ptt/start', {
    method: 'POST',
    body: JSON.stringify(payload || {}),
  });
}

export function stopPttMic(payload?: {
  language?: string;
}): Promise<{ ok?: boolean; text: string; error?: string }> {
  return request(
    '/api/stt/ptt/stop',
    {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    },
    30000,
  );
}

export function prewarmClonedEngine(): Promise<{
  ok?: boolean;
  started?: boolean;
  message?: string;
  error?: string;
}> {
  return request('/api/voices/cloned/prewarm', { method: 'POST', body: '{}' }, 30000);
}

export function setSoundMeta(payload: {
  name: string;
  favorite?: boolean;
  tags?: string[];
  hotkey?: string;
}): Promise<{
  ok?: boolean;
  sound_favorites?: string[];
  sound_tags?: Record<string, string[]>;
  sound_hotkeys?: Record<string, string>;
  error?: string;
}> {
  return request('/api/sounds/meta', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function exportConfigZip(path: string): Promise<{
  ok?: boolean;
  path?: string;
  error?: string;
}> {
  return request(
    '/api/config/export',
    {
      method: 'POST',
      body: JSON.stringify({ path }),
    },
    20000,
  );
}

export function importConfigZip(path: string): Promise<{
  ok?: boolean;
  config: AppConfig;
  error?: string;
}> {
  return request(
    '/api/config/import',
    {
      method: 'POST',
      body: JSON.stringify({ path }),
    },
    20000,
  );
}

export function checkForUpdates(): Promise<UpdateCheckResponse> {
  return request('/api/system/check_update', { method: 'GET' }, 10000);
}

export function getSoundStatus(): Promise<SoundPlaybackStatus> {
  return request('/api/sounds/status', { method: 'GET' }, 4000);
}

/* --------------------------------------------------------------------------
 * Live TTS & Soundboard Queue
 * -------------------------------------------------------------------------- */
export function getQueueStatus(): Promise<QueueStatusResponse> {
  return request('/api/queue/status', { method: 'GET' }, 4000);
}

export function removeQueueItem(
  id: string,
): Promise<{ ok: boolean; removed: boolean }> {
  return request(
    '/api/queue/remove',
    {
      method: 'POST',
      body: JSON.stringify({ id }),
    },
    6000,
  );
}

export function clearQueue(opts?: {
  stop_active?: boolean;
  clear_recent?: boolean;
}): Promise<{ ok: boolean }> {
  return request(
    '/api/queue/clear',
    {
      method: 'POST',
      body: JSON.stringify(opts || {}),
    },
    6000,
  );
}

export function seekSound(positionSec: number): Promise<{
  ok: boolean;
  playing: boolean;
  position_sec: number;
  duration_sec: number;
}> {
  return request(
    '/api/sounds/seek',
    {
      method: 'POST',
      body: JSON.stringify({ position_sec: positionSec }),
    },
    6000,
  );
}

export function setSoundVolume(volume: number): Promise<{ ok: boolean; volume: number }> {
  return request(
    '/api/sounds/volume',
    {
      method: 'POST',
      body: JSON.stringify({ volume }),
    },
    4000,
  );
}

export function importSound(payload: {
  path: string;
  name?: string;
}): Promise<{ ok: boolean; sound?: SoundItem; error?: string }> {
  return request('/api/sounds/import', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function deleteSound(payload: {
  id?: string;
  name?: string;
  path?: string;
}): Promise<{ ok: boolean; error?: string }> {
  return request('/api/sounds', {
    method: 'DELETE',
    body: JSON.stringify(payload),
  });
}

export function renameSound(payload: {
  id?: string;
  name?: string;
  path?: string;
  new_name: string;
}): Promise<{ ok: boolean; sound?: SoundItem; error?: string }> {
  return request('/api/sounds/rename', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getSoundRecordingStatus(): Promise<SoundRecordStatus> {
  return request('/api/sounds/record/status', { method: 'GET' }, 4000);
}

export function startSoundRecording(payload: {
  source: 'mic' | 'system';
  input_device?: string;
  monitor_device?: string;
}): Promise<{ ok: boolean; recording: boolean; source: string; device?: string; error?: string }> {
  return request('/api/sounds/record/start', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function stopSoundRecording(payload?: {
  name?: string;
  cancel?: boolean;
}): Promise<{ ok: boolean; cancelled?: boolean; sound?: SoundItem; error?: string }> {
  return request('/api/sounds/record/stop', {
    method: 'POST',
    body: JSON.stringify(payload || {}),
  }, 20000);
}

export function getSoundWaveform(payload: {
  id?: string;
  name?: string;
  path?: string;
  bins?: number;
}): Promise<SoundWaveformResponse> {
  return request(
    '/api/sounds/waveform',
    {
      method: 'POST',
      body: JSON.stringify({ bins: 120, ...payload }),
    },
    15000,
  );
}

export function previewSoundEdit(
  payload: SoundEditPayload & {
    volume?: number;
    output_device?: string;
    monitor_device?: string;
    play_monitor?: boolean;
  },
): Promise<{ ok: boolean; error?: string }> {
  return request('/api/sounds/preview_edit', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function editSound(
  payload: SoundEditPayload,
): Promise<{ ok: boolean; sound: SoundItem; error?: string }> {
  return request(
    '/api/sounds/edit',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    25000,
  );
}

/* --------------------------------------------------------------------------
 * Cloned Voices
 * -------------------------------------------------------------------------- */
export async function getClonedVoices(): Promise<ClonedVoicesResponse> {
  const res = await request<ClonedVoicesResponse | ClonedVoicesResponse['voices']>(
    '/api/voices/cloned',
    { method: 'GET' },
  );
  if (Array.isArray(res)) {
    return { ok: true, voices: res };
  }
  return {
    ok: res?.ok ?? true,
    voices: Array.isArray(res?.voices) ? res.voices : [],
    runtime_available: res?.runtime_available,
    loaded: res?.loaded,
  };
}

export function importClonedVoice(payload: {
  path: string;
  name?: string;
  max_seconds?: number;
  ref_text?: string;
}): Promise<{ ok: boolean; voice?: { id?: string; name: string; path?: string }; error?: string }> {
  return request('/api/voices/cloned/import', {
    method: 'POST',
    body: JSON.stringify(payload),
  }, 60000);
}

export function warmupClonedVoices(speakerWav?: string): Promise<{
  ok: boolean;
  result?: unknown;
  message?: string;
  error?: string;
}> {
  return request('/api/voices/cloned/warmup', {
    method: 'POST',
    body: JSON.stringify(speakerWav ? { speaker_wav: speakerWav } : {}),
  }, 120000);
}

export function deleteClonedVoice(payload: {
  id?: string;
  name?: string;
  path?: string;
}): Promise<{ ok: boolean; error?: string }> {
  return request('/api/voices/cloned', {
    method: 'DELETE',
    body: JSON.stringify(payload),
  });
}

export function getClonedLicense(): Promise<ClonedLicenseStatus> {
  return request('/api/voices/cloned/license', { method: 'GET' });
}

export function acceptClonedLicense(): Promise<ClonedLicenseStatus> {
  return request('/api/voices/cloned/license/accept', {
    method: 'POST',
    body: JSON.stringify({ accepted: true }),
  });
}

export function getClonedVoiceSamples(
  name: string,
): Promise<ClonedVoiceSamplesResponse> {
  return request(
    `/api/voices/cloned/samples?name=${encodeURIComponent(name)}`,
    { method: 'GET' },
    10000,
  );
}

export function enhanceClonedVoice(payload: {
  name: string;
  path: string;
  sample_name?: string;
  ref_text?: string;
}): Promise<ClonedVoiceSamplesResponse & { error?: string }> {
  return request(
    '/api/voices/cloned/enhance',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    60000,
  );
}

export function deleteClonedVoiceSample(payload: {
  name: string;
  sample_id: string;
}): Promise<ClonedVoiceSamplesResponse & { error?: string }> {
  return request(
    '/api/voices/cloned/samples/delete',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    30000,
  );
}

/* --------------------------------------------------------------------------
 * ElevenLabs Voices
 * -------------------------------------------------------------------------- */
export async function fetchElevenLabsVoices(
  apiKey?: string,
): Promise<ElevenLabsVoice[]> {
  const res = await request<
    ElevenLabsVoice[] | { ok?: boolean; voices?: ElevenLabsVoice[] }
  >('/api/elevenlabs/voices', {
    method: 'POST',
    body: JSON.stringify(apiKey ? { api_key: apiKey } : {}),
  }, 30000);
  if (Array.isArray(res)) return res;
  if (res && Array.isArray(res.voices)) return res.voices;
  return [];
}

/* --------------------------------------------------------------------------
 * Realtime Dictation (STT -> TTS)
 * -------------------------------------------------------------------------- */
export function startRealtimeMic(payload?: {
  input_device?: string;
  language?: string;
}): Promise<{ ok: boolean; active: boolean; device?: string; error?: string }> {
  return request('/api/mic/realtime/start', {
    method: 'POST',
    body: JSON.stringify(payload || {}),
  });
}

export function stopRealtimeMic(): Promise<{ ok: boolean; active: boolean }> {
  return request('/api/mic/realtime/stop', { method: 'POST', body: '{}' });
}

export function getRealtimeMicStatus(): Promise<{
  ok: boolean;
  active: boolean;
  last_text?: string;
  error?: string;
}> {
  return request('/api/mic/realtime/status', { method: 'GET' }, 6000);
}

/* --------------------------------------------------------------------------
 * AI Cover / Song Generation
 * -------------------------------------------------------------------------- */
export function getSongRuntime(): Promise<SongRuntimeStatus> {
  return request('/api/song/runtime', { method: 'GET' }, 8000);
}

export function probeSongMedia(source: string): Promise<SongProbeResult> {
  return request(
    '/api/song/probe',
    {
      method: 'POST',
      body: JSON.stringify({ source }),
    },
    35000,
  );
}

export function generateSong(payload: {
  source?: string;
  file_path?: string;
  dir_path?: string;
  link_url?: string;
  url?: string;
  path?: string;
  title?: string;
  mode: 'seed_vc' | 'elevenlabs_sts';
  target_voice?: string;
  diffusion_steps?: number;
  auto_f0_adjust?: boolean;
  pitch_semitones?: number;
  name?: string;
  elevenlabs_voice_id?: string;
  elevenlabs_api_key?: string;
  voice_id?: string;
  voice?: string;
  provider?: string;
  start_sec?: number;
  duration_sec?: number;
  vocal_vol?: number;
  inst_vol?: number;
}): Promise<{ ok: boolean; job_id?: string; id?: string; status?: string; error?: string }> {
  return request('/api/song/generate', {
    method: 'POST',
    body: JSON.stringify(payload),
  }, 30000);
}

export function getSongStatus(jobId?: string): Promise<SongJobStatus> {
  const q = jobId ? `?job_id=${encodeURIComponent(jobId)}` : '';
  return request(`/api/song/status${q}`, { method: 'GET' }, 10000);
}

export function cancelSong(jobId?: string): Promise<{
  ok: boolean;
  job_id?: string;
  cancelled?: boolean;
  error?: string;
}> {
  return request(
    '/api/song/cancel',
    {
      method: 'POST',
      body: JSON.stringify(jobId ? { job_id: jobId } : {}),
    },
    10000,
  );
}
