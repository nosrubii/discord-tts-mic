import React, { useMemo, useState } from 'react';
import type { AppConfig, DevicesResponse } from '../lib/types';
import { IconCheck, IconMic, IconSpark } from './Icons';

interface OnboardingModalProps {
  open: boolean;
  config: AppConfig;
  devices: DevicesResponse;
  onComplete: (patch: Partial<AppConfig>) => Promise<void>;
  onSkip: () => Promise<void>;
}

function normalizeList(
  primary?: string[],
  fallback?: ({ name: string } | string)[],
): string[] {
  const src = Array.isArray(primary) && primary.length > 0 ? primary : fallback || [];
  return src.map((d) => (typeof d === 'string' ? d : d.name)).filter(Boolean);
}

export const OnboardingModal: React.FC<OnboardingModalProps> = ({
  open,
  config,
  devices,
  onComplete,
  onSkip,
}) => {
  const outputDevices = useMemo(
    () => normalizeList(devices.output_devices, devices.outputs),
    [devices],
  );
  const inputDevices = useMemo(
    () => normalizeList(devices.input_devices, devices.inputs),
    [devices],
  );

  const detectedCable = useMemo(
    () =>
      outputDevices.find((n) => /cable input|vb-audio|virtual cable/i.test(n)) || '',
    [outputDevices],
  );

  const [outputDevice, setOutputDevice] = useState(
    () => config.output_device || detectedCable || '',
  );
  const [monitorDevice, setMonitorDevice] = useState(
    () => config.monitor_device || '',
  );
  const [inputDevice, setInputDevice] = useState(
    () => config.input_device || '',
  );

  if (!open) return null;

  const handleFinish = async () => {
    await onComplete({
      output_device: outputDevice,
      monitor_device: monitorDevice,
      input_device: inputDevice,
      onboarding_done: true,
    });
  };

  return (
    <div className="confirm-backdrop" role="dialog" aria-modal="true" aria-labelledby="onboarding-title">
      <div className="onboarding-modal">
        <div className="row" style={{ gap: 10 }}>
          <span className="brand-mark" aria-hidden="true">
            <IconSpark size={15} />
          </span>
          <div>
            <h2 id="onboarding-title" className="confirm-title">
              Bem-vindo ao Discord AI Mic
            </h2>
            <p style={{ fontSize: 12, color: 'var(--muted)' }}>
              Configure seus dispositivos de áudio em segundos para falar no Discord.
            </p>
          </div>
        </div>

        <div className={`inline-note ${detectedCable ? 'success' : 'warning'}`}>
          {detectedCable ? (
            <>
              <IconCheck size={13} style={{ verticalAlign: 'middle', marginRight: 6 }} />
              <strong>VB-Cable detectado:</strong> {detectedCable}
            </>
          ) : (
            <>
              <strong>VB-Cable não detectado.</strong> Instale o VB-Audio Virtual Cable e
              selecione <em>CABLE Input</em> como saída virtual para o Discord ouvir sua voz IA.
            </>
          )}
        </div>

        <div className="field">
          <span className="field-label">Saída Virtual (VB-Cable para o Discord)</span>
          <select
            className="select"
            value={outputDevice}
            onChange={(e) => setOutputDevice(e.target.value)}
          >
            <option value="">Padrão do sistema</option>
            {outputDevices.map((d) => (
              <option key={`ob-out-${d}`} value={d}>
                {d}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <span className="field-label">Monitor (seu fone para ouvir retorno)</span>
          <select
            className="select"
            value={monitorDevice}
            onChange={(e) => setMonitorDevice(e.target.value)}
          >
            <option value="">Padrão do sistema</option>
            {outputDevices.map((d) => (
              <option key={`ob-mon-${d}`} value={d}>
                {d}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <span className="field-label">
            <span className="row" style={{ gap: 5 }}>
              <IconMic size={13} />
              <span>Microfone para Ditado (STT)</span>
            </span>
          </span>
          <select
            className="select"
            value={inputDevice}
            onChange={(e) => setInputDevice(e.target.value)}
          >
            <option value="">Padrão do sistema</option>
            {inputDevices.map((d) => (
              <option key={`ob-in-${d}`} value={d}>
                {d}
              </option>
            ))}
          </select>
        </div>

        <div className="confirm-actions">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void onSkip()}
          >
            Pular por agora
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => void handleFinish()}
          >
            <IconCheck size={14} />
            <span>Concluir</span>
          </button>
        </div>
      </div>
    </div>
  );
};
