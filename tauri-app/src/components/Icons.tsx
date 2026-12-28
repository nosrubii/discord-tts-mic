import React from 'react';

interface IconProps extends React.SVGProps<SVGSVGElement> {
  size?: number;
}

const baseProps = (size: number, props: IconProps) => ({
  width: size,
  height: size,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.85,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
  ...props,
});

export const IconMic: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <rect x="9" y="2.5" width="6" height="11" rx="3" />
    <path d="M5 10.5a7 7 0 0 0 14 0" />
    <path d="M12 17.5V21.5" />
    <path d="M8.5 21.5h7" />
  </svg>
);

export const IconVolume: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M11 5L6 9H3v6h3l5 4V5z" />
    <path d="M15.5 8.5a5 5 0 0 1 0 7" />
    <path d="M18.5 5.5a9 9 0 0 1 0 13" />
  </svg>
);

export const IconZap: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
  </svg>
);

export const IconMusic: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M9 18V5l12-2v13" />
    <circle cx="6" cy="18" r="3" />
    <circle cx="18" cy="16" r="3" />
  </svg>
);

export const IconGrid: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <rect x="3" y="3" width="7" height="7" rx="1.5" />
    <rect x="14" y="3" width="7" height="7" rx="1.5" />
    <rect x="3" y="14" width="7" height="7" rx="1.5" />
    <rect x="14" y="14" width="7" height="7" rx="1.5" />
  </svg>
);

export const IconWave: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M3 12h2l2-6 3 12 3-14 3 10 2-4h3" />
  </svg>
);

export const IconBook: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
    <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
  </svg>
);

export const IconSettings: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.09a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.09a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
  </svg>
);

export const IconPlay: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <polygon points="6 4 20 12 6 20 6 4" fill="currentColor" stroke="none" />
  </svg>
);

export const IconStop: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none" />
  </svg>
);

export const IconPlus: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);

export const IconTrash: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M3 6h18" />
    <path d="M8 6V4h8v2" />
    <path d="M19 6l-1 14H6L5 6" />
    <path d="M10 11v6M14 11v6" />
  </svg>
);

export const IconUpload: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
    <polyline points="17 8 12 3 7 8" />
    <line x1="12" y1="3" x2="12" y2="15" />
  </svg>
);

export const IconRefresh: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <polyline points="23 4 23 10 17 10" />
    <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
  </svg>
);

export const IconSearch: React.FC<IconProps> = ({ size = 16, ...props }) => (
  <svg {...baseProps(size, props)}>
    <circle cx="11" cy="11" r="8" />
    <line x1="21" y1="21" x2="16.65" y2="16.65" />
  </svg>
);

export const IconMinimize: React.FC<IconProps> = ({ size = 14, ...props }) => (
  <svg {...baseProps(size, props)}>
    <line x1="5" y1="12" x2="19" y2="12" />
  </svg>
);

export const IconMaximize: React.FC<IconProps> = ({ size = 13, ...props }) => (
  <svg {...baseProps(size, props)}>
    <rect x="4" y="4" width="16" height="16" rx="2" />
  </svg>
);

export const IconClose: React.FC<IconProps> = ({ size = 14, ...props }) => (
  <svg {...baseProps(size, props)}>
    <line x1="6" y1="6" x2="18" y2="18" />
    <line x1="18" y1="6" x2="6" y2="18" />
  </svg>
);

export const IconRadial: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <circle cx="12" cy="12" r="9" />
    <circle cx="12" cy="12" r="3" />
    <line x1="12" y1="3" x2="12" y2="9" />
    <line x1="12" y1="15" x2="12" y2="21" />
    <line x1="3" y1="12" x2="9" y2="12" />
    <line x1="15" y1="12" x2="21" y2="12" />
  </svg>
);

export const IconCheck: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <polyline points="20 6 9 17 4 12" />
  </svg>
);

export const IconAlert: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <circle cx="12" cy="12" r="9" />
    <line x1="12" y1="8" x2="12" y2="12" />
    <line x1="12" y1="16" x2="12.01" y2="16" />
  </svg>
);

export const IconShield: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M12 2l8 4v6c0 5-3.4 9.7-8 11-4.6-1.3-8-6-8-11V6l8-4z" />
  </svg>
);

export const IconSpark: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" />
  </svg>
);

export const IconEdit: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <path d="M12 20h9" />
    <path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z" />
  </svg>
);

export const IconChevronDown: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <polyline points="6 9 12 15 18 9" />
  </svg>
);

export const IconChevronUp: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <polyline points="18 15 12 9 6 15" />
  </svg>
);

export const IconScissors: React.FC<IconProps> = ({ size = 15, ...props }) => (
  <svg {...baseProps(size, props)}>
    <circle cx="6" cy="6" r="3" />
    <circle cx="6" cy="18" r="3" />
    <line x1="20" y1="4" x2="8.12" y2="15.88" />
    <line x1="14.47" y1="14.48" x2="20" y2="20" />
    <line x1="8.12" y1="8.12" x2="12" y2="12" />
  </svg>
);
