"""Engine 5 — Explainer, Educational & Motion-Graphics Video Renderer (Zero GPU Required)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import numpy as np
from PIL import Image, ImageDraw

from workers.audio.tts_engine import build_scene_audio_track, viseme_at_time
from workers.cartoon_2d.renderer import DEFAULT_CHARACTER_LIBRARY, draw_articulated_character
from workers.common.config import (
    SceneSpec,
    StoryProductionPlan,
    VoiceProfile,
    parse_resolution,
)
from workers.common.drawing import (
    build_vertical_gradient,
    draw_subtitle_overlay,
    get_font,
    hex_to_rgb,
    wrap_text_lines,
)
from workers.compositor.ffmpeg_compositor import encode_frames_to_scene_mp4


def _iter_explainer_frames(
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
    presenter = plan.characters[0] if plan.characters else DEFAULT_CHARACTER_LIBRARY[1]

    f_title = get_font(max(22, int(height * 0.048)), bold=True)
    f_sub = get_font(max(15, int(height * 0.026)), bold=True)
    f_body = get_font(max(14, int(height * 0.025)), bold=False)
    f_stat = get_font(max(16, int(height * 0.030)), bold=True)

    accent = hex_to_rgb(scene.background.accentColor, (56, 189, 248))
    bullets = scene.infographics.bulletPoints or [scene.visualSummary or scene.title]
    labels = scene.infographics.chartLabels or ["Step 1", "Step 2", "Step 3"]
    values = scene.infographics.chartValues or [78.0, 88.0, 96.0]

    for f_idx in range(total_frames):
        t = f_idx / float(fps)
        base = build_vertical_gradient(width, height, "#0B1120", "#1E293B").copy()
        img = Image.fromarray(base).convert("RGBA")
        draw = ImageDraw.Draw(img, "RGBA")

        # Animated subtle tech grid
        step = max(44, width // 24)
        drift = int((t * 14) % step)
        for gx in range(-step + drift, width, step):
            draw.line([(gx, 0), (gx, height)], fill=(148, 163, 184, 18), width=1)
        for gy in range(0, height, step):
            draw.line([(0, gy), (width, gy)], fill=(148, 163, 184, 18), width=1)

        # Top kinetic header bar + progress pill
        pad_x = int(width * 0.055)
        top_y = int(height * 0.065)
        stat_txt = scene.infographics.highlightStat or f"SECTION {scene.index + 1}"
        bb_stat = draw.textbbox((0, 0), stat_txt, font=f_sub)
        sw = (bb_stat[2] - bb_stat[0]) + 28
        draw.rounded_rectangle((pad_x, top_y, pad_x + sw, top_y + int(height * 0.048)), radius=10, fill=accent + (45,), outline=accent + (210,), width=2)
        draw.text((pad_x + 14, top_y + 6), stat_txt, font=f_sub, fill=accent + (255,))

        # Animated Main Heading slide-in
        head_slide = int((1.0 - min(1.0, t / 0.45)) * -35)
        heading_text = scene.infographics.heading or scene.title
        head_lines = wrap_text_lines(draw, heading_text, f_title, int(width * 0.88))[:2]
        hy = top_y + int(height * 0.068)
        for hl in head_lines:
            draw.text((pad_x + head_slide, hy), hl, font=f_title, fill=(248, 250, 252, 255))
            hy += int(height * 0.058)

        # Left column: Animated staggered Bullet Cards
        col_left_w = int(width * 0.46)
        card_y = int(height * 0.27)
        card_h = int(height * 0.115)
        for b_i, bullet in enumerate(bullets[:4]):
            appear_t = 0.35 + b_i * 0.55
            if t < appear_t:
                continue
            anim = min(1.0, (t - appear_t) / 0.38)
            ease = 1.0 - (1.0 - anim) ** 3
            alpha = int(245 * ease)
            dx = int((1.0 - ease) * -28)
            y0 = card_y + b_i * (card_h + 14)

            draw.rounded_rectangle(
                (pad_x + dx, y0, pad_x + col_left_w + dx, y0 + card_h),
                radius=14,
                fill=(30, 41, 59, int(alpha * 0.88)),
                outline=accent + (int(alpha * 0.65),),
                width=2,
            )
            # Number badge
            badge_r = int(card_h * 0.28)
            bx = pad_x + dx + 18 + badge_r
            by = y0 + card_h // 2
            draw.ellipse((bx - badge_r, by - badge_r, bx + badge_r, by + badge_r), fill=accent + (alpha,))
            draw.text((bx - 6, by - int(badge_r * 0.65)), str(b_i + 1), font=f_sub, fill=(15, 23, 42, alpha))

            b_lines = wrap_text_lines(draw, bullet, f_body, col_left_w - badge_r * 2 - 48)[:2]
            ty = y0 + (card_h - len(b_lines) * int(height * 0.034)) // 2
            for bl in b_lines:
                draw.text((bx + badge_r + 16, ty), bl, font=f_body, fill=(226, 232, 240, alpha))
                ty += int(height * 0.034)

        # Right column: Animated Infographic Chart + Mini Presenter Rig
        chart_x0 = int(width * 0.55)
        chart_x1 = int(width * 0.945)
        chart_y0 = int(height * 0.27)
        chart_y1 = int(height * 0.72)
        draw.rounded_rectangle((chart_x0, chart_y0, chart_x1, chart_y1), radius=18, fill=(15, 23, 42, 225), outline=(71, 85, 105, 190), width=2)

        chart_anim = min(1.0, max(0.0, (t - 0.5) / 1.1))
        chart_ease = 1.0 - (1.0 - chart_anim) ** 3

        if scene.infographics.chartType == "cycle":
            # Animated circular process diagram
            cx = (chart_x0 + chart_x1) // 2
            cy = (chart_y0 + chart_y1) // 2
            rad = int(min(chart_x1 - chart_x0, chart_y1 - chart_y0) * 0.31)
            draw.arc((cx - rad, cy - rad, cx + rad, cy + rad), start=0, end=int(360 * chart_ease), fill=accent + (210,), width=5)
            n_nodes = max(3, len(labels[:4]))
            for ni in range(n_nodes):
                ang = (2 * math.pi * ni / n_nodes) - math.pi / 2 + t * 0.18
                nx = cx + int(math.cos(ang) * rad)
                ny = cy + int(math.sin(ang) * rad)
                nr = int(rad * 0.26)
                col_n = [(56, 189, 248), (52, 211, 153), (250, 204, 21), (168, 85, 247)][ni % 4]
                draw.ellipse((nx - nr, ny - nr, nx + nr, ny + nr), fill=col_n + (245,), outline=(255, 255, 255, 220), width=2)
                lbl = labels[ni % len(labels)][:11]
                bb_l = draw.textbbox((0, 0), lbl, font=f_body)
                draw.text((nx - (bb_l[2] - bb_l[0]) // 2, ny - (bb_l[3] - bb_l[1]) // 2), lbl, font=f_body, fill=(15, 23, 42, 255))
        else:
            # Animated proportional horizontal/vertical bar metrics
            n_bars = min(4, max(1, len(labels)))
            inner_pad = 28
            usable_h = (chart_y1 - chart_y0) - inner_pad * 2
            row_h = usable_h // n_bars
            bar_palette = [(56, 189, 248), (52, 211, 153), (251, 191, 36), (167, 139, 250)]
            for idx_b in range(n_bars):
                lbl = labels[idx_b]
                val = float(values[idx_b % len(values)]) if values else 85.0
                pct = max(0.08, min(1.0, val / 100.0)) * chart_ease
                ry = chart_y0 + inner_pad + idx_b * row_h
                draw.text((chart_x0 + inner_pad, ry), lbl, font=f_sub, fill=(226, 232, 240, 255))
                val_str = f"{int(round(val * chart_ease))}%"
                draw.text((chart_x1 - inner_pad - 52, ry), val_str, font=f_stat, fill=bar_palette[idx_b % 4] + (255,))

                track_y = ry + int(height * 0.042)
                track_w = (chart_x1 - chart_x0) - inner_pad * 2
                bar_h = max(12, int(height * 0.026))
                draw.rounded_rectangle((chart_x0 + inner_pad, track_y, chart_x0 + inner_pad + track_w, track_y + bar_h), radius=8, fill=(30, 41, 59, 255))
                fill_w = max(14, int(track_w * pct))
                draw.rounded_rectangle((chart_x0 + inner_pad, track_y, chart_x0 + inner_pad + fill_w, track_y + bar_h), radius=8, fill=bar_palette[idx_b % 4] + (255,))

        # Animated Lip-Synced Educator Character in bottom-right presenter corner
        spk_vis = visemes_by_speaker.get(presenter.characterId) or visemes_by_speaker.get("narrator", [])
        vis = viseme_at_time(spk_vis, t)
        draw_articulated_character(
            img,
            char=presenter,
            x_px=int(width * 0.88),
            ground_y_px=int(height * 0.96),
            unit_px=height * 0.095,
            t=t,
            action="point" if vis != "X" else "idle",
            expression="happy",
            viseme=vis,
            flip_x=True,
        )

        # Scene timeline progress bar along very top
        prog_w = int(width * (t / max(0.01, actual_duration)))
        draw.rectangle((0, 0, prog_w, 5), fill=accent + (255,))

        if plan.project.subtitlesEnabled:
            draw_subtitle_overlay(img, subtitles, t)

        yield np.asarray(img.convert("RGB"), dtype=np.uint8)


def render_explainer_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    width, height = parse_resolution(plan.project.resolution, plan.project.aspectRatio)
    fps = plan.project.fps
    voices_map: dict[str, VoiceProfile] = {"narrator": VoiceProfile(voiceId="en-gb-presenter")}
    for c in plan.characters:
        voices_map[c.characterId] = c.voice

    audio_bundle = build_scene_audio_track(
        scene_dir=scene_work_dir,
        narration=scene.narration,
        dialogue=[d.model_dump() for d in scene.dialogue],
        voices_by_character=voices_map,
        target_duration=scene.duration,
        music_mood=scene.audio.musicMood if scene.audio.musicMood != "none" else "educational",
        music_volume=scene.audio.musicVolume,
        sfx_list=scene.audio.sfx,
        music_enabled=plan.project.musicEnabled,
    )

    frames = _iter_explainer_frames(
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
