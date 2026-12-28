import React, { useCallback, useEffect, useRef, useState } from 'react';
import { getConfig, getSounds, playSound, speakTts } from '../lib/api';
import { hideOverlay, isTauri, listenTauriEvent } from '../lib/tauri';
import type { AppConfig, SoundItem, ThemeId } from '../lib/types';
import { getActiveVoiceId } from './tabs/SpeakTab';

interface RadialSlot {
  label: string;
  sublabel: string;
  kind: 'sound' | 'phrase' | 'empty';
  sound?: SoundItem;
  phrase?: string;
}

interface RadialOpenedPayload {
  mode: 'cursor' | 'analog';
  inGame: boolean;
  autoMode: boolean;
}

interface AnalogDeltaPayload {
  dx: number;
  dy: number;
}

const STICK_GAIN = 0.65;
const STICK_MAX_R = 46;
const STICK_DEADZONE = 14;
const STICK_NEUTRAL_R = 9;
const VIEWBOX_SIZE = 440;

function polarToCartesian(cx: number, cy: number, r: number, angleDeg: number) {
  const rad = ((angleDeg - 90) * Math.PI) / 180;
  return {
    x: cx + r * Math.cos(rad),
    y: cy + r * Math.sin(rad),
  };
}

function donutSlicePath(
  cx: number,
  cy: number,
  innerR: number,
  outerR: number,
  startAngle: number,
  endAngle: number,
) {
  const outerStart = polarToCartesian(cx, cy, outerR, endAngle);
  const outerEnd = polarToCartesian(cx, cy, outerR, startAngle);
  const innerStart = polarToCartesian(cx, cy, innerR, endAngle);
  const innerEnd = polarToCartesian(cx, cy, innerR, startAngle);
  const largeArc = endAngle - startAngle <= 180 ? '0' : '1';
  return [
    `M ${outerStart.x} ${outerStart.y}`,
    `A ${outerR} ${outerR} 0 ${largeArc} 0 ${outerEnd.x} ${outerEnd.y}`,
    `L ${innerEnd.x} ${innerEnd.y}`,
    `A ${innerR} ${innerR} 0 ${largeArc} 1 ${innerStart.x} ${innerStart.y}`,
    'Z',
  ].join(' ');
}

function truncateLabel(text: string, max = 13): string {
  if (text.length <= max) return text;
  return `${text.slice(0, max - 1)}…`;
}

function confirmButtonHint(btn: string): string {
  switch (btn) {
    case 'right':
      return 'Botão dir. confirma';
    case 'middle':
      return 'Botão meio confirma';
    case 'enter':
      return 'Enter confirma';
    case 'space':
      return 'Espaço confirma';
    default:
      return 'Clique confirma';
  }
}

