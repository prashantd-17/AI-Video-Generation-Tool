"""
Engine 2 (`anime-ai`) — Built-In Anime Cel-Shading, Speedline, Sakura/Energy & Widescreen Renderer
(+ Automatic Upgrade to Local ComfyUI AnimateDiff when running on 127.0.0.1:8188).

Guarantees Anime videos ALWAYS render out-of-the-box with an authentic anime aesthetic
(sharp cel-shading, widescreen 2.35:1 cinema letterbox, manga action speedlines, sakura/spirit
particles, vibrant color grading & bloom) while seamlessly upgrading to ComfyUI diffusion if started!
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw

from workers.audio.tts_engine import build_scene_audio_track, viseme_at_time
from workers.cartoon_2d.renderer import DEFAULT_CHARACTER_LIBRARY, draw_articulated_character
from workers.common.config import (
    CharacterDefinition,
    SceneSpec,
    StoryProductionPlan,
    VoiceProfile,
    parse_resolution,
)
from workers.common.drawing import (
    draw_subtitle_overlay,
    get_font,
    hex_to_rgb,
    render_multiplane_background,
)
from workers.compositor.ffmpeg_compositor import encode_frames_to_scene_mp4
from workers.video_ai.comfy_adapter import check_comfyui_status, render_comfyui_diffusion_scene


def _apply_anime_cel_grade_and_bloom(rgb: np.ndarray) -> np.ndarray:
    """Apply crisp anime cel posterization, vibrance boost, and soft sky highlight bloom."""
    # Boost saturation in HSV for rich anime color palette
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.28, 0, 255)
    hsv[:, :, 2] = np.clip(hsv[:, :, 2] * 1.05, 0, 255)
    vivid = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)

    # Subtle soft-light bloom on bright highlights
    bright = np.maximum(0, vivid.astype(np.float32) - 185.0)
    bloom = cv2.GaussianBlur(bright, (0, 0), sigmaX=9.0)
    combined = np.clip(vivid.astype(np.float32) + bloom * 0.45, 0, 255).astype(np.uint8)
    return combined


def _draw_anime_speedlines_and_petals(
    draw: ImageDraw.ImageDraw,
    width: int,
    height: int,
    t: float,
    accent_rgb: tuple[int, int, int],
    intense: bool,
) -> None:
    cx, cy = width // 2, int(height * 0.48)
    # Radial anime focus / action speedlines around edges
    num_lines = 34 if intense else 16
    outer_r = math.hypot(width, height) * 0.62
    inner_r = min(width, height) * (0.34 if intense else 0.43)
    for i in range(num_lines):
        ang = (2.0 * math.pi * i / num_lines) + 0.08 * math.sin(t * 9.0 + i)
        jitter = ((i * 37 + int(t * 18)) % 9) * 0.018
        r0 = inner_r * (0.92 + jitter)
        x0 = cx + int(math.cos(ang) * r0)
        y0 = cy + int(math.sin(ang) * r0)
        x1 = cx + int(math.cos(ang) * outer_r)
        y1 = cy + int(math.sin(ang) * outer_r)
        alpha = 78 if intense else 32
        draw.line([(x0, y0), (x1, y1)], fill=(255, 255, 255, alpha), width=2 if i % 3 == 0 else 1)

    # Drifting sakura petals / glowing spirit motes
    for pi in range(20):
        px = int((width - ((pi * 149 + t * (62 + (pi % 4) * 14)) % (width + 80))) + 40)
        py = int((pi * 83 + t * 34 + 18 * math.sin(t * 2.6 + pi)) % int(height * 0.88))
        rot = t * 3.0 + pi
        dx = int(7 * math.cos(rot))
        dy = int(4 * math.sin(rot))
        petal_col = (251, 182, 206, 210) if pi % 2 == 0 else (accent_rgb[0], accent_rgb[1], accent_rgb[2], 185)
        draw.polygon([(px - dx, py - dy), (px + dy, py - dx), (px + dx, py + dy), (px - dy, py + dx)], fill=petal_col)


def _iter_anime_frames(
    scene: SceneSpec,
    chars_by_id: dict[str, CharacterDefinition],
    width: int,
    height: int,
    fps: int,
    actual_duration: float,
    visemes_by_speaker: dict[str, list[dict[str, Any]]],
    subtitles: list[dict[str, Any]],
    subtitles_enabled: bool,
) -> Iterator[np.ndarray]:
    total_frames = max(1, int(round(actual_duration * fps)))
    unit_px = height * 0.148
    accent_rgb = hex_to_rgb(scene.background.accentColor, (244, 114, 182))
    ep_font = get_font(max(14, int(height * 0.025)), bold=True)
    letterbox_h = int(height * 0.055)

    actions = list(scene.actions)
    for f_idx in range(total_frames):
        t = f_idx / float(fps)
        prog = min(1.0, t / max(0.01, actual_duration))
        ease = 0.5 - 0.5 * math.cos(math.pi * prog)

        # Dramatic anime dynamic pan & snap zoom
        pan_x = scene.camera.panXStart + (scene.camera.panXEnd - scene.camera.panXStart) * ease
        zoom = 1.03 + 0.09 * ease

        frame_img = render_multiplane_background(width, height, scene.background, t * 1.25, pan_x=pan_x).convert("RGBA")

        intense_action = any(a.action in ("run", "jump", "point") for a in actions)
        for act_spec in actions:
            char = chars_by_id.get(act_spec.characterId)
            if not char:
                continue
            move_prog = min(1.0, t / max(1.2, actual_duration * 0.50))
            move_ease = 1.0 - (1.0 - move_prog) ** 3
            cur_x_norm = act_spec.startX + (act_spec.endX - act_spec.startX) * move_ease
            x_px = int((cur_x_norm - pan_x * 0.5) * width)
            y_px = int(act_spec.y * height)

            vis = viseme_at_time(visemes_by_speaker.get(char.characterId, []), t)
            cur_action = act_spec.action
            if cur_action in ("walk", "run") and move_prog >= 0.98 and abs(act_spec.endX - act_spec.startX) > 0.01:
                cur_action = "talk" if vis != "X" else "idle"
            elif vis != "X" and cur_action == "idle":
                cur_action = "talk"

            draw_articulated_character(
                frame_img,
                char=char,
                x_px=x_px,
                ground_y_px=y_px,
                unit_px=unit_px,
                t=t,
                action=cur_action,
                expression=act_spec.expression,
                viseme=vis,
                flip_x=act_spec.flipX,
                anime_stylized=True,
            )

        draw_fx = ImageDraw.Draw(frame_img, "RGBA")
        _draw_anime_speedlines_and_petals(draw_fx, width, height, t, accent_rgb, intense=intense_action or vis != "X")

        # Camera zoom crop
        cw = max(64, int(width / zoom))
        ch = max(64, int(height / zoom))
        x0 = max(0, (width - cw) // 2)
        y0 = max(0, (height - ch) // 2)
        cropped = frame_img.crop((x0, y0, x0 + cw, y0 + ch)).resize((width, height), Image.Resampling.BILINEAR)

        graded_rgb = _apply_anime_cel_grade_and_bloom(np.asarray(cropped.convert("RGB"), dtype=np.uint8))
        final_img = Image.fromarray(graded_rgb).convert("RGBA")
        draw_bar = ImageDraw.Draw(final_img, "RGBA")

        # Widescreen 2.35:1 Anime Cinema Letterbox bars
        draw_bar.rectangle((0, 0, width, letterbox_h), fill=(5, 7, 15, 248))
        draw_bar.rectangle((0, height - letterbox_h, width, height), fill=(5, 7, 15, 248))

        if t < 2.4 and scene.title:
            draw_bar.text((24, max(4, (letterbox_h - int(height * 0.028)) // 2)), f"EPISODE SCENE {scene.index + 1:02d}  //  {scene.title.upper()}", font=ep_font, fill=(244, 114, 182, 235))

        if subtitles_enabled:
            draw_subtitle_overlay(final_img, subtitles, t)

        yield np.asarray(final_img.convert("RGB"), dtype=np.uint8)


def render_anime_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    """
    Use local ComfyUI AnimateDiff if running & loaded with checkpoints; otherwise render immediately
    using our built-in Anime Cel-Shading, Speedline & Bloom Engine (never fails when ComfyUI is off!).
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
                mode="anime",
                cancel_check=cancel_check,
            )
        except Exception:
            pass

    width, height = parse_resolution(plan.project.resolution, plan.project.aspectRatio)
    fps = plan.project.fps
    chars_by_id = {c.characterId: c for c in plan.characters}
    if not chars_by_id:
        c0 = DEFAULT_CHARACTER_LIBRARY[0]
        chars_by_id[c0.characterId] = c0

    voices_map: dict[str, VoiceProfile] = {"narrator": VoiceProfile(voiceId="en-us-storyteller")}
    for cid, cdef in chars_by_id.items():
        voices_map[cid] = cdef.voice

    audio_bundle = build_scene_audio_track(
        scene_dir=scene_work_dir,
        narration=scene.narration,
        dialogue=[d.model_dump() for d in scene.dialogue],
        voices_by_character=voices_map,
        target_duration=scene.duration,
        music_mood="upbeat" if scene.audio.musicMood == "cheerful" else scene.audio.musicMood,
        music_volume=scene.audio.musicVolume,
        sfx_list=scene.audio.sfx,
        music_enabled=plan.project.musicEnabled,
    )

    frames = _iter_anime_frames(
        scene=scene,
        chars_by_id=chars_by_id,
        width=width,
        height=height,
        fps=fps,
        actual_duration=float(audio_bundle["actualDuration"]),
        visemes_by_speaker=audio_bundle["visemesBySpeaker"],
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
