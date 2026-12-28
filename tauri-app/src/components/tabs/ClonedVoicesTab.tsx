import React, { useEffect, useMemo, useState } from 'react';
import {
  acceptClonedLicense,
  deleteClonedVoice,
  deleteClonedVoiceSample,
  enhanceClonedVoice,
  getClonedVoiceSamples,
  importClonedVoice,
  speakTts,
  stopTts,
  warmupClonedVoices,
} from '../../lib/api';
import { pickAudioFile } from '../../lib/tauri';
import type {
  AppConfig,
  ClonedLicenseStatus,
  ClonedVoice,
  ClonedVoiceSample,
  ConfirmOptions,
  SoundItem,
} from '../../lib/types';
import {
  IconCheck,
  IconMic,
  IconPlay,
  IconPlus,
  IconShield,
  IconSpark,
  IconStop,
  IconTrash,
  IconUpload,
} from '../Icons';

const TEST_VOICE_PHRASE =
  'Olá! Esse é um teste da minha voz clonada aqui no Discord AI Mic.';

interface ClonedVoicesTabProps {
  config: AppConfig;
  voices: ClonedVoice[];
  sounds: SoundItem[];
  runtimeAvailable: boolean;
  license: ClonedLicenseStatus | null;
  onPatchConfig: (patch: Partial<AppConfig>) => Promise<void>;
  onPlaySound: (sound: SoundItem) => Promise<void>;
  onRefreshCloned: () => Promise<void>;
  onConfirm: (opts: ConfirmOptions) => void;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

export const ClonedVoicesTab: React.FC<ClonedVoicesTabProps> = ({
  config,
  voices,
  sounds,
  runtimeAvailable,
  license,
  onPatchConfig,
  onPlaySound,
  onRefreshCloned,
  onConfirm,
  onToast,
}) => {
  const [name, setName] = useState('');
  const [recVoiceName, setRecVoiceName] = useState('');
  const [busy, setBusy] = useState(false);
  const [testingVoice, setTestingVoice] = useState<string | null>(null);

  // Enhance multi-sample state
  const [expandedVoice, setExpandedVoice] = useState<string | null>(null);
  const [samples, setSamples] = useState<ClonedVoiceSample[]>([]);
  const [samplesLoading, setSamplesLoading] = useState(false);
  const [samplesBusy, setSamplesBusy] = useState(false);
  const [enhanceRecKey, setEnhanceRecKey] = useState<string>('');

  const recordings = useMemo(
    () => sounds.filter((s) => s.category === 'recording'),
    [sounds],
  );
  const [selectedRecKey, setSelectedRecKey] = useState<string>('');

  useEffect(() => {
    if (recordings.length === 0) {
      setSelectedRecKey('');
      return;
    }
    const stillExists = recordings.some(
      (r) => (r.id || r.path || r.name) === selectedRecKey,
    );
    if (!stillExists) {
      setSelectedRecKey(recordings[0].id || recordings[0].path || recordings[0].name);
    }
  }, [recordings, selectedRecKey]);

  const selectedRec = useMemo(
    () =>
      recordings.find((r) => (r.id || r.path || r.name) === selectedRecKey) ||
      recordings[0] ||
      null,
    [recordings, selectedRecKey],
  );

  useEffect(() => {
    if (recordings.length === 0) {
      setEnhanceRecKey('');
      return;
    }
    const exists = recordings.some(
      (r) => (r.id || r.path || r.name) === enhanceRecKey,
    );
    if (!exists) {
      setEnhanceRecKey(recordings[0].id || recordings[0].path || recordings[0].name);
    }
  }, [recordings, enhanceRecKey]);

  const loadVoiceSamples = async (voiceName: string) => {
    setSamplesLoading(true);
    try {
      const res = await getClonedVoiceSamples(voiceName);
      setSamples(Array.isArray(res.samples) ? res.samples : []);
    } catch (err) {
      onToast(
        err instanceof Error ? err.message : 'Erro ao carregar amostras da voz.',
        'error',
      );
      setSamples([]);
    } finally {
      setSamplesLoading(false);
    }
  };

  const toggleEnhancePanel = (voiceName: string) => {
    if (expandedVoice === voiceName) {
      setExpandedVoice(null);
      setSamples([]);
      return;
    }
    setExpandedVoice(voiceName);
    void loadVoiceSamples(voiceName);
  };

  const handleAddSampleFile = async (voiceName: string) => {
    setSamplesBusy(true);
    try {
      const path = await pickAudioFile();
      if (!path) {
        setSamplesBusy(false);
        return;
      }
      const res = await enhanceClonedVoice({ name: voiceName, path });
      setSamples(Array.isArray(res.samples) ? res.samples : []);
      await onRefreshCloned();
      onToast('Amostra adicionada e voz aprimorada!', 'success');
    } catch (err) {
      onToast(
        err instanceof Error ? err.message : 'Erro ao adicionar amostra.',
        'error',
      );
    } finally {
      setSamplesBusy(false);
    }
  };

  const handleAddSampleRecording = async (voiceName: string) => {
    const rec =
      recordings.find((r) => (r.id || r.path || r.name) === enhanceRecKey) ||
      recordings[0];
    if (!rec?.path) {
      onToast('Selecione uma gravação válida.', 'error');
      return;
    }
    setSamplesBusy(true);
    try {
      const res = await enhanceClonedVoice({
        name: voiceName,
        path: rec.path,
        sample_name: rec.name,
      });
      setSamples(Array.isArray(res.samples) ? res.samples : []);
      await onRefreshCloned();
      onToast(`Gravação "${rec.name}" adicionada à voz!`, 'success');
    } catch (err) {
      onToast(
        err instanceof Error ? err.message : 'Erro ao adicionar gravação.',
        'error',
      );
    } finally {
      setSamplesBusy(false);
    }
  };

  const handleRemoveSample = (voiceName: string, sample: ClonedVoiceSample) => {
    onConfirm({
      title: 'Remover amostra',
      message: `Remover a amostra "${sample.name}" da voz "${voiceName}"?`,
      confirmLabel: 'Remover',
      danger: true,
      onConfirm: async () => {
        setSamplesBusy(true);
        try {
          const res = await deleteClonedVoiceSample({
            name: voiceName,
            sample_id: sample.id,
          });
          setSamples(Array.isArray(res.samples) ? res.samples : []);
          await onRefreshCloned();
          onToast('Amostra removida e voz reconstruída.', 'info');
        } catch (err) {
          onToast(
            err instanceof Error ? err.message : 'Erro ao remover amostra.',
            'error',
          );
        } finally {
          setSamplesBusy(false);
        }
      },
    });
  };

  const handleCloneFromRecording = async () => {
    if (!selectedRec?.path) {
      onToast('Selecione uma gravação válida.', 'error');
      return;
    }
    setBusy(true);
    try {
      await importClonedVoice({
        path: selectedRec.path,
        name: recVoiceName.trim() || selectedRec.name,
      });
      setRecVoiceName('');
      await onRefreshCloned();
      onToast('Voz clonada criada a partir da gravação!', 'success');
    } catch (err) {
      onToast(
        err instanceof Error ? err.message : 'Erro ao criar voz da gravação.',
        'error',
      );
    } finally {
      setBusy(false);
    }
  };

  const licenseObj =
    license?.license && typeof license.license === 'object'
      ? license.license
      : null;
  const accepted = Boolean(
    license?.accepted ??
      license?.license_accepted ??
      (licenseObj && 'accepted' in licenseObj ? licenseObj.accepted : false),
  );

  const handleAcceptLicense = async () => {
    setBusy(true);
    try {
      await acceptClonedLicense();
      await onRefreshCloned();
      onToast('Licença aceita.', 'success');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao aceitar licença.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleWarmup = async () => {
    setBusy(true);
    onToast('Aquecendo modelo de clonagem de voz...', 'info');
    try {
      await warmupClonedVoices(config.clone_voice || undefined);
      await onRefreshCloned();
      onToast('Runtime aquecido e pronto.', 'success');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro no warmup.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleImport = async () => {
    setBusy(true);
    try {
      const path = await pickAudioFile();
      if (!path) {
        setBusy(false);
        return;
      }
      await importClonedVoice({ path, name: name.trim() || undefined });
      setName('');
      await onRefreshCloned();
      onToast('Voz de referência importada.', 'success');
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao importar voz.', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleTestVoice = async (voice: ClonedVoice) => {
    const key = voice.path || voice.id || voice.name;
    if (testingVoice === key) {
      try {
        await stopTts();
      } catch {
        // ignore
      }
      setTestingVoice(null);
      return;
    }
    setTestingVoice(key);
    onToast(`Testando voz "${voice.name}"...`, 'info');
    try {
      await speakTts({
        text: TEST_VOICE_PHRASE,
        provider: 'cloned',
        voice: voice.id || voice.name,
        output_device: config.output_device || undefined,
        monitor_device: config.monitor_device || undefined,
        play_monitor: config.monitor_enabled,
        rate: config.rate,
        pitch: config.pitch,
        volume: config.volume,
        interrupt: true,
      });
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao testar voz.', 'error');
    } finally {
      setTestingVoice((cur) => (cur === key ? null : cur));
    }
  };

  const handleDelete = (voice: ClonedVoice) => {
    onConfirm({
      title: 'Excluir voz clonada',
      message: `Tem certeza que deseja excluir a voz "${voice.name}"? O arquivo de referência e o perfil local serão removidos.`,
      confirmLabel: 'Excluir',
      danger: true,
      onConfirm: async () => {
        try {
          await deleteClonedVoice({ id: voice.id, name: voice.name, path: voice.path });
          await onRefreshCloned();
          onToast(`Voz "${voice.name}" removida.`, 'info');
        } catch (err) {
          onToast(err instanceof Error ? err.message : 'Erro ao excluir voz.', 'error');
        }
      },
    });
  };

  return (
    <section className="tab-panel">
      <div className="page-header">
        <div>
          <h1 className="page-title">Vozes Clonadas</h1>
          <p className="page-subtitle">
            Gerencie o runtime local, a licença e suas amostras de voz de referência.
          </p>
        </div>
        <span className={`badge ${runtimeAvailable ? 'success' : 'warning'}`}>
          {runtimeAvailable ? 'Runtime disponível' : 'Runtime indisponível'}
        </span>
      </div>

      {/* License & Runtime */}
      <div className="card">
        <div className="row-between">
          <div className="card-title">
            <IconShield size={15} />
            <span>Status e Licença</span>
          </div>
          <span className={`badge ${accepted ? 'success' : 'warning'}`}>
            {accepted ? 'Licença aceita' : 'Pendente'}
          </span>
        </div>

        <p style={{ fontSize: 12, color: 'var(--muted)' }}>
          Para usar clonagem de voz local, confirme os termos de licença do modelo e aqueça o runtime.
        </p>

        <div className="row-wrap">
          {!accepted && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => void handleAcceptLicense()}
              disabled={busy}
            >
              <IconCheck size={14} />
              <span>Aceitar licença</span>
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void handleWarmup()}
            disabled={busy}
          >
            <IconSpark size={14} />
            <span>Aquecer runtime (Warmup)</span>
          </button>
        </div>
      </div>

      {/* OmniVoice Optimization & Language */}
      <div className="card">
        <div className="card-title">
          <IconSpark size={15} />
          <span>Otimização e Idioma (OmniVoice)</span>
        </div>

        <div className="grid-2">
          <label className="field">
            <span className="field-label">Idioma da síntese</span>
            <select
              className="select"
              value={config.clone_language || 'auto'}
              onChange={(e) => void onPatchConfig({ clone_language: e.target.value })}
            >
              <option value="auto">Automático (Multilíngue)</option>
              <option value="pt">Português (BR)</option>
              <option value="en">Inglês</option>
              <option value="es">Espanhol</option>
              <option value="ja">Japonês</option>
              <option value="fr">Francês</option>
            </select>
          </label>

          <label className="field">
            <span className="field-label">Velocidade / Qualidade</span>
            <select
              className="select"
              value={String(config.clone_num_steps ?? 16)}
              onChange={(e) =>
                void onPatchConfig({ clone_num_steps: Number(e.target.value) })
              }
            >
              <option value="12">Ultra-rápido (12 passos)</option>
              <option value="16">Equilibrado (16 passos — Recomendado)</option>
              <option value="28">Alta qualidade (28 passos)</option>
            </select>
          </label>
        </div>

        <div className="toggle-row">
          <div>
            <div style={{ fontSize: 12.5, fontWeight: 600 }}>
              Corrigir acentos PT-BR automaticamente
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>
              Corrige palavras comuns (ex: Nao → Não, voce → você), preservando frases em outros idiomas.
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={config.clone_ptbr_accents !== false}
            className={`toggle ${config.clone_ptbr_accents !== false ? 'on' : ''}`}
            onClick={() =>
              void onPatchConfig({
                clone_ptbr_accents: !(config.clone_ptbr_accents !== false),
              })
            }
          >
            <span className="toggle-thumb" />
          </button>
        </div>
      </div>

      {/* Import Reference */}
      <div className="card">
        <div className="card-title">
          <IconUpload size={15} />
          <span>Importar voz de referência</span>
        </div>
        <div className="row">
          <input
            type="text"
            className="input flex-1"
            placeholder="Nome da voz (opcional)"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleImport()}
            disabled={busy}
          >
            <IconUpload size={14} />
            <span>Selecionar áudio</span>
          </button>
        </div>
      </div>

      {/* Clone from Soundboard Recording */}
      <div className="card">
        <div className="card-title">
          <IconMic size={15} />
          <span>Usar Gravação do Soundboard</span>
        </div>
        {recordings.length === 0 ? (
          <div className="inline-note">
            Nenhuma gravação salva ainda. Grave um áudio (do microfone ou do sistema) na aba Soundboard para clonar uma voz aqui.
          </div>
        ) : (
          <>
            <div className="row">
              <select
                className="select flex-1"
                value={selectedRecKey}
                onChange={(e) => setSelectedRecKey(e.target.value)}
              >
                {recordings.map((r) => {
                  const key = r.id || r.path || r.name;
                  return (
                    <option key={key} value={key}>
                      {r.name}
                    </option>
                  );
                })}
              </select>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={!selectedRec}
                onClick={() => {
                  if (selectedRec) void onPlaySound(selectedRec);
                }}
                title="Ouvir gravação"
              >
                <IconPlay size={13} />
                <span>Ouvir</span>
              </button>
            </div>
            <div className="row">
              <input
                type="text"
                className="input flex-1"
                placeholder="Nome da nova voz (opcional)"
                value={recVoiceName}
                onChange={(e) => setRecVoiceName(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={busy || !selectedRec}
                onClick={() => void handleCloneFromRecording()}
              >
                <IconSpark size={14} />
                <span>Gerar voz clonada da gravação</span>
              </button>
            </div>
          </>
        )}
      </div>

      {/* Voice List */}
      <div className="card">
        <div className="card-title">Amostras salvas ({voices.length})</div>
        {voices.length === 0 ? (
          <div className="empty-state">
            <span>Nenhuma voz clonada ainda. Importe uma amostra limpa de 6–15 segundos.</span>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {voices.map((voice) => {
              const id = voice.path || voice.id || voice.name;
              const isSelected = Boolean(
                config.clone_voice &&
                  (config.clone_voice === voice.id ||
                    config.clone_voice === voice.path ||
                    config.clone_voice === voice.name),
              );
              const isExpanded = expandedVoice === voice.name;
              const sampleCount = voice.sample_count ?? 1;
              const metaParts: string[] = [
                `${sampleCount} ${sampleCount === 1 ? 'amostra' : 'amostras'}`,
              ];
              if (typeof voice.duration === 'number' && voice.duration > 0) {
                metaParts.push(`${voice.duration.toFixed(1)}s`);
              }
              return (
                <div key={id} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div className="list-item">
                    <div className="flex-1" style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>{voice.name}</div>
                      <div style={{ fontSize: 11, color: 'var(--muted)' }}>
                        {metaParts.join(' · ')}
                      </div>
                    </div>
                    <button
                      type="button"
                      className={`btn btn-sm ${testingVoice === id ? 'btn-danger' : 'btn-secondary'}`}
                      onClick={() => void handleTestVoice(voice)}
                      title={
                        testingVoice === id
                          ? 'Parar teste de voz'
                          : 'Testar voz com frase pronta'
                      }
                    >
                      {testingVoice === id ? <IconStop size={12} /> : <IconPlay size={12} />}
                      <span>{testingVoice === id ? 'Parar' : 'Testar'}</span>
                    </button>
                    <button
                      type="button"
                      className={`btn btn-sm ${isExpanded ? 'btn-primary' : 'btn-secondary'}`}
                      onClick={() => toggleEnhancePanel(voice.name)}
                      title="Adicionar ou remover amostras para aprimorar esta voz"
                    >
                      <IconSpark size={13} />
                      <span>Aprimorar</span>
                    </button>
                    <button
                      type="button"
                      className={`btn btn-sm ${isSelected ? 'btn-primary' : 'btn-secondary'}`}
                      onClick={() =>
                        void onPatchConfig({ engine: 'cloned', clone_voice: voice.id || voice.name })
                      }
                    >
                      {isSelected ? 'Selecionada' : 'Usar voz'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-icon"
                      onClick={() => void handleDelete(voice)}
                      title="Excluir voz"
                    >
                      <IconTrash size={14} />
                    </button>
                  </div>

                  {isExpanded && (
                    <div className="voice-enhance-panel">
                      <p style={{ fontSize: 11.5, color: 'var(--muted)' }}>
                        Adicione de 2 a 6 trechos variados da mesma pessoa (tom calmo, animado, perguntas) para enriquecer a voz no TTS e no AI Cover.
                      </p>

                      {samplesLoading ? (
                        <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                          Carregando amostras...
                        </div>
                      ) : (
                        <div className="voice-sample-list">
                          {samples.map((s) => (
                            <div key={s.id} className="voice-sample-row">
                              <span className="flex-1" style={{ fontSize: 12.5, fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                {s.name}
                              </span>
                              <span className="badge">{s.duration.toFixed(1)}s</span>
                              <button
                                type="button"
                                className="btn btn-ghost btn-icon"
                                style={{ width: 26, height: 26 }}
                                onClick={() => void onPlaySound({ name: s.name, path: s.path })}
                                title="Ouvir amostra"
                              >
                                <IconPlay size={12} />
                              </button>
                              <button
                                type="button"
                                className="btn btn-ghost btn-icon"
                                style={{ width: 26, height: 26 }}
                                disabled={samplesBusy || samples.length <= 1}
                                onClick={() => handleRemoveSample(voice.name, s)}
                                title={
                                  samples.length <= 1
                                    ? 'Uma voz precisa manter pelo menos 1 amostra'
                                    : 'Remover amostra'
                                }
                              >
                                <IconTrash size={13} />
                              </button>
                            </div>
                          ))}
                        </div>
                      )}

                      {samples.length >= 6 ? (
                        <div className="inline-note warning">
                          Máximo de 6 amostras atingido. Remova uma antes de adicionar outra.
                        </div>
                      ) : (
                        <div className="row-wrap" style={{ gap: 8 }}>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={samplesBusy}
                            onClick={() => void handleAddSampleFile(voice.name)}
                          >
                            <IconUpload size={13} />
                            <span>Adicionar arquivo de áudio</span>
                          </button>

                          {recordings.length > 0 && (
                            <div className="row" style={{ gap: 6, flex: 1, minWidth: 200 }}>
                              <select
                                className="select"
                                style={{ height: 28, padding: '0 8px', fontSize: 12 }}
                                value={enhanceRecKey}
                                onChange={(e) => setEnhanceRecKey(e.target.value)}
                              >
                                {recordings.map((r) => {
                                  const rKey = r.id || r.path || r.name;
                                  return (
                                    <option key={rKey} value={rKey}>
                                      {r.name}
                                    </option>
                                  );
                                })}
                              </select>
                              <button
                                type="button"
                                className="btn btn-primary btn-sm"
                                disabled={samplesBusy}
                                onClick={() => void handleAddSampleRecording(voice.name)}
                              >
                                <IconPlus size={12} />
                                <span>Gravação</span>
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
};
