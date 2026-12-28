import React, { useEffect, useState } from 'react';

interface HotkeyRecorderProps {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  disabled?: boolean;
  compact?: boolean;
}

const MODIFIER_KEYS = new Set(['Control', 'Shift', 'Alt', 'Meta', 'OS']);

function keyEventToToken(e: KeyboardEvent): string | null {
  const code = e.code || '';
  if (code.startsWith('Key') && code.length === 4) {
    return code.slice(3).toUpperCase();
  }
  if (code.startsWith('Digit') && code.length === 6) {
    return code.slice(5);
  }
  if (code.startsWith('Numpad')) {
    const rest = code.slice(6);
    if (rest.length === 1 && rest >= '0' && rest <= '9') return `Numpad${rest}`;
    if (rest === 'Add') return 'NumpadAdd';
    if (rest === 'Subtract') return 'NumpadSubtract';
    if (rest === 'Multiply') return 'NumpadMultiply';
    if (rest === 'Divide') return 'NumpadDivide';
    if (rest === 'Decimal') return 'NumpadDecimal';
    if (rest === 'Enter') return 'NumpadEnter';
  }
  if (/^F([1-9]|1[0-9]|2[0-4])$/.test(code)) {
    return code;
  }
  if (code === 'Space') return 'Space';
  if (code === 'Enter') return 'Enter';
  if (code === 'Tab') return 'Tab';
  if (code === 'Backspace') return 'Backspace';
  if (code === 'Delete') return 'Delete';
  if (code === 'Insert') return 'Insert';
  if (code === 'Home') return 'Home';
  if (code === 'End') return 'End';
  if (code === 'PageUp') return 'PageUp';
  if (code === 'PageDown') return 'PageDown';
  if (
    code === 'ArrowUp' ||
    code === 'ArrowDown' ||
    code === 'ArrowLeft' ||
    code === 'ArrowRight'
  ) {
    return code;
  }
  if (code === 'Minus') return '-';
  if (code === 'Equal') return '=';
  if (code === 'BracketLeft') return '[';
  if (code === 'BracketRight') return ']';
  if (code === 'Semicolon') return ';';
  if (code === 'Quote') return "'";
  if (code === 'Comma') return ',';
  if (code === 'Period') return '.';
  if (code === 'Slash') return '/';
  if (code === 'Backslash') return '\\';
  if (code === 'Backquote') return '`';

  if (e.key && e.key.length === 1) {
    return e.key.toUpperCase();
  }
  return null;
}

export const HotkeyRecorder: React.FC<HotkeyRecorderProps> = ({
  value,
  onChange,
  placeholder = 'Clique para definir',
  disabled = false,
  compact = false,
}) => {
  const [recording, setRecording] = useState(false);

  useEffect(() => {
    if (!recording) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();

      if (e.key === 'Escape') {
        setRecording(false);
        onChange('');
        return;
      }

      if (MODIFIER_KEYS.has(e.key)) {
        return;
      }

      const token = keyEventToToken(e);
      if (!token) return;

      const parts: string[] = [];
      if (e.ctrlKey) parts.push('Ctrl');
      if (e.altKey) parts.push('Alt');
      if (e.shiftKey) parts.push('Shift');
      if (e.metaKey) parts.push('Super');
      parts.push(token);

      setRecording(false);
      onChange(parts.join('+'));
    };

    const handleBlur = () => {
      setRecording(false);
    };

    window.addEventListener('keydown', handleKeyDown, true);
    window.addEventListener('blur', handleBlur);
    return () => {
      window.removeEventListener('keydown', handleKeyDown, true);
      window.removeEventListener('blur', handleBlur);
    };
  }, [recording, onChange]);

  const cleanVal = (value || '').trim();
  const isDisabledVal =
    !cleanVal || cleanVal.toLowerCase() === 'desativado';

  return (
    <div className={`hotkey-recorder-wrap ${compact ? 'compact' : ''}`}>
      <button
        type="button"
        disabled={disabled}
        className={`hotkey-recorder ${recording ? 'recording' : ''} ${
          isDisabledVal && !recording ? 'empty' : ''
        }`}
        onClick={() => setRecording((r) => !r)}
        title={
          recording
            ? 'Pressione a combinação desejada ou Esc para limpar'
            : 'Clique e pressione a tecla desejada (Esc limpa)'
        }
      >
        {recording
          ? 'Pressione... (Esc limpa)'
          : isDisabledVal
            ? placeholder
            : cleanVal}
      </button>
      {!compact && !isDisabledVal && !recording && (
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => onChange('')}
          disabled={disabled}
          title="Limpar atalho"
        >
          Limpar
        </button>
      )}
    </div>
  );
};
