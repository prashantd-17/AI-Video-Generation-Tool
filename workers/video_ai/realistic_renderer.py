"""
Engine 4 (`realistic-ai`) — Built-In Cinematic Photorealistic Procedural Renderer
(+ Automatic Upgrade to local ComfyUI diffusion when running with a checkpoint).

Renders genuine cinematic motion picture footage procedurally on CPU / 4 GB VRAM machines:
multi-octave fractal terrain, Rayleigh atmospheric scattering skies, volumetric sun god-rays,
animated water ripples with specular sun-path reflections, procedural city skylines, nebula space
plates, cinematic subject silhouettes with rim lighting, shallow depth-of-field bokeh, 35 mm film
grain, ACES-style tone mapping and anamorphic letterbox — with a real moving camera (2.5D depth
parallax dolly / pan), never a static slideshow.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from workers.audio.tts_engine import build_scene_audio_track
from workers.common.config import SceneSpec, StoryProductionPlan, VoiceProfile, parse_resolution
from workers.common.drawing import draw_subtitle_overlay, hex_to_rgb
from workers.compositor.ffmpeg_compositor import encode_frames_to_scene_mp4
from workers.image_to_video.renderer import _compute_pseudo_depth_map, _iter_i2v_frames
from workers.video_ai.comfy_adapter import check_comfyui_status, render_comfyui_diffusion_scene


# ---------------------------------------------------------------------------
# Procedural fractal noise utilities
# ---------------------------------------------------------------------------

def _value_noise(width: int, height: int, cells: int, rng: np.random.Generator) -> np.ndarray:
    """Smooth bilinear-interpolated value noise at a given cell resolution."""
    cw, ch = max(2, cells), max(2, int(cells * height / max(1, width)))
    grid = rng.random((ch, cw)).astype(np.float32)
    return cv2.resize(grid, (width, height), interpolation=cv2.INTER_CUBIC)


def _fractal_noise(
    width: int,
    height: int,
    rng: np.random.Generator,
    octaves: int = 5,
    base_cells: int = 3,
    persistence: float = 0.55,
) -> np.ndarray:
    """Multi-octave fractal (fBm) noise normalized to [0, 1]."""
    out = np.zeros((height, width), dtype=np.float32)
    amp = 1.0
    total = 0.0
    cells = base_cells
    for _ in range(octaves):
        out += amp * _value_noise(width, height, cells, rng)
        total += amp
        amp *= persistence
        cells = int(cells * 2.1) + 1
    out /= max(1e-6, total)
    lo, hi = float(out.min()), float(out.max())
    if hi - lo > 1e-6:
        out = (out - lo) / (hi - lo)
    return out


def _horizon_mask(width: int, height: int, horizon_y: float, softness: float = 0.012) -> np.ndarray:
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    return np.clip((yy - (horizon_y - softness)) / (2 * softness), 0.0, 1.0)


def _rayleigh_sky(
    width: int,
    height: int,
    zenith_rgb: tuple[int, int, int],
    horizon_rgb: tuple[int, int, int],
    sun_x: float,
    sun_y: float,
    sun_rgb: tuple[int, int, int],
    sun_strength: float = 1.0,
) -> np.ndarray:
    """Atmospheric Rayleigh-like sky gradient with a physically plausible sun halo & haze band."""
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :]

    zen = np.array(zenith_rgb, dtype=np.float32)
    hor = np.array(horizon_rgb, dtype=np.float32)
    t = np.clip(yy ** 1.65, 0.0, 1.0)  # (H, 1)
    sky = zen[None, None, :] * (1.0 - t[:, :, None]) + hor[None, None, :] * t[:, :, None]
    sky = np.broadcast_to(sky, (height, width, 3)).copy()

    # Sun halo: inverse-square falloff + wide scattering glow (broadcast to full frame)
    dist = np.sqrt(((xx - sun_x) * 1.0) ** 2 + ((yy - sun_y) * 0.62) ** 2)
    halo = np.exp(-(dist ** 2) / (2 * 0.20 ** 2)) * 0.85 + np.exp(-(dist ** 2) / (2 * 0.55 ** 2)) * 0.25
    halo = np.broadcast_to(halo, (height, width)).astype(np.float32)
    sun = np.array(sun_rgb, dtype=np.float32)
    sky += halo[:, :, None] * sun[None, None, :] * float(sun_strength) * 0.55

    # Horizon haze band lift (aerosol scattering)
    haze = np.exp(-((yy - 0.52) ** 2) / (2 * 0.16 ** 2))
    haze = np.broadcast_to(haze, (height, width)).astype(np.float32)
    sky += haze[:, :, None] * np.array([250, 238, 220], dtype=np.float32)[None, None, :] * 0.10
    return np.clip(sky, 0, 255)


def _blur_depth(rgb: np.ndarray, depth: np.ndarray, focus: float, amount: float) -> np.ndarray:
    """Depth-of-field: blur far & near planes, keep the focal plane sharp."""
    coc = np.clip(np.abs(depth - focus) * amount, 0.0, 1.0)
    small = cv2.resize(rgb, (max(16, rgb.shape[1] // 3), max(16, rgb.shape[0] // 3)), interpolation=cv2.INTER_AREA)
    blurred = cv2.resize(small, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_CUBIC)
    blurred = cv2.GaussianBlur(blurred, (0, 0), 3.0)
    mix = np.clip(coc * 1.15, 0, 1)[:, :, None]
    return np.clip(rgb.astype(np.float32) * (1 - mix) + blurred.astype(np.float32) * mix, 0, 255).astype(np.uint8)


def _draw_silhouette_subject(
    img_rgb: np.ndarray,
    species: str,
    cx: int,
    base_y: int,
    height_px: int,
    top_color: tuple[int, int, int],
    rim_rgb: tuple[int, int, int],
    flip: bool = False,
    opacity: float = 0.94,
) -> np.ndarray:
    """Compose a cinematic rim-lit character silhouette (human or animal) onto the plate."""
    h, w = img_rgb.shape[:2]
    pad = int(height_px * 0.6)
    cw, ch = int(pad * 2), int(height_px * 1.25)
    layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    u = ch * 0.82  # usable body height unit
    body_top = ch - int(u * 0.98)
    body = (int(top_color[0] * 0.30), int(top_color[1] * 0.30), int(top_color[2] * 0.32), int(255 * opacity))

    mid_x = cw // 2

    if species in ("cat", "fox", "dog", "rabbit", "bear", "bird", "owl"):
        body_h = int(u * 0.46)
        # Body / haunch
        d.ellipse(
            (mid_x - int(u * 0.24), body_top + int(u * 0.40), mid_x + int(u * 0.24), body_top + int(u * 0.40) + body_h),
            fill=body,
        )
        # Head
        hr = int(u * 0.15)
        hy = body_top + int(u * 0.33)
        d.ellipse((mid_x - hr, hy - hr, mid_x + hr, hy + hr), fill=body)
        # Ears / crest
        if species in ("cat", "fox", "dog", "rabbit", "bear"):
            for side in (-1, 1):
                d.polygon(
                    [
                        (mid_x + side * hr - 2, hy - hr + 3),
                        (mid_x + side * int(hr * 0.62), hy - int(hr * 1.9)),
                        (mid_x + side * int(hr * 0.06), hy - hr + 2),
                    ],
                    fill=body,
                )
        elif species in ("bird", "owl"):
            d.ellipse((mid_x - hr, hy - int(hr * 1.9), mid_x + hr, hy), fill=body)
        # Legs
        for side in (-1, 1):
            d.rounded_rectangle(
                (
                    mid_x + side * int(u * 0.10) - int(u * 0.035),
                    body_top + int(u * 0.68),
                    mid_x + side * int(u * 0.10) + int(u * 0.035),
                    body_top + int(u * 0.86),
                ),
                radius=int(u * 0.03),
                fill=body,
            )
        # Tail
        d.line(
            [(mid_x + int(u * 0.22), body_top + int(u * 0.60)), (mid_x + int(u * 0.44), body_top + int(u * 0.42))],
            fill=body,
            width=max(3, int(u * 0.055)),
        )
    else:
        # Human silhouette — head, torso, legs, arms with slight contrapposto
        hr = int(u * 0.095)
        head_cy = body_top + hr + int(u * 0.01)
        d.ellipse((mid_x - hr, head_cy - hr, mid_x + hr, head_cy + hr), fill=body)
        neck_y = head_cy + hr
        hip_y = body_top + int(u * 0.60)
        d.polygon(
            [
                (mid_x - int(u * 0.135), neck_y),
                (mid_x + int(u * 0.135), neck_y),
                (mid_x + int(u * 0.115), hip_y),
                (mid_x - int(u * 0.115), hip_y),
            ],
            fill=body,
        )
        for side in (-1, 1):
            d.line(
                [
                    (mid_x + side * int(u * 0.115), neck_y + int(u * 0.02)),
                    (mid_x + side * int(u * 0.175), neck_y + int(u * 0.24)),
                ],
                fill=body,
                width=max(4, int(u * 0.042)),
            )
            d.line(
                [
                    (mid_x + side * int(u * 0.055), hip_y),
                    (mid_x + side * int(u * 0.075), body_top + int(u * 0.86)),
                ],
                fill=body,
                width=max(5, int(u * 0.058)),
            )

    # Rim light: bright offset of the silhouette on the key-light side
    if flip:
        layer = layer.transpose(Image.FLIP_LEFT_RIGHT)
    rim = layer.copy()
    rim = rim.filter(ImageFilter.GaussianBlur(max(1, height_px // 160)))
    rim_arr = np.asarray(rim, dtype=np.float32)
    rim_mask = (rim_arr[:, :, 3] > 8).astype(np.float32)

    sil_arr = np.asarray(layer, dtype=np.float32)
    sil_mask = sil_arr[:, :, 3] / 255.0

    # Rim edge = dilated silhouette minus silhouette
    k = max(3, int(height_px * 0.012) | 1)
    dil = cv2.dilate(rim_mask, np.ones((k, k), np.uint8), iterations=1)
    edge = np.clip(dil - rim_mask, 0, 1)
    edge = cv2.GaussianBlur(edge, (0, 0), max(1.0, height_px * 0.006))
    edge = np.clip(edge * 0.85, 0, 1)

    dst_x = cx - cw // 2
    dst_y = base_y - ch + int(ch * 0.16)
    x0, y0 = max(0, dst_x), max(0, dst_y)
    x1, y1 = min(w, dst_x + cw), min(h, dst_y + ch)
    if x1 <= x0 or y1 <= y0:
        return img_rgb
    sx0, sy0 = x0 - dst_x, y0 - dst_y
    sx1, sy1 = sx0 + (x1 - x0), sy0 + (y1 - y0)

    region = img_rgb[y0:y1, x0:x1].astype(np.float32)
    a = sil_mask[sy0:sy1, sx0:sx1][:, :, None]
    dark = sil_arr[sy0:sy1, sx0:sx1, :3]
    region = region * (1 - a) + dark * a

    e = edge[sy0:sy1, sx0:sx1][:, :, None]
    region = np.clip(region + e * np.array(rim_rgb, dtype=np.float32)[None, None, :] * 0.95, 0, 255)
    img_rgb[y0:y1, x0:x1] = region.astype(np.uint8)
    return img_rgb


def build_cinematic_plate(
    scene: SceneSpec,
    width: int,
    height: int,
    chars_by_id: dict[str, Any],
) -> np.ndarray:
    """Generate the photorealistic procedural hero plate (sky, terrain/water/city, subjects, grade)."""
    rng = np.random.default_rng(abs(hash((scene.location, scene.index, scene.title))) % (2 ** 32))
    theme = (scene.background.theme or scene.location or "meadow").lower()
    is_night = scene.background.timeOfDay == "night"
    is_sunset = scene.background.timeOfDay == "sunset"
    sky_top = hex_to_rgb(scene.background.skyTop, (18, 38, 84))
    sky_bot = hex_to_rgb(scene.background.skyBottom, (215, 160, 120))
    if is_sunset:
        sky_top = (58, 46, 104)
        sky_bot = (255, 154, 92)
    elif is_night:
        sky_top = (8, 12, 30)
        sky_bot = (52, 62, 96)
    elif scene.background.timeOfDay == "morning":
        sky_top = (86, 116, 190)
        sky_bot = (255, 214, 170)
    accent = hex_to_rgb(scene.background.accentColor, (255, 196, 128))

    # --- Sky & atmosphere -------------------------------------------------
    sun_x = 0.22 + 0.55 * ((scene.index % 3) / 2.0)
    sun_y = 0.30 if is_sunset else (0.20 if not is_night else 0.14)
    sky = _rayleigh_sky(
        width,
        height,
        zenith_rgb=sky_top,
        horizon_rgb=sky_bot,
        sun_x=sun_x,
        sun_y=sun_y,
        sun_rgb=(255, 224, 178) if not is_night else (196, 214, 255),
        sun_strength=0.45 if is_night else 0.70,
    )
    if theme == "space":
        sky = _rayleigh_sky(width, height, (3, 5, 16), (14, 20, 48), 0.8, 0.18, (180, 200, 255), 0.5)

    # --- Photographic cloud decks: silhouette-shaped, layered, lit from the sun side ---
    sun_screen = np.array([sun_x, sun_y], dtype=np.float32)
    yy_n = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    xx_n = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :]
    for deck, (cells, cover, brightness, tint) in enumerate(
        ((3, 0.62, 0.62, (255, 244, 232)), (6, 0.70, 0.30, (238, 230, 226)), (11, 0.76, 0.14, (216, 212, 216)))
    ):
        field = _fractal_noise(width, height, rng, octaves=6, base_cells=cells, persistence=0.62)
        field = cv2.GaussianBlur(field, (0, 0), max(0.8, width * 0.0016 * (deck + 1)))
        if deck == 0:
            # Storm deck: hard-edged, darker underside
            mask = np.clip((field - cover) / 0.16, 0, 1) ** 0.7
        else:
            mask = np.clip((field - cover) / 0.30, 0, 1)
        mask = mask.astype(np.float32)
        mask = mask * np.clip(1.02 - yy_n * (0.62 + 0.26 * deck), 0, 1)  # fade toward the horizon
        mask = mask ** 1.4
        # Directional cloud lighting: brighter toward the sun
        dist_sun = np.sqrt((xx_n - sun_screen[0]) ** 2 + (yy_n - sun_screen[1]) ** 2)
        lit = np.clip(1.15 - dist_sun * 1.5, 0.35, 1.15)
        col = np.array(tint if not is_night else (70, 84, 120), dtype=np.float32)
        # Bottom-lit silver lining on the storm layer at sunset
        if deck == 0 and (is_sunset or True):
            edge = np.clip(1.0 - np.abs(mask - 0.35) * 3.2, 0, 1)
            col = col * (1 + edge[:, :, None] * 0.22)
        sky = sky * (1 - mask[:, :, None] * brightness) + (col[None, None, :] * lit[:, :, None]) * mask[:, :, None] * brightness

    # Volumetric light shafts breaking through the cloud deck toward the water/ground
    if not is_night:
        shafts = np.zeros((height, width), dtype=np.float32)
        for s_i in range(9):
            ang = -1.15 + s_i * 0.06
            band = ((xx_n - sun_x) * math.sin(ang) + (yy_n - sun_y) * math.cos(ang))
            perp = np.abs((xx_n - sun_x) * math.cos(ang) - (yy_n - sun_y) * math.sin(ang))
            width_b = 0.012 + 0.006 * s_i
            shafts += np.clip(1 - perp / width_b, 0, 1) * np.clip(1 - band * 1.4, 0, 1) * 0.045
        shafts = cv2.GaussianBlur(shafts.astype(np.float32), (0, 0), max(2.0, width * 0.006))
        sky = np.clip(sky + shafts[:, :, None] * np.array([255, 236, 198], dtype=np.float32)[None, None, :], 0, 255)

    # Normalise the sky buffer to a plain (H, W, 3) float32 image.
    sky = np.array(sky, dtype=np.float32).reshape(height, width, 3)

    # Sun disc + tight core glow
    if not is_night:
        sun_px = (int(sun_x * width), int(sun_y * height))
        disc = max(4, int(min(width, height) * 0.022))
        glow = sky.copy()
        cv2.circle(glow, sun_px, disc * 3, (255, 226, 168), -1, lineType=cv2.LINE_AA)
        sky = sky * 0.86 + glow * 0.14
        cv2.circle(sky, sun_px, disc, (255, 252, 236), -1, lineType=cv2.LINE_AA)

    if theme == "space":
        # Deep nebula + stars + ringed planet
        neb = _fractal_noise(width, height, rng, octaves=5, base_cells=3)
        neb_col = np.stack(
            [
                90 + 130 * neb,
                40 + 70 * _fractal_noise(width, height, rng, octaves=4, base_cells=3),
                140 + 110 * np.roll(neb, width // 9, axis=1),
            ],
            axis=-1,
        ).astype(np.float32)
        sky = sky * 0.55 + neb_col * 0.45
        stars = rng.random((height, width)).astype(np.float32)
        star_mask = (stars > 0.9985).astype(np.float32)
        star_glow = cv2.GaussianBlur(star_mask, (0, 0), 1.2) * 2.6
        sky = np.clip(sky + (star_mask[:, :, None] * 255 + star_glow[:, :, None] * 120), 0, 255)
        pr = int(min(width, height) * 0.19)
        px, py = int(width * 0.74), int(height * 0.36)
        yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
        dist = np.sqrt((xx - px) ** 2 + (yy - py) ** 2)
        planet = np.clip(1.0 - dist / pr, 0, 1)
        light = np.clip(0.95 - 0.75 * ((xx - px) / pr * 0.6 + (yy - py) / pr * 0.4 + 0.5), 0.08, 1.0)
        pcol = np.stack([210 * light + 40, 170 * light + 30, 140 * light + 30], axis=-1)
        mask = (planet > 0)[:, :, None]
        sky = np.where(mask, pcol * planet[:, :, None] + sky * (1 - planet[:, :, None]), sky)

    # --- Ground / water / city ------------------------------------------
    horizon_y = 0.460 if theme not in ("ocean", "beach") else 0.415
    horizon = int(height * horizon_y)
    mask_ground = _horizon_mask(width, height, horizon_y)

    if theme in ("city", "cyberpunk"):
        ground_col = np.array((28, 30, 40) if is_night else (74, 80, 96), dtype=np.float32)
        # Wet asphalt sheen
        ground = np.ones((height, width, 3), dtype=np.float32) * ground_col[None, None, :]
        refl = _fractal_noise(width, height, rng, octaves=4, base_cells=6)
        ground += refl[:, :, None] * np.array([26, 30, 40], dtype=np.float32)[None, None, :]
        # Skyline: procedural towers with lit windows
        for bx in range(0, width, max(18, width // 34)):
            bw = int(rng.integers(max(12, width // 60), max(26, width // 26)))
            bh = int(rng.integers(int(height * 0.06), int(height * 0.30)))
            top = horizon - bh
            shade = 26 + int(rng.integers(0, 34))
            col = (shade, shade + 4, shade + 14)
            cv2.rectangle(sky, (bx, top), (bx + bw, horizon + 2), col, -1)
            if is_night or theme == "cyberpunk":
                for wy in range(top + 6, horizon - 6, 11):
                    for wx in range(bx + 4, bx + bw - 4, 9):
                        if rng.random() > 0.45:
                            wc = (255, 226, 150) if rng.random() > 0.3 else (150, 230, 255)
                            cv2.rectangle(sky, (wx, wy), (wx + 3, wy + 4), wc, -1)
        # Soft city glow near horizon
        glow = np.exp(-((np.linspace(0, 1, height, dtype=np.float32)[:, None] - horizon_y) ** 2) / (2 * 0.10 ** 2))
        sky = np.clip(sky + glow[:, :, None] * np.array(accent, dtype=np.float32)[None, None, :] * 0.35, 0, 255)
        plate = sky.copy()
        under = mask_ground[:, :, None]
        plate = plate * (1 - under) + ground * under

    elif theme in ("ocean", "beach"):
        water_col = np.array((10, 34, 58) if is_night else (14, 62, 96), dtype=np.float32)
        water = np.ones((height, width, 3), dtype=np.float32) * water_col[None, None, :]
        # Perspective compression: ripples are tiny near the horizon, large near the camera.
        yy_water = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
        ripple_small = _fractal_noise(width, height, rng, octaves=5, base_cells=14, persistence=0.55)
        ripple_big = _fractal_noise(width, height, rng, octaves=4, base_cells=5, persistence=0.6)
        blend = np.clip((yy_water - horizon_y) / max(1e-3, 1.0 - horizon_y), 0, 1)
        ripple = np.ascontiguousarray(ripple_small * (1 - blend) + ripple_big * blend, dtype=np.float32)
        ripple = cv2.GaussianBlur(ripple, (0, 0), 1.0)
        water += (ripple[:, :, None] - 0.5) * np.array([34, 46, 52], dtype=np.float32)[None, None, :]
        # Storm-chop highlights
        crest = np.clip((ripple - 0.74) / 0.26, 0, 1) ** 1.6
        water += crest[:, :, None] * np.array([120, 150, 160], dtype=np.float32)[None, None, :]
        # Sky reflection on the water surface (darker, desaturated copy of the sky)
        refl = np.ascontiguousarray(np.asarray(sky, dtype=np.float32)[::-1, :, :])
        refl = cv2.resize(cv2.resize(refl, (max(8, width // 8), max(8, height // 2)), interpolation=cv2.INTER_AREA),
                          (width, height), interpolation=cv2.INTER_LINEAR)
        refl = np.dstack([cv2.GaussianBlur(refl[:, :, c], (0, 0), max(3.0, height * 0.02)) for c in range(3)])
        water = water * 0.84 + refl * 0.16
        # Sun glitter path (stretched specular band under the sun)
        stretch = max(3, int(height * 0.02)) | 1
        path = cv2.GaussianBlur(ripple, (max(3, int(width * 0.02)) | 1, stretch), 0)
        path = np.clip((path - 0.56) / 0.44, 0, 1) ** 1.3
        sun_col = np.array((255, 224, 176) if not is_night else (186, 208, 255), dtype=np.float32)
        x_fall = np.exp(-((np.linspace(0, 1, width, dtype=np.float32)[None, :] - sun_x) ** 2) / (2 * 0.075 ** 2))
        water = np.clip(water + path[:, :, None] * sun_col[None, None, :] * (0.35 + 1.25 * x_fall[:, :, None]), 0, 255)
        water = np.array(water, dtype=np.float32).reshape(height, width, 3)
        plate = sky * (1 - mask_ground[:, :, None]) + water * mask_ground[:, :, None]
        if theme == "beach":
            sand_y = int(height * 0.86)
            sand_col = np.array((214, 188, 150) if not is_night else (96, 86, 74), dtype=np.float32)
            sand_noise = _fractal_noise(width, height, rng, octaves=4, base_cells=10)
            plate[sand_y:] = sand_col[None, None, :] + (sand_noise[sand_y:, :, None] - 0.5) * 26

    elif theme in ("mountain", "snow"):
        # Layered mountain ridges with atmospheric perspective
        plate = sky.copy()
        base_col = (232, 240, 250) if theme == "snow" else (86, 104, 128)
        layers = 4
        for li in range(layers):
            far = (layers - 1 - li) / float(layers - 1)
            ridge = _fractal_noise(width, height, rng, octaves=5, base_cells=3 + li * 2, persistence=0.62)
            profile = np.zeros(width, dtype=np.float32)
            for x in range(width):
                profile[x] = ridge[int(height * 0.5), x]
            ridge_y = horizon - (height * 0.20) * (1.0 - far) + (profile - 0.5) * height * 0.15 - height * 0.05 * li
            for x in range(width):
                y_top = int(np.clip(ridge_y[x] + height * 0.16 * (1 - far) * 0.4, 0, height))
                if y_top >= height:
                    continue
                depth_t = 1.0 - far
                snow_cap = 0.35 + far * 0.45
                col = np.array(base_col, dtype=np.float32) * (0.55 + depth_t * 0.5)
                haze = np.array(sky_bot, dtype=np.float32) * (0.55 - far * 0.35)
                col = col * (1 - (0.45 - far * 0.3)) + haze * (0.45 - far * 0.3)
                cv2.line(plate, (x, y_top), (x, height - 1), col.astype(np.uint8).tolist(), 1)
                # Snow cap near the ridge crest
                cap_h = int(height * 0.035 * snow_cap)
                if li == 0 and cap_h > 2:
                    cv2.line(plate, (x, y_top), (x, min(height - 1, y_top + cap_h)), (246, 250, 255), 1)
        ground_y = int(height * 0.80)
        g_col = (240, 246, 252) if theme == "snow" else (78, 96, 78)
        plate[ground_y:] = plate[ground_y:] * 0.25 + np.array(g_col, dtype=np.float32)[None, None, :] * 0.75

    elif theme == "desert":
        dune = _fractal_noise(width, height, rng, octaves=5, base_cells=5, persistence=0.6)
        plate = sky.copy()
        for y in range(horizon, height):
            depth_t = (y - horizon) / max(1, (height - horizon))
            row_noise = dune[y]
            sun_lit = 0.55 + 0.45 * (row_noise - 0.4)
            col = np.stack(
                [
                    236 * sun_lit,
                    198 * sun_lit,
                    148 * sun_lit,
                ],
                axis=-1,
            )
            plate[y] = col
        # Distant dune ridge line
        for x in range(width):
            ry = int(horizon + (dune[horizon, x] - 0.5) * height * 0.09)
            cv2.line(plate, (x, ry), (x, horizon), (232, 202, 158), 1)

    elif theme in ("forest", "garden", "meadow", "home", "classroom", "laboratory", "castle", "stadium"):
        plate = sky.copy()
        ground_col = hex_to_rgb(scene.background.groundColor, (46, 104, 62))
        tone = np.array(ground_col, dtype=np.float32)
        if is_night:
            tone *= 0.38
        field = _fractal_noise(width, height, rng, octaves=5, base_cells=7, persistence=0.58)
        ground = np.ones((height, width, 3), dtype=np.float32) * tone[None, None, :]
        ground += (field[:, :, None] - 0.5) * np.array([30, 34, 24], dtype=np.float32)[None, None, :]
        # Grass / foliage texture near camera
        blades = _fractal_noise(width, height, rng, octaves=3, base_cells=26)
        ground += (blades[:, :, None] - 0.5) * np.array([18, 24, 12], dtype=np.float32)[None, None, :]
        plate = plate * (1 - mask_ground[:, :, None]) + ground * mask_ground[:, :, None]
        # Tree-line / structural silhouettes on the horizon
        for tx in range(int(width * 0.04), int(width * 0.97), max(40, width // 12)):
            th = int(rng.integers(int(height * 0.14), int(height * 0.30)))
            tw = int(rng.integers(int(width * 0.012), int(width * 0.03)))
            col = (36, 48, 40) if not is_night else (16, 22, 24)
            cv2.rectangle(plate, (tx, horizon - th), (tx + tw, horizon), col, -1)
            cv2.circle(plate, (tx + tw // 2, horizon - th), int(tw * 2.4), col, -1, lineType=cv2.LINE_AA)
        if theme in ("classroom", "laboratory", "home"):
            # Interior perspective: wall, window light, floor
            wall_y = int(height * 0.68)
            wall_col = np.array((58, 66, 84) if is_night else (214, 208, 196), dtype=np.float32)
            plate[:wall_y] = plate[:wall_y] * 0.22 + wall_col[None, None, :] * 0.78
            floor_col = np.array((122, 96, 74), dtype=np.float32) * (0.4 if is_night else 1.0)
            plate[wall_y:] = plate[wall_y:] * 0.35 + floor_col[None, None, :] * 0.65
            # Window with volumetric shaft
            wx0, wx1 = int(width * 0.58), int(width * 0.82)
            cv2.rectangle(plate, (wx0, int(height * 0.14)), (wx1, int(height * 0.52)), (246, 236, 210), -1)
            shaft = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            sd = ImageDraw.Draw(shaft)
            sd.polygon(
                [(wx0, int(height * 0.20)), (wx1, int(height * 0.20)), (wx1 + int(width * 0.16), wall_y), (wx0 + int(width * 0.06), wall_y)],
                fill=(255, 240, 200, 44),
            )
            plate = np.clip(
                np.asarray(
                    Image.alpha_composite(Image.fromarray(plate.astype(np.uint8)).convert("RGBA"), shaft.filter(ImageFilter.GaussianBlur(9))),
                    dtype=np.float32,
                )[:, :, :3],
                0,
                255,
            )

    elif theme == "castle":
        plate = sky.copy()
        plate = plate * (1 - mask_ground[:, :, None]) + np.array((70, 66, 62), dtype=np.float32)[None, None, :] * mask_ground[:, :, None]
        for k in range(6):
            bx = int(width * (0.18 + k * 0.13))
            bh = int(height * (0.22 + 0.05 * (k % 3)))
            col = (92, 86, 82) if not is_night else (30, 30, 36)
            cv2.rectangle(plate, (bx, horizon - bh), (bx + int(width * 0.055), horizon), col, -1)
            for t in range(bx, bx + int(width * 0.055), max(6, int(width * 0.012))):
                cv2.rectangle(plate, (t, horizon - bh - 8), (t + max(4, int(width * 0.006)), horizon - bh), col, -1)
            if is_night:
                cv2.rectangle(plate, (bx + int(width * 0.022), horizon - int(bh * 0.6)), (bx + int(width * 0.033), horizon - int(bh * 0.48)), (255, 208, 130), -1)
        # Atmospheric fog over castle base
        fog = np.exp(-((np.linspace(0, 1, height, dtype=np.float32)[:, None] - horizon_y) ** 2) / (2 * 0.07 ** 2))
        plate = np.clip(plate * (1 - fog[:, :, None] * 0.35) + np.array((206, 214, 226), dtype=np.float32)[None, None, :] * fog[:, :, None] * 0.35, 0, 255)
    else:
        plate = sky.copy()

    # --- Volumetric god-rays from the sun --------------------------------
    if not is_night:
        rays = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rays)
        sx_px, sy_px = int(width * sun_x), int(height * sun_y)
        for i in range(16):
            ang = math.radians(18 + i * 10.5)
            length = math.hypot(width, height)
            rd.polygon(
                [
                    (sx_px, sy_px),
                    (sx_px + int(math.cos(ang - 0.045) * length), sy_px + int(math.sin(ang - 0.045) * length)),
                    (sx_px + int(math.cos(ang + 0.045) * length), sy_px + int(math.sin(ang + 0.045) * length)),
                ],
                fill=(255, 236, 196, 12 if is_sunset else 9),
            )
        rays = rays.filter(ImageFilter.GaussianBlur(max(3, width // 150)))
        plate = np.clip(
            np.asarray(Image.alpha_composite(Image.fromarray(plate.astype(np.uint8)).convert("RGBA"), rays), dtype=np.float32)[:, :, :3],
            0,
            255,
        )

    # --- Subjects with rim lighting --------------------------------------
    # Ground line where a subject can believably stand, per environment.
    if theme in ("ocean", "space"):
        stand_line = 1.06  # subjects are silhouetted against the horizon (no ground plane)
    elif theme in ("mountain", "snow", "desert"):
        stand_line = 0.98
    elif theme in ("classroom", "laboratory", "home"):
        stand_line = 1.0
    elif theme in ("city", "cyberpunk"):
        stand_line = 1.02
    else:
        stand_line = 0.99

    for idx, act in enumerate(scene.actions[:3]):
        char = chars_by_id.get(act.characterId)
        species = char.appearance.species if char else "human"
        top_col = hex_to_rgb(char.appearance.primaryColor, (60, 80, 120)) if char else (60, 80, 120)
        x_px = int(np.clip(act.startX + (act.endX - act.startX) * 0.5, 0.1, 0.9) * width)
        base_px = int(np.clip(act.y, 0.55, stand_line) * height) + (int(height * 0.04) if theme not in ("ocean", "space") else 0)
        base_px = min(height - int(height * 0.10), base_px)
        _subj_scale = 0.72 if theme in ("ocean", "space", "mountain", "desert") else 1.0
        subj_h = int(height * (0.40 if species == "human" else 0.22) * _subj_scale * (0.95 + 0.05 * idx))
        brim = (255, 232, 196) if not is_night else (176, 200, 255)
        plate = _draw_silhouette_subject(plate, species, x_px, base_px, subj_h, top_col, brim, flip=act.flipX)
        # Contact shadow under the subject (only where a ground plane exists)
        if theme in ("ocean", "space"):
            continue
        shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).ellipse(
            (x_px - int(subj_h * 0.30), base_px - int(subj_h * 0.035), x_px + int(subj_h * 0.30), base_px + int(subj_h * 0.03)),
            fill=(0, 0, 0, 96),
        )
        plate = np.asarray(
            Image.alpha_composite(
                Image.fromarray(plate.astype(np.uint8)).convert("RGBA"),
                shadow.filter(ImageFilter.GaussianBlur(max(2, subj_h // 22))),
            ),
            dtype=np.float32,
        )[:, :, :3]

    # --- Cinematic post: bloom, depth of field, ACES-ish grade ------------
    f = plate.astype(np.float32)
    bright = np.clip(f - 205.0, 0, 255)
    bloom = cv2.GaussianBlur(bright, (0, 0), max(2.0, width * 0.008))
    f = np.clip(f + bloom * 0.42, 0, 255)

    depth_est = _compute_pseudo_depth_map(np.clip(f, 0, 255).astype(np.uint8))
    f = _blur_depth(np.clip(f, 0, 255).astype(np.uint8), depth_est, focus=0.55, amount=0.30).astype(np.float32)

    # ACES-style filmic tone curve
    x = np.clip(f / 255.0, 0, 1)
    a, b, c, d, e = 2.51, 0.03, 2.43, 0.59, 0.14
    f = np.clip((x * (a * x + b)) / (x * (c * x + d) + e), 0, 1) * 255.0
    # Split-tone: cool shadows, warm highlights
    lum = (0.2126 * f[:, :, 0] + 0.7152 * f[:, :, 1] + 0.0722 * f[:, :, 2]) / 255.0
    shadow_tint = np.array([0.955, 0.985, 1.045], dtype=np.float32)
    highlight_tint = np.array([1.045, 1.008, 0.965], dtype=np.float32)
    tint = shadow_tint[None, None, :] * (1 - lum[:, :, None]) + highlight_tint[None, None, :] * lum[:, :, None]
    f = np.clip(f * tint, 0, 255)
    # Saturation lift (cinematic colour pop)
    hsv = cv2.cvtColor(np.clip(f, 0, 255).astype(np.uint8), cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.18, 0, 255)
    f = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB).astype(np.float32)

    # Slight contrast S-curve
    f = np.clip((f / 255.0 - 0.5) * 1.22 + 0.5, 0, 1) * 255.0
    f = np.clip(f * 0.96 + 4, 0, 255)
    return f.astype(np.uint8)


def _build_bokeh_overlay(width: int, height: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Pre-render soft anamorphic bokeh discs as an RGBA overlay (rgb, alpha)."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for _ in range(14):
        r = int(rng.integers(max(6, width // 90), max(12, width // 34)))
        cx = int(rng.integers(0, width))
        cy = int(rng.integers(0, int(height * 0.72)))
        a = int(rng.integers(10, 32))
        col = (255, 238, 205, a) if rng.random() > 0.4 else (198, 226, 255, a)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)
        d.ellipse((cx - r + 2, cy - r + 2, cx + r - 2, cy + r - 2), outline=(255, 255, 255, a), width=2)
    img = img.filter(ImageFilter.GaussianBlur(max(2, width // 190)))
    arr = np.asarray(img, dtype=np.float32)
    return arr[:, :, :3], arr[:, :, 3] / 255.0


def _iter_cinematic_frames(
    plate_rgb: np.ndarray,
    depth_map: np.ndarray,
    scene: SceneSpec,
    width: int,
    height: int,
    fps: int,
    actual_duration: float,
    subtitles: list[dict[str, Any]],
    subtitles_enabled: bool,
    is_night: bool,
) -> Iterator[np.ndarray]:
    """Wrap 2.5D camera parallax frames with animated grain, flicker, bokeh drift & letterbox."""
    rng = np.random.default_rng(abs(hash((scene.sceneId, "grain"))) % (2 ** 32))
    # Precompute a small bank of film-grain fields (cheap + repeated)
    grain_bank = [
        cv2.resize(
            rng.normal(0, 1, (max(24, height // 4), max(32, width // 4))).astype(np.float32),
            (width, height),
            interpolation=cv2.INTER_CUBIC,
        )
        for _ in range(5)
    ]
    yy = np.linspace(-1.0, 1.0, height, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    r2 = xx ** 2 + yy ** 2
    vignette = np.clip(1.0 - 0.30 * r2, 0.55, 1.0).astype(np.float32)
    bokeh_rgb, bokeh_a = _build_bokeh_overlay(width, height, abs(hash(scene.sceneId)) % 9999)

    letterbox_h = int(height * 0.052)  # cinematic 2.39:1 bars
    base_iter = _iter_i2v_frames(
        base_rgb=plate_rgb,
        depth_map=depth_map,
        scene=scene,
        width=width,
        height=height,
        fps=fps,
        actual_duration=actual_duration,
        subtitles=[],
        subtitles_enabled=False,
    )

    for idx, frame in enumerate(base_iter):
        t = idx / float(max(1, fps))
        f = frame.astype(np.float32)

        # Warm exposure breathing (as if auto-iris on a real lens)
        f *= 1.0 + 0.010 * math.sin(t * 2.1) + 0.005 * math.sin(t * 7.3)
        # Drifting bokeh (parallax of out-of-focus highlights)
        if bokeh_a is not None and bokeh_a.size:
            shift = int(round(math.sin(t * 0.8) * width * 0.012))
            br = np.roll(bokeh_rgb, shift, axis=1)
            ba = np.roll(bokeh_a, shift, axis=1)[:, :, None] * (0.55 + 0.45 * math.sin(t * 1.4) ** 2)
            f = f * (1 - ba) + br * ba
        # Animated 35 mm film grain
        g = grain_bank[int(t * 18) % len(grain_bank)]
        f += g[:, :, None] * (2.2 if not is_night else 1.6)
        # Vignette
        f *= vignette[:, :, None]
        out = np.clip(f, 0, 255).astype(np.uint8)

        # Anamorphic letterbox + subtle scene stamp
        out[:letterbox_h] = (out[:letterbox_h] * 0.25).astype(np.uint8)
        out[height - letterbox_h:] = (out[height - letterbox_h:] * 0.25).astype(np.uint8)

        if subtitles_enabled:
            pil = Image.fromarray(out).convert("RGBA")
            draw_subtitle_overlay(pil, subtitles, t)
            yield np.asarray(pil.convert("RGB"), dtype=np.uint8)
        else:
            yield out


def render_realistic_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    cancel_check: Optional[Callable[[], bool]] = None,
    source_image_path: Optional[str] = None,
) -> dict[str, Any]:
    """
    Render a cinematic photorealistic scene: uses local ComfyUI diffusion when actually available,
    otherwise the built-in procedural volumetric renderer (always succeeds on CPU / 4 GB VRAM).
    """
    comfy = check_comfyui_status()
    if comfy.get("available") and comfy.get("checkpoints"):
        try:
            return render_comfyui_diffusion_scene(
                plan=plan,
                scene=scene,
                scene_work_dir=scene_work_dir,
                output_clip_path=output_clip_path,
                thumbnail_path=thumbnail_path,
                mode="realistic",
                cancel_check=cancel_check,
            )
        except Exception:
            pass

    width, height = parse_resolution(plan.project.resolution, plan.project.aspectRatio)
    fps = plan.project.fps
    chars_by_id = {c.characterId: c for c in plan.characters}

    voices_map: dict[str, VoiceProfile] = {"narrator": VoiceProfile(voiceId="en-us-narrator")}
    for cid, c in chars_by_id.items():
        voices_map[cid] = c.voice

    audio_bundle = build_scene_audio_track(
        scene_dir=scene_work_dir,
        narration=scene.narration,
        dialogue=[d.model_dump() for d in scene.dialogue],
        voices_by_character=voices_map,
        target_duration=scene.duration,
        music_mood="cinematic" if scene.audio.musicMood in ("none", "cheerful") else scene.audio.musicMood,
        music_volume=scene.audio.musicVolume,
        sfx_list=scene.audio.sfx,
        music_enabled=plan.project.musicEnabled,
    )

    if source_image_path and Path(source_image_path).is_file():
        try:
            plate = np.asarray(Image.open(source_image_path).convert("RGB"))
            plate = cv2.resize(plate, (width, height), interpolation=cv2.INTER_CUBIC)
        except Exception:
            plate = build_cinematic_plate(scene, width, height, chars_by_id)
    else:
        plate = build_cinematic_plate(scene, width, height, chars_by_id)

    depth_map = _compute_pseudo_depth_map(plate)
    frames = _iter_cinematic_frames(
        plate_rgb=plate,
        depth_map=depth_map,
        scene=scene,
        width=width,
        height=height,
        fps=fps,
        actual_duration=float(audio_bundle["actualDuration"]),
        subtitles=audio_bundle["subtitles"],
        subtitles_enabled=plan.project.subtitlesEnabled,
        is_night=scene.background.timeOfDay == "night",
    )
    enc = encode_frames_to_scene_mp4(
        frame_iterable=frames,
        width=width,
        height=height,
        fps=fps,
        output_mp4=output_clip_path,
        audio_wav=Path(audio_bundle["audioPath"]),
        quality_profile=plan.project.qualityProfile,
        thumbnail_path=thumbnail_path,
        cancel_check=cancel_check,
    )
    enc["subtitles"] = audio_bundle["subtitles"]
    return enc
