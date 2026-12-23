import math
from typing import Dict, Tuple

from PIL import Image, ImageDraw, ImageTk


_ICON_CACHE: Dict[Tuple, ImageTk.PhotoImage] = {}


def _rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def clear_icon_cache() -> None:
    _ICON_CACHE.clear()


def get_icon(
    name: str,
    size: int = 16,
    accent: str = "#6366F1",
    fg: str = "#F3F4F6",
    muted: str = "#8B93A7",
    cutout: str = "#1C1E24",
    danger: str = "#EF4444",
) -> ImageTk.PhotoImage:
    """
    Render a crisp 4x supersampled Bold Geometric (Preset 3) icon with RGBA transparency.
    Coordinates are authored on a 24x24 virtual grid and scaled by 4x for LANCZOS antialiasing.
    """
    key = (name, size, accent.lower(), fg.lower(), muted.lower(), cutout.lower(), danger.lower())
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached

    scale = 4
    dim = size * scale
    img = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Coordinate helper from 24x24 design space -> supersampled pixels
    k = dim / 24.0

    def p(x: float, y: float) -> Tuple[float, float]:
        return (x * k, y * k)

    def rbox(x1: float, y1: float, x2: float, y2: float):
        return [x1 * k, y1 * k, x2 * k, y2 * k]

    def w(px: float) -> int:
        return max(1, int(round(px * k)))

    def circle(cx: float, cy: float, rad: float, fill):
        d.ellipse(rbox(cx - rad, cy - rad, cx + rad, cy + rad), fill=fill)

    def thick_arc(x1: float, y1: float, x2: float, y2: float, start_deg: float, end_deg: float, width_u: float, fill):
        """Draw a smooth anti-aliased arc with rounded endcaps."""
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        rx = (x2 - x1) / 2.0
        ry = (y2 - y1) / 2.0
        steps = 28
        pts = []
        for i in range(steps + 1):
            ang = math.radians(start_deg + (end_deg - start_deg) * (i / steps))
            pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
        rad = width_u / 2.0
        for i in range(len(pts) - 1):
            d.line([p(*pts[i]), p(*pts[i + 1])], fill=fill, width=w(width_u))
        for px, py in pts:
            circle(px, py, rad * 0.96, fill)

    def round_line(x1: float, y1: float, x2: float, y2: float, width_u: float, fill):
        d.line([p(x1, y1), p(x2, y2)], fill=fill, width=w(width_u))
        rad = width_u / 2.0
        circle(x1, y1, rad * 0.95, fill)
        circle(x2, y2, rad * 0.95, fill)

    c_acc = _rgba(accent)
    c_fg = _rgba(fg)
    c_mut = _rgba(muted)
    c_cut = _rgba(cutout)
    c_err = _rgba(danger)

    if name == "mic":
        # Solid rounded mic capsule + bold U-cradle & base
        d.rounded_rectangle(rbox(8.0, 2.0, 16.0, 14.0), radius=w(4.0), fill=c_acc)
        thick_arc(5.0, 4.0, 19.0, 18.0, 0, 180, 2.3, c_fg)
        round_line(12.0, 18.0, 12.0, 21.5, 2.3, c_fg)
        round_line(8.5, 21.5, 15.5, 21.5, 2.3, c_fg)

    elif name == "phrases":
        # Bold solid lightning bolt
        pts = [p(13.8, 1.8), p(4.2, 13.8), p(11.0, 13.8), p(9.8, 22.2), p(19.8, 10.0), p(12.8, 10.0)]
        d.polygon(pts, fill=c_acc)

    elif name == "sounds":
        # Bold stem + two solid rounded note heads
        round_line(9.2, 17.5, 9.2, 5.2, 2.2, c_fg)
        round_line(20.0, 15.5, 20.0, 3.2, 2.2, c_fg)
        round_line(9.2, 5.2, 20.0, 3.2, 2.6, c_fg)
        circle(6.8, 18.2, 3.3, c_acc)
        circle(17.6, 16.2, 3.3, c_acc)

    elif name == "history":
        # Solid circle with clean cutout clock hands
        circle(12.0, 12.0, 9.4, c_fg)
        round_line(12.0, 7.0, 12.0, 12.2, 2.3, c_cut)
        round_line(12.0, 12.2, 15.8, 14.3, 2.3, c_cut)

    elif name == "settings":
        # Two rounded tracks + two bold accent knobs
        d.rounded_rectangle(rbox(2.8, 5.8, 21.2, 8.4), radius=w(1.3), fill=c_mut)
        d.rounded_rectangle(rbox(2.8, 15.6, 21.2, 18.2), radius=w(1.3), fill=c_mut)
        circle(9.0, 7.1, 3.3, c_acc)
        circle(15.2, 16.9, 3.3, c_acc)

    elif name == "headphones":
        # Bold top headband + two solid earcups
        thick_arc(4.4, 4.5, 19.6, 19.5, 180, 360, 2.3, c_fg)
        d.rounded_rectangle(rbox(2.4, 12.0, 7.6, 19.8), radius=w(2.5), fill=c_acc)
        d.rounded_rectangle(rbox(16.4, 12.0, 21.6, 19.8), radius=w(2.5), fill=c_acc)

    elif name == "cut":
        # Bold interrupt bolt (clean, unmistakable)
        pts = [p(13.6, 2.0), p(4.6, 13.4), p(11.0, 13.4), p(9.8, 22.0), p(19.4, 10.4), p(12.8, 10.4)]
        d.polygon(pts, fill=c_acc)

    elif name == "speak":
        # Solid speaker body + rounded sound wave arc
        d.rounded_rectangle(rbox(3.5, 8.2, 9.2, 15.8), radius=w(1.6), fill=c_acc)
        d.polygon([p(7.5, 8.4), p(14.8, 3.8), p(14.8, 20.2), p(7.5, 15.6)], fill=c_acc)
        thick_arc(12.5, 7.2, 20.8, 16.8, -48, 48, 2.3, c_fg)

    elif name == "stop":
        # Solid rounded square
        d.rounded_rectangle(rbox(4.6, 4.6, 19.4, 19.4), radius=w(4.2), fill=c_err)

    elif name == "pin":
        # Bold pin head + rounded stem
        circle(12.0, 8.2, 5.0, c_acc)
        d.rounded_rectangle(rbox(10.6, 12.0, 13.4, 21.2), radius=w(1.4), fill=c_fg)

    elif name == "compact":
        # Solid rounded window + bottom bar cutout
        d.rounded_rectangle(rbox(2.6, 4.4, 21.4, 19.6), radius=w(4.0), fill=c_fg)
        d.rounded_rectangle(rbox(5.2, 10.6, 18.8, 17.0), radius=w(2.0), fill=c_cut)

    elif name == "expand":
        # Solid rounded window + top & bottom cutout
        d.rounded_rectangle(rbox(2.6, 4.4, 21.4, 19.6), radius=w(4.0), fill=c_acc)
        d.rounded_rectangle(rbox(5.4, 7.2, 18.6, 16.8), radius=w(2.0), fill=c_cut)
        round_line(9.5, 12.0, 14.5, 12.0, 2.2, c_acc)
        round_line(12.0, 9.5, 12.0, 14.5, 2.2, c_acc)

    elif name == "edit":
        # Bold angled pencil
        d.polygon([p(16.0, 3.2), p(20.8, 8.0), p(9.5, 19.3), p(4.7, 14.5)], fill=c_acc)
        d.polygon([p(4.7, 14.5), p(9.5, 19.3), p(3.5, 20.5)], fill=c_fg)

    elif name == "theme_dark":
        # Bold crescent moon
        circle(12.2, 12.2, 8.2, c_acc)
        circle(16.0, 8.4, 7.2, c_cut)

    elif name == "theme_light":
        # Bold sun + rays
        circle(12.0, 12.0, 4.8, c_acc)
        for deg in range(0, 360, 45):
            ang = math.radians(deg)
            round_line(
                12.0 + 7.2 * math.cos(ang),
                12.0 + 7.2 * math.sin(ang),
                12.0 + 9.4 * math.cos(ang),
                12.0 + 9.4 * math.sin(ang),
                2.0,
                c_acc,
            )

    elif name == "theme_midnight":
        # Bold crescent moon + bright sparkle star
        circle(11.2, 12.8, 7.6, c_acc)
        circle(14.8, 9.2, 6.6, c_cut)
        # 4-point star top-right
        d.polygon([p(18.5, 2.5), p(19.6, 5.4), p(22.5, 6.5), p(19.6, 7.6), p(18.5, 10.5), p(17.4, 7.6), p(14.5, 6.5), p(17.4, 5.4)], fill=c_fg)

    elif name == "theme_glass":
        # Frosted glass diamond / rounded layered panes
        d.rounded_rectangle(rbox(3.5, 3.5, 15.5, 15.5), radius=w(3.5), fill=c_acc)
        d.rounded_rectangle(rbox(8.5, 8.5, 20.5, 20.5), radius=w(3.5), fill=c_cut, outline=c_fg, width=w(2.1))
        circle(18.2, 5.8, 1.8, c_fg)

    elif name == "key":
        # Bold key ring + notched shaft
        circle(7.8, 12.0, 5.0, c_acc)
        circle(7.8, 12.0, 2.2, c_cut)
        d.rounded_rectangle(rbox(11.5, 10.6, 21.5, 13.4), radius=w(1.3), fill=c_fg)
        d.rounded_rectangle(rbox(17.5, 12.5, 20.0, 16.5), radius=w(1.0), fill=c_fg)

    elif name == "help":
        # Solid circle with clean ? glyph
        circle(12.0, 12.0, 9.4, c_fg)
        thick_arc(9.0, 6.2, 15.0, 11.8, 190, 390, 2.1, c_cut)
        round_line(12.0, 12.0, 12.0, 13.8, 2.1, c_cut)
        circle(12.0, 17.0, 1.35, c_cut)

    elif name == "folder":
        # Bold rounded folder
        d.rounded_rectangle(rbox(2.5, 5.0, 11.5, 10.0), radius=w(2.2), fill=c_acc)
        d.rounded_rectangle(rbox(2.5, 7.6, 21.5, 19.6), radius=w(3.0), fill=c_fg)

    elif name == "refresh":
        thick_arc(4.5, 4.5, 19.5, 19.5, 35, 315, 2.4, c_fg)
        d.polygon([p(19.8, 4.2), p(20.2, 10.5), p(14.2, 8.6)], fill=c_acc)

    elif name == "plus":
        round_line(12.0, 5.0, 12.0, 19.0, 2.8, c_acc)
        round_line(5.0, 12.0, 19.0, 12.0, 2.8, c_acc)

    elif name == "trash":
        d.rounded_rectangle(rbox(5.0, 5.2, 19.0, 7.6), radius=w(1.2), fill=c_fg)
        d.rounded_rectangle(rbox(9.0, 3.0, 15.0, 5.8), radius=w(1.2), fill=c_fg)
        d.rounded_rectangle(rbox(6.5, 8.4, 17.5, 20.5), radius=w(2.4), fill=c_mut)

    elif name == "min":
        round_line(5.5, 12.5, 18.5, 12.5, 2.2, c_fg)

    elif name == "max":
        d.rounded_rectangle(rbox(5.2, 5.2, 18.8, 18.8), radius=w(2.8), outline=c_fg, width=w(2.1))

    elif name == "restore":
        d.rounded_rectangle(rbox(7.8, 4.5, 19.2, 15.9), radius=w(2.4), outline=c_fg, width=w(1.9))
        d.rounded_rectangle(rbox(4.8, 8.1, 16.2, 19.5), radius=w(2.4), fill=c_cut, outline=c_fg, width=w(2.0))

    elif name == "close":
        round_line(6.2, 6.2, 17.8, 17.8, 2.3, c_fg)
        round_line(17.8, 6.2, 6.2, 17.8, 2.3, c_fg)

    elif name == "warn":
        d.polygon([p(12.0, 2.8), p(21.6, 19.6), p(2.4, 19.6)], fill=c_acc)
        round_line(12.0, 9.2, 12.0, 13.6, 2.2, c_cut)
        circle(12.0, 16.8, 1.3, c_cut)

    elif name == "sing":
        # Bold beamed double eighth-note glyph
        d.polygon([p(8.2, 5.2), p(20.0, 3.2), p(20.0, 6.2), p(8.2, 8.2)], fill=c_acc)
        d.rounded_rectangle(rbox(8.2, 6.2, 10.6, 17.5), radius=w(1.0), fill=c_fg)
        d.rounded_rectangle(rbox(17.6, 4.2, 20.0, 15.8), radius=w(1.0), fill=c_fg)
        circle(7.4, 17.6, 3.1, c_acc)
        circle(16.8, 15.8, 3.1, c_acc)

    elif name == "upload":
        # Bold upward arrow + rounded tray
        d.polygon([p(12.0, 3.2), p(17.5, 9.5), p(6.5, 9.5)], fill=c_acc)
        d.rounded_rectangle(rbox(10.5, 8.5, 13.5, 15.5), radius=w(1.2), fill=c_acc)
        d.rounded_rectangle(rbox(4.2, 16.8, 19.8, 20.0), radius=w(1.4), fill=c_fg)

    else:
        circle(12.0, 12.0, 7.0, c_acc)

    img = img.resize((size, size), Image.Resampling.LANCZOS)
    photo = ImageTk.PhotoImage(img)
    _ICON_CACHE[key] = photo
    return photo


