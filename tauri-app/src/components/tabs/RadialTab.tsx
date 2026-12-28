import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toggleRadial } from '../../lib/tauri';
import type {
  AppConfig,
  ConfirmOptions,
  RadialItemConfig,
  SoundItem,
} from '../../lib/types';
import {
  IconClose,
  IconPlay,
  IconPlus,
  IconRadial,
  IconRefresh,
  IconSearch,
  IconTrash,
} from '../Icons';

interface RadialTabProps {
  config: AppConfig;
  sounds: SoundItem[];
  onPatchConfig: (patch: Partial<AppConfig>) => Promise<void>;
  onPlaySound: (sound: SoundItem) => Promise<void>;
  onSpeakPhrase: (text: string) => Promise<void>;
  onRequestConfirm: (opts: ConfirmOptions) => void;
  onToast: (message: string, kind?: 'info' | 'success' | 'error') => void;
}

type LibraryFilter = 'all' | 'sounds' | 'phrases';

type DragPayload =
  | {
      source: 'library';
      item: RadialItemConfig;
      displayLabel: string;
    }
  | {
      source: 'slot';
      fromIdx: number;
      item: RadialItemConfig;
      displayLabel: string;
    };

type ActiveDrag = DragPayload & {
  x: number;
  y: number;
};

const DIRECTIONS = [
  'Topo',
  'Nordeste',
  'Direita',
  'Sudeste',
  'Baixo',
  'Sudoeste',
  'Esquerda',
  'Noroeste',
];

const VIEWBOX_SIZE = 340;
const CX = VIEWBOX_SIZE / 2;
const CY = VIEWBOX_SIZE / 2;
const INNER_R = 54;
const OUTER_R = 156;
const SLICE_ANGLE = 360 / 8;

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

function truncateLabel(text: string, max = 12): string {
  if (text.length <= max) return text;
  return `${text.slice(0, max - 1)}…`;
}

function buildEffectiveSlots(
  config: AppConfig,
  sounds: SoundItem[],
): RadialItemConfig[] {
  if (Array.isArray(config.radial_items) && config.radial_items.length > 0) {
    const list: RadialItemConfig[] = config.radial_items.slice(0, 8).map((item) => {
      if (item.kind === 'sound' || item.kind === 'phrase') {
        return {
          kind: item.kind,
          sound_name: item.sound_name,
          phrase: item.phrase,
          label: item.label,
        };
      }
      return { kind: 'empty' };
    });
    while (list.length < 8) list.push({ kind: 'empty' });
    return list;
  }

  // Auto-default fallback mirroring RadialOverlay
  const auto: RadialItemConfig[] = [];
  for (const s of sounds.slice(0, 4)) {
    auto.push({ kind: 'sound', sound_name: s.name });
  }
  for (const p of config.quick_phrases || []) {
    if (auto.length >= 8) break;
    auto.push({ kind: 'phrase', phrase: p });
  }
  while (auto.length < 8) auto.push({ kind: 'empty' });
  return auto;
}

function getSlotDisplayLabel(slot: RadialItemConfig): string {
  if (slot.kind === 'empty') return 'Vazio';
  if (slot.label && slot.label.trim()) return slot.label.trim();
  if (slot.kind === 'sound') return slot.sound_name || 'Som';
  return slot.phrase || 'Frase';
}

