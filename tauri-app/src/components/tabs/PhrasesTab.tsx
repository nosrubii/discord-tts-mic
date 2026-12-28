import React, { useState } from 'react';
import { speakTts } from '../../lib/api';
import type { AppConfig, ConfirmOptions } from '../../lib/types';
import { IconPlay, IconPlus, IconTrash } from '../Icons';
import { getActiveVoiceId } from './SpeakTab';

interface PhrasesTabProps {
  config: AppConfig;
  onPatchConfig: (patch: Partial<AppConfig>) => Promise<void>;
  onConfirm: (opts: ConfirmOptions) => void;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

export const PhrasesTab: React.FC<PhrasesTabProps> = ({
  config,
  onPatchConfig,
  onConfirm,
  onToast,
}) => {
  const [newPhrase, setNewPhrase] = useState('');
  const phrases = config.quick_phrases || [];
  const hotkeys = config.quick_hotkeys || [];

  const handleAdd = async () => {
    const clean = newPhrase.trim();
    if (!clean) return;
    await onPatchConfig({ quick_phrases: [...phrases, clean] });
    setNewPhrase('');
    onToast('Frase rápida adicionada.', 'success');
  };

  const handleDelete = (idx: number) => {
    const label = phrases[idx] || `Frase ${idx + 1}`;
    onConfirm({
      title: 'Excluir frase rápida',
      message: `Deseja remover "${label}" das Frases Rápidas?`,
      confirmLabel: 'Excluir',
      danger: true,
      onConfirm: async () => {
        const next = phrases.filter((_, i) => i !== idx);
        await onPatchConfig({ quick_phrases: next });
        onToast('Frase removida.', 'info');
      },
    });
  };

  const handleSpeak = async (text: string) => {
    try {
      await speakTts({
        text,
        provider: config.engine,
        voice: getActiveVoiceId(config),
        rate: config.rate,
        pitch: config.pitch,
        volume: config.volume,
        output_device: config.output_device || undefined,
        monitor_device: config.monitor_device || undefined,
        play_monitor: config.monitor_enabled,
      });
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Erro ao reproduzir frase.', 'error');
    }
  };

  return (
    <section className="tab-panel">
      <div className="page-header">
        <div>
          <h1 className="page-title">Frases Rápidas</h1>
          <p className="page-subtitle">
            Dispare frases prontas com um clique ou pelos atalhos rápidos.
          </p>
        </div>
        <span className="badge">{phrases.length} frases</span>
      </div>

      <div className="card">
        <div className="row">
          <input
            type="text"
            className="input flex-1"
            placeholder="Adicionar nova frase rápida..."
            value={newPhrase}
            onChange={(e) => setNewPhrase(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void handleAdd();
            }}
          />
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleAdd()}
            disabled={!newPhrase.trim()}
          >
            <IconPlus size={14} />
            <span>Adicionar</span>
          </button>
        </div>
      </div>

      <div className="card">
        {phrases.length === 0 ? (
          <div className="empty-state">
            <span>Nenhuma frase cadastrada ainda.</span>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {phrases.map((phrase, idx) => (
              <div key={`${idx}-${phrase}`} className="list-item">
                <button
                  type="button"
                  className="btn btn-primary btn-sm btn-icon"
                  onClick={() => void handleSpeak(phrase)}
                  title="Falar frase"
                >
                  <IconPlay size={12} />
                </button>
                <span className="flex-1" style={{ fontSize: 13 }}>
                  {phrase}
                </span>
                {hotkeys[idx] && hotkeys[idx] !== 'Desativado' && (
                  <span className="kbd">{hotkeys[idx]}</span>
                )}
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  onClick={() => void handleDelete(idx)}
                  title="Excluir frase"
                >
                  <IconTrash size={14} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
};
