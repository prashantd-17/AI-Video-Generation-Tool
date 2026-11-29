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
    """
    Isotropic band-limited noise: white noise smoothed by a Gaussian whose sigma matches the requested
    feature size, then normalised to zero mean / unit variance.

    A small value-noise lattice (the obvious implementation) is numerically fine but visually wrong: with
    only one or two cells across the frame the interpolation stretches into perfectly vertical bands, which
    then show up as vertical striping in clouds and terrain. Blurred white noise has no lattice, so it is
    isotropic at every scale.
    """
    # Feature size is measured horizontally so a noise field can be sampled with any height (e.g. a tall
    # strip, or a single row used as a mountain skyline) and still keep its scale.
    feature = max(2.0, width / max(1.0, float(cells)))
    sigma = max(0.5, feature * 0.42)
    if sigma > 48.0:
        # Cheap large-scale octave: blur a downsampled noise field, then upsample.
        f = max(1.0, sigma / 6.0)
        sw, sh = max(4, int(width / f)), max(4, int(height / f))
        small = rng.random((sh, sw)).astype(np.float32)
        small = cv2.GaussianBlur(small, (0, 0), max(1.0, sigma / f))
        out = cv2.resize(small, (width, height), interpolation=cv2.INTER_CUBIC)
    else:
        out = cv2.GaussianBlur(rng.random((height, width)).astype(np.float32), (0, 0), sigma)
    out = out - float(out.mean())
    std = float(out.std())
    return out / max(1e-5, std)


def _fractal_noise(
    width: int,
    height: int,
    rng: np.random.Generator,
    octaves: int = 5,
    base_cells: int = 3,
    persistence: float = 0.55,
) -> np.ndarray:
    """Multi-octave fractal (fBm) noise normalised to [0, 1]."""
    out = np.zeros((height, width), dtype=np.float32)
    amp = 1.0
    total = 0.0
    cells = max(2, base_cells)
    for _ in range(max(1, octaves)):
        if cells > max(width, height):
            break  # finer than the pixel grid: would only alias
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
    halo = np.exp(-(dist ** 2) / (2 * 0.13 ** 2)) * 0.75 + np.exp(-(dist ** 2) / (2 * 0.42 ** 2)) * 0.16
    halo = np.broadcast_to(halo, (height, width)).astype(np.float32)
    sun = np.array(sun_rgb, dtype=np.float32)
    sky += halo[:, :, None] * sun[None, None, :] * float(sun_strength) * 0.42

    # Horizon haze band lift (aerosol scattering)
    haze = np.exp(-((yy - 0.60) ** 2) / (2 * 0.10 ** 2))
    haze = np.broadcast_to(haze, (height, width)).astype(np.float32)
    sky += haze[:, :, None] * np.array([255, 214, 176], dtype=np.float32)[None, None, :] * 0.07
    return np.clip(sky, 0, 255)