def render_app_icon(
    size: int = 256,
    accent: str = "#6366F1",
    fg: str = "#F3F4F6",
    bg: str = "#1E2238",
    border: str = "#383F66",
) -> Image.Image:
    """Render a crisp 4x supersampled rounded-square app icon matching the titlebar logo badge."""
    scale = 4
    dim = size * scale
    img = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    k = dim / 24.0

    def p(x: float, y: float) -> Tuple[float, float]:
        return (x * k, y * k)

    def rbox(x1: float, y1: float, x2: float, y2: float):
        return [x1 * k, y1 * k, x2 * k, y2 * k]

    def w(px: float) -> int:
        return max(1, int(round(px * k)))

    def circle(cx: float, cy: float, rad: float, fill):
        d.ellipse(rbox(cx - rad, cy - rad, cx + rad, cy + rad), fill=fill)

    def thick_arc(x1: float, y1: float, x2: float, y2: float, start_deg: float, end_deg: float, width_u: float, fill):
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        rx = (x2 - x1) / 2.0
        ry = (y2 - y1) / 2.0
        steps = 36
        pts = []
        for i in range(steps + 1):
            ang = math.radians(start_deg + (end_deg - start_deg) * (i / steps))
            pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
        rad = width_u / 2.0
        for i in range(len(pts) - 1):
            d.line([p(*pts[i]), p(*pts[i + 1])], fill=fill, width=w(width_u))
        for px, py in pts:
            circle(px, py, rad * 0.96, fill)

    def round_line(x1: float, y1: float, x2: float, y2: float, width_u: float, fill):
        d.line([p(x1, y1), p(x2, y2)], fill=fill, width=w(width_u))
        rad = width_u / 2.0
        circle(x1, y1, rad * 0.95, fill)
        circle(x2, y2, rad * 0.95, fill)

    c_bg = _rgba(bg)
    c_border = _rgba(border)
    c_acc = _rgba(accent)
    c_fg = _rgba(fg)

    # Rounded badge background (fills 22x22 inside 24x24 grid for crisp taskbar proportions)
    d.rounded_rectangle(rbox(1.0, 1.0, 23.0, 23.0), radius=w(6.0), fill=c_bg, outline=c_border, width=w(0.9))

    # Centered bold geometric mic glyph (scaled inside badge)
    # Virtual mic coordinates mapped cleanly into [4.8..19.2]
    ms = 0.68
    ox = 12.0 * (1.0 - ms)
    oy = 12.0 * (1.0 - ms)

    def mp(x: float, y: float) -> Tuple[float, float]:
        return (ox + x * ms, oy + y * ms)

    def mrbox(x1: float, y1: float, x2: float, y2: float):
        a = mp(x1, y1)
        b = mp(x2, y2)
        return rbox(a[0], a[1], b[0], b[1])

    d.rounded_rectangle(mrbox(8.0, 2.0, 16.0, 14.0), radius=w(4.0 * ms), fill=c_acc)
    a1, b1 = mp(5.0, 4.0), mp(19.0, 18.0)
    thick_arc(a1[0], a1[1], b1[0], b1[1], 0, 180, 2.35 * ms, c_fg)
    s1, s2 = mp(12.0, 18.0), mp(12.0, 21.5)
    round_line(s1[0], s1[1], s2[0], s2[1], 2.35 * ms, c_fg)
    l1, l2 = mp(8.5, 21.5), mp(15.5, 21.5)
    round_line(l1[0], l1[1], l2[0], l2[1], 2.35 * ms, c_fg)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def ensure_app_ico(
    path: str,
    accent: str = "#6366F1",
    fg: str = "#F3F4F6",
    bg: str = "#1E2238",
    border: str = "#383F66",
) -> str:
    """Create a multi-resolution Windows .ico file containing the app badge icon."""
    base = render_app_icon(256, accent=accent, fg=fg, bg=bg, border=border)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    base.save(path, format="ICO", sizes=sizes)
    return path


def get_app_icon_photos(
    accent: str = "#6366F1",
    fg: str = "#F3F4F6",
    bg: str = "#1E2238",
    border: str = "#383F66",
) -> Tuple[ImageTk.PhotoImage, ImageTk.PhotoImage, ImageTk.PhotoImage]:
    """Return (64px, 32px, 16px) PhotoImage tuple for Tk root.iconphoto(True, ...)."""
    return (
        ImageTk.PhotoImage(render_app_icon(64, accent=accent, fg=fg, bg=bg, border=border)),
        ImageTk.PhotoImage(render_app_icon(32, accent=accent, fg=fg, bg=bg, border=border)),
        ImageTk.PhotoImage(render_app_icon(16, accent=accent, fg=fg, bg=bg, border=border)),
    )
