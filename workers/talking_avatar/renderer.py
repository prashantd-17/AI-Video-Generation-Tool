"""Engine 6 — Talking Characters & Avatars Renderer (Offline TTS + Lip-Sync + Head/Eye/Gesture Rig)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import numpy as np
from PIL import Image, ImageDraw

from workers.audio.tts_engine import build_scene_audio_track, viseme_at_time
from workers.cartoon_2d.renderer import DEFAULT_CHARACTER_LIBRARY, draw_articulated_character
from workers.common.config import SceneSpec, StoryProductionPlan, VoiceProfile, parse_resolution
from workers.common.drawing import (
    build_vertical_gradient,
    draw_subtitle_overlay,
    get_font,
    hex_to_rgb,
    wrap_text_lines,
)
from workers.compositor.ffmpeg_compositor import encode_frames_to_scene_mp4


def _iter_avatar_frames(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    width: int,
    height: int,
    fps: int,
    actual_duration: float,
    visemes_by_speaker: dict[str, list[dict[str, Any]]],
    subtitles: list[dict[str, Any]],
) -> Iterator[np.ndarray]:
    total_frames = max(1, int(round(actual_duration * fps)))
    speakers = plan.characters[:2] if plan.characters else [DEFAULT_CHARACTER_LIBRARY[1]]
    f_title = get_font(max(20, int(height * 0.040)), bold=True)
    f_name = get_font(max(15, int(height * 0.026)), bold=True)
    f_body = get_font(max(14, int(height * 0.024)), bold=False)
    accent = hex_to_rgb(scene.background.accentColor, (56, 189, 248))

    for f_idx in range(total_frames):
        t = f_idx / float(fps)
        base = build_vertical_gradient(width, height, "#0F172A", "#1E1B4B").copy()
        img = Image.fromarray(base).convert("RGBA")
        draw = ImageDraw.Draw(img, "RGBA")

        # Studio ambient ring glow
        glow_r = int(min(width, height) * (0.36 + 0.015 * math.sin(t * 2.0)))
        draw.ellipse(
            (width // 2 - glow_r, height // 2 - glow_r, width // 2 + glow_r, height // 2 + glow_r),
            outline=accent + (40,),
            width=3,
        )

        # Top studio topic banner
        draw.rounded_rectangle((int(width * 0.06), int(height * 0.05), int(width * 0.94), int(height * 0.15)), radius=14, fill=(15, 23, 42, 215), outline=accent + (140,), width=2)
        draw.text((int(width * 0.09), int(height * 0.075)), scene.title, font=f_title, fill=(248, 250, 252, 255))

        if len(speakers) == 1:
            spk = speakers[0]
            vis = viseme_at_time(visemes_by_speaker.get(spk.characterId) or visemes_by_speaker.get("narrator", []), t)
            # Solo studio presenter + right-hand key points card
            draw.rounded_rectangle((int(width * 0.07), int(height * 0.20), int(width * 0.48), int(height * 0.84)), radius=20, fill=(30, 41, 59, 210), outline=accent + (180 if vis != "X" else 70,), width=3)
            draw_articulated_character(
                img,
                char=spk,
                x_px=int(width * 0.275),
                ground_y_px=int(height * 0.96),
                unit_px=height * 0.19,
                t=t,
                action="point" if vis != "X" else "idle",
                expression="happy",
                viseme=vis,
                flip_x=False,
            )
            draw.text((int(width * 0.10), int(height * 0.22)), spk.name, font=f_name, fill=accent + (255,))

            # Key talking points card on right
            draw.rounded_rectangle((int(width * 0.53), int(height * 0.20), int(width * 0.93), int(height * 0.84)), radius=20, fill=(15, 23, 42, 220), outline=(71, 85, 105, 160), width=2)
            cy = int(height * 0.26)
            for bp in (scene.infographics.bulletPoints or [scene.narration or scene.visualSummary])[:4]:
                lines = wrap_text_lines(draw, f"• {bp}", f_body, int(width * 0.34))
                for ln in lines:
                    draw.text((int(width * 0.56), cy), ln, font=f_body, fill=(226, 232, 240, 245))
                    cy += int(height * 0.042)
                cy += 12
        else:
            # Dual-speaker podcast / dialogue studio split-screen with active speaker audio ring!
            positions = [(int(width * 0.07), int(width * 0.48), int(width * 0.275), False), (int(width * 0.52), int(width * 0.93), int(width * 0.725), True)]
            for idx_s, spk in enumerate(speakers[:2]):
                x0, x1, cx, flip = positions[idx_s]
                vis = viseme_at_time(visemes_by_speaker.get(spk.characterId, []), t)
                if vis == "X" and idx_s == 0:
                    vis = viseme_at_time(visemes_by_speaker.get("narrator", []), t)
                speaking = vis != "X"
                border_col = accent + (245,) if speaking else (71, 85, 105, 130)
                draw.rounded_rectangle((x0, int(height * 0.20), x1, int(height * 0.84)), radius=22, fill=(30, 41, 59, 215 if speaking else 165), outline=border_col, width=4 if speaking else 2)

                # Clip avatar cleanly to speaker panel
                panel_clip = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                draw_articulated_character(
                    panel_clip,
                    char=spk,
                    x_px=cx,
                    ground_y_px=int(height * 0.98),
                    unit_px=height * 0.185,
                    t=t,
                    action="talk" if speaking else "idle",
                    expression="excited" if speaking else "happy",
                    viseme=vis,
                    flip_x=flip,
                )
                mask = Image.new("L", (width, height), 0)
                ImageDraw.Draw(mask).rounded_rectangle((x0, int(height * 0.20), x1, int(height * 0.84)), radius=22, fill=255)
                img = Image.composite(Image.alpha_composite(img, panel_clip), img, mask)
                draw = ImageDraw.Draw(img, "RGBA")

                # Speaker nameplate + live voice waveform bars
                draw.rounded_rectangle((x0 + 16, int(height * 0.76), x1 - 16, int(height * 0.825)), radius=10, fill=(15, 23, 42, 225))
                draw.text((x0 + 28, int(height * 0.773)), spk.name, font=f_name, fill=(248, 250, 252, 255))
                for wb in range(6):
                    bh = int(height * (0.012 + (0.028 * abs(math.sin(t * 14 + wb)) if speaking else 0.004)))
                    bx = x1 - 88 + wb * 10
                    by = int(height * 0.792)
                    draw.rectangle((bx, by - bh // 2, bx + 6, by + bh // 2), fill=accent + (240 if speaking else 90,))

        if plan.project.subtitlesEnabled:
            draw_subtitle_overlay(img, subtitles, t)

        yield np.asarray(img.convert("RGB"), dtype=np.uint8)


def render_talking_avatar_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    width, height = parse_resolution(plan.project.resolution, plan.project.aspectRatio)
    fps = plan.project.fps
    voices_map: dict[str, VoiceProfile] = {"narrator": VoiceProfile(voiceId="en-us-narrator")}
    for c in plan.characters:
        voices_map[c.characterId] = c.voice

    audio_bundle = build_scene_audio_track(
        scene_dir=scene_work_dir,
        narration=scene.narration,
        dialogue=[d.model_dump() for d in scene.dialogue],
        voices_by_character=voices_map,
        target_duration=scene.duration,
        music_mood=scene.audio.musicMood,
        music_volume=min(0.10, scene.audio.musicVolume),
        sfx_list=scene.audio.sfx,
        music_enabled=plan.project.musicEnabled,
    )

    frames = _iter_avatar_frames(
        plan=plan,
        scene=scene,
        width=width,
        height=height,
        fps=fps,
        actual_duration=float(audio_bundle["actualDuration"]),
        visemes_by_speaker=audio_bundle["visemesBySpeaker"],
        subtitles=audio_bundle["subtitles"],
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