def _blur_depth(rgb: np.ndarray, depth: np.ndarray, focus: float, amount: float) -> np.ndarray:
    """Depth-of-field: blur far & near planes, keep the focal plane sharp."""
    coc = np.clip(np.abs(depth - focus) * amount, 0.0, 1.0)
    small = cv2.resize(rgb, (max(16, rgb.shape[1] // 3), max(16, rgb.shape[0] // 3)), interpolation=cv2.INTER_AREA)
    blurred = cv2.resize(small, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_CUBIC)
    blurred = cv2.GaussianBlur(blurred, (0, 0), 2.2)
    mix = np.clip(coc * 1.15, 0, 1)[:, :, None]
    return np.clip(rgb.astype(np.float32) * (1 - mix) + blurred.astype(np.float32) * mix, 0, 255).astype(np.uint8)


def _landscape_depth(height: int, width: int, horizon_y: float) -> np.ndarray:
    """
    A physically-sensible depth ramp for a landscape frame: everything at/below the horizon line sits on a
    receding ground/water plane, so depth grows smoothly from the camera (bottom of frame) to infinity
    (horizon). Using this instead of a luminance guess keeps the terrain sharp where it should be.
    """
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    below = np.clip((yy - horizon_y) / max(1e-3, 1.0 - horizon_y), 0.0, 1.0)
    # 1.0 right at the horizon (infinity) -> 0.0 at the bottom edge (closest to camera)
    depth = 1.0 - below ** 0.65
    return np.broadcast_to(depth, (height, width)).astype(np.float32)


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
    light_side: float = -1.0,
) -> np.ndarray:
    """Compose a cinematic rim-lit character silhouette (human or animal) onto the plate.

    `light_side` is -1 when the key light is to the left of the subject and +1 when it is to the right:
    a rim light belongs on the lit edge only. A ring of bright outline all the way round reads as a
    sticker, not a person standing in front of a sunset.
    """
    h, w = img_rgb.shape[:2]
    pad = int(height_px * 0.6)
    cw, ch = int(pad * 2), int(height_px * 1.25)
    layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    u = ch * 0.82  # usable body height unit
    body_top = ch - int(u * 0.98)
    # A backlit figure is a dark mass with the faintest colour cast from its own wardrobe. At 0.30 the
    # character's palette colour produced a bright blue cut-out glued to a photographic plate.
    _lit = np.clip(np.array(top_color, dtype=np.float32) / 255.0, 0.0, 1.0)
    _dark = _lit * 0.10 + np.array((0.03, 0.03, 0.04), dtype=np.float32)
    body = (int(_dark[0] * 255), int(_dark[1] * 255), int(_dark[2] * 255), int(255 * opacity))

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
    sil_mask = cv2.GaussianBlur(sil_mask, (0, 0), max(0.5, height_px * 0.0016))

    # Rim edge = dilated silhouette minus silhouette
    k = max(3, int(height_px * 0.012) | 1)
    dil = cv2.dilate(rim_mask, np.ones((k, k), np.uint8), iterations=1)
    edge = np.clip(dil - rim_mask, 0, 1)
    edge = cv2.GaussianBlur(edge, (0, 0), max(1.0, height_px * 0.006))
    edge = np.clip(edge * 0.85, 0, 1)
    # Only the edge facing the key light picks up the rim.
    _xl = np.arange(cw, dtype=np.float32)[None, :]
    _rel = (_xl - cw * 0.5) / max(4.0, cw * 0.30)
    edge = edge * np.clip(0.18 + 0.82 * (0.5 + 0.5 * light_side * _rel), 0.0, 1.0) ** 1.6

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
    region = np.clip(region + e * np.array(rim_rgb, dtype=np.float32)[None, None, :] * 0.42, 0, 255)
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
        sky_top = (38, 26, 74)
        sky_bot = (255, 138, 62)
    elif is_night:
        sky_top = (8, 12, 30)
        sky_bot = (52, 62, 96)
    elif scene.background.timeOfDay == "morning":
        sky_top = (86, 116, 190)
        sky_bot = (255, 214, 170)
    accent = hex_to_rgb(scene.background.accentColor, (255, 196, 128))
    # Horizon line (shared by the sky, the water plane and the depth-of-field ramp).
    horizon_y = 0.460 if theme not in ("ocean", "beach") else 0.415

    # --- Sky & atmosphere -------------------------------------------------
    sun_x = 0.22 + 0.55 * ((scene.index % 3) / 2.0)
    # A low sun is the single strongest "golden hour" cue: sit it just above the horizon and make it big.
    sun_y = (horizon_y - 0.075) if is_sunset else (0.20 if not is_night else 0.14)
    sky = _rayleigh_sky(
        width,
        height,
        zenith_rgb=sky_top,
        horizon_rgb=sky_bot,
        sun_x=sun_x,
        sun_y=sun_y,
        sun_rgb=(255, 206, 146) if not is_night else (196, 214, 255),
        sun_strength=0.34 if is_night else 0.34,
    )
    if theme == "space":
        sky = _rayleigh_sky(width, height, (3, 5, 16), (14, 20, 48), 0.8, 0.18, (180, 200, 255), 0.5)

    # --- Photographic cloud decks -------------------------------------------------------------
    # Clouds are the single most important realism cue, so they get proper structure: fractal fields are
    # vertically compressed toward the horizon (perspective), shaded by a fake normal derived from the
    # field's slope so tops are bright and undersides are dark, and rim-lit on the sun side.
    sun_screen = np.array([sun_x, sun_y], dtype=np.float32)
    yy_n = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    xx_n = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :]
    sky_horizon = max(1, int(height * horizon_y))

    def _cloud_field(cells: int, octaves: int = 5) -> np.ndarray:
        """
        Build the cloud noise at *sky* resolution (perspective compression), never by squashing a
        full-frame field: down-sampling high-frequency octaves is what produces the vertical
        stripe/moiré artefacts that read as a striped curtain behind the sun.
        """
        top_h = max(24, int(sky_horizon * 0.80))
        field = _fractal_noise(width, top_h, rng, octaves=octaves, base_cells=cells, persistence=0.55)
        field = cv2.GaussianBlur(field, (0, 0), max(0.9, width * 0.0022))
        out = np.empty((height, width), dtype=np.float32)
        out[:top_h] = field
        out[top_h:] = field[-1]  # fill down to the horizon line
        return out

    # Large-scale mask so the sky is not uniformly covered: real skies have expanses of open colour
    # between cloud banks, and that contrast is what makes them read as photographic.
    openness = _fractal_noise(width, height, rng, octaves=3, base_cells=2, persistence=0.5)
    openness = cv2.GaussianBlur(openness, (0, 0), max(6.0, width * 0.03))
    openness = np.clip((openness - 0.16) / 0.62, 0.0, 1.0)

    cloud_density = np.zeros((height, width), dtype=np.float32)
    decks = (
        # cells, coverage, opacity, tint
        (3, 0.30, 0.96, (196, 204, 228) if not is_sunset else (255, 168, 130)),
        (6, 0.34, 0.72, (228, 232, 246) if not is_sunset else (255, 162, 126)),
        (12, 0.38, 0.44, (242, 245, 255) if not is_sunset else (255, 198, 168)),
    )
    for deck, (cells, cover, opacity, tint) in enumerate(decks):
        field = _cloud_field(cells, octaves=5)

        # Coverage mask: soft shoulders give billowy edges rather than a flat fog.
        mask = np.clip((field - cover) / 0.20, 0.0, 1.0) ** 0.8
        mask *= openness
        mask *= np.clip(1.10 - yy_n * 1.05, 0.0, 1.0)  # fade out toward the horizon

        # Fake normal from the field gradient -> top-lit / bottom-shaded volume.
        gy, gx = np.gradient(field)
        light = np.clip(0.55 + (-gy * 26.0) + (-gx * 9.0), 0.0, 1.35)
        dist_sun = np.sqrt((xx_n - sun_screen[0]) ** 2 + ((yy_n - sun_screen[1]) * 1.6) ** 2)
        sun_lit = np.clip(1.15 - dist_sun * 1.15, 0.22, 1.15)
        shade = np.array((30, 30, 52) if not is_night else (14, 17, 30), dtype=np.float32)
        lit_col = np.array(tint if not is_night else (74, 86, 118), dtype=np.float32)
        col = shade[None, None, :] + (lit_col - shade)[None, None, :] * (light * sun_lit)[:, :, None]

        # Silver lining: bright edges where the mask transitions, strongest near the sun.
        edge = np.clip(1.0 - np.abs(mask - 0.42) * 3.4, 0.0, 1.0) * mask
        col = col + edge[:, :, None] * np.array((255, 248, 236), dtype=np.float32)[None, None, :] * (
            0.34 * sun_lit[:, :, None]
        )

        a = (mask * opacity)[:, :, None]
        sky = sky * (1.0 - a) + col * a
        cloud_density = np.clip(cloud_density + mask * opacity, 0.0, 1.0)

    # Aerial perspective right above the horizon: everything there dissolves into the haze colour.
    haze_band = np.clip(1.0 - np.abs(yy_n - horizon_y) / 0.07, 0.0, 1.0) ** 1.6
    haze_col = np.array(sky_bot, dtype=np.float32) * 0.8 + np.array((190, 190, 200), dtype=np.float32) * 0.2
    sky = sky * (1.0 - haze_band[:, :, None] * 0.20) + haze_col[None, None, :] * haze_band[:, :, None] * 0.20

    # Crepuscular rays: light escapes only through gaps in the cloud deck, so the shaft pattern is the
    # inverse of the cloud density (that dependency is what stops it looking like striped wallpaper).
    if not is_night:
        gap = np.clip(1.0 - cloud_density * 1.35, 0.0, 1.0) ** 1.5
        ang = np.arctan2(yy_n - sun_y, (xx_n - sun_x) * 1.05)
        shafts = np.zeros((height, width), dtype=np.float32)
        for k in range(4):
            jitter = (math.sin(k * 12.9898) * 43758.5453) % 1.0
            a0 = -math.pi + jitter * 2 * math.pi
            w0 = 0.34 + 0.16 * ((k * 7) % 5) / 4.0
            shafts += np.exp(-((ang - a0) ** 2) / (2 * w0 ** 2)) * (0.4 + 0.6 * jitter)
        shafts *= gap
        # Keep the effect tightly local to the sun: wide-angle wedges turn into vertical stripes far away.
        dist_sun2 = np.sqrt((xx_n - sun_x) ** 2 + ((yy_n - sun_y) * 1.4) ** 2)
        shafts *= np.clip(1.0 - dist_sun2 * 2.3, 0.0, 1.0) ** 1.5
        shafts = cv2.GaussianBlur(shafts.astype(np.float32), (0, 0), max(3.0, width * 0.010))
        sky = np.clip(sky + shafts[:, :, None] * np.array([255, 218, 172], dtype=np.float32)[None, None, :] * 0.34, 0, 255)

    # Volumetric light: a single, wide, radially-blurred glow around the sun instead of discrete bands.
    # (Discrete bands read as a striped curtain — real haze scatters smoothly around the source.)
    if not is_night:
        glow_r = np.sqrt(((xx_n - sun_x) * 1.0) ** 2 + ((yy_n - sun_y) * 0.75) ** 2)
        core = np.exp(-(glow_r ** 2) / (2 * 0.055 ** 2)) * 0.55
        wide = np.exp(-(glow_r ** 2) / (2 * 0.26 ** 2)) * 0.20
        # Slight downward bias: sunlight pools toward the horizon/water.
        downward = np.clip((yy_n - sun_y) * 1.4, 0.0, 1.0) * 0.10
        glow = np.clip(core + wide + downward, 0.0, 1.2)
        glow = cv2.GaussianBlur(glow.astype(np.float32), (0, 0), max(1.5, width * 0.004))
        sky = np.clip(
            sky + glow[:, :, None] * np.array([255, 226, 178], dtype=np.float32)[None, None, :],
            0, 255,
        )

    # Normalise the sky buffer to a plain (H, W, 3) float32 image.
    sky = np.array(sky, dtype=np.float32).reshape(height, width, 3)

    # Sun disc + tight core glow
    if not is_night:
        sun_px = (int(sun_x * width), int(sun_y * height))
        disc = max(4, int(min(width, height) * (0.042 if is_sunset else 0.024)))
        # Radial falloff bloom drawn with alpha rings (a flat circle reads as a sticker).
        sun_layer = np.zeros((height, width, 3), dtype=np.float32)
        for ring in range(disc * 7, disc, -max(1, disc // 5)):
            t = 1.0 - (ring - disc) / max(1.0, disc * 6.0)
            a = 0.030 * max(0.0, t) ** 2.4
            cv2.circle(sun_layer, sun_px, ring, (255, 200, 138), -1, lineType=cv2.LINE_AA)
            sun_layer = cv2.addWeighted(sun_layer, 1.0, sun_layer, 0.0, 0.0)
            sky = np.clip(sky + sun_layer * a, 0, 255)
            sun_layer[:] = 0
        # Hot core, slightly warm-white rather than pure white
        cv2.circle(sky, sun_px, disc, (255, 248, 226), -1, lineType=cv2.LINE_AA)
        cv2.circle(sky, sun_px, max(2, int(disc * 0.78)), (255, 255, 250), -1, lineType=cv2.LINE_AA)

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

    # --- Distant haze & mist banks ------------------------------------------------------------
    # Depth separation: a soft band of mist sitting on the horizon (misty valleys, sea haze, dust) and a
    # couple of low drifting banks in front of the far ridges. This is what makes a landscape feel deep
    # rather than like two flat halves of colour.
    horizon = int(height * horizon_y)
    haze_col = np.array(sky_bot, dtype=np.float32) * 0.62 + np.array((198, 204, 214), dtype=np.float32) * 0.38
    yy_f = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    flat = np.clip(1.0 - np.abs(yy_f - horizon_y) / 0.11, 0.0, 1.0) ** 2.0
    mist = _fractal_noise(width, height, rng, octaves=4, base_cells=5, persistence=0.55)
    mist = cv2.GaussianBlur(mist, (0, 0), max(3.0, height * 0.012))[:, :, None]
    sky = np.clip(
        sky * (1 - flat * 0.10)[:, :, None]
        + (haze_col[None, None, :] * (0.80 + 0.30 * mist)) * (flat[:, :, None] * 0.10),
        0, 255,
    )
    for bank in range(2):
        bank_y = horizon_y - 0.055 - bank * 0.05
        band = np.clip(1.0 - np.abs(yy_f - bank_y) / (0.030 + 0.012 * bank), 0.0, 1.0) ** 2.0
        band = band * _fractal_noise(width, height, rng, octaves=4, base_cells=7 + bank * 3, persistence=0.6)
        band = cv2.GaussianBlur(band.astype(np.float32), (0, 0), max(3.0, height * 0.010))
        sky = np.clip(
            sky * (1 - band[:, :, None] * 0.16)
            + np.array((230, 232, 240), dtype=np.float32)[None, None, :] * band[:, :, None] * 0.16,
            0, 255,
        )

    # --- Ground / water / city ------------------------------------------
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
        # --- Open water: perspective ripple lattice, choppy crests, sky reflection, sun glitter -------
        water_col = np.array((12, 34, 56) if is_night else (16, 62, 96), dtype=np.float32)
        water = np.ones((height, width, 3), dtype=np.float32) * water_col[None, None, :]

        # Ripples. Ocean texture at a distance is dominated by two things: (a) fine, high-frequency
        # "cat's paw" wind texture, and (b) the slow swell. Both are perspective-compressed toward the
        # horizon. Everything is smooth noise — no analytic sine terms, which create the banding/stripe
        # artefacts that make procedural water look synthetic.
        yy_w = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
        depth_t = np.clip((yy_w - horizon_y) / max(1e-3, 1.0 - horizon_y), 0.0, 1.0)
        dist = 1.0 - depth_t  # 0 at the bottom edge (near camera), 1 at the horizon

        # Fine wind texture. It is generated at the frame's own aspect (so isotropic blobs stay round)
        # and then foreshortened with an anisotropic blur that grows toward the horizon — that is what
        # compressing a water plane into perspective does, without stretching noise into vertical streaks.
        fine = _fractal_noise(width, height, rng, octaves=5, base_cells=44, persistence=0.6)
        fine = cv2.GaussianBlur(fine, (0, 0), max(0.6, width * 0.0012))
        smear = cv2.GaussianBlur(fine, (max(3, width // 220) | 1, max(5, height // 40) | 1), 0)
        fine = fine * (1.0 - dist ** 1.4) + smear * (dist ** 1.4)

        # Slow swell: broad, low-contrast, and stretched horizontally by the viewing angle.
        swell = _fractal_noise(width, height, rng, octaves=4, base_cells=7, persistence=0.55)
        swell = cv2.GaussianBlur(swell, (max(3, width // 90) | 1, max(9, height // 22) | 1), 0)
        swell = cv2.resize(swell, (width, height), interpolation=cv2.INTER_LINEAR)

        # Distance blend: fine texture is only legible near the camera; the far water is nearly flat.
        ripple = np.ascontiguousarray(
            (fine - 0.5) * (0.35 + 0.65 * (1.0 - dist) ** 1.2) + (swell - 0.5) * 0.55,
            dtype=np.float32,
        )

        # Shading: crests catch the sky light, troughs fall into shadow.
        water += ripple[:, :, None] * np.array([30, 44, 54], dtype=np.float32)[None, None, :]
        crest = np.clip((ripple - 0.10) / 0.42, 0.0, 1.0) ** 1.7
        water += crest[:, :, None] * np.array([84, 118, 134], dtype=np.float32)[None, None, :]

        # Sky reflection: strongest near the horizon (grazing angle) and weaker toward the camera.
        refl = np.ascontiguousarray(np.asarray(sky, dtype=np.float32)[::-1, :, :])
        refl = cv2.GaussianBlur(refl, (0, 0), max(2.0, height * 0.010))
        refl_w = np.clip(0.40 - depth_t * 0.08, 0.0, 0.40)
        water = water * (1.0 - refl_w[:, :, None]) + refl * refl_w[:, :, None]

        # Breaking crests: elongated whitecaps following the swell (a key ocean-read cue).
        caps = _fractal_noise(width, height, rng, octaves=3, base_cells=24, persistence=0.5)
        caps = cv2.GaussianBlur(caps, (max(5, width // 200) | 1, 1), 0)
        cap_mask = np.clip((caps * 0.55 + ripple * 0.45 - 0.66) / 0.20, 0.0, 1.0) ** 2.2
        cap_mask *= np.clip(1.05 - dist * 0.95, 0.0, 1.0)
        water = water + cap_mask[:, :, None] * np.array([188, 202, 210], dtype=np.float32)[None, None, :] * 0.30

        # Sun glitter: a vertical, widening specular path under the sun.
        sun_col = np.array((255, 226, 178) if not is_night else (186, 208, 255), dtype=np.float32)
        x_fall = np.exp(-((np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :] - sun_x) ** 2) / (2 * 0.075 ** 2))
        sparkle = np.clip((ripple * 0.5 + 0.5 - 0.62) / 0.38, 0.0, 1.0) ** 1.2
        glitter = sparkle * x_fall * np.clip(0.45 + depth_t * 1.9, 0.0, 2.2)
        water = np.clip(water + glitter[:, :, None] * sun_col[None, None, :] * 1.35, 0, 255)

        # Wet-edge darkening right under the horizon keeps the two planes visually separate.
        seam = np.clip(1.0 - np.abs(yy_w - horizon_y) / 0.035, 0.0, 1.0)
        water *= (1.0 - seam[:, :, None] * 0.22)
        water = np.array(water, dtype=np.float32).reshape(height, width, 3)
        plate = sky * (1 - mask_ground[:, :, None]) + water * mask_ground[:, :, None]

        if theme == "ocean" and scene.actions:
            # A character in an ocean shot must stand on something. Without a foreground headland the
            # figure floats at the waterline — the classic "pasted on open water" bug. A dark rocky
            # shore in the near field also frames the water instead of leaving it a flat blue field.
            gy = np.arange(height, dtype=np.float32)[:, None]
            edge_n = _fractal_noise(width, 8, rng, octaves=3, base_cells=4, persistence=0.5)[4]
            edge_n = cv2.GaussianBlur(edge_n.reshape(1, -1), (9, 1), 0)[0]
            edge = (horizon_y + 0.34) * height + (edge_n - 0.5) * height * 0.16
            shore_mask = np.clip((gy - edge[None, :]) / max(1.0, height * 0.006), 0.0, 1.0)
            rock_n = _fractal_noise(width, height, rng, octaves=4, base_cells=18, persistence=0.55)
            rock_n = cv2.GaussianBlur(rock_n, (0, 0), 1.1)
            rock_fine = _fractal_noise(width, height, rng, octaves=2, base_cells=80, persistence=0.5)
            depth_shore = np.clip((gy - edge[None, :]) / max(1.0, height * 0.4), 0.0, 1.0)
            shore_col = np.array((26, 30, 38) if is_night else (34, 38, 44), dtype=np.float32)
            shore = (
                shore_col[None, None, :]
                * (0.80 + 0.55 * rock_n[:, :, None])
                * (0.90 + 0.20 * rock_fine[:, :, None])
                * (1.0 - 0.35 * depth_shore[:, :, None])
            )
            # Wet rim along the top edge, catching the sky.
            rim = np.clip(1.0 - np.abs(gy - edge[None, :]) / max(1.0, height * 0.008), 0.0, 1.0)
            shore = shore + rim[:, :, None] * np.array((150, 168, 190), dtype=np.float32)[None, None, :] * 0.35
            plate = plate * (1 - shore_mask[:, :, None]) + shore * shore_mask[:, :, None]

        if theme == "beach":
            sand_y = int(height * 0.84)
            sand_col = np.array((206, 180, 142) if not is_night else (86, 78, 66), dtype=np.float32)
            sand_noise = _fractal_noise(width, height, rng, octaves=5, base_cells=9)
            plate[sand_y:] = sand_col[None, None, :] + (sand_noise[sand_y:, :, None] - 0.5) * 30
            # Foam line where the water meets sand
            foam = (np.clip(1.0 - np.abs(np.arange(height, dtype=np.float32) - sand_y) / 7.0, 0, 1) ** 2)[:, None]
            plate = np.clip(plate + foam[:, :, None] * np.array((236, 242, 246), dtype=np.float32)[None, None, :] * 0.8, 0, 255)

    elif theme in ("mountain", "snow"):
        # Layered ridges painted FAR to NEAR (painter's algorithm). Masks are built per column with numpy
        # (rows from the crest down) instead of polygons: a jagged skyline makes a polygon self-intersect,
        # which spills fill above the ridge line.
        plate = sky.copy()
        xs = np.arange(width, dtype=np.float32)
        ys = np.arange(height, dtype=np.float32)[:, None]
        layers = 4
        for li in range(layers - 1, -1, -1):
            far = li / float(layers - 1)  # 0 = nearest, 1 = furthest
            big = _fractal_noise(width, 32, rng, octaves=2, base_cells=4 + li, persistence=0.5)[16]
            # Ridged detail (1 - |2n-1|) is what makes a skyline read as sharp peaks instead of dunes.
            jag = _fractal_noise(width, 32, rng, octaves=3, base_cells=14 + li * 8, persistence=0.55)[16]
            detail = (1.0 - np.abs(jag * 2.0 - 1.0)) ** 1.8
            profile = big * 0.72 + detail * 0.28
            profile = cv2.GaussianBlur(profile.reshape(1, -1), (7, 1), 0)[0]
            profile = (profile - profile.min()) / max(1e-5, profile.max() - profile.min())

            # Perspective: the furthest ridge is the tallest and the lightest, and each nearer ridge
            # sits lower and darker until the nearest one is a silhouette along the valley floor.
            base_y = horizon_y + (1.0 - far) * 0.035
            amp = 0.10 + far * 0.20
            crest = np.clip((base_y - profile * amp) * height, height * 0.03, height * 0.90)

            # Rock colour with aerial perspective toward neutral blue-grey haze. The near ridge is a
            # dark silhouette; each further ridge steps up in value and down in saturation, which is the
            # only cue that separates four ridges stacked on top of each other.
            aerial = float(far ** 1.15 * 0.58)
            haze = np.array((132, 152, 184), dtype=np.float32)
            if theme == "snow":
                rock = np.array((92, 106, 134), dtype=np.float32)
            else:
                rock = np.array((60, 70, 92), dtype=np.float32) * (0.82 + 0.30 * far)
            rock = rock * (1 - aerial) + haze * aerial

            mask = (ys >= crest[None, :]).astype(np.float32)[:, :, None]

            # Shading is a function of absolute height in frame (light near the horizon, darker toward the
            # foreground) plus large-scale face lighting from the ridge's *blurred* horizontal slope.
            # Shading keyed to each column's own crest produces thin vertical stripes along a jagged
            # skyline, which is exactly what a mountain must not look like.
            depth_abs = np.clip((ys - height * 0.06) / max(1.0, height * 0.5), 0.0, 1.0)
            ramp = (1.14 - 0.46 * depth_abs ** 0.9)[:, :, None]

            # Light gathers just under the crest line (that band is what makes the ridge look lit from
            # behind) and falls away with depth. NOTE: never light a ridge as a function of x alone — a
            # column-constant shade is a vertical stripe, which is the fastest way to ruin a mountain.
            depth_in = np.clip((ys - crest[None, :]) / max(1.0, height * 0.26), 0.0, 1.0)
            crest_light = np.exp(-depth_in ** 1.4 * 2.2)[:, :, None]

            # Rock texture: fine 2D fractal detail so the slope is not a smooth gradient (which bands).
            # Two scales: gullies/faces plus a finer grain, so the near ridge has structure all the way
            # down instead of one soft value ramp.
            tex = _fractal_noise(width, height, rng, octaves=4, base_cells=16 + li * 5, persistence=0.55)
            tex = cv2.GaussianBlur(tex, (0, 0), 1.2)
            grain = _fractal_noise(width, height, rng, octaves=3, base_cells=110 + li * 15, persistence=0.55)
            grain = cv2.GaussianBlur(grain, (0, 0), 0.5)
            # The nearer the ridge, the more contrast its faces carry (aerial perspective flattens the
            # far ones). Still isotropic noise — stretching it vertically would stripe the slope.
            tex_amp = 0.20 + 0.30 * (1.0 - far)
            tex3 = ((1.0 - tex_amp * 0.5 + tex_amp * tex) * (0.84 + 0.32 * grain))[:, :, None]
            # Broad directional falloff toward the sun's side of the frame. Deliberately wide (hundreds of
            # pixels) and low amplitude: a slow lighting gradient, not a per-column shade.
            sun_fall = 1.0 + 0.22 * np.exp(-(((xx_n - sun_x) * 1.1) ** 2) / (2 * 0.42 ** 2))
            body = (
                rock[None, None, :]
                * ramp
                * tex3
                * (0.88 + 0.30 * crest_light)
                * sun_fall[:, :, None]
            )
            plate = plate * (1 - mask) + body * mask

            # Snow cap: only the top slice of that ridge, and never the whole layer.
            span = float(crest.max() - crest.min())
            if span > height * (0.10 if theme == "snow" else 0.16) and far > 0.6:
                # Per-column snow line a fixed depth below each crest: the cap hugs the skyline and is
                # always visible regardless of how jagged that particular ridge happens to be.
                snow_line = crest + height * (0.030 if theme != "snow" else 0.048)
                cap = ((ys >= crest[None, :]) & (ys <= snow_line[None, :])).astype(np.float32)[:, :, None]
                # Break the cap edge up so it follows the rock, not a horizontal ruler line.
                # Break the cap's lower edge up so it follows the rock instead of reading as a ribbon,
                # and let a 2D field eat holes in it so the snow is patchy (a constant-thickness band
                # hugging the skyline looks like it was drawn with a pen).
                cap *= np.clip((detail[None, :, None] - 0.15) * 1.7, 0.0, 1.0)
                snow_tex = _fractal_noise(width, height, rng, octaves=4, base_cells=18, persistence=0.55)
                snow_tex = cv2.GaussianBlur(snow_tex, (0, 0), 1.6)
                cap *= np.clip((snow_tex[:, :, None] - 0.34) * 3.2, 0.0, 1.0)
                cap = np.clip(cap, 0, 1) * 0.80
                snow_col = np.array((232, 239, 250), dtype=np.float32) * (1 - aerial * 0.6) \
                    + np.array((186, 202, 226), dtype=np.float32) * (aerial * 0.6)
                plate = plate * (1 - cap) + snow_col[None, None, :] * cap

            # Valley mist: a soft horizontal band just below this layer's crest. Keyed to the layer's
            # *mean* crest (a constant), never to the per-column crest, which would draw vertical columns.
            if li > 0:
                band_center = float(crest.mean()) / height + 0.012 + (1.0 - far) * 0.03
                band_w = 0.020 + 0.030 * far
                fmask = np.exp(-((yy_f - band_center) ** 2) / (2 * band_w ** 2))
                fmask = np.broadcast_to(fmask, (height, width)).astype(np.float32)
                # Drift the band laterally so it looks like moving valley cloud, not a vignette.
                drift = _fractal_noise(width, height, rng, octaves=3, base_cells=6, persistence=0.5)
                fmask = fmask * np.clip(0.45 + 1.1 * drift, 0.0, 1.0)
                fmask = cv2.GaussianBlur(fmask, (0, 0), max(2.0, height * 0.014))
                fmask = (fmask * (0.34 * far + 0.06))[:, :, None]
                mist_col = np.array((214, 222, 238), dtype=np.float32)
                plate = plate * (1 - fmask) + mist_col[None, None, :] * fmask

            # Sunlit rim along the crest, on the sun's side only. A full outline reads as a drawn
            # contour line; a partial one reads as the sun catching the ridge.
            rim = np.zeros((height, width), dtype=np.float32)
            pts = np.stack([xs, crest], axis=1).astype(np.int32)
            cv2.polylines(rim, [pts.reshape(-1, 1, 2)], False, 1.0, max(1, int(height * 0.0018)),
                          lineType=cv2.LINE_AA)
            rim = cv2.GaussianBlur(rim, (0, 0), max(0.7, height * 0.0012))
            sun_side = np.clip(1.0 - np.abs(xs / width - sun_x) * 1.7, 0.0, 1.0)
            rim = rim * (0.15 + 0.85 * sun_side)[None, :]
            rim = rim[:, :, None]
            rim_col = np.array((255, 226, 186) if not is_night else (168, 194, 255), dtype=np.float32)
            plate = np.clip(plate + rim * rim_col[None, None, :] * (0.22 * (0.35 + 0.65 * far)), 0, 255)

        # Foreground slope the subject stands on. Its top edge is a soft curve: a flat horizontal band
        # with a razor edge reads as a rectangle pasted over the mountains.
        ground_y = int(height * 0.80)
        gy = np.arange(height, dtype=np.float32)[:, None]
        edge_n = _fractal_noise(width, 8, rng, octaves=2, base_cells=3, persistence=0.5)[4]
        edge = ground_y + (edge_n - 0.5) * height * 0.07
        slope_mask = np.clip((gy - edge[None, :]) / max(1.0, height * 0.014), 0.0, 1.0)[:, :, None]
        g_noise = _fractal_noise(width, height, rng, octaves=4, base_cells=20, persistence=0.55)
        g_fine = _fractal_noise(width, height, rng, octaves=2, base_cells=64, persistence=0.5)
        depth_g = np.clip((gy - ground_y) / max(1.0, height - ground_y), 0.0, 1.0)
        if theme == "snow":
            g_col = np.array((150, 166, 194), dtype=np.float32)
        else:
            g_col = np.array((48, 58, 54), dtype=np.float32)
        # Lit toward the ridge, shaded near camera; the subject then reads as a silhouette.
        light = (0.68 + 0.44 * (1.0 - depth_g))[:, :, None]
        ground = (
            g_col[None, None, :]
            * light
            * (0.82 + 0.28 * g_noise[:, :, None])
            * (0.92 + 0.16 * g_fine[:, :, None])
        )
        plate = plate * (1 - slope_mask) + ground * slope_mask

        # Haze where the slope meets the ridge base, so the foreground is not glued on.
        seam = np.exp(-((yy_f - (ground_y / height - 0.005)) ** 2) / (2 * 0.016 ** 2))
        seam = cv2.GaussianBlur(np.broadcast_to(seam, (height, width)).astype(np.float32), (0, 0), height * 0.008)
        seam = (seam * 0.13)[:, :, None]
        plate = plate * (1 - seam) + np.array((188, 200, 220), dtype=np.float32)[None, None, :] * seam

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
        # The theme palettes are written for the cartoon engines and are far too saturated and bright to
        # photograph: pull the ground toward a dark, slightly warm neutral, then re-light it below.
        _lum = float(tone.mean())
        tone = tone * 0.20 + np.array((_lum, _lum * 0.92, _lum * 0.66), dtype=np.float32) * 0.80
        tone *= 0.60
        if is_night:
            tone *= 0.45
        elif is_sunset:
            tone = tone * np.array((1.16, 0.94, 0.68), dtype=np.float32)
        field = _fractal_noise(width, height, rng, octaves=5, base_cells=7, persistence=0.58)
        blades = _fractal_noise(width, height, rng, octaves=3, base_cells=26)

        # Perspective. A flat noise field has the same feature size at the bottom of the frame as at the
        # horizon, which is the single most obvious "this is not a photograph" tell on a ground plane.
        # Remapping the rows non-linearly compresses the far ground and magnifies the near ground, so
        # clumps grow toward the camera.
        _gy = np.arange(height, dtype=np.float32)[:, None]
        _t = np.clip((_gy - horizon) / max(1.0, height - horizon), 0.0, 1.0)
        _src = (horizon + (_t ** 0.45) * (height - horizon)).astype(np.float32)
        _map = np.repeat(_src, width, axis=1)
        _idx = np.tile(np.arange(width, dtype=np.float32)[None, :], (height, 1))
        field = cv2.remap(field, _idx, _map, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        blades = cv2.remap(blades, _idx, _map, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)

        ground = np.ones((height, width, 3), dtype=np.float32) * tone[None, None, :]
        ground += (field[:, :, None] - 0.5) * np.array([34, 40, 26], dtype=np.float32)[None, None, :]
        # Grass / foliage texture near camera
        ground += (blades[:, :, None] - 0.5) * np.array([22, 30, 14], dtype=np.float32)[None, None, :]
        # The ground recedes into the same haze as the treeline, so it never reads as a flat green carpet.
        _ground_depth = np.clip((_gy - horizon) / max(1.0, height - horizon), 0.0, 1.0)
        _far_fog = np.clip(1.0 - _ground_depth / 0.26, 0.0, 1.0) ** 1.8
        _fog_col = np.array(sky_bot if sky_bot is not None else (150, 170, 190), dtype=np.float32)
        _fog_w = (_far_fog * 0.34)[:, :, None]
        ground = ground * (1 - _fog_w) + _fog_col[None, None, :] * _fog_w
        if theme in ("meadow", "garden", "forest"):
            # Grass. A pure noise field never reads as grass: the eye needs directional blades, dense and
            # long near the camera and thinning out with distance.
            stroke_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            sd = ImageDraw.Draw(stroke_layer)
            n_strokes = 900 if width >= 900 else 420
            for _ in range(n_strokes):
                gx = rng.random()
                gt = rng.random() ** 0.55  # biased toward the camera
                gy_px = horizon + gt * (height - horizon)
                blade_h = (2.0 + 13.0 * gt) * (height / 540.0)
                lean = (rng.random() - 0.5) * blade_h * 0.55
                shade = 0.45 + 1.05 * rng.random()
                base = np.clip(tone * shade * (0.55 + 0.9 * gt), 0, 255)
                # Alternating warm/cool blades read as separate stems instead of a tint over the ground.
                base = np.clip(
                    base + (np.array((18, 12, -10), dtype=np.float32) if rng.random() < 0.5
                            else np.array((-14, -10, 6), dtype=np.float32)),
                    0, 255,
                )
                alpha = int(np.clip(150 + 105 * gt, 0, 255))
                sd.line(
                    [(gx * width, gy_px), (gx * width + lean, gy_px - blade_h)],
                    fill=(int(base[0]), int(base[1]), int(base[2]), alpha),
                    width=max(1, int(blade_h * 0.22)),
                )
            stroke_arr = np.asarray(stroke_layer.filter(ImageFilter.GaussianBlur(0.6)), dtype=np.float32)
            sa = (stroke_arr[:, :, 3] / 255.0)[:, :, None] * mask_ground[:, :, None]
            ground = ground * (1 - sa) + stroke_arr[:, :, :3] * sa

        plate = plate * (1 - mask_ground[:, :, None]) + ground * mask_ground[:, :, None]
        # Tree-line on the horizon. Conifers read as a forest; lollipop trees read as placeholder art.
        # Distant ranks are hazier and smaller, giving the treeline real depth.
        _is_wood = bool(theme in ("forest", "garden", "castle"))
        if not _is_wood:
            # Rolling distance: two soft ridges, the far one hazier, so an open meadow has depth
            # without a wall of trees standing in it.
            _hx = np.arange(width, dtype=np.float32)
            _hy = np.arange(height, dtype=np.float32)[:, None]
            for _k in range(2):
                _prof = _fractal_noise(width, 16, rng, octaves=3, base_cells=3 + _k * 2, persistence=0.5)[8]
                _prof = cv2.GaussianBlur(_prof.reshape(1, -1), (0, 0), max(2.0, width * 0.006))[0]
                _prof = (_prof - _prof.min()) / max(1e-5, _prof.max() - _prof.min())
                _crest = horizon - (0.045 - _k * 0.020) * height - _prof * height * (0.055 - _k * 0.022)
                _m = np.clip((_hy - _crest[None, :]) / max(1.0, height * 0.004), 0.0, 1.0)[:, :, None]
                _haze = 0.55 if _k == 0 else 0.30
                _hill = np.array(sky_bot, dtype=np.float32) * 0.62 + tone * 0.55
                _hill = _hill * (1 - _haze) + np.array(sky_bot, dtype=np.float32) * _haze
                plate = plate * (1 - _m) + _hill[None, None, :] * _m
        for rank in range(2 if _is_wood else 0):
            depth_rank = 1 - rank * 0.55
            step = max(16, int(width / (46 * depth_rank)))
            base_h = height * (0.10 + 0.11 * depth_rank) * (1.0 if _is_wood else 0.55)
            for tx in range(-step, width + step, step):
                jitter = int(rng.integers(0, step))
                x = tx + jitter
                th = int(base_h * (0.65 + 0.55 * rng.random()))
                tw = max(4, int(step * (0.55 + 0.35 * rng.random())))
                base_y = horizon + int(rng.integers(-2, 6))
                haze = 0.45 if rank else 0.0
                if is_night:
                    col = np.array((14, 20, 26), dtype=np.float32)
                elif is_sunset:
                    col = np.array((58, 52, 38), dtype=np.float32)
                else:
                    col = np.array((34, 46, 40), dtype=np.float32)
                col = col * (1 - haze) + np.array(sky_bot, dtype=np.float32) * haze * 0.7
                col_u8 = tuple(int(v) for v in np.clip(col, 0, 255))
                # Trunk
                cv2.line(plate, (x, base_y), (x, base_y - th // 3), col_u8, max(2, tw // 4))
                # Three stacked conifer tiers
                for tier in range(3):
                    tier_y = base_y - int(th * (0.22 + 0.26 * tier))
                    tier_w = int(tw * (1.0 - 0.24 * tier))
                    cv2.fillPoly(
                        plate,
                        [np.array([
                            (x - tier_w, tier_y),
                            (x + tier_w, tier_y),
                            (x, tier_y - int(th * 0.42)),
                        ], dtype=np.int32)],
                        col_u8,
                        lineType=cv2.LINE_AA,
                    )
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
                    Image.alpha_composite(
                        Image.fromarray(np.clip(plate, 0, 255).astype(np.uint8)).convert("RGBA"),
                        shaft.filter(ImageFilter.GaussianBlur(9)),
                    ),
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

    # --- Atmospheric light spill -------------------------------------------------------------
    # A broad, soft veil of light around the sun (screen-blended). Deliberately smooth: hard radial
    # polygons read as a striped curtain, which is the classic tell of procedural "god rays".
    if not is_night:
        veil = np.zeros((height, width), dtype=np.float32)
        d = np.sqrt(((xx_n - sun_x) * 1.0) ** 2 + ((yy_n - sun_y) * 0.80) ** 2)
        veil += np.exp(-(d ** 2) / (2 * (0.16 if is_sunset else 0.12) ** 2)) * (0.16 if is_sunset else 0.10)
        veil = cv2.GaussianBlur(veil, (0, 0), max(2.0, width * 0.01))
        plate = np.clip(
            plate + veil[:, :, None] * np.array([255, 224, 186], dtype=np.float32)[None, None, :], 0, 255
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
        plate = _draw_silhouette_subject(
            plate, species, x_px, base_px, subj_h, top_col, brim,
            flip=act.flipX, light_side=(-1.0 if sun_x * width < x_px else 1.0),
        )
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
                Image.fromarray(np.clip(plate, 0, 255).astype(np.uint8)).convert("RGBA"),
                shadow.filter(ImageFilter.GaussianBlur(max(2, subj_h // 22))),
            ),
            dtype=np.float32,
        )[:, :, :3]

    # --- Cinematic post: bloom, depth of field, ACES-ish grade ------------
    f = plate.astype(np.float32)
    bright = np.clip(f - 205.0, 0, 255)
    bloom = cv2.GaussianBlur(bright, (0, 0), max(1.5, width * 0.006))
    f = np.clip(f + bloom * 0.30, 0, 255)

    # Depth of field: focus on the mid-ground, let the far horizon soften slightly. Geometric, not
    # luminance-based, so the water/terrain texture is never smeared into mush.
    depth_est = _landscape_depth(height, width, horizon_y)
    focus = 0.55
    f = _blur_depth(np.clip(f, 0, 255).astype(np.uint8), depth_est, focus=focus, amount=0.20).astype(np.float32)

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
    f = cv2.cvtColor(np.clip(hsv, 0, 255).astype(np.uint8), cv2.COLOR_HSV2RGB).astype(np.float32)

    # Dither: a sub-LSB noise floor stops the smooth sky/rock gradients from banding once the contrast
    # curve and unsharp mask below stretch them.
    dither = np.random.default_rng(1234).normal(0.0, 1.1, (height, width, 3)).astype(np.float32)
    f = np.clip(f + dither, 0, 255)

    # Local contrast (unsharp mask) before the S-curve: the procedural plate is soft by nature, and this
    # restores a crisp "photographic" bite without adding noise.
    soft = cv2.GaussianBlur(np.clip(f, 0, 255).astype(np.uint8), (0, 0), max(1.2, width * 0.0016))
    f = np.clip(f + (f - soft.astype(np.float32)) * 0.55, 0, 255)
    # Slight contrast S-curve
    f = np.clip((f / 255.0 - 0.5) * 1.30 + 0.5, 0, 1) * 255.0
    f = np.clip(f * 0.96 + 4, 0, 255)
    # Always clip immediately before the uint8 cast: a negative float wraps to a bright colour (which is
    # how a dark forest floor ended up speckled with pure-red "gravel").
    return np.clip(f, 0, 255).astype(np.uint8)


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