export const RadialOverlay: React.FC = () => {
  const [slots, setSlots] = useState<RadialSlot[]>([]);
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);
  const [stick, setStick] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [mode, setMode] = useState<'cursor' | 'analog'>('cursor');
  const [centerHovered, setCenterHovered] = useState(false);
  const [config, setConfig] = useState<AppConfig | null>(null);

  const svgRef = useRef<SVGSVGElement | null>(null);
  const stickRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const lastMouseRef = useRef<{ x: number; y: number } | null>(null);
  const selectedRef = useRef<number | null>(null);
  const slotsRef = useRef<RadialSlot[]>([]);
  const configRef = useRef<AppConfig | null>(null);
  const modeRef = useRef<'cursor' | 'analog'>('cursor');

  useEffect(() => {
    selectedRef.current = selectedIdx;
  }, [selectedIdx]);

  useEffect(() => {
    slotsRef.current = slots;
  }, [slots]);

  useEffect(() => {
    configRef.current = config;
  }, [config]);

  useEffect(() => {
    modeRef.current = mode;
  }, [mode]);

  const resetStick = useCallback(() => {
    stickRef.current = { x: 0, y: 0 };
    lastMouseRef.current = null;
    selectedRef.current = null;
    setStick({ x: 0, y: 0 });
    setSelectedIdx(null);
    setCenterHovered(false);
  }, []);

  const applyAnalogDelta = useCallback((dx: number, dy: number) => {
    if (dx === 0 && dy === 0) return;

    let nx = stickRef.current.x + dx * STICK_GAIN;
    let ny = stickRef.current.y + dy * STICK_GAIN;
    let r = Math.hypot(nx, ny);
    if (r > STICK_MAX_R && r > 1e-6) {
      const s = STICK_MAX_R / r;
      nx *= s;
      ny *= s;
      r = STICK_MAX_R;
    }
    stickRef.current = { x: nx, y: ny };
    setStick({ x: nx, y: ny });

    const count = slotsRef.current.length;
    if (r >= STICK_DEADZONE && count > 0) {
      const ang = ((Math.atan2(ny, nx) * 180) / Math.PI + 90 + 360) % 360;
      const sliceDeg = 360 / count;
      const shifted = (ang + sliceDeg / 2) % 360;
      const idx = Math.floor(shifted / sliceDeg) % count;
      if (idx !== selectedRef.current) {
        selectedRef.current = idx;
        setSelectedIdx(idx);
      }
    } else if (r < STICK_NEUTRAL_R && selectedRef.current !== null) {
      selectedRef.current = null;
      setSelectedIdx(null);
    }
  }, []);

  const loadData = useCallback(async () => {
    resetStick();
    try {
      const [cfg, sounds] = await Promise.all([
        getConfig(),
        getSounds().catch(() => [] as SoundItem[]),
      ]);
      setConfig(cfg);
      const theme: ThemeId = cfg.theme || 'dark';
      document.documentElement.setAttribute('data-theme', theme);

      if (!isTauri()) {
        const manualMode = cfg.radial_selection_mode === 'analog' ? 'analog' : 'cursor';
        modeRef.current = manualMode;
        setMode(manualMode);
      }

      const items: RadialSlot[] = [];
      if (Array.isArray(cfg.radial_items) && cfg.radial_items.length > 0) {
        for (const item of cfg.radial_items.slice(0, 8)) {
          if (item.kind === 'sound') {
            const target = (item.sound_name || '').trim();
            const match = sounds.find(
              (s) => s.name === target || s.filename === target || s.id === target,
            );
            if (match) {
              items.push({
                label: truncateLabel(item.label?.trim() || match.name),
                sublabel: 'Som',
                kind: 'sound',
                sound: match,
              });
            } else {
              items.push({
                label: truncateLabel(item.label?.trim() || target || 'Som removido'),
                sublabel: '—',
                kind: 'empty',
              });
            }
          } else if (item.kind === 'phrase') {
            const phrase = (item.phrase || '').trim();
            if (phrase) {
              items.push({
                label: truncateLabel(item.label?.trim() || phrase),
                sublabel: 'Frase',
                kind: 'phrase',
                phrase,
              });
            } else {
              items.push({ label: 'Vazio', sublabel: '—', kind: 'empty' });
            }
          } else {
            items.push({ label: 'Vazio', sublabel: '—', kind: 'empty' });
          }
        }
      } else {
        for (const s of sounds.slice(0, 4)) {
          items.push({
            label: truncateLabel(s.name),
            sublabel: 'Som',
            kind: 'sound',
            sound: s,
          });
        }
        const phrases = cfg.quick_phrases || [];
        for (const p of phrases) {
          if (items.length >= 8) break;
          items.push({
            label: truncateLabel(p),
            sublabel: 'Frase',
            kind: 'phrase',
            phrase: p,
          });
        }
      }
      while (items.length < 8) {
        items.push({ label: 'Vazio', sublabel: '—', kind: 'empty' });
      }
      setSlots(items);
    } catch {
      document.documentElement.setAttribute('data-theme', 'dark');
    }
  }, [resetStick]);

  const triggerSlot = useCallback(async (slot: RadialSlot) => {
    if (slot.kind === 'empty') {
      await hideOverlay('radial');
      return;
    }
    const cfg = configRef.current;
    try {
      if (slot.kind === 'sound' && slot.sound) {
        await playSound({
          id: slot.sound.id,
          name: slot.sound.name,
          path: slot.sound.path,
          output_device: cfg?.output_device,
          monitor_device: cfg?.monitor_device,
          play_monitor: cfg?.monitor_enabled,
          volume: cfg?.soundboard_volume,
        });
      } else if (slot.kind === 'phrase' && slot.phrase) {
        await speakTts({
          text: slot.phrase,
          provider: cfg?.engine,
          voice: cfg ? getActiveVoiceId(cfg) : undefined,
          output_device: cfg?.output_device,
          monitor_device: cfg?.monitor_device,
          play_monitor: cfg?.monitor_enabled,
          rate: cfg?.rate,
          pitch: cfg?.pitch,
          volume: cfg?.volume,
        });
      }
    } catch (err) {
      console.error('Radial trigger error:', err);
    } finally {
      await hideOverlay('radial');
    }
  }, []);

  const confirmSelected = useCallback(() => {
    const idx = selectedRef.current;
    const list = slotsRef.current;
    if (idx === null || idx < 0 || idx >= list.length) {
      void hideOverlay('radial');
      return;
    }
    void triggerSlot(list[idx]);
  }, [triggerSlot]);

  useEffect(() => {
    void loadData();

    const onFocus = () => {
      if (modeRef.current === 'cursor') {
        void loadData();
      }
    };

    const onKeyDown = (e: KeyboardEvent) => {
      const confirmBtn = (configRef.current?.radial_confirm_button || 'left').toLowerCase();
      if (e.key === 'Escape') {
        e.preventDefault();
        void hideOverlay('radial');
        return;
      }
      if (confirmBtn === 'enter' && e.key === 'Enter') {
        e.preventDefault();
        confirmSelected();
        return;
      }
      if (confirmBtn === 'space' && (e.code === 'Space' || e.key === ' ')) {
        e.preventDefault();
        confirmSelected();
      }
    };

    window.addEventListener('focus', onFocus);
    window.addEventListener('keydown', onKeyDown);

    const cleanups: (() => void)[] = [];
    void listenTauriEvent<RadialOpenedPayload>('radial:opened', (payload) => {
      const nextMode: 'cursor' | 'analog' =
        payload?.mode === 'analog' ? 'analog' : 'cursor';
      modeRef.current = nextMode;
      setMode(nextMode);
      resetStick();
      void loadData();
    }).then((fn) => cleanups.push(fn));

    void listenTauriEvent<AnalogDeltaPayload>('radial:analog-delta', (payload) => {
      if (modeRef.current !== 'analog') return;
      applyAnalogDelta(Number(payload?.dx || 0), Number(payload?.dy || 0));
    }).then((fn) => cleanups.push(fn));

    void listenTauriEvent('radial:analog-confirm', () => {
      confirmSelected();
    }).then((fn) => cleanups.push(fn));

    void listenTauriEvent('radial:analog-cancel', () => {
      void hideOverlay('radial');
    }).then((fn) => cleanups.push(fn));

    return () => {
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('keydown', onKeyDown);
      for (const fn of cleanups) fn();
    };
  }, [applyAnalogDelta, confirmSelected, loadData, resetStick]);

  const cx = VIEWBOX_SIZE / 2;
  const cy = VIEWBOX_SIZE / 2;
  const innerR = 68;
  const outerR = 198;
  const sliceAngle = 360 / 8;

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (modeRef.current === 'cursor') {
      const svg = svgRef.current;
      if (!svg) return;
      const rect = svg.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const sx = ((e.clientX - rect.left) / rect.width) * VIEWBOX_SIZE;
      const sy = ((e.clientY - rect.top) / rect.height) * VIEWBOX_SIZE;
      const dx = sx - cx;
      const dy = sy - cy;
      const dist = Math.hypot(dx, dy);

      setCenterHovered(dist < innerR);

      if (dist < innerR || dist > outerR + 18) {
        if (selectedRef.current !== null) {
          selectedRef.current = null;
          setSelectedIdx(null);
        }
        return;
      }

      const count = slotsRef.current.length;
      if (count > 0) {
        const ang = ((Math.atan2(dy, dx) * 180) / Math.PI + 90 + 360) % 360;
        const sliceDeg = 360 / count;
        const shifted = (ang + sliceDeg / 2) % 360;
        const idx = Math.floor(shifted / sliceDeg) % count;
        if (idx !== selectedRef.current) {
          selectedRef.current = idx;
          setSelectedIdx(idx);
        }
      }
      return;
    }

    // Browser preview fallback when running outside Tauri in analog mode
    if (!isTauri()) {
      if (lastMouseRef.current === null) {
        lastMouseRef.current = { x: e.clientX, y: e.clientY };
        return;
      }
      const dx = e.clientX - lastMouseRef.current.x;
      const dy = e.clientY - lastMouseRef.current.y;
      lastMouseRef.current = { x: e.clientX, y: e.clientY };
      applyAnalogDelta(dx, dy);
    }
  };

  const confirmBtn = (config?.radial_confirm_button || 'left').toLowerCase();

  const handleMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    const isConfirm =
      (confirmBtn === 'left' && e.button === 0) ||
      (confirmBtn === 'right' && e.button === 2) ||
      (confirmBtn === 'middle' && e.button === 1);

    if (isConfirm) {
      e.preventDefault();
      confirmSelected();
      return;
    }
    if (e.button === 2 && confirmBtn !== 'right') {
      e.preventDefault();
      void hideOverlay('radial');
    }
  };

  const activeSlot = selectedIdx !== null ? slots[selectedIdx] : null;
  const isAnalog = mode === 'analog';
  const isCenterActive = isAnalog ? selectedIdx === null : centerHovered;
  const puckX = cx + stick.x * 0.72;
  const puckY = cy + stick.y * 0.72;

  const hubTopText = activeSlot ? activeSlot.label : 'Fechar';
  const hubBottomText = activeSlot
    ? confirmButtonHint(confirmBtn)
    : isCenterActive
      ? isAnalog
        ? 'Clique / Esc fecha'
        : 'Clique para fechar'
      : 'Centro fecha';

  return (
    <div
      className="radial-overlay-root"
      style={{ background: 'transparent', border: 'none', boxShadow: 'none' }}
      onMouseMove={handleMouseMove}
      onMouseLeave={() => setCenterHovered(false)}
      onMouseDown={handleMouseDown}
      onContextMenu={(e) => e.preventDefault()}
    >
      <svg
        ref={svgRef}
        className="radial-svg"
        viewBox={`0 0 ${VIEWBOX_SIZE} ${VIEWBOX_SIZE}`}
        role="menu"
        aria-label="Roda radial de favoritos"
        style={{ background: 'transparent', overflow: 'visible' }}
      >
        {slots.map((slot, i) => {
          const start = i * sliceAngle - sliceAngle / 2 + 1.5;
          const end = (i + 1) * sliceAngle - sliceAngle / 2 - 1.5;
          const mid = (start + end) / 2;
          const textPos = polarToCartesian(cx, cy, (innerR + outerR) / 2 + 2, mid);
          const isActive = selectedIdx === i;
          return (
            <g key={i}>
              <path
                d={donutSlicePath(cx, cy, innerR, outerR, start, end)}
                className="radial-slice"
                fill={
                  isActive
                    ? 'var(--accent)'
                    : slot.kind === 'empty'
                      ? 'var(--surface)'
                      : 'var(--surface-alt)'
                }
                stroke="var(--border)"
                strokeWidth="1.5"
                opacity={slot.kind === 'empty' ? 0.62 : 0.96}
              />
              <text
                x={textPos.x}
                y={textPos.y - 4}
                textAnchor="middle"
                dominantBaseline="middle"
                fill={isActive ? '#FFFFFF' : 'var(--text)'}
                fontSize="12"
                fontWeight="600"
                style={{ pointerEvents: 'none' }}
              >
                {slot.label}
              </text>
              <text
                x={textPos.x}
                y={textPos.y + 12}
                textAnchor="middle"
                dominantBaseline="middle"
                fill={isActive ? 'rgba(255,255,255,0.85)' : 'var(--muted)'}
                fontSize="9.5"
                fontWeight="600"
                style={{ pointerEvents: 'none' }}
              >
                {slot.sublabel.toUpperCase()}
              </text>
            </g>
          );
        })}

        {/* Center hub — closes menu when clicked */}
        {isCenterActive && (
          <circle
            cx={cx}
            cy={cy}
            r={innerR - 4}
            className="radial-center-pulse"
            style={{ pointerEvents: 'none' }}
          />
        )}
        <circle
          cx={cx}
          cy={cy}
          r={innerR - 4}
          className={`radial-center-hub ${isCenterActive ? 'is-close-active' : ''}`}
          fill="var(--surface)"
          stroke="var(--border)"
          strokeWidth="2"
          style={{ cursor: 'pointer' }}
          onMouseDown={(e) => {
            e.stopPropagation();
            e.preventDefault();
            void hideOverlay('radial');
          }}
        />

        {/* Virtual Analog Stick Guide Ring & Puck (only in analog mode) */}
        {isAnalog && (
          <>
            <circle
              cx={cx}
              cy={cy}
              r={STICK_MAX_R * 0.72}
              fill="none"
              stroke={isCenterActive ? 'var(--danger)' : 'var(--border)'}
              strokeWidth="1"
              strokeDasharray="3 3"
              opacity={isCenterActive ? '0.65' : '0.7'}
              style={{ pointerEvents: 'none', transition: 'stroke 160ms ease, opacity 160ms ease' }}
            />
            <line
              x1={cx}
              y1={cy}
              x2={puckX}
              y2={puckY}
              stroke={isCenterActive ? 'var(--danger)' : activeSlot ? 'var(--accent-text)' : 'var(--muted)'}
              strokeWidth="2"
              strokeLinecap="round"
              opacity="0.82"
              style={{ pointerEvents: 'none', transition: 'stroke 160ms ease' }}
            />
            <circle
              cx={puckX}
              cy={puckY}
              r={6}
              fill={isCenterActive ? 'var(--danger)' : activeSlot ? 'var(--accent)' : 'var(--muted)'}
              stroke="#FFFFFF"
              strokeWidth="1.2"
              style={{ pointerEvents: 'none', transition: 'fill 160ms ease' }}
            />
          </>
        )}

        <text
          x={cx}
          y={isAnalog ? cy - 22 : cy - 7}
          textAnchor="middle"
          dominantBaseline="middle"
          fill={isCenterActive ? '#ffffff' : 'var(--text)'}
          fontSize="11.5"
          fontWeight="600"
          style={{ pointerEvents: 'none', transition: 'fill 160ms ease' }}
        >
          {hubTopText}
        </text>
        <text
          x={cx}
          y={isAnalog ? cy + 24 : cy + 12}
          textAnchor="middle"
          dominantBaseline="middle"
          fill={isCenterActive ? 'rgba(255, 255, 255, 0.88)' : 'var(--muted)'}
          fontSize="9.5"
          style={{ pointerEvents: 'none', transition: 'fill 160ms ease' }}
        >
          {hubBottomText}
        </text>
      </svg>
    </div>
  );
};
