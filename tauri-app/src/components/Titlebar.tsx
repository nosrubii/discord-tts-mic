import React from 'react';
import type { ThemeId } from '../lib/types';
import {
  toggleQuickSpeak,
  toggleRadial,
  windowClose,
  windowMinimize,
  windowToggleMaximize,
} from '../lib/tauri';
import {
  IconClose,
  IconMaximize,
  IconMic,
  IconMinimize,
  IconRadial,
  IconZap,
} from './Icons';

interface TitlebarProps {
  theme: ThemeId;
  onThemeChange: (theme: ThemeId) => void;
  backendStatus: 'connecting' | 'online' | 'offline';
  sidebarCollapsed: boolean;
  onToggleSidebar: () => void;
  isMaximized: boolean;
}

const THEMES: { id: ThemeId; label: string }[] = [
  { id: 'dark', label: 'Escuro' },
  { id: 'light', label: 'Claro' },
  { id: 'midnight', label: 'Midnight' },
  { id: 'glass', label: 'Glass' },
];

export const Titlebar: React.FC<TitlebarProps> = ({
  theme,
  onThemeChange,
  backendStatus,
  sidebarCollapsed,
  onToggleSidebar,
  isMaximized,
}) => {
  const statusLabel =
    backendStatus === 'online'
      ? 'Áudio pronto'
      : backendStatus === 'connecting'
        ? 'Iniciando...'
        : 'Offline';

  return (
    <header className="titlebar" data-tauri-drag-region>
      <div
        className="titlebar-brand"
        data-tauri-drag-region
        onDoubleClick={(e) => {
          if (!(e.target as HTMLElement).closest('button')) {
            void windowToggleMaximize();
          }
        }}
      >
        <button
          type="button"
          className={`hamburger-btn ${sidebarCollapsed ? 'is-collapsed' : ''}`}
          onClick={onToggleSidebar}
          aria-expanded={!sidebarCollapsed}
          aria-label={sidebarCollapsed ? 'Expandir barra lateral' : 'Recolher barra lateral'}
          title={sidebarCollapsed ? 'Expandir barra lateral' : 'Recolher barra lateral'}
        >
          <span className="hamburger-line" />
          <span className="hamburger-line" />
          <span className="hamburger-line" />
        </button>
        <span className="brand-mark" data-tauri-drag-region>
          <IconMic size={15} />
        </span>
        <span className="brand-title" data-tauri-drag-region>
          Discord AI Mic
        </span>
        <span className="backend-pill" title={`Status da ponte Python: ${statusLabel}`}>
          <span className={`status-dot ${backendStatus}`} />
          <span>{statusLabel}</span>
        </span>
      </div>

      <div className="titlebar-actions">
        <div className="theme-switcher" role="group" aria-label="Selecionar tema">
          {THEMES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`theme-btn ${theme === item.id ? 'active' : ''}`}
              onClick={() => onThemeChange(item.id)}
              title={`Tema ${item.label}`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          className="overlay-trigger"
          onClick={() => void toggleQuickSpeak()}
          title="Abrir barra rápida de fala"
        >
          <IconZap size={13} />
          <span>Rápido</span>
        </button>

        <button
          type="button"
          className="overlay-trigger"
          onClick={() => void toggleRadial()}
          title="Abrir roda radial de favoritos"
        >
          <IconRadial size={13} />
          <span>Radial</span>
        </button>

        <div className="window-controls">
          <button
            type="button"
            className="win-btn"
            onClick={() => void windowMinimize()}
            aria-label="Minimizar"
            title="Minimizar"
          >
            <IconMinimize size={14} />
          </button>
          <button
            type="button"
            className="win-btn"
            onClick={() => void windowToggleMaximize()}
            aria-label={isMaximized ? 'Restaurar' : 'Maximizar ou restaurar'}
            title={isMaximized ? 'Restaurar' : 'Maximizar'}
          >
            <IconMaximize size={12} />
          </button>
          <button
            type="button"
            className="win-btn close"
            onClick={() => void windowClose()}
            aria-label="Fechar"
            title="Fechar"
          >
            <IconClose size={14} />
          </button>
        </div>
      </div>
    </header>
  );
};