export const RadialTab: React.FC<RadialTabProps> = ({
  config,
  sounds,
  onPatchConfig,
  onPlaySound,
  onSpeakPhrase,
  onRequestConfirm,
  onToast,
}) => {
  const slots = useMemo(
    () => buildEffectiveSlots(config, sounds),
    [config.radial_items, config.quick_phrases, sounds],
  );
  const usingDefault = !Array.isArray(config.radial_items) || config.radial_items.length === 0;
  const phrases = config.quick_phrases || [];

  const [selectedIdx, setSelectedIdx] = useState<number>(0);
  const [filter, setFilter] = useState<LibraryFilter>('all');
  const [search, setSearch] = useState('');
  const [customPhrase, setCustomPhrase] = useState('');
  const [activeDrag, setActiveDrag] = useState<ActiveDrag | null>(null);
  const [hoverSlotIdx, setHoverSlotIdx] = useState<number | null>(null);
  const [hoverCenterTrash, setHoverCenterTrash] = useState(false);

  const svgRef = useRef<SVGSVGElement | null>(null);
  const pendingDragRef = useRef<{
    payload: DragPayload;
    startX: number;
    startY: number;
    started: boolean;
  } | null>(null);
  const slotsRef = useRef<RadialItemConfig[]>(slots);
  const hoverSlotRef = useRef<number | null>(null);
  const hoverTrashRef = useRef(false);

  useEffect(() => {
    slotsRef.current = slots;
  }, [slots]);

  const saveSlots = useCallback(
    async (next: RadialItemConfig[]) => {
      const padded = next.slice(0, 8);
      while (padded.length < 8) padded.push({ kind: 'empty' });
      await onPatchConfig({ radial_items: padded });
    },
    [onPatchConfig],
  );

  const hitTestWheel = useCallback((clientX: number, clientY: number, isSlotDrag: boolean) => {
    const svg = svgRef.current;
    if (!svg) return { slotIdx: null as number | null, centerTrash: false };
    const rect = svg.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) {
      return { slotIdx: null as number | null, centerTrash: false };
    }
    const sx = ((clientX - rect.left) / rect.width) * VIEWBOX_SIZE;
    const sy = ((clientY - rect.top) / rect.height) * VIEWBOX_SIZE;
    const dx = sx - CX;
    const dy = sy - CY;
    const dist = Math.hypot(dx, dy);

    if (dist < INNER_R && isSlotDrag) {
      return { slotIdx: null as number | null, centerTrash: true };
    }
    if (dist >= INNER_R && dist <= OUTER_R + 18) {
      const ang = ((Math.atan2(dy, dx) * 180) / Math.PI + 90 + 360) % 360;
      const shifted = (ang + SLICE_ANGLE / 2) % 360;
      const idx = Math.floor(shifted / SLICE_ANGLE) % 8;
      return { slotIdx: idx, centerTrash: false };
    }
    return { slotIdx: null as number | null, centerTrash: false };
  }, []);

  useEffect(() => {
    const onPointerMove = (e: PointerEvent) => {
      const pending = pendingDragRef.current;
      if (!pending) return;

      if (!pending.started) {
        const moveDist = Math.hypot(e.clientX - pending.startX, e.clientY - pending.startY);
        if (moveDist < 5) return;
        pending.started = true;
      }

      setActiveDrag({
        ...pending.payload,
        x: e.clientX,
        y: e.clientY,
      });

      const hit = hitTestWheel(e.clientX, e.clientY, pending.payload.source === 'slot');
      hoverSlotRef.current = hit.slotIdx;
      hoverTrashRef.current = hit.centerTrash;
      setHoverSlotIdx(hit.slotIdx);
      setHoverCenterTrash(hit.centerTrash);
    };

    const onPointerUp = () => {
      const pending = pendingDragRef.current;
      pendingDragRef.current = null;

      if (!pending) return;

      if (pending.started) {
        const targetSlot = hoverSlotRef.current;
        const dropTrash = hoverTrashRef.current;
        const currentSlots = [...slotsRef.current];

        if (targetSlot !== null) {
          if (pending.payload.source === 'library') {
            currentSlots[targetSlot] = pending.payload.item;
            setSelectedIdx(targetSlot);
            void saveSlots(currentSlots);
            onToast(
              `"${pending.payload.displayLabel}" adicionado no Slot #${targetSlot + 1} (${DIRECTIONS[targetSlot]}).`,
              'success',
            );
          } else if (pending.payload.fromIdx !== targetSlot) {
            const from = pending.payload.fromIdx;
            const tmp = currentSlots[from];
            currentSlots[from] = currentSlots[targetSlot];
            currentSlots[targetSlot] = tmp;
            setSelectedIdx(targetSlot);
            void saveSlots(currentSlots);
            onToast(
              `Slot #${from + 1} trocado com Slot #${targetSlot + 1}.`,
              'info',
            );
          }
        } else if (dropTrash && pending.payload.source === 'slot') {
          const from = pending.payload.fromIdx;
          currentSlots[from] = { kind: 'empty' };
          void saveSlots(currentSlots);
          onToast(`Slot #${from + 1} (${DIRECTIONS[from]}) removido.`, 'info');
        }
      } else if (pending.payload.source === 'slot') {
        setSelectedIdx(pending.payload.fromIdx);
      }

      hoverSlotRef.current = null;
      hoverTrashRef.current = false;
      setHoverSlotIdx(null);
      setHoverCenterTrash(false);
      setActiveDrag(null);
    };

    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerUp);
    window.addEventListener('pointercancel', onPointerUp);
    return () => {
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
      window.removeEventListener('pointercancel', onPointerUp);
    };
  }, [hitTestWheel, onToast, saveSlots]);

  const startPointerDrag = (e: React.PointerEvent, payload: DragPayload) => {
    if (e.button !== 0) return;
    pendingDragRef.current = {
      payload,
      startX: e.clientX,
      startY: e.clientY,
      started: false,
    };
  };

  const handleAddToNextEmpty = async (item: RadialItemConfig, label: string) => {
    const emptyIdx = slots.findIndex((s) => s.kind === 'empty');
    if (emptyIdx === -1) {
      onToast('Todos os 8 espaços estão ocupados. Arraste para substituir um slot.', 'error');
      return;
    }
    const next = [...slots];
    next[emptyIdx] = item;
    setSelectedIdx(emptyIdx);
    await saveSlots(next);
    onToast(`"${label}" adicionado no Slot #${emptyIdx + 1} (${DIRECTIONS[emptyIdx]}).`, 'success');
  };

  const handleAddCustomPhrase = async () => {
    const text = customPhrase.trim();
    if (!text) return;
    await handleAddToNextEmpty({ kind: 'phrase', phrase: text }, text);
    setCustomPhrase('');
  };

  const handleClearSlot = (idx: number) => {
    const slot = slots[idx];
    if (!slot || slot.kind === 'empty') return;
    onRequestConfirm({
      title: `Limpar Slot #${idx + 1}`,
      message: `Remover "${getSlotDisplayLabel(slot)}" do Slot #${idx + 1} (${DIRECTIONS[idx]})?`,
      confirmLabel: 'Remover',
      danger: true,
      onConfirm: async () => {
        const next = [...slots];
        next[idx] = { kind: 'empty' };
        await saveSlots(next);
        onToast(`Slot #${idx + 1} limpo.`, 'info');
      },
    });
  };

  const handleResetDefault = () => {
    onRequestConfirm({
      title: 'Restaurar roda padrão',
      message:
        'Voltar ao preenchimento automático (primeiros 4 sons + frases rápidas)? Sua organização personalizada será apagada.',
      confirmLabel: 'Restaurar',
      danger: true,
      onConfirm: async () => {
        await onPatchConfig({ radial_items: [] });
        onToast('Menu Radial restaurado para o padrão automático.', 'info');
      },
    });
  };

  const handlePreviewSlot = async (slot: RadialItemConfig) => {
    if (slot.kind === 'sound' && slot.sound_name) {
      const match = sounds.find(
        (s) =>
          s.name === slot.sound_name ||
          s.filename === slot.sound_name ||
          s.id === slot.sound_name,
      );
      if (match) {
        await onPlaySound(match);
      } else {
        onToast('Som não encontrado no Soundboard.', 'error');
      }
    } else if (slot.kind === 'phrase' && slot.phrase) {
      await onSpeakPhrase(slot.phrase);
    }
  };

  const libraryItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list: {
      key: string;
      kind: 'sound' | 'phrase';
      label: string;
      item: RadialItemConfig;
      sound?: SoundItem;
    }[] = [];

    if (filter === 'all' || filter === 'sounds') {
      for (const s of sounds) {
        if (q && !s.name.toLowerCase().includes(q)) continue;
        list.push({
          key: `snd-${s.id || s.path || s.name}`,
          kind: 'sound',
          label: s.name,
          item: { kind: 'sound', sound_name: s.name },
          sound: s,
        });
      }
    }

    if (filter === 'all' || filter === 'phrases') {
      phrases.forEach((p, i) => {
        if (q && !p.toLowerCase().includes(q)) return;
        list.push({
          key: `phr-${i}-${p}`,
          kind: 'phrase',
          label: p,
          item: { kind: 'phrase', phrase: p },
        });
      });
    }

    return list;
  }, [filter, phrases, search, sounds]);

  const selectedSlot = slots[selectedIdx];
  const isDraggingSlot = activeDrag?.source === 'slot';
  const showCenterTrash = Boolean(isDraggingSlot && hoverCenterTrash);

  const centerTopText = showCenterTrash
    ? 'Soltar p/ remover'
    : hoverSlotIdx !== null
      ? `Soltar em #${hoverSlotIdx + 1}`
      : activeDrag
        ? isDraggingSlot
          ? 'Trocar ou remover'
          : 'Arraste p/ fatia'
        : `Slot #${selectedIdx + 1}`;

  const centerBottomText = showCenterTrash
    ? 'Limpar espaço'
    : hoverSlotIdx !== null
      ? DIRECTIONS[hoverSlotIdx]
      : activeDrag
        ? isDraggingSlot
          ? 'Centro remove'
          : 'Qualquer espaço'
        : DIRECTIONS[selectedIdx];

  return (
    <section className="tab-panel">
      <div className="page-header">
        <div>
          <h1 className="page-title">Menu Radial</h1>
          <p className="page-subtitle">
            Arraste sons ou frases direto para a fatia desejada. Arraste entre fatias para trocar de lugar ou solte no centro para remover.
          </p>
        </div>
        <div className="row">
          {usingDefault && <span className="badge">Padrão automático</span>}
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void toggleRadial()}
          >
            <IconRadial size={14} />
            <span>Testar Roda</span>
          </button>
          <button
            type="button"
            className="btn btn-danger btn-sm"
            onClick={handleResetDefault}
          >
            <IconRefresh size={13} />
            <span>Restaurar padrão</span>
          </button>
        </div>
      </div>

      <div className="radial-manager-grid">
        {/* Left: Interactive Drag & Drop Wheel */}
        <div className="card" style={{ alignItems: 'center', justifyContent: 'space-between', gap: 14 }}>
          <svg
            ref={svgRef}
            className="radial-preview-svg"
            viewBox={`0 0 ${VIEWBOX_SIZE} ${VIEWBOX_SIZE}`}
            aria-label="Roda radial interativa (solte itens aqui)"
            style={{ touchAction: 'none', userSelect: 'none' }}
          >
            {slots.map((slot, i) => {
              const start = i * SLICE_ANGLE - SLICE_ANGLE / 2 + 1.6;
              const end = (i + 1) * SLICE_ANGLE - SLICE_ANGLE / 2 - 1.6;
              const mid = (start + end) / 2;
              const pos = polarToCartesian(CX, CY, (INNER_R + OUTER_R) / 2 + 2, mid);
              const isDropTarget = hoverSlotIdx === i && activeDrag !== null;
              const isSelected = selectedIdx === i && !activeDrag;
              const isBeingDragged =
                activeDrag?.source === 'slot' && activeDrag.fromIdx === i;

              return (
                <g
                  key={i}
                  className={isDropTarget ? 'radial-slice-drop-target' : undefined}
                  style={{
                    cursor: slot.kind !== 'empty' ? 'grab' : 'pointer',
                    opacity: isBeingDragged ? 0.35 : 1,
                    transition: 'opacity 140ms ease',
                  }}
                  onPointerDown={(e) => {
                    if (slot.kind === 'empty') {
                      setSelectedIdx(i);
                      return;
                    }
                    startPointerDrag(e, {
                      source: 'slot',
                      fromIdx: i,
                      item: slot,
                      displayLabel: getSlotDisplayLabel(slot),
                    });
                  }}
                >
                  <path
                    d={donutSlicePath(CX, CY, INNER_R, OUTER_R, start, end)}
                    fill={
                      isDropTarget
                        ? 'var(--accent)'
                        : isSelected
                          ? 'var(--accent-soft)'
                          : slot.kind === 'empty'
                            ? 'var(--surface-alt)'
                            : 'var(--hover)'
                    }
                    stroke={
                      isDropTarget
                        ? '#FFFFFF'
                        : isSelected
                          ? 'var(--accent)'
                          : 'var(--border)'
                    }
                    strokeWidth={isDropTarget ? '2.5' : isSelected ? '2' : '1.2'}
                    opacity={slot.kind === 'empty' && !isDropTarget && !isSelected ? 0.58 : 1}
                    style={{ transition: 'fill 140ms ease, stroke 140ms ease' }}
                  />
                  <text
                    x={pos.x}
                    y={pos.y - 12}
                    textAnchor="middle"
                    dominantBaseline="middle"
                    fill={isDropTarget ? '#FFFFFF' : 'var(--accent-text)'}
                    fontSize="9"
                    fontWeight="700"
                    style={{ pointerEvents: 'none' }}
                  >
                    #{i + 1} · {slot.kind === 'sound' ? 'SOM' : slot.kind === 'phrase' ? 'FRASE' : 'LIVRE'}
                  </text>
                  <text
                    x={pos.x}
                    y={pos.y + 4}
                    textAnchor="middle"
                    dominantBaseline="middle"
                    fill={
                      isDropTarget
                        ? '#FFFFFF'
                        : slot.kind === 'empty'
                          ? 'var(--muted)'
                          : 'var(--text)'
                    }
                    fontSize="10.5"
                    fontWeight="600"
                    style={{ pointerEvents: 'none' }}
                  >
                    {slot.kind === 'empty'
                      ? 'Solte aqui'
                      : truncateLabel(getSlotDisplayLabel(slot), 11)}
                  </text>
                </g>
              );
            })}

            {showCenterTrash && (
              <circle
                cx={CX}
                cy={CY}
                r={INNER_R - 4}
                className="radial-center-pulse"
                style={{ pointerEvents: 'none' }}
              />
            )}
            <circle
              cx={CX}
              cy={CY}
              r={INNER_R - 4}
              className={`radial-center-hub ${showCenterTrash ? 'is-close-active' : ''}`}
              fill="var(--surface)"
              stroke={isDraggingSlot ? 'var(--danger)' : 'var(--border)'}
              strokeWidth={isDraggingSlot ? '2' : '1.5'}
              strokeDasharray={isDraggingSlot && !showCenterTrash ? '4 3' : undefined}
            />
            <text
              x={CX}
              y={CY - 7}
              textAnchor="middle"
              dominantBaseline="middle"
              fill={showCenterTrash ? '#FFFFFF' : 'var(--text)'}
              fontSize="10.5"
              fontWeight="700"
              style={{ pointerEvents: 'none' }}
            >
              {centerTopText}
            </text>
            <text
              x={CX}
              y={CY + 10}
              textAnchor="middle"
              dominantBaseline="middle"
              fill={showCenterTrash ? 'rgba(255,255,255,0.88)' : 'var(--muted)'}
              fontSize="9.5"
              style={{ pointerEvents: 'none' }}
            >
              {centerBottomText}
            </text>
          </svg>

          <div className="radial-wheel-footer">
            <div style={{ minWidth: 0 }}>
              <div style={{ fontSize: 11, color: 'var(--muted)' }}>
                Slot #{selectedIdx + 1} · {DIRECTIONS[selectedIdx]}
              </div>
              <div
                style={{
                  fontSize: 13,
                  fontWeight: 600,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {selectedSlot ? getSlotDisplayLabel(selectedSlot) : 'Vazio'}
              </div>
            </div>
            <div className="row" style={{ gap: 6, flexShrink: 0 }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={!selectedSlot || selectedSlot.kind === 'empty'}
                onClick={() => selectedSlot && void handlePreviewSlot(selectedSlot)}
                title="Testar item"
              >
                <IconPlay size={12} />
                <span>Testar</span>
              </button>
              <button
                type="button"
                className="btn btn-danger btn-sm"
                disabled={!selectedSlot || selectedSlot.kind === 'empty'}
                onClick={() => handleClearSlot(selectedIdx)}
                title="Remover do slot"
              >
                <IconTrash size={13} />
                <span>Remover</span>
              </button>
            </div>
          </div>
        </div>

        {/* Right: Draggable Library (Sounds & Phrases) */}
        <div className="card" style={{ gap: 10 }}>
          <div className="row-between">
            <div className="card-title" style={{ marginBottom: 0 }}>
              Arrastar para a Roda
            </div>
            <div className="row" style={{ gap: 4 }}>
              {(
                [
                  { id: 'all', label: 'Todos' },
                  { id: 'sounds', label: `Sons (${sounds.length})` },
                  { id: 'phrases', label: `Frases (${phrases.length})` },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  className={`btn btn-sm ${
                    filter === tab.id ? 'btn-primary' : 'btn-secondary'
                  }`}
                  style={{ height: 28, padding: '0 10px', fontSize: 11.5 }}
                  onClick={() => setFilter(tab.id)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div style={{ position: 'relative' }}>
            <IconSearch
              size={14}
              style={{
                position: 'absolute',
                left: 10,
                top: '50%',
                transform: 'translateY(-50%)',
                color: 'var(--muted)',
                pointerEvents: 'none',
              }}
            />
            <input
              type="text"
              className="input"
              style={{ paddingLeft: 32, paddingRight: search ? 30 : undefined }}
              placeholder="Buscar som ou frase..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            {search && (
              <button
                type="button"
                className="btn btn-ghost btn-icon"
                style={{
                  position: 'absolute',
                  right: 4,
                  top: '50%',
                  transform: 'translateY(-50%)',
                  width: 24,
                  height: 24,
                }}
                onClick={() => setSearch('')}
                title="Limpar busca"
              >
                <IconClose size={12} />
              </button>
            )}
          </div>

          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              void handleAddCustomPhrase();
            }}
          >
            <input
              type="text"
              className="input flex-1"
              style={{ height: 34 }}
              placeholder="Ou digite uma frase personalizada..."
              value={customPhrase}
              onChange={(e) => setCustomPhrase(e.target.value)}
            />
            <button
              type="submit"
              className="btn btn-secondary btn-sm"
              style={{ height: 34 }}
              disabled={!customPhrase.trim()}
              title="Adicionar no próximo espaço vazio"
            >
              <IconPlus size={14} />
              <span>Adicionar</span>
            </button>
          </form>

          <div className="radial-drag-library">
            {libraryItems.length === 0 ? (
              <div
                style={{
                  padding: '22px 12px',
                  textAlign: 'center',
                  fontSize: 12.5,
                  color: 'var(--muted)',
                }}
              >
                Nenhum som ou frase encontrado.
              </div>
            ) : (
              libraryItems.map((entry) => {
                const isDraggingThis =
                  activeDrag?.source === 'library' &&
                  activeDrag.item.kind === entry.item.kind &&
                  activeDrag.displayLabel === entry.label;
                return (
                  <div
                    key={entry.key}
                    className={`radial-drag-chip ${isDraggingThis ? 'is-dragging' : ''}`}
                    onPointerDown={(e) => {
                      if ((e.target as HTMLElement).closest('button')) return;
                      startPointerDrag(e, {
                        source: 'library',
                        item: entry.item,
                        displayLabel: entry.label,
                      });
                    }}
                  >
                    <span className="radial-drag-grip" aria-hidden="true">
                      ⋮⋮
                    </span>
                    <span className={entry.kind === 'sound' ? 'badge' : 'badge success'}>
                      {entry.kind === 'sound' ? 'SOM' : 'FRASE'}
                    </span>
                    <span className="radial-slot-label">{entry.label}</span>
                    <div className="row" style={{ gap: 2, flexShrink: 0 }}>
                      <button
                        type="button"
                        className="btn btn-ghost btn-icon"
                        style={{ width: 26, height: 26 }}
                        onClick={() =>
                          entry.sound
                            ? void onPlaySound(entry.sound)
                            : void onSpeakPhrase(entry.label)
                        }
                        title="Testar"
                      >
                        <IconPlay size={12} />
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-icon"
                        style={{ width: 26, height: 26 }}
                        onClick={() => void handleAddToNextEmpty(entry.item, entry.label)}
                        title="Adicionar no próximo espaço vazio"
                      >
                        <IconPlus size={13} />
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>

      {/* Floating Drag Ghost */}
      {activeDrag && (
        <div
          className="radial-drag-ghost"
          style={{
            left: activeDrag.x + 14,
            top: activeDrag.y - 16,
          }}
        >
          <span
            className={
              activeDrag.item.kind === 'sound' ? 'badge' : 'badge success'
            }
          >
            {activeDrag.item.kind === 'sound' ? 'SOM' : 'FRASE'}
          </span>
          <span>{truncateLabel(activeDrag.displayLabel, 24)}</span>
        </div>
      )}
    </section>
  );
};
