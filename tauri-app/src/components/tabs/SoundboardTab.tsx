import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  deleteSound,
  getSoundRecordingStatus,
  importSound,
  playSound,
  renameSound,
  setSoundMeta,
  startSoundRecording,
  stopSoundRecording,
  stopSounds,
} from '../../lib/api';
import { openSoundsDir, pickAudioFile } from '../../lib/tauri';
import type {
  AppConfig,
  ConfirmOptions,
  SoundCategory,
  SoundItem,
  SoundRecordStatus,
} from '../../lib/types';
import { HotkeyRecorder } from '../HotkeyRecorder';
import {
  IconCheck,
  IconClose,
  IconEdit,
  IconMic,
  IconPlay,
  IconScissors,
  IconSearch,
  IconStop,
  IconTrash,
  IconUpload,
  IconVolume,
  IconZap,
} from '../Icons';
import { AudioEditorModal } from '../AudioEditorModal';

interface SoundboardTabProps {
  config: AppConfig;
  sounds: SoundItem[];
  onRefreshSounds: () => Promise<void>;
  onPatchConfig?: (patch: Partial<AppConfig>) => Promise<void>;
  onSoundHotkeysChanged?: (nextHotkeys: Record<string, string>) => void;
  onSoundStarted?: () => void;
  onConfirm: (opts: ConfirmOptions) => void;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

type FilterId = 'all' | 'favorites' | SoundCategory;

function getCategory(s: SoundItem): SoundCategory {
  if (s.category === 'recording' || s.category === 'ai_cover' || s.category === 'imported') {
    return s.category;
  }
  return 'imported';
}

function formatMMSS(sec: number): string {
  const total = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(total / 60);
  const r = total % 60;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

export const SoundboardTab: React.FC<SoundboardTabProps> = ({
  config,
  sounds,
  onRefreshSounds,
  onPatchConfig,
  onSoundHotkeysChanged,
  onSoundStarted,
  onConfirm,
  onToast,
}) => {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<FilterId>('all');
  const [activeTag, setActiveTag] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editValue, setEditValue] = useState('');
  const [renaming, setRenaming] = useState(false);
  const [audioEditorSound, setAudioEditorSound] = useState<SoundItem | null>(null);
  const [hotkeyKey, setHotkeyKey] = useState<string | null>(null);
  const [tagKey, setTagKey] = useState<string | null>(null);
  const [tagInput, setTagInput] = useState('');

  // Audio Recorder state
  const [recSource, setRecSource] = useState<'mic' | 'system'>('mic');
  const [recName, setRecName] = useState('');
  const [recBusy, setRecBusy] = useState(false);
  const [recStatus, setRecStatus] = useState<SoundRecordStatus>({
    recording: false,
    source: '',
    elapsed_sec: 0,
    level: 0,
  });
  const pollRef = useRef<number | null>(null);

  const stopRecPolling = () => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  useEffect(() => {
    let alive = true;
    void getSoundRecordingStatus()
      .then((st) => {
        if (alive && st) setRecStatus(st);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
      stopRecPolling();
    };
  }, []);

  useEffect(() => {
    if (!recStatus.recording) {
      stopRecPolling();
      return;
    }
    stopRecPolling();
    pollRef.current = window.setInterval(() => {
      void getSoundRecordingStatus()
        .then((st) => setRecStatus(st))
        .catch(() => undefined);
    }, 200);
    return () => stopRecPolling();
  }, [recStatus.recording]);

  const handleStartRec = async () => {
    setRecBusy(true);
    try {
      const res = await startSoundRecording({
        source: recSource,
        input_device: config.input_device || undefined,
        monitor_device: config.monitor_device || undefined,
      });
      setRecStatus({
        recording: true,
        source: recSource,
        device: res.device,
        elapsed_sec: 0,
        level: 0,
      });
      onToast(
        recSource === 'mic'
          ? 'Gravando do microfone...'
          : 'Gravando áudio do sistema (loopback)...',
        'info',
      );
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao iniciar gravação.', 'error');
    } finally {
      setRecBusy(false);
    }
  };

  const handleStopRec = async (cancel = false) => {
    setRecBusy(true);
    try {
      const res = await stopSoundRecording({
        name: cancel ? undefined : recName.trim() || undefined,
        cancel,
      });
      setRecStatus({ recording: false, source: '', elapsed_sec: 0, level: 0 });
      if (cancel || res.cancelled) {
        onToast('Gravação cancelada.', 'info');
      } else {
        setRecName('');
        await onRefreshSounds();
        setFilter('recording');
        onToast(
          res.sound?.name
            ? `Gravação salva: "${res.sound.name}".`
            : 'Gravação salva em Gravações!',
          'success',
        );
      }
    } catch (err) {
      setRecStatus({ recording: false, source: '', elapsed_sec: 0, level: 0 });
      onToast(err instanceof Error ? err.message : 'Erro ao finalizar gravação.', 'error');
    } finally {
      setRecBusy(false);
    }
  };

  const favSet = useMemo(() => {
    const s = new Set<string>(config.sound_favorites || []);
    for (const item of sounds) {
      if (item.favorite) s.add(item.name);
    }
    return s;
  }, [config.sound_favorites, sounds]);

  const getSoundTags = (s: SoundItem): string[] => {
    if (Array.isArray(s.tags) && s.tags.length > 0) return s.tags;
    return config.sound_tags?.[s.name] || [];
  };

  const getSoundHotkey = (s: SoundItem): string => {
    return s.hotkey ?? config.sound_hotkeys?.[s.name] ?? '';
  };

  const allTags = useMemo(() => {
    const set = new Set<string>();
    for (const s of sounds) {
      for (const t of getSoundTags(s)) {
        if (t.trim()) set.add(t.trim());
      }
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [sounds, config.sound_tags]);

  const handleToggleFavorite = async (sound: SoundItem) => {
    const nextFav = !favSet.has(sound.name);
    try {
      const res = await setSoundMeta({ name: sound.name, favorite: nextFav });
      if (onPatchConfig && res.sound_favorites) {
        await onPatchConfig({ sound_favorites: res.sound_favorites });
      }
      await onRefreshSounds();
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao atualizar favorito.', 'error');
    }
  };

  const handleAddTag = async (sound: SoundItem) => {
    const clean = tagInput.trim().toLowerCase();
    if (!clean) return;
    const current = getSoundTags(sound);
    if (current.includes(clean)) {
      setTagInput('');
      return;
    }
    const nextTags = [...current, clean];
    try {
      const res = await setSoundMeta({ name: sound.name, tags: nextTags });
      if (onPatchConfig && res.sound_tags) {
        await onPatchConfig({ sound_tags: res.sound_tags });
      }
      setTagInput('');
      await onRefreshSounds();
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao salvar tag.', 'error');
    }
  };

  const handleRemoveTag = async (sound: SoundItem, tag: string) => {
    const nextTags = getSoundTags(sound).filter((t) => t !== tag);
    try {
      const res = await setSoundMeta({ name: sound.name, tags: nextTags });
      if (onPatchConfig && res.sound_tags) {
        await onPatchConfig({ sound_tags: res.sound_tags });
      }
      if (activeTag === tag && !sounds.some((x) => x.name !== sound.name && getSoundTags(x).includes(tag))) {
        setActiveTag(null);
      }
      await onRefreshSounds();
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao remover tag.', 'error');
    }
  };

  const handleSaveSoundHotkey = async (sound: SoundItem, hotkey: string) => {
    try {
      const res = await setSoundMeta({ name: sound.name, hotkey });
      if (res.sound_hotkeys) {
        onSoundHotkeysChanged?.(res.sound_hotkeys);
      }
      await onRefreshSounds();
      onToast(
        hotkey ? `Atalho "${hotkey}" salvo para "${sound.name}".` : `Atalho removido de "${sound.name}".`,
        'success',
      );
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao salvar atalho do som.', 'error');
    }
  };

  const counts = useMemo(() => {
    let imported = 0;
    let ai_cover = 0;
    let recording = 0;
    let favorites = 0;
    for (const s of sounds) {
      if (favSet.has(s.name)) favorites++;
      const cat = getCategory(s);
      if (cat === 'ai_cover') ai_cover++;
      else if (cat === 'recording') recording++;
      else imported++;
    }
    return { all: sounds.length, favorites, imported, ai_cover, recording };
  }, [sounds, favSet]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = sounds.filter((s) => {
      if (filter === 'favorites' && !favSet.has(s.name)) return false;
      if (filter !== 'all' && filter !== 'favorites' && getCategory(s) !== filter) return false;
      if (activeTag && !getSoundTags(s).includes(activeTag)) return false;
      if (!q) return true;
      return (
        s.name.toLowerCase().includes(q) ||
        (s.filename || '').toLowerCase().includes(q) ||
        getSoundTags(s).some((t) => t.includes(q))
      );
    });
    // Pin favorites first
    return [...list].sort((a, b) => {
      const fa = favSet.has(a.name) ? 1 : 0;
      const fb = favSet.has(b.name) ? 1 : 0;
      return fb - fa;
    });
  }, [sounds, query, filter, activeTag, favSet, config.sound_tags]);

  const grouped = useMemo(() => {
    const recording: SoundItem[] = [];
    const ai_cover: SoundItem[] = [];
    const imported: SoundItem[] = [];
    for (const s of filtered) {
      const cat = getCategory(s);
      if (cat === 'recording') recording.push(s);
      else if (cat === 'ai_cover') ai_cover.push(s);
      else imported.push(s);
    }
    return { recording, ai_cover, imported };
  }, [filtered]);

  const handleImport = async () => {
    setImporting(true);
    try {
      const path = await pickAudioFile();
      if (!path) {
        setImporting(false);
        return;
      }
      await importSound({ path });
      await onRefreshSounds();
      onToast('Som importado para o soundboard.', 'success');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao importar áudio.', 'error');
    } finally {
      setImporting(false);
    }
  };

  const handlePlay = async (sound: SoundItem) => {
    try {
      await playSound({
        id: sound.id,
        name: sound.name,
        path: sound.path,
        volume: config.soundboard_volume,
        output_device: config.output_device || undefined,
        monitor_device: config.monitor_device || undefined,
        play_monitor: config.monitor_enabled,
      });
      onSoundStarted?.();
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao tocar som.', 'error');
    }
  };

  const handleStop = async () => {
    try {
      await stopSounds();
      onToast('Sons interrompidos.', 'info');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao parar sons.', 'error');
    }
  };

  const handleDelete = (sound: SoundItem) => {
    onConfirm({
      title: 'Excluir som',
      message: `Tem certeza que deseja excluir "${sound.name}" do Soundboard? Essa ação não pode ser desfeita.`,
      confirmLabel: 'Excluir',
      danger: true,
      onConfirm: async () => {
        try {
          await deleteSound({ id: sound.id, name: sound.name, path: sound.path });
          await onRefreshSounds();
          onToast(`"${sound.name}" removido.`, 'info');
        } catch (err) {
          onToast(err instanceof Error ? err.message : 'Erro ao excluir som.', 'error');
        }
      },
    });
  };

  const startRename = (sound: SoundItem, key: string) => {
    setEditingKey(key);
    setEditValue(sound.name);
  };

  const cancelRename = () => {
    setEditingKey(null);
    setEditValue('');
  };

  const submitRename = async (sound: SoundItem) => {
    const trimmed = editValue.trim();
    if (!trimmed) {
      onToast('Informe um novo nome válido.', 'error');
      return;
    }
    if (trimmed === sound.name) {
      cancelRename();
      return;
    }
    setRenaming(true);
    try {
      await renameSound({
        id: sound.id,
        name: sound.name,
        path: sound.path,
        new_name: trimmed,
      });
      await onRefreshSounds();
      onToast(`Renomeado para "${trimmed}".`, 'success');
      cancelRename();
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao renomear som.', 'error');
    } finally {
      setRenaming(false);
    }
  };

  const renderSoundGrid = (items: SoundItem[]) => (
    <div className="sound-grid">
      {items.map((sound) => {
        const key = sound.id || sound.path || sound.name;
        const isEditing = editingKey === key;
        const isFav = favSet.has(sound.name);
        const sTags = getSoundTags(sound);
        const sHotkey = getSoundHotkey(sound);
        const isHotkeyOpen = hotkeyKey === key;
        const isTagOpen = tagKey === key;
        return (
          <div key={key} className="sound-card">
            {isEditing ? (
              <div className="sound-rename-row">
                <input
                  type="text"
                  className="input flex-1"
                  style={{ padding: '4px 8px', fontSize: 12.5 }}
                  value={editValue}
                  disabled={renaming}
                  autoFocus
                  onChange={(e) => setEditValue(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      void submitRename(sound);
                    } else if (e.key === 'Escape') {
                      e.preventDefault();
                      cancelRename();
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn-primary btn-sm btn-icon"
                  style={{ width: 28, height: 28 }}
                  disabled={renaming}
                  onClick={() => void submitRename(sound)}
                  title="Salvar nome"
                >
                  <IconCheck size={13} />
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  style={{ width: 28, height: 28 }}
                  disabled={renaming}
                  onClick={cancelRename}
                  title="Cancelar"
                >
                  <IconClose size={13} />
                </button>
              </div>
            ) : (
              <div className="row-between" style={{ gap: 6 }}>
                <div className="sound-card-name flex-1" title={sound.name}>
                  {sound.name}
                </div>
                <button
                  type="button"
                  className={`sound-fav-btn ${isFav ? 'active' : ''}`}
                  onClick={() => void handleToggleFavorite(sound)}
                  title={isFav ? 'Remover dos favoritos' : 'Favoritar som'}
                  aria-label={isFav ? 'Remover dos favoritos' : 'Favoritar som'}
                >
                  {isFav ? '★' : '☆'}
                </button>
              </div>
            )}

            <div className="sound-tags">
              {sHotkey && <span className="kbd" style={{ fontSize: 9.5 }}>{sHotkey}</span>}
              {sTags.map((t) => (
                <span key={t} className="sound-tag-chip">
                  <span>#{t}</span>
                  <button
                    type="button"
                    onClick={() => void handleRemoveTag(sound, t)}
                    title={`Remover tag ${t}`}
                  >
                    ×
                  </button>
                </span>
              ))}
              <button
                type="button"
                className="sound-tag-add-btn"
                onClick={() => {
                  setTagKey(isTagOpen ? null : key);
                  setTagInput('');
                }}
              >
                + tag
              </button>
            </div>

            {isTagOpen && (
              <div className="row" style={{ gap: 4 }}>
                <input
                  type="text"
                  className="input flex-1"
                  style={{ padding: '3px 7px', fontSize: 11.5 }}
                  placeholder="Nova tag..."
                  value={tagInput}
                  autoFocus
                  onChange={(e) => setTagInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      void handleAddTag(sound);
                    } else if (e.key === 'Escape') {
                      setTagKey(null);
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  style={{ height: 24, padding: '0 8px', fontSize: 11 }}
                  onClick={() => void handleAddTag(sound)}
                >
                  OK
                </button>
              </div>
            )}

            {isHotkeyOpen && (
              <div>
                <HotkeyRecorder
                  compact
                  value={sHotkey}
                  placeholder="Pressione atalho..."
                  onChange={(val) => {
                    void handleSaveSoundHotkey(sound, val);
                    setHotkeyKey(null);
                  }}
                />
              </div>
            )}

            <div className="row-between" style={{ gap: 4 }}>
              <button
                type="button"
                className="btn btn-primary btn-sm flex-1"
                onClick={() => void handlePlay(sound)}
              >
                <IconPlay size={12} />
                <span>Tocar</span>
              </button>
              <button
                type="button"
                className={`btn btn-ghost btn-icon ${isHotkeyOpen || sHotkey ? 'active-accent' : ''}`}
                style={{ width: 26, height: 26 }}
                onClick={() => setHotkeyKey(isHotkeyOpen ? null : key)}
                title="Atalho direto deste som"
              >
                <IconZap size={13} />
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-icon"
                style={{ width: 26, height: 26 }}
                onClick={() => setAudioEditorSound(sound)}
                title="Editar áudio (cortar, volume, fade)"
              >
                <IconScissors size={13} />
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-icon"
                style={{ width: 26, height: 26 }}
                onClick={() => startRename(sound, key)}
                title="Renomear som"
              >
                <IconEdit size={13} />
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-icon"
                style={{ width: 26, height: 26 }}
                onClick={() => void handleDelete(sound)}
                title="Excluir som"
              >
                <IconTrash size={13} />
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );

  const meterPct = Math.max(0, Math.min(100, Math.round((recStatus.level || 0) * 100)));

  return (
    <section className="tab-panel">
      <div className="page-header">
        <div>
          <h1 className="page-title">Soundboard</h1>
          <p className="page-subtitle">
            Reproduza efeitos sonoros, grave do microfone ou do sistema e organize tudo por categoria.
          </p>
        </div>
        <div className="row">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void openSoundsDir()}
            title="Abrir pasta sounds/ no Explorador de Arquivos"
          >
            Abrir pasta
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => void handleImport()}
            disabled={importing}
          >
            <IconUpload size={14} />
            <span>{importing ? 'Importando...' : 'Importar áudio'}</span>
          </button>
          <button
            type="button"
            className="btn btn-danger btn-sm"
            onClick={() => void handleStop()}
          >
            <IconStop size={13} />
            <span>Parar tudo</span>
          </button>
        </div>
      </div>

      {/* Audio Recorder Card */}
      <div className="card recorder-card">
        <div className="row-between">
          <div className="card-title" style={{ marginBottom: 0 }}>
            <IconMic size={15} />
            <span>Gravar Áudio</span>
          </div>
          <div className="row" style={{ gap: 6 }}>
            <button
              type="button"
              className={`btn btn-sm ${recSource === 'mic' ? 'btn-primary' : 'btn-secondary'}`}
              disabled={recStatus.recording || recBusy}
              onClick={() => setRecSource('mic')}
            >
              <IconMic size={13} />
              <span>O que estou falando (Mic)</span>
            </button>
            <button
              type="button"
              className={`btn btn-sm ${recSource === 'system' ? 'btn-primary' : 'btn-secondary'}`}
              disabled={recStatus.recording || recBusy}
              onClick={() => setRecSource('system')}
            >
              <IconVolume size={13} />
              <span>O que estou escutando (Sistema)</span>
            </button>
          </div>
        </div>

        <div className="row">
          <input
            type="text"
            className="input flex-1"
            placeholder="Nome da gravação (opcional)"
            value={recName}
            disabled={recBusy}
            onChange={(e) => setRecName(e.target.value)}
          />
          {!recStatus.recording ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={recBusy}
              onClick={() => void handleStartRec()}
            >
              <IconMic size={13} />
              <span>Gravar áudio</span>
            </button>
          ) : (
            <>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={recBusy}
                onClick={() => void handleStopRec(false)}
              >
                <IconStop size={12} />
                <span>Parar e Salvar</span>
              </button>
              <button
                type="button"
                className="btn btn-danger btn-sm"
                disabled={recBusy}
                onClick={() => void handleStopRec(true)}
              >
                <span>Cancelar</span>
              </button>
            </>
          )}
        </div>

        {recStatus.recording && (
          <div className="recorder-status">
            <div className="row" style={{ gap: 8, flexShrink: 0 }}>
              <span className="recorder-dot" aria-hidden="true" />
              <span style={{ fontSize: 12, fontWeight: 600 }}>
                Gravando ({recStatus.source === 'system' ? 'Sistema' : 'Mic'}) ·{' '}
                {formatMMSS(recStatus.elapsed_sec)}
              </span>
            </div>
            <div className="recorder-meter" aria-label="Nível de áudio">
              <div
                className="recorder-meter-fill"
                style={{ width: `${meterPct}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* Search & Category Filter Pills */}
      <div className="card">
        <div className="sound-filter-row">
          <div style={{ position: 'relative', flex: 1, minWidth: 180 }}>
            <IconSearch
              size={14}
              style={{
                position: 'absolute',
                left: 10,
                top: '50%',
                transform: 'translateY(-50%)',
                color: 'var(--muted)',
              }}
            />
            <input
              type="text"
              className="input"
              style={{ paddingLeft: 32 }}
              placeholder="Filtrar por nome..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>

          <div className="row-wrap" style={{ gap: 6 }}>
            <button
              type="button"
              className={`btn btn-sm ${filter === 'all' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setFilter('all')}
            >
              Todos ({counts.all})
            </button>
            <button
              type="button"
              className={`btn btn-sm ${filter === 'favorites' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setFilter('favorites')}
            >
              Favoritos ({counts.favorites})
            </button>
            <button
              type="button"
              className={`btn btn-sm ${filter === 'imported' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setFilter('imported')}
            >
              Sons Importados ({counts.imported})
            </button>
            <button
              type="button"
              className={`btn btn-sm ${filter === 'ai_cover' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setFilter('ai_cover')}
            >
              AI Cover ({counts.ai_cover})
            </button>
            <button
              type="button"
              className={`btn btn-sm ${filter === 'recording' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setFilter('recording')}
            >
              Gravações ({counts.recording})
            </button>
          </div>
        </div>

        {allTags.length > 0 && (
          <div className="row-wrap" style={{ gap: 6, marginTop: 2 }}>
            <span style={{ fontSize: 11, color: 'var(--muted)', fontWeight: 600 }}>Tags:</span>
            <button
              type="button"
              className={`sound-tag-filter ${activeTag === null ? 'active' : ''}`}
              onClick={() => setActiveTag(null)}
            >
              Todas
            </button>
            {allTags.map((t) => (
              <button
                key={t}
                type="button"
                className={`sound-tag-filter ${activeTag === t ? 'active' : ''}`}
                onClick={() => setActiveTag(activeTag === t ? null : t)}
              >
                #{t}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Categorized Sound Lists */}
      {filter === 'all' ? (
        filtered.length === 0 ? (
          <div className="card">
            <div className="empty-state">
              <span>Nenhum som encontrado. Importe um arquivo WAV/MP3/OGG ou faça uma gravação acima.</span>
            </div>
          </div>
        ) : (
          <>
            {grouped.recording.length > 0 && (
              <div className="card">
                <div className="sound-section-header">
                  <span className="card-title" style={{ marginBottom: 0 }}>
                    Gravações
                  </span>
                  <span className="badge">{grouped.recording.length}</span>
                </div>
                {renderSoundGrid(grouped.recording)}
              </div>
            )}

            {grouped.ai_cover.length > 0 && (
              <div className="card">
                <div className="sound-section-header">
                  <span className="card-title" style={{ marginBottom: 0 }}>
                    AI Cover
                  </span>
                  <span className="badge">{grouped.ai_cover.length}</span>
                </div>
                {renderSoundGrid(grouped.ai_cover)}
              </div>
            )}

            {grouped.imported.length > 0 && (
              <div className="card">
                <div className="sound-section-header">
                  <span className="card-title" style={{ marginBottom: 0 }}>
                    Sons Importados
                  </span>
                  <span className="badge">{grouped.imported.length}</span>
                </div>
                {renderSoundGrid(grouped.imported)}
              </div>
            )}
          </>
        )
      ) : (
        <div className="card">
          {filtered.length === 0 ? (
            <div className="empty-state">
              <span>
                {filter === 'recording'
                  ? 'Nenhuma gravação salva ainda. Use o gravador acima para capturar do microfone ou do sistema.'
                  : filter === 'ai_cover'
                    ? 'Nenhum AI Cover gerado ainda. Crie um na aba AI Cover / Músicas.'
                    : 'Nenhum som importado encontrado. Clique em "Importar áudio" para adicionar.'}
              </span>
            </div>
          ) : (
            renderSoundGrid(filtered)
          )}
        </div>
      )}

      <AudioEditorModal
        sound={audioEditorSound}
        config={config}
        onClose={() => setAudioEditorSound(null)}
        onSaved={onRefreshSounds}
        onToast={onToast}
      />
    </section>
  );
};
