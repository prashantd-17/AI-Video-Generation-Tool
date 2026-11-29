"""Drawing helpers: hex colors, fonts, gradients, rich 16-biome multi-plane environments, and subtitles."""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from workers.common.config import BackgroundSpec, resolve_font_path


def hex_to_rgb(hex_color: str, default: tuple[int, int, int] = (59, 130, 246)) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        try:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        except ValueError:
            pass
    return default


def darken(rgb: tuple[int, int, int], factor: float = 0.75) -> tuple[int, int, int]:
    return (
        max(0, min(255, int(rgb[0] * factor))),
        max(0, min(255, int(rgb[1] * factor))),
        max(0, min(255, int(rgb[2] * factor))),
    )


def lighten(rgb: tuple[int, int, int], factor: float = 0.25) -> tuple[int, int, int]:
    return (
        max(0, min(255, int(rgb[0] + (255 - rgb[0]) * factor))),
        max(0, min(255, int(rgb[1] + (255 - rgb[1]) * factor))),
        max(0, min(255, int(rgb[2] + (255 - rgb[2]) * factor))),
    )


@lru_cache(maxsize=32)
def get_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fpath = resolve_font_path(bold=bold)
    if fpath:
        try:
            return ImageFont.truetype(fpath, size=max(10, int(size)))
        except Exception:
            pass
    return ImageFont.load_default()


@lru_cache(maxsize=24)
def build_vertical_gradient(width: int, height: int, top_hex: str, bottom_hex: str) -> np.ndarray:
    top = np.array(hex_to_rgb(top_hex), dtype=np.float32)
    bot = np.array(hex_to_rgb(bottom_hex), dtype=np.float32)
    t = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    col = top[None, None, :] * (1.0 - t) + bot[None, None, :] * t
    grad = np.broadcast_to(col, (height, width, 3)).astype(np.uint8).copy()
    return grad


