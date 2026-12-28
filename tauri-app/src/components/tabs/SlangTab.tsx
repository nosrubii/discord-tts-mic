import React, { useMemo, useState } from 'react';
import type { AppConfig, ConfirmOptions } from '../../lib/types';
import { IconBook, IconPlus, IconTrash } from '../Icons';

interface SlangTabProps {
  config: AppConfig;
  onPatchConfig: (patch: Partial<AppConfig>) => Promise<void>;
  onConfirm: (opts: ConfirmOptions) => void;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

export const SlangTab: React.FC<SlangTabProps> = ({
  config,
  onPatchConfig,
  onConfirm,
  onToast,
}) => {
  const [term, setTerm] = useState('');
  const [replacement, setReplacement] = useState('');

  const entries = useMemo(
    () => Object.entries(config.slang_dict || {}).sort(([a], [b]) => a.localeCompare(b)),
    [config.slang_dict],
  );

  const handleAdd = async () => {
    const key = term.trim().toLowerCase();
    const val = replacement.trim();
    if (!key || !val) return;
    await onPatchConfig({
      slang_dict: {
        ...(config.slang_dict || {}),
        [key]: val,
      },
    });
    setTerm('');
    setReplacement('');
    onToast(`Gíria "${key}" salva.`, 'success');
  };

  const handleDelete = (key: string) => {
    onConfirm({
      title: 'Excluir gíria',
      message: `Remover a abreviação "${key}" do dicionário de gírias?`,
      confirmLabel: 'Excluir',
      danger: true,
      onConfirm: async () => {
        const next = { ...(config.slang_dict || {}) };
        delete next[key];
        await onPatchConfig({ slang_dict: next });
        onToast(`Gíria "${key}" removida.`, 'info');
      },
    });
  };

  return (
    <section className="tab-panel">
      <div className="page-header">
        <div>
          <h1 className="page-title">Dicionário de Gírias</h1>
          <p className="page-subtitle">
            Expande abreviações automaticamente antes de enviar para o motor de voz.
          </p>
        </div>
        <div className="row" style={{ gap: 12 }}>
          <span className="badge">{entries.length} gírias</span>
          <span style={{ fontSize: 12, color: 'var(--muted)' }}>Ativar expansão</span>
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
      </div>

      <div className="card">
        <div className="card-title">
          <IconBook size={15} />
          <span>Adicionar ou atualizar gíria</span>
        </div>
        <div className="row">
          <input
            type="text"
            className="input"
            style={{ maxWidth: 180 }}
            placeholder="Ex: vlw"
            value={term}
            onChange={(e) => setTerm(e.target.value)}
          />
          <input
            type="text"
            className="input flex-1"
            placeholder="Substituir por (ex: valeu)"
            value={replacement}
            onChange={(e) => setReplacement(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void handleAdd();
            }}
          />
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleAdd()}
            disabled={!term.trim() || !replacement.trim()}
          >
            <IconPlus size={14} />
            <span>Salvar</span>
          </button>
        </div>
      </div>

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Abreviação</th>
              <th>Pronúncia expandida</th>
              <th style={{ width: 64, textAlign: 'right' }}>Ação</th>
            </tr>
          </thead>
          <tbody>
            {entries.length === 0 ? (
              <tr>
                <td colSpan={3} style={{ textAlign: 'center', padding: 24, color: 'var(--muted)' }}>
                  Nenhuma regra cadastrada.
                </td>
              </tr>
            ) : (
              entries.map(([key, value]) => (
                <tr key={key}>
                  <td>
                    <span className="kbd">{key}</span>
                  </td>
                  <td>{value}</td>
                  <td style={{ textAlign: 'right' }}>
                    <button
                      type="button"
                      className="btn btn-ghost btn-icon"
                      onClick={() => void handleDelete(key)}
                      title={`Excluir ${key}`}
                    >
                      <IconTrash size={14} />
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
};
