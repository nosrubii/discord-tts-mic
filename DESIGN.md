# DESIGN.md — Discord AI Mic

Design system baseline captured and refined with [Impeccable](https://impeccable.style/).

## Mode & Platform

- **Mode:** Operate (utility desktop app for real-time TTS, soundboard, and voice cloning)
- **Platform:** Windows 11 native desktop app (Python Tkinter + Win32 DWM Acrylic + Per-Monitor DPI Awareness V2)
- **Primary language:** Brazilian Portuguese (`pt-BR`)

## Typography

Resolved dynamically in `themes.py` (`resolve_app_fonts`):
- Preferred: `Segoe UI Variable Display Semib` / `Segoe UI Variable Text` / `Segoe UI Variable Small Semibol`
- Fallbacks: `Bahnschrift` → `Segoe UI`
- Scale:
  - `heading`: 12pt display semibold
  - `title`: 11pt display semibold
  - `input`: 11pt regular
  - `regular_md`: 10pt regular
  - `semibold` / `regular`: 9pt
  - `semibold_sm` / `small` / `section`: 8pt

## Themes & WCAG AA Contrast (Verified >= 4.5:1)

All four themes (`dark`, `light`, `midnight`, `glass`) live in `themes.py` (`THEMES`).
Semantic tokens (`text`, `muted`, `accent`, `accent_fg`, `accent_text`, `danger`, `success`, `warning`) are tuned so every text/surface and button/foreground pair meets **WCAG AA >= 4.5:1**.

| Theme | `bg` | `surface` | `accent` | `accent_text` | `muted` | `danger` | `success` | `warning` |
|---|---|---|---|---|---|---|---|---|
| `dark` (Escuro) | `#141519` | `#1C1E24` | `#5B5BE6` | `#939BFF` | `#9BA3B8` | `#F87171` | `#22C55E` | `#F59E0B` |
| `light` (Claro) | `#F4F6FA` | `#FFFFFF` | `#4F46E5` | `#4338CA` | `#475569` | `#C81E45` | `#157A3D` | `#A14D05` |
| `midnight` (Midnight) | `#06080F` | `#0D111E` | `#6F4EF5` | `#A491FF` | `#8C9BC4` | `#F43F5E` | `#34D399` | `#FBBF24` |
| `glass` (Transparent) | Acrylic key | `#151923` | `#5B5BE6` | `#939BFF` | `#B4C0D4` | `#FB7185` | `#34D399` | `#FBBF24` |

Use `accent` for solid interactive fills paired with `accent_fg` (`#FFFFFF`), and `accent_text` for accent-colored text on `bg`, `surface`, or `accent_soft`.

## Iconography & Controls

- Icons are rendered in `icons.py` as 4x supersampled geometric RGBA sprites with LANCZOS antialiasing on a 24x24 virtual grid.
- Prefer explicit action labels (`Ver` / `Ocultar`, `Salvar`, `Cancelar`) over emoji glyphs on buttons.
- Form inputs (`tk.Entry`) use a subtle 1px border (`highlightbackground=t["border"]`) and accent focus ring (`highlightcolor=t["accent"]`).
