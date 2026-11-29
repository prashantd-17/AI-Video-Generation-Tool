"""Engine 7 — Image-to-Video 2.5D Depth-Heuristic Parallax, Camera Pan/Zoom & Atmospheric Motion."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import cv2
import numpy as np
from PIL import Image

from workers.audio.tts_engine import build_scene_audio_track
from workers.common.config import SceneSpec, StoryProductionPlan, VoiceProfile, parse_resolution
from workers.common.drawing import draw_subtitle_overlay, render_multiplane_background
from workers.compositor.ffmpeg_compositor import encode_frames_to_scene_mp4


def _compute_pseudo_depth_map(rgb: np.ndarray) -> np.ndarray:
    """
    Estimate a smooth normalized [0..1] foreground saliency + vertical perspective depth map
    using OpenCV Laplacian focus + center-bottom foreground prior (100% CPU, <15ms).
    """
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    lap = np.abs(cv2.Laplacian(gray, cv2.CV_32F, ksize=3))
    lap_smooth = cv2.GaussianBlur(lap, (31, 31), 0)
    if float(lap_smooth.max()) > 1e-5:
        lap_smooth /= float(lap_smooth.max())

    # Vertical perspective gradient (lower = closer) + center subject bias
    yy = np.linspace(0.15, 0.95, h, dtype=np.float32)[:, None]
    xx = 1.0 - 0.35 * np.abs(np.linspace(-1.0, 1.0, w, dtype=np.float32))[None, :]
    prior = np.clip(yy * xx, 0.0, 1.0)

    depth = 0.55 * prior + 0.45 * lap_smooth
    depth = cv2.GaussianBlur(depth, (45, 45), 0)
    d_min, d_max = float(depth.min()), float(depth.max())
    if d_max - d_min > 1e-5:
        depth = (depth - d_min) / (d_max - d_min)
    return depth.astype(np.float32)


def _iter_i2v_frames(
    base_rgb: np.ndarray,
    depth_map: np.ndarray,
    scene: SceneSpec,
    width: int,
    height: int,
    fps: int,
    actual_duration: float,
    subtitles: list[dict[str, Any]],
    subtitles_enabled: bool,
) -> Iterator[np.ndarray]:
    total_frames = max(1, int(round(actual_duration * fps)))
    # Overscan source by 14% so parallax + pan never expose black borders
    over_w, over_h = int(width * 1.14), int(height * 1.14)
    src_over = cv2.resize(base_rgb, (over_w, over_h), interpolation=cv2.INTER_CUBIC)
    depth_over = cv2.resize(depth_map, (over_w, over_h), interpolation=cv2.INTER_LINEAR)

    grid_x, grid_y = np.meshgrid(np.arange(over_w, dtype=np.float32), np.arange(over_h, dtype=np.float32))

    for f_idx in range(total_frames):
        t = f_idx / float(fps)
        prog = min(1.0, t / max(0.01, actual_duration))
        ease = 0.5 - 0.5 * math.cos(math.pi * prog)

        # Differential 2.5D parallax shift (foreground moves faster than distant background)
        shift_amp_x = (ease - 0.5) * width * 0.045 + math.sin(t * 0.9) * width * 0.008
        shift_amp_y = math.cos(t * 0.7) * height * 0.006

        # The warp is a resampling map, so it needs real *pixel* displacements (applied in the overscan
        # space). Multiplying the normalised 0..1 depth straight in gives a pixel offset of well under one
        # pixel — visually a static frame — while clamping the map away from the image area, which is what
        # produced coloured smears near the borders.
        map_x = grid_x - depth_over * (shift_amp_x * over_w / max(1.0, width))
        map_y = grid_y - depth_over * (shift_amp_y * over_h / max(1.0, height))
        warped = cv2.remap(src_over, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)

        # Smooth camera zoom + pan crop back to (width, height)
        zoom = 1.0 + 0.08 * ease
        crop_w = min(over_w, max(64, int(over_w / zoom)))
        crop_h = min(over_h, max(64, int(over_h / zoom)))
        pan_norm = scene.camera.panXStart + (scene.camera.panXEnd - scene.camera.panXStart) * ease
        cx = over_w // 2 + int(pan_norm * (over_w - crop_w) * 0.45)
        cy = over_h // 2
        x0 = max(0, min(over_w - crop_w, cx - crop_w // 2))
        y0 = max(0, min(over_h - crop_h, cy - crop_h // 2))

        cropped = warped[y0 : y0 + crop_h, x0 : x0 + crop_w]
        out_rgb = cv2.resize(cropped, (width, height), interpolation=cv2.INTER_LINEAR)

        img = Image.fromarray(out_rgb).convert("RGBA")
        if subtitles_enabled:
            draw_subtitle_overlay(img, subtitles, t)

        yield np.asarray(img.convert("RGB"), dtype=np.uint8)


def render_image_to_video_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    source_image_path: Optional[str] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    width, height = parse_resolution(plan.project.resolution, plan.project.aspectRatio)
    fps = plan.project.fps

    img_candidate = source_image_path or scene.background.imagePath
    if img_candidate and Path(img_candidate).is_file():
        pil_src = Image.open(img_candidate).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        base_rgb = np.asarray(pil_src, dtype=np.uint8)
    else:
        # Synthesize rich procedural keyframe artwork when no custom photo was uploaded
        pil_bg = render_multiplane_background(width, height, scene.background, t=1.2, pan_x=0.0).convert("RGB")
        base_rgb = np.asarray(pil_bg, dtype=np.uint8)

    depth_map = _compute_pseudo_depth_map(base_rgb)

    voices_map: dict[str, VoiceProfile] = {"narrator": VoiceProfile(voiceId="en-us-narrator")}
    for c in plan.characters:
        voices_map[c.characterId] = c.voice

    audio_bundle = build_scene_audio_track(
        scene_dir=scene_work_dir,
        narration=scene.narration,
        dialogue=[d.model_dump() for d in scene.dialogue],
        voices_by_character=voices_map,
        target_duration=scene.duration,
        music_mood="cinematic" if plan.project.category == "cinematic" else scene.audio.musicMood,
        music_volume=scene.audio.musicVolume,
        sfx_list=scene.audio.sfx,
        music_enabled=plan.project.musicEnabled,
    )

    frames = _iter_i2v_frames(
        base_rgb=base_rgb,
        depth_map=depth_map,
        scene=scene,
        width=width,
        height=height,
        fps=fps,
        actual_duration=float(audio_bundle["actualDuration"]),
        subtitles=audio_bundle["subtitles"],
        subtitles_enabled=plan.project.subtitlesEnabled,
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
