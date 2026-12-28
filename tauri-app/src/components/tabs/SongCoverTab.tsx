import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  generateSong,
  getSongRuntime,
  probeSongMedia,
} from '../../lib/api';
import { pickAudioFile } from '../../lib/tauri';
import type {
  AppConfig,
  ClonedVoice,
  SongJobStatus,
  SongProbeResult,
  SongRuntimeStatus,
} from '../../lib/types';
import {
  IconMusic,
  IconPlay,
  IconSearch,
  IconSpark,
  IconStop,
  IconUpload,
  IconVolume,
} from '../Icons';

type CoverMode = 'seed_vc' | 'elevenlabs_sts';

interface SongCoverTabProps {
  config: AppConfig;
  clonedVoices: ClonedVoice[];
  droppedFile?: { path: string; nonce: number } | null;
  songJobId: string | null;
  songStatus: SongJobStatus | null;
  onStartSongJob: (jobId: string | null) => void;
  onCancelSongJob: () => Promise<void>;
  onPlayResult: () => Promise<void>;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

function formatMMSS(sec: number): string {
  const s = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
}

const SONG_COVER_STORAGE_KEY = 'discord_ai_mic_song_cover_state_v1';

interface SavedSongCoverState {
  source?: string;
  title?: string;
  mode?: CoverMode;
  targetVoice?: string;
  diffusionSteps?: number;
  autoF0Adjust?: boolean;
  pitchSemitones?: number;
  vocalVolPct?: number;
  instVolPct?: number;
  startSec?: number;
  durationSec?: number;
  mediaInfo?: SongProbeResult | null;
}

function loadSongCoverState(): SavedSongCoverState {
  try {
    const raw = window.localStorage.getItem(SONG_COVER_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? (parsed as SavedSongCoverState) : {};
  } catch {
    return {};
  }
}

export const SongCoverTab: React.FC<SongCoverTabProps> = ({
  config,
  clonedVoices,
  droppedFile,
  songJobId,
  songStatus,
  onStartSongJob,
  onCancelSongJob,
  onPlayResult,
  onToast,
}) => {
  const initialRef = useRef<SavedSongCoverState | null>(null);
  if (initialRef.current === null) {
    initialRef.current = loadSongCoverState();
  }
  const saved = initialRef.current;

  const [source, setSource] = useState(() =>
    typeof saved.source === 'string' ? saved.source : '',
  );
  const [title, setTitle] = useState(() =>
    typeof saved.title === 'string' ? saved.title : '',
  );
  const [mode, setMode] = useState<CoverMode>(() =>
    saved.mode === 'elevenlabs_sts' ? 'elevenlabs_sts' : 'seed_vc',
  );
  const [targetVoice, setTargetVoice] = useState(() =>
    typeof saved.targetVoice === 'string' && saved.targetVoice
      ? saved.targetVoice
      : config.clone_voice || clonedVoices[0]?.name || '',
  );
  const [diffusionSteps, setDiffusionSteps] = useState<number>(() =>
    typeof saved.diffusionSteps === 'number' && Number.isFinite(saved.diffusionSteps)
      ? saved.diffusionSteps
      : 25,
  );
  const [autoF0Adjust, setAutoF0Adjust] = useState<boolean>(() =>
    typeof saved.autoF0Adjust === 'boolean' ? saved.autoF0Adjust : true,
  );
  const [pitchSemitones, setPitchSemitones] = useState<number>(() =>
    typeof saved.pitchSemitones === 'number' && Number.isFinite(saved.pitchSemitones)
      ? Math.max(-12, Math.min(12, saved.pitchSemitones))
      : 0,
  );
  const [vocalVolPct, setVocalVolPct] = useState<number>(() =>
    typeof saved.vocalVolPct === 'number' && Number.isFinite(saved.vocalVolPct)
      ? Math.max(0, Math.min(200, saved.vocalVolPct))
      : 105,
  );
  const [instVolPct, setInstVolPct] = useState<number>(() =>
    typeof saved.instVolPct === 'number' && Number.isFinite(saved.instVolPct)
      ? Math.max(0, Math.min(200, saved.instVolPct))
      : 80,
  );
  const [startSec, setStartSec] = useState(() =>
    typeof saved.startSec === 'number' && Number.isFinite(saved.startSec)
      ? Math.max(0, saved.startSec)
      : 0,
  );
  const [durationSec, setDurationSec] = useState(() =>
    typeof saved.durationSec === 'number' && Number.isFinite(saved.durationSec)
      ? Math.max(5, saved.durationSec)
      : 30,
  );
  const [probing, setProbing] = useState(false);
  const [mediaInfo, setMediaInfo] = useState<SongProbeResult | null>(() =>
    saved.mediaInfo && typeof saved.mediaInfo === 'object' ? saved.mediaInfo : null,
  );
  const [runtime, setRuntime] = useState<SongRuntimeStatus | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const lastProbedRef = useRef<string>(
    saved.mediaInfo && typeof saved.source === 'string' ? saved.source.trim() : '',
  );

  useEffect(() => {
    try {
      const snapshot: SavedSongCoverState = {
        source,
        title,
        mode,
        targetVoice,
        diffusionSteps,
        autoF0Adjust,
        pitchSemitones,
        vocalVolPct,
        instVolPct,
        startSec,
        durationSec,
        mediaInfo,
      };
      window.localStorage.setItem(SONG_COVER_STORAGE_KEY, JSON.stringify(snapshot));
    } catch {
      // ignore storage quota errors
    }
  }, [
    source,
    title,
    mode,
    targetVoice,
    diffusionSteps,
    autoF0Adjust,
    pitchSemitones,
    vocalVolPct,
    instVolPct,
    startSec,
    durationSec,
    mediaInfo,
  ]);

  useEffect(() => {
    let alive = true;
    void getSongRuntime()
      .then((res) => {
        if (alive) setRuntime(res);
      })
      .catch(() => {
        if (alive) setRuntime(null);
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!targetVoice) {
      const next = config.clone_voice || clonedVoices[0]?.name || '';
      if (next) setTargetVoice(next);
    }
  }, [clonedVoices, config.clone_voice, targetVoice]);

  const runProbe = useCallback(
    async (raw: string, silent = false) => {
      const target = raw.trim();
      if (!target) return;
      setProbing(true);
      lastProbedRef.current = target;
      try {
        const info = await probeSongMedia(target);
        setMediaInfo(info);
        if (info.title && !title.trim()) {
          setTitle(info.title);
        }
        const total = Math.max(0, Number(info.duration_sec || 0));
        if (total > 0) {
          setStartSec((prev) => Math.min(prev, Math.max(0, total - 5)));
          setDurationSec((prev) => Math.min(prev > 0 ? prev : 30, Math.max(5, total)));
        }
        if (!silent) {
          onToast(`Mídia reconhecida: ${info.title}`, 'success');
        }
      } catch (err) {
        setMediaInfo(null);
        if (!silent) {
          onToast(err instanceof Error ? err.message : 'Erro ao reconhecer mídia.', 'error');
        }
      } finally {
        setProbing(false);
      }
    },
    [onToast, title],
  );

  useEffect(() => {
    if (droppedFile?.path) {
      setSource(droppedFile.path);
      void runProbe(droppedFile.path, false);
    }
  }, [droppedFile?.nonce]);

  const handlePickFile = async () => {
    const path = await pickAudioFile();
    if (path) {
      setSource(path);
      void runProbe(path, false);
    }
  };

  const handleSourceBlur = () => {
    const trimmed = source.trim();
    if (
      trimmed &&
      trimmed !== lastProbedRef.current &&
      (/^https?:\/\//i.test(trimmed) || trimmed.length > 4)
    ) {
      void runProbe(trimmed, true);
    }
  };

  const handleGenerate = async () => {
    const trimmed = source.trim();
    if (!trimmed) {
      onToast('Informe um arquivo ou URL de música.', 'error');
      return;
    }
    if (mode === 'seed_vc' && !targetVoice) {
      onToast('Selecione ou importe uma voz clonada primeiro.', 'error');
      return;
    }
    setSubmitting(true);
    const isUrl = /^https?:\/\//i.test(trimmed);
    try {
      const res = await generateSong({
        link_url: isUrl ? trimmed : undefined,
        file_path: !isUrl ? trimmed : undefined,
        source: trimmed,
        title: title.trim() || mediaInfo?.title || undefined,
        mode,
        target_voice: mode === 'seed_vc' ? targetVoice : undefined,
        diffusion_steps: mode === 'seed_vc' ? diffusionSteps : undefined,
        auto_f0_adjust: mode === 'seed_vc' ? autoF0Adjust : undefined,
        pitch_semitones: mode === 'seed_vc' ? pitchSemitones : undefined,
        vocal_vol: vocalVolPct / 100,
        inst_vol: instVolPct / 100,
        start_sec: Math.max(0, startSec),
        duration_sec: Math.max(5, durationSec),
        elevenlabs_api_key: config.elevenlabs_api_key || undefined,
        elevenlabs_voice_id: config.elevenlabs_voice_id || undefined,
      });
      const id = res.job_id || res.id || null;
      onStartSongJob(id);
      onToast('Geração neural iniciada em segundo plano.', 'info');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao gerar música.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = async () => {
    if (cancelling) return;
    setCancelling(true);
    try {
      await onCancelSongJob();
    } finally {
      setCancelling(false);
    }
  };

  const status = songStatus;
  const jobId = songJobId;

  const runtimeReady = Boolean(runtime?.demucs_ready && runtime?.seed_vc_ready);
  const runtimeBadgeLabel = !runtime
    ? 'Verificando...'
    : runtimeReady
      ? runtime.cuda_available
        ? 'Seed-VC + Demucs (GPU)'
        : 'Seed-VC + Demucs (CPU)'
      : 'Setup pendente';

  const totalDur = Math.max(0, Number(mediaInfo?.duration_sec || 0));
  const maxStart = totalDur > 5 ? Math.floor(totalDur - 5) : 300;
  const maxClipDur =
    totalDur > 0 ? Math.max(5, Math.min(180, Math.floor(totalDur - startSec))) : 180;
  const barLeftPct = totalDur > 0 ? Math.min(100, (startSec / totalDur) * 100) : 0;
  const barWidthPct =
    totalDur > 0 ? Math.max(2, Math.min(100 - barLeftPct, (durationSec / totalDur) * 100)) : 20;

  const pct = Math.max(0, Math.min(100, Number(status?.progress ?? status?.percent ?? 0)));
  const isRunning = Boolean(jobId && status && !status.done && !status.error);

  return (
    <section className="tab-panel">
      <div className="page-header">
        <div>
          <h1 className="page-title">AI Cover / Músicas</h1>
          <p className="page-subtitle">
            Separe voz e instrumental com Demucs e transforme o vocal com Seed-VC (grátis na GPU) ou ElevenLabs STS.
          </p>
        </div>
        <span className={`badge ${runtimeReady ? 'success' : 'warning'}`}>
          {runtimeBadgeLabel}
        </span>
      </div>

      {/* Source & Media Probe */}
      <div className="card">
        <div className="card-title">
          <IconMusic size={15} />
          <span>Fonte e Trecho</span>
        </div>

        <label className="field">
          <span className="field-label">Arquivo local ou URL (YouTube / áudio)</span>
          <div className="row">
            <input
              type="text"
              className="input flex-1"
              placeholder="Cole um link do YouTube ou arraste um arquivo aqui..."
              value={source}
              onChange={(e) => setSource(e.target.value)}
              onBlur={handleSourceBlur}
              onPaste={(e) => {
                const pasted = e.clipboardData.getData('text');
                if (pasted && /^https?:\/\//i.test(pasted.trim())) {
                  window.setTimeout(() => void runProbe(pasted.trim(), false), 80);
                }
              }}
            />
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => void runProbe(source, false)}
              disabled={probing || !source.trim()}
              title="Reconhecer título, autor e duração"
            >
              <IconSearch size={14} />
              <span>{probing ? 'Buscando...' : 'Reconhecer'}</span>
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => void handlePickFile()}
            >
              <IconUpload size={14} />
              <span>Arquivo</span>
            </button>
          </div>
        </label>

        {mediaInfo && (
          <div className="media-probe-card">
            <div className="media-probe-header">
              <div>
                <div className="media-probe-title">{mediaInfo.title}</div>
                <div className="media-probe-meta">
                  {mediaInfo.author} · Duração total: <strong>{formatMMSS(totalDur)}</strong>
                </div>
              </div>
              <span className="badge success">
                {mediaInfo.source_type === 'url' ? 'Link' : 'Local'}
              </span>
            </div>

            <div className="timeline-track" aria-hidden="true">
              <div
                className="timeline-fill"
                style={{ left: `${barLeftPct}%`, width: `${barWidthPct}%` }}
              />
            </div>
          </div>
        )}

        <div className="grid-2">
          <label className="field">
            <span className="field-label">
              <span>Início do trecho</span>
              <span>{formatMMSS(startSec)}</span>
            </span>
            <input
              type="range"
              className="slider"
              min={0}
              max={Math.max(1, maxStart)}
              value={Math.min(startSec, Math.max(1, maxStart))}
              onChange={(e) => {
                const nextStart = Number(e.target.value);
                setStartSec(nextStart);
                if (totalDur > 0 && nextStart + durationSec > totalDur) {
                  setDurationSec(Math.max(5, Math.floor(totalDur - nextStart)));
                }
              }}
            />
          </label>

          <label className="field">
            <span className="field-label">
              <span>Duração do cover</span>
              <span>
                {formatMMSS(durationSec)} (até {formatMMSS(startSec + durationSec)})
              </span>
            </span>
            <input
              type="range"
              className="slider"
              min={5}
              max={Math.max(5, maxClipDur)}
              value={Math.min(durationSec, Math.max(5, maxClipDur))}
              onChange={(e) => setDurationSec(Number(e.target.value))}
            />
          </label>
        </div>
      </div>

      {/* Neural Engine Settings */}
      <div className="card">
        <div className="card-title">
          <IconSpark size={15} />
          <span>Motor Neural &amp; Voz Alvo</span>
        </div>

        <div className="grid-2">
          <label className="field">
            <span className="field-label">Modo de geração</span>
            <select
              className="select"
              value={mode}
              onChange={(e) => setMode(e.target.value as CoverMode)}
            >
              <option value="seed_vc">Cover Neural Local (Seed-VC + Demucs — Grátis)</option>
              <option value="elevenlabs_sts">Cover Neural (ElevenLabs STS — API)</option>
            </select>
          </label>

          <label className="field">
            <span className="field-label">Título no Soundboard (opcional)</span>
            <input
              type="text"
              className="input"
              placeholder="Ex: Cover Épico"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
        </div>

        {mode === 'seed_vc' && (
          <>
            {clonedVoices.length === 0 ? (
              <div className="inline-note warning">
                Nenhuma voz clonada cadastrada. Importe uma amostra de áudio na aba{' '}
                <strong>Vozes Clonadas</strong> para usar no Seed-VC.
              </div>
            ) : null}

            <div className="grid-2">
              <label className="field">
                <span className="field-label">Voz Clonada alvo</span>
                <select
                  className="select"
                  value={targetVoice}
                  onChange={(e) => setTargetVoice(e.target.value)}
                >
                  {clonedVoices.length === 0 ? (
                    <option value="">Nenhuma voz disponível</option>
                  ) : (
                    clonedVoices.map((v) => {
                      const val = v.name || v.id || v.path || '';
                      return (
                        <option key={v.id || v.path || v.name} value={val}>
                          {v.name}
                        </option>
                      );
                    })
                  )}
                </select>
              </label>

              <label className="field">
                <span className="field-label">Qualidade (Passos de Difusão)</span>
                <select
                  className="select"
                  value={String(diffusionSteps)}
                  onChange={(e) => setDiffusionSteps(Number(e.target.value))}
                >
                  <option value="15">Rápido (15 passos)</option>
                  <option value="25">Equilibrado (25 passos — Recomendado)</option>
                  <option value="40">Estúdio (40 passos)</option>
                </select>
              </label>
            </div>

            <div className="grid-2" style={{ alignItems: 'center' }}>
              <div className="toggle-row">
                <div>
                  <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                    Auto-ajustar tom à voz
                  </div>
                  <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                    Ajusta automaticamente em oitavas exatas (-12 / 0 / +12 st) para manter a afinação com o instrumental
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={autoF0Adjust}
                  className={`toggle ${autoF0Adjust ? 'on' : ''}`}
                  onClick={() => setAutoF0Adjust((v) => !v)}
                >
                  <span className="toggle-thumb" />
                </button>
              </div>

              <label className="field">
                <span className="field-label">
                  <span>Transposição manual (semitons)</span>
                  <span>{pitchSemitones > 0 ? `+${pitchSemitones}` : pitchSemitones} st</span>
                </span>
                <input
                  type="range"
                  className="slider"
                  min={-12}
                  max={12}
                  step={1}
                  value={pitchSemitones}
                  onChange={(e) => setPitchSemitones(Number(e.target.value))}
                />
              </label>
            </div>
          </>
        )}
      </div>

      {/* Mix */}
      <div className="card">
        <div className="card-title">
          <IconVolume size={15} />
          <span>Mixagem Final</span>
        </div>

        <div className="grid-2">
          <label className="field">
            <span className="field-label">
              <span>Volume do Vocal</span>
              <span>{vocalVolPct}%</span>
            </span>
            <input
              type="range"
              className="slider"
              min={0}
              max={180}
              value={vocalVolPct}
              onChange={(e) => setVocalVolPct(Number(e.target.value))}
            />
          </label>

          <label className="field">
            <span className="field-label">
              <span>Volume do Instrumental</span>
              <span>{instVolPct}%</span>
            </span>
            <input
              type="range"
              className="slider"
              min={0}
              max={150}
              value={instVolPct}
              onChange={(e) => setInstVolPct(Number(e.target.value))}
            />
          </label>
        </div>

        <div className="row">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleGenerate()}
            disabled={submitting || isRunning || !source.trim()}
          >
            <IconPlay size={14} />
            <span>
              {submitting || isRunning
                ? 'Gerando cover...'
                : 'Gerar e salvar no Soundboard'}
            </span>
          </button>

          {isRunning && (
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void handleCancel()}
              disabled={cancelling}
            >
              <IconStop size={14} />
              <span>{cancelling ? 'Cancelando...' : 'Cancelar geração'}</span>
            </button>
          )}
        </div>
      </div>

      {status && (
        <div className="card">
          <div className="row-between">
            <div className="card-title" style={{ marginBottom: 0 }}>
              {status.error
                ? 'Erro na geração'
                : status.done
                  ? 'Concluído'
                  : status.step || status.message || 'Processando...'}
            </div>
            <span className="badge">{Math.round(pct)}%</span>
          </div>

          <div className="progress-track">
            <div className="progress-fill" style={{ width: `${pct}%` }} />
          </div>

          {status.error ? (
            <div
              style={{
                padding: '8px 10px',
                borderRadius: 8,
                background: 'var(--danger-soft)',
                color: 'var(--danger)',
                fontSize: 12,
              }}
            >
              {status.error}
            </div>
          ) : status.done ? (
            <div className="row-between">
              <div style={{ fontSize: 12.5, color: 'var(--success)' }}>
                Salvo na Soundboard
                {status.result?.sound_name || status.result?.name
                  ? `: ${status.result.sound_name || status.result.name}`
                  : '.'}
              </div>
              {status.result && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => void onPlayResult()}
                >
                  <IconPlay size={13} />
                  <span>Tocar resultado</span>
                </button>
              )}
            </div>
          ) : (
            <div style={{ fontSize: 12, color: 'var(--muted)' }}>
              {status.step || status.message || 'Separando vocal e instrumental...'}
            </div>
          )}
        </div>
      )}
    </section>
  );
};