def wrap_text_lines(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        bbox = draw.textbbox((0, 0), test, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def render_multiplane_background(
    width: int,
    height: int,
    bg: BackgroundSpec,
    t: float,
    pan_x: float = 0.0,
) -> Image.Image:
    """
    Render a rich multi-plane parallax environment tailored to 15+ distinct world themes:
    forest, garden, meadow, city, cyberpunk, space, ocean, beach, desert, snow, mountain,
    castle, classroom, laboratory, stadium, home.
    """
    if bg.imagePath and Path(bg.imagePath).is_file():
        try:
            src = Image.open(bg.imagePath).convert("RGB").resize((width, height), Image.Resampling.BILINEAR)
            return src
        except Exception:
            pass

    base_arr = build_vertical_gradient(width, height, bg.skyTop, bg.skyBottom).copy()
    img = Image.fromarray(base_arr)
    draw = ImageDraw.Draw(img, "RGBA")

    ground_rgb = hex_to_rgb(bg.groundColor, (21, 128, 61))
    accent_rgb = hex_to_rgb(bg.accentColor, (52, 211, 153))
    horizon_y = int(height * 0.72)

    theme = (bg.theme or "forest").lower()
    parallax_far = int(pan_x * width * 0.25)
    parallax_mid = int(pan_x * width * 0.55)
    parallax_fg = int(pan_x * width * 0.95)

    # Space starfield + ringed planet + nebula
    if theme == "space":
        for si in range(65):
            sx = (si * 173 - parallax_far // 2) % width
            sy = (si * 97) % horizon_y
            twinkle = int(130 + 120 * (0.5 + 0.5 * math.sin(t * 3.2 + si)))
            sr = 1 + (si % 2)
            draw.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(255, 255, 255, twinkle))
        # Ringed planet
        px, py, pr = int(width * 0.76 - parallax_far * 0.3), int(height * 0.25), int(min(width, height) * 0.11)
        draw.arc((px - int(pr * 1.9), py - int(pr * 0.45), px + int(pr * 1.9), py + int(pr * 0.45)), start=160, end=380, fill=accent_rgb + (180,), width=6)
        draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(99, 102, 241, 245), outline=lighten(accent_rgb, 0.3) + (220,), width=2)
        draw.arc((px - int(pr * 1.9), py - int(pr * 0.45), px + int(pr * 1.9), py + int(pr * 0.45)), start=-10, end=190, fill=lighten(accent_rgb, 0.35) + (220,), width=5)
    elif theme not in ("classroom", "laboratory", "home"):
        # Sun / Moon / Sunset orb
        sun_x = int(width * 0.80 - parallax_far * 0.4)
        sun_y = int(height * (0.28 if bg.timeOfDay == "sunset" else 0.18))
        sun_r = int(min(width, height) * (0.095 if bg.timeOfDay == "sunset" else 0.072))
        pulse = int(4 * math.sin(t * 1.8))
        is_night = bg.timeOfDay == "night" or theme == "cyberpunk"
        halo_col = (236, 72, 153, 65) if theme == "cyberpunk" else ((251, 146, 60, 85) if bg.timeOfDay == "sunset" else ((226, 232, 240, 55) if is_night else (253, 224, 71, 65)))
        core_col = (244, 114, 182, 235) if theme == "cyberpunk" else ((253, 186, 116, 245) if bg.timeOfDay == "sunset" else ((248, 250, 252, 235) if is_night else (254, 240, 138, 240)))
        draw.ellipse((sun_x - sun_r - 18 - pulse, sun_y - sun_r - 18 - pulse, sun_x + sun_r + 18 + pulse, sun_y + sun_r + 18 + pulse), fill=halo_col)
        draw.ellipse((sun_x - sun_r, sun_y - sun_r, sun_x + sun_r, sun_y + sun_r), fill=core_col)

    # Drifting clouds for outdoor atmospheres
    if theme in ("forest", "garden", "meadow", "city", "ocean", "beach", "mountain", "castle", "stadium"):
        for c_i in range(4):
            cx = int(((c_i * width * 0.31 + t * (14 + c_i * 4) - parallax_far) % (width + 220)) - 110)
            cy = int(height * (0.12 + (c_i % 2) * 0.08))
            cw = int(width * 0.09)
            ch = int(height * 0.040)
            cloud_col = (255, 255, 255, 145 if bg.timeOfDay != "night" else 42)
            draw.ellipse((cx - cw, cy - ch, cx + cw, cy + ch), fill=cloud_col)
            draw.ellipse((cx - int(cw * 0.5), cy - int(ch * 1.45), cx + int(cw * 0.65), cy + int(ch * 0.8)), fill=cloud_col)

    # Biome-specific midground architecture & scenery
    if theme in ("forest", "garden", "meadow"):
        hill_far = darken(ground_rgb, 0.68) + (215,)
        pts_far = [(0, horizon_y)]
        for x in range(-80, width + 120, 40):
            hy = horizon_y - int(height * 0.11 * (0.55 + 0.45 * math.sin((x + parallax_far) * 0.006)))
            pts_far.append((x, hy))
        pts_far.extend([(width, height), (0, height)])
        draw.polygon(pts_far, fill=hill_far)

        tree_trunk = (92, 54, 32, 255)
        canopy_main = darken(ground_rgb, 0.88) + (245,)
        canopy_hi = lighten(ground_rgb, 0.18) + (235,)
        num_trees = 7 if theme == "forest" else 4
        spacing = int((width + 240) / num_trees)
        for ti in range(num_trees + 1):
            tx = ((ti * spacing - parallax_mid) % (width + 240)) - 120
            sway = int(3.5 * math.sin(t * 1.9 + ti))
            th = int(height * (0.24 + (ti % 3) * 0.05))
            tw = int(width * 0.016)
            base_y = horizon_y + int(height * 0.03)
            draw.rectangle((tx - tw // 2, base_y - th, tx + tw // 2, base_y + 12), fill=tree_trunk)
            cr = int(th * 0.44)
            draw.ellipse((tx - cr + sway, base_y - th - cr // 2, tx + cr + sway, base_y - th + cr), fill=canopy_main)
            draw.ellipse((tx - int(cr * 0.7) + sway, base_y - th - int(cr * 0.85), tx + int(cr * 0.5) + sway, base_y - th + int(cr * 0.3)), fill=canopy_hi)
            if theme == "garden":
                for bi in range(4):
                    bx = tx + sway + int(math.cos(bi * 1.7) * cr * 0.5)
                    by = base_y - th + int(math.sin(bi * 1.7) * cr * 0.3)
                    draw.ellipse((bx - 5, by - 5, bx + 5, by + 5), fill=(251, 113, 133, 235))

    elif theme in ("city", "cyberpunk"):
        is_cyber = theme == "cyberpunk"
        b_cols = [(15, 23, 42, 250), (30, 27, 75, 250), (24, 24, 37, 250)] if is_cyber else [(30, 41, 59, 245), (51, 65, 85, 245), (30, 27, 75, 245)]
        bw = max(52, width // 11)
        for bi in range(-1, 13):
            bx = bi * bw - (parallax_mid % bw)
            bh = int(height * (0.25 + ((bi * 37) % 5) * 0.07))
            draw.rectangle((bx + 3, horizon_y - bh, bx + bw - 3, horizon_y + 10), fill=b_cols[bi % 3])
            if is_cyber:
                neon = [(34, 211, 238, 220), (236, 72, 153, 220), (168, 85, 247, 220)][bi % 3]
                draw.line([(bx + 4, horizon_y - bh), (bx + bw - 4, horizon_y - bh)], fill=neon, width=3)
            for wy in range(horizon_y - bh + 14, horizon_y - 12, 22):
                for wx in range(bx + 12, bx + bw - 14, 16):
                    if (wx + wy + bi) % 3 != 0:
                        wcol = (34, 211, 238, 195) if (is_cyber and (wx + wy) % 2 == 0) else ((244, 114, 182, 195) if is_cyber else (253, 224, 71, 185))
                        draw.rectangle((wx, wy, wx + 8, wy + 11), fill=wcol)

    elif theme in ("mountain", "snow"):
        # Jagged snow-capped peaks
        peaks = [(-60, horizon_y)]
        for pi in range(8):
            px = pi * (width // 6) - (parallax_far % (width // 6))
            ph = int(height * (0.28 + (pi % 3) * 0.09))
            peaks.append((px, horizon_y - ph))
            peaks.append((px + width // 12, horizon_y - int(ph * 0.35)))
        peaks.extend([(width + 80, horizon_y), (width + 80, height), (-60, height)])
        m_col = (100, 116, 139, 240) if theme == "mountain" else (148, 163, 184, 240)
        draw.polygon(peaks, fill=m_col)
        # Snow caps
        for pi in range(8):
            px = pi * (width // 6) - (parallax_far % (width // 6))
            ph = int(height * (0.28 + (pi % 3) * 0.09))
            top_y = horizon_y - ph
            draw.polygon([(px, top_y), (px - 28, top_y + 42), (px + 28, top_y + 42)], fill=(248, 250, 252, 240))

    elif theme == "desert":
        # Golden sweeping dunes + cacti / pyramids
        dunes = [(0, horizon_y)]
        for x in range(-60, width + 100, 45):
            dy = horizon_y - int(height * 0.10 * (0.5 + 0.5 * math.sin((x + parallax_far) * 0.005)))
            dunes.append((x, dy))
        dunes.extend([(width, height), (0, height)])
        draw.polygon(dunes, fill=(217, 119, 6, 225))
        # Pyramid silhouette + saguaro cacti
        pyr_x = int(width * 0.30 - parallax_far * 0.4)
        draw.polygon([(pyr_x - 95, horizon_y), (pyr_x, horizon_y - int(height * 0.20)), (pyr_x + 95, horizon_y)], fill=(180, 83, 9, 235))
        for ci in range(4):
            cx = ((ci * 320 - parallax_mid) % (width + 160)) - 80
            cy = horizon_y + 8
            draw.rectangle((cx - 6, cy - 64, cx + 6, cy), fill=(21, 128, 61, 255))
            draw.rectangle((cx - 22, cy - 46, cx - 6, cy - 36), fill=(21, 128, 61, 255))
            draw.rectangle((cx - 22, cy - 58, cx - 14, cy - 36), fill=(21, 128, 61, 255))

    elif theme in ("ocean", "beach"):
        # Animated ocean waves & island / palms
        sea_y = int(height * 0.60)
        draw.rectangle((0, sea_y, width, horizon_y + 14), fill=(3, 105, 161, 245))
        for wi in range(5):
            wy = sea_y + wi * int((horizon_y - sea_y) / 5)
            pts_w = []
            for x in range(0, width + 40, 32):
                pts_w.append((x, wy + int(4 * math.sin(t * 2.8 + x * 0.03 + wi))))
            draw.line(pts_w, fill=(125, 211, 252, 165), width=2)
        if theme == "beach":
            # Palm tree on left/right
            for px in (int(width * 0.14 - parallax_mid * 0.3), int(width * 0.88 - parallax_mid * 0.3)):
                draw.line([(px, horizon_y + 12), (px + 18, horizon_y - int(height * 0.28))], fill=(120, 53, 15, 255), width=11)
                top_x, top_y = px + 18, horizon_y - int(height * 0.28)
                for ang in (-2.4, -1.7, -0.9, -0.3, 0.4):
                    fx = top_x + int(math.cos(ang) * 68)
                    fy = top_y + int(math.sin(ang) * 42)
                    draw.line([(top_x, top_y), (fx, fy)], fill=(22, 163, 74, 245), width=6)

    elif theme == "castle":
        # Fantasy stone castle towers & banners in midground
        cx = int(width * 0.50 - parallax_far * 0.35)
        wall_col = (71, 85, 105, 245)
        roof_col = (124, 58, 237, 245)
        draw.rectangle((cx - 130, horizon_y - int(height * 0.22), cx + 130, horizon_y + 6), fill=wall_col)
        for tx_off, th_mul in ((-145, 0.32), (0, 0.38), (145, 0.32)):
            tx = cx + tx_off
            th = int(height * th_mul)
            draw.rectangle((tx - 32, horizon_y - th, tx + 32, horizon_y + 6), fill=lighten(wall_col[:3], 0.12) + (255,))
            draw.polygon([(tx - 40, horizon_y - th), (tx, horizon_y - th - 48), (tx + 40, horizon_y - th)], fill=roof_col)

    elif theme == "stadium":
        # Crowd tiers + stadium floodlights
        draw.rectangle((0, int(height * 0.44), width, horizon_y), fill=(30, 41, 59, 245))
        for ri in range(5):
            ry = int(height * 0.47) + ri * 18
            for sx in range(12, width, 18):
                bob = int(2 * math.sin(t * 6.0 + sx))
                col_s = [(239, 68, 68, 210), (59, 130, 246, 210), (250, 204, 21, 210)][(sx + ri) % 3]
                draw.ellipse((sx, ry + bob, sx + 8, ry + 8 + bob), fill=col_s)

    elif theme in ("classroom", "laboratory", "home"):
        step = max(36, width // 22)
        for gx in range(0, width, step):
            draw.line([(gx, 0), (gx, horizon_y)], fill=(255, 255, 255, 15), width=1)
        for gy in range(0, horizon_y, step):
            draw.line([(0, gy), (width, gy)], fill=(255, 255, 255, 15), width=1)
        bx0, by0 = int(width * 0.18 - parallax_far * 0.3), int(height * 0.12)
        bx1, by1 = int(width * 0.82 - parallax_far * 0.3), int(height * 0.56)
        if theme == "home":
            # Warm window frame looking outside
            draw.rounded_rectangle((bx0, by0, bx0 + int(width * 0.24), by1), radius=8, fill=(56, 189, 248, 195), outline=(248, 250, 252, 230), width=5)
        else:
            draw.rounded_rectangle((bx0 - 6, by0 - 6, bx1 + 6, by1 + 6), radius=14, fill=(148, 163, 184, 210))
            draw.rounded_rectangle((bx0, by0, bx1, by1), radius=10, fill=(15, 23, 42, 235))

    # Foreground ground plane
    draw.rectangle((0, horizon_y, width, height), fill=ground_rgb + (255,))
    if theme == "cyberpunk":
        # Perspective neon synthwave floor grid
        for gx in range(-width, width * 2, max(48, width // 10)):
            top_gx = width // 2 + (gx - width // 2) // 4 - (parallax_fg % 48)
            draw.line([(top_gx, horizon_y), (gx - (parallax_fg % 48), height)], fill=accent_rgb + (130,), width=2)
        for gy in range(horizon_y, height, max(16, (height - horizon_y) // 6)):
            draw.line([(0, gy), (width, gy)], fill=accent_rgb + (110,), width=1)
    else:
        draw.rectangle((0, horizon_y, width, horizon_y + int(height * 0.025)), fill=lighten(ground_rgb, 0.22) + (255,))

    # Foreground grass / flowers for lush biomes
    if theme in ("forest", "garden", "meadow"):
        for gi in range(18):
            gx = ((gi * 97 - parallax_fg) % (width + 60)) - 30
            gy = horizon_y + 18 + (gi % 4) * int(height * 0.05)
            bend = int(4 * math.sin(t * 2.8 + gi))
            blade_col = lighten(ground_rgb, 0.28) + (220,)
            draw.line([(gx, gy), (gx + bend - 4, gy - 16)], fill=blade_col, width=3)
            draw.line([(gx, gy), (gx + bend + 5, gy - 14)], fill=blade_col, width=3)
            if gi % 3 == 0:
                fcol = (250, 204, 21, 240) if gi % 2 == 0 else (244, 114, 182, 240)
                draw.ellipse((gx + bend - 4, gy - 21, gx + bend + 4, gy - 13), fill=fcol)

    # Weather particles: snow, rain, sparkles/fireflies
    if bg.weather == "snow" or theme == "snow":
        for si in range(42):
            sx = int((si * 113 + t * 28 + 14 * math.sin(t * 1.5 + si)) % width)
            sy = int((si * 67 + t * (55 + (si % 4) * 15)) % height)
            r = 2 + (si % 3)
            draw.ellipse((sx - r, sy - r, sx + r, sy + r), fill=(255, 255, 255, 215))
    elif bg.weather == "rain":
        for ri in range(50):
            rx = int((ri * 89 - t * 90) % width)
            ry = int((ri * 53 + t * 280) % height)
            draw.line([(rx, ry), (rx - 6, ry + 18)], fill=(186, 230, 253, 155), width=2)
    elif bg.weather in ("sparkles", "fireflies") or theme == "space":
        for si in range(22):
            sx = int(((si * 137 + t * (18 + (si % 5) * 5)) % width))
            sy = int((si * 79 + 18 * math.sin(t * 2.1 + si)) % int(height * 0.82))
            alpha = int(110 + 125 * (0.5 + 0.5 * math.sin(t * 3.4 + si * 0.9)))
            r = 2 + (si % 3)
            draw.ellipse((sx - r - 3, sy - r - 3, sx + r + 3, sy + r + 3), fill=accent_rgb + (alpha // 3,))
            draw.ellipse((sx - r, sy - r, sx + r, sy + r), fill=(255, 255, 220, alpha))
                # NB: accent colours for sparkle/firefly weather must stay pale — a saturated accent
                # (magenta, red) turns each mote into a blob that looks like a rendering bug.

    return img


def draw_subtitle_overlay(
    img: Image.Image,
    subtitles: list[dict[str, Any]],
    t: float,
) -> None:
    """Render clean cinematic subtitle pill at bottom of frame for active speech at time `t`."""
    active = None
    for sub in subtitles:
        if float(sub["start"]) <= t <= float(sub["end"]):
            active = sub
            break
    if not active:
        return

    w, h = img.size
    draw = ImageDraw.Draw(img, "RGBA")
    font = get_font(max(16, int(h * 0.032)), bold=True)
    spk = str(active.get("speaker") or "").strip()
    txt = str(active.get("text") or "").strip()
    full_text = f"{spk}: {txt}" if spk and spk.lower() != "narrator" else txt

    lines = wrap_text_lines(draw, full_text, font, int(w * 0.80))
    if not lines:
        return

    line_h = int(h * 0.044)
    total_h = len(lines) * line_h + 16
    max_lw = 0
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=font)
        max_lw = max(max_lw, bb[2] - bb[0])

    pad_x = 24
    box_w = min(int(w * 0.90), max_lw + pad_x * 2)
    x0 = (w - box_w) // 2
    y1 = int(h * 0.945)
    y0 = y1 - total_h

    draw.rounded_rectangle((x0, y0, x0 + box_w, y1), radius=12, fill=(9, 13, 24, 198), outline=(255, 255, 255, 48), width=1)
    cy = y0 + 8
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=font)
        lw = bb[2] - bb[0]
        tx = (w - lw) // 2
        draw.text((tx, cy), ln, font=font, fill=(248, 250, 252, 255))
        cy += line_h
