import React from 'react';
import { IconAlert, IconRefresh } from './Icons';

interface StatusBarProps {
  status: 'connecting' | 'online' | 'offline';
  message?: string;
  onRetry: () => void;
}

export const StatusBar: React.FC<StatusBarProps> = ({
  status,
  message,
  onRetry,
}) => {
  if (status === 'online') return null;

  return (
    <div className={`status-banner ${status === 'offline' ? 'error' : ''}`} role="status">
      <div className="row">
        <IconAlert size={15} />
        <span>
          {status === 'connecting'
            ? message || 'Iniciando a ponte de áudio Python (127.0.0.1)... Aguarde alguns segundos.'
            : message || 'Ponte de áudio Python desconectada. Tentando reconectar automaticamente...'}
        </span>
      </div>
      <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
        <IconRefresh size={13} />
        <span>Tentar agora</span>
      </button>
    </div>
  );
};
