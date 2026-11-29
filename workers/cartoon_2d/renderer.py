"""Engine 1 — 2D Cartoon Skeletal Character Rig, Character Library, Lip-Sync & Scene Animator."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import numpy as np
from PIL import Image, ImageDraw

from workers.audio.tts_engine import build_scene_audio_track, viseme_at_time
from workers.common.config import (
    ASSETS_DIR,
    CharacterAppearance,
    CharacterDefinition,
    SceneSpec,
    StoryProductionPlan,
    VoiceProfile,
    get_logger,
    parse_resolution,
)
from workers.common.drawing import (
    darken,
    draw_subtitle_overlay,
    get_font,
    hex_to_rgb,
    lighten,
    render_multiplane_background,
)
from workers.compositor.ffmpeg_compositor import encode_frames_to_scene_mp4

logger = get_logger("workers.cartoon_2d")

CHAR_LIBRARY_FILE = ASSETS_DIR / "characters" / "library.json"


DEFAULT_CHARACTER_LIBRARY: list[CharacterDefinition] = [
    CharacterDefinition(
        characterId="lib-leo-explorer",
        name="Leo the Explorer",
        role="protagonist",
        description="Curious 9-year-old boy with spiky brown hair, cobalt jacket, and red adventure backpack.",
        appearance=CharacterAppearance(
            species="human",
            skinColor="#F3C6A5",
            hairColor="#451A03",
            hairStyle="spiky",
            primaryColor="#2563EB",
            secondaryColor="#1E3A8A",
            accentColor="#EF4444",
            accessory="backpack",
            scale=0.94,
        ),
        voice=VoiceProfile(voiceId="en-us-boy", gender="masculine", pitch=70, rate=170, timbre="child"),
    ),
    CharacterDefinition(
        characterId="lib-maya-educator",
        name="Dr. Maya",
        role="educator",
        description="Warm science presenter with teal blazer, dark bun hair, and round glasses.",
        appearance=CharacterAppearance(
            species="human",
            skinColor="#E8B490",
            hairColor="#1E1B4B",
            hairStyle="bun",
            primaryColor="#0D9488",
            secondaryColor="#115E59",
            accentColor="#F59E0B",
            accessory="glasses",
            scale=1.0,
        ),
        voice=VoiceProfile(voiceId="en-gb-presenter", gender="feminine", pitch=56, rate=164, timbre="crisp"),
    ),
    CharacterDefinition(
        characterId="lib-milo-cat",
        name="Milo the Tabby Cat",
        role="animal-hero",
        description="Playful orange tabby cat with emerald eyes, perked ears, swishing tail, and blue bowtie.",
        appearance=CharacterAppearance(
            species="cat",
            skinColor="#F97316",
            hairColor="#C2410C",
            hairStyle="ears",
            primaryColor="#EA580C",
            secondaryColor="#FDBA74",
            accentColor="#2563EB",
            eyeColor="#10B981",
            accessory="bowtie",
            scale=0.92,
        ),
        voice=VoiceProfile(voiceId="en-us-cat", gender="masculine", pitch=56, rate=160, timbre="warm"),
    ),
    CharacterDefinition(
        characterId="lib-pip-bird",
        name="Pip the Songbird",
        role="animal-companion",
        description="Cheerful sky-blue songbird with flapping wings, golden crest, and melodic voice.",
        appearance=CharacterAppearance(
            species="bird",
            skinColor="#38BDF8",
            hairColor="#0284C7",
            hairStyle="crest",
            primaryColor="#0EA5E9",
            secondaryColor="#BAE6FD",
            accentColor="#FACC15",
            scale=0.68,
        ),
        voice=VoiceProfile(voiceId="en-us-bird", gender="feminine", pitch=84, rate=178, timbre="bright"),
    ),
    CharacterDefinition(
        characterId="lib-barnaby-owl",
        name="Barnaby Owl",
        role="mentor",
        description="Wise woodland owl with amber eyes, brass spectacles, and feathered wings.",
        appearance=CharacterAppearance(
            species="owl",
            skinColor="#92400E",
            hairColor="#78350F",
            hairStyle="crest",
            primaryColor="#B45309",
            secondaryColor="#FDE68A",
            accentColor="#F59E0B",
            eyeColor="#FBBF24",
            accessory="glasses",
            scale=0.80,
        ),
        voice=VoiceProfile(voiceId="en-us-wise", gender="masculine", pitch=36, rate=148, timbre="deep"),
    ),
]


def load_character_library() -> list[CharacterDefinition]:
    CHAR_LIBRARY_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not CHAR_LIBRARY_FILE.is_file():
        save_character_library(DEFAULT_CHARACTER_LIBRARY)
        return list(DEFAULT_CHARACTER_LIBRARY)
    try:
        raw = json.loads(CHAR_LIBRARY_FILE.read_text(encoding="utf-8"))
        return [CharacterDefinition.model_validate(item) for item in raw]
    except Exception:
        return list(DEFAULT_CHARACTER_LIBRARY)


def save_character_library(chars: list[CharacterDefinition]) -> None:
    CHAR_LIBRARY_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = [c.model_dump() for c in chars]
    CHAR_LIBRARY_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _draw_viseme_mouth(
    draw: ImageDraw.ImageDraw,
    mx: int,
    my: int,
    unit: float,
    viseme: str,
    expression: str,
) -> None:
    """Draw Preston-Blair 9-viseme mouth shapes synced to phoneme audio."""
    lip_col = (127, 29, 29, 255)
    inner_col = (153, 27, 27, 255)
    tongue_col = (248, 113, 113, 255)
    teeth_col = (255, 255, 255, 250)

    w = max(5, int(unit * 0.28))
    if viseme in ("X", "A"):
        # Closed / resting smile or expression curve
        if expression in ("sad",):
            draw.arc((mx - w, my, mx + w, my + int(w * 0.8)), start=200, end=340, fill=lip_col, width=3)
        elif expression in ("surprised",):
            r = max(3, int(w * 0.42))
            draw.ellipse((mx - r, my - r, mx + r, my + r), fill=inner_col, outline=lip_col, width=2)
        else:
            draw.arc((mx - w, my - int(w * 0.6), mx + w, my + int(w * 0.65)), start=15, end=165, fill=lip_col, width=3)
    elif viseme == "B":
        h = max(3, int(unit * 0.11))
        draw.rounded_rectangle((mx - w, my - h, mx + w, my + h), radius=4, fill=inner_col, outline=lip_col, width=2)
        draw.rectangle((mx - w + 3, my - h + 2, mx + w - 3, my), fill=teeth_col)
    elif viseme == "C":
        h = max(5, int(unit * 0.17))
        draw.ellipse((mx - w, my - h, mx + w, my + h), fill=inner_col, outline=lip_col, width=2)
        draw.chord((mx - int(w * 0.7), my, mx + int(w * 0.7), my + h), start=0, end=180, fill=tongue_col)
    elif viseme == "D":
        # Wide open vowel 'AA'
        h = max(7, int(unit * 0.24))
        draw.ellipse((mx - int(w * 1.08), my - h, mx + int(w * 1.08), my + h), fill=inner_col, outline=lip_col, width=2)
        draw.rectangle((mx - int(w * 0.75), my - h + 2, mx + int(w * 0.75), my - int(h * 0.45)), fill=teeth_col)
        draw.ellipse((mx - int(w * 0.6), my, mx + int(w * 0.6), my + h - 2), fill=tongue_col)
    elif viseme in ("E", "F"):
        # Rounded 'O' / 'OO'
        rw = max(4, int(w * (0.68 if viseme == "E" else 0.48)))
        rh = max(5, int(unit * (0.20 if viseme == "E" else 0.16)))
        draw.ellipse((mx - rw, my - rh, mx + rw, my + rh), fill=inner_col, outline=lip_col, width=2)
    elif viseme == "G":
        # F/V upper teeth on lower lip
        h = max(3, int(unit * 0.09))
        draw.rounded_rectangle((mx - w, my - h, mx + w, my + h), radius=3, fill=lip_col)
        draw.rectangle((mx - w + 3, my - h, mx + w - 3, my), fill=teeth_col)
    else:
        # H ('L' tongue raised)
        h = max(5, int(unit * 0.16))
        draw.ellipse((mx - w, my - h, mx + w, my + h), fill=inner_col, outline=lip_col, width=2)
        draw.ellipse((mx - int(w * 0.45), my - int(h * 0.3), mx + int(w * 0.45), my + h - 1), fill=tongue_col)


def draw_articulated_character(
    canvas: Image.Image,
    char: CharacterDefinition,
    x_px: int,
    ground_y_px: int,
    unit_px: float,
    t: float,
    action: str = "idle",
    expression: str = "happy",
    viseme: str = "X",
    flip_x: bool = False,
    anime_stylized: bool = False,
) -> None:
    """
    Draw a full articulated 2D character rig onto a transparent sprite buffer (for crisp flipping
    and scale consistency) and composite onto `canvas` at `(x_px, ground_y_px)`.
    Supports human, cat, dog, rabbit, fox, bird, owl, and robot species with real limb kinematics!
    """
    app = char.appearance
    u = max(28.0, float(unit_px) * float(app.scale))
    sprite_w = int(u * 3.2)
    sprite_h = int(u * 4.2)
    sprite = Image.new("RGBA", (sprite_w, sprite_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sprite, "RGBA")

    cx = sprite_w // 2
    foot_y = int(sprite_h - u * 0.22)

    skin = hex_to_rgb(app.skinColor, (244, 194, 159))
    hair = hex_to_rgb(app.hairColor, (59, 40, 32))
    prim = hex_to_rgb(app.primaryColor, (59, 130, 246))
    sec = hex_to_rgb(app.secondaryColor, (30, 64, 175))
    acc = hex_to_rgb(app.accentColor, (245, 158, 11))
    eye_col = hex_to_rgb(app.eyeColor, (31, 41, 55))
    outline = (18, 24, 38, 255)

    # Kinematic phase oscillators
    act = (action or "idle").lower()
    is_speaking = viseme != "X"
    freq = 6.5 if act == "run" else (4.2 if act == "walk" else 2.2)
    phase = t * freq

    # Vertical bounce / jump offset
    bounce = 0.0
    if act in ("walk", "run"):
        bounce = abs(math.sin(phase)) * u * (0.14 if act == "run" else 0.08)
    elif act == "jump":
        bounce = abs(math.sin(t * 3.8)) * u * 0.55
    else:
        bounce = math.sin(t * 2.1) * u * 0.03

    # Ground contact shadow (shrinks as character jumps)
    shadow_scale = max(0.45, 1.0 - bounce / (u * 1.2))
    sw = int(u * 0.65 * shadow_scale)
    sh = max(4, int(u * 0.14 * shadow_scale))
    draw.ellipse((cx - sw, foot_y - sh, cx + sw, foot_y + sh), fill=(0, 0, 0, 75))

    # Periodic natural eye blink (every ~3.4 seconds for 130ms)
    blinking = (t + hash(char.characterId) % 7 * 0.41) % 3.4 < 0.13

    species = app.species

    if species in ("bird", "owl"):
        # Avian rigged character (flapping wings, tail feathers, talons, crest, beak visemes)
        hover = math.sin(t * 5.2) * u * 0.12 + bounce
        body_cy = int(foot_y - u * 1.15 - hover)
        rx, ry = int(u * 0.58), int(u * 0.68)

        # Tail feathers
        tail_wag = int(math.sin(t * 4.5) * u * 0.1)
        draw.polygon(
            [(cx - rx + 6, body_cy + int(ry * 0.4)), (cx - rx - int(u * 0.45), body_cy + int(ry * 0.7) + tail_wag), (cx - rx - int(u * 0.35), body_cy + int(ry * 0.15) + tail_wag)],
            fill=darken(prim, 0.8) + (255,),
            outline=outline,
        )

        # Back wing flap
        flap = math.sin(t * (11.0 if act in ("jump", "run", "walk") else 5.5)) * u * 0.42
        draw.ellipse(
            (cx - int(u * 0.2), body_cy - int(u * 0.35 + flap * 0.5), cx + int(u * 0.72), body_cy + int(u * 0.25 - flap * 0.3)),
            fill=darken(prim, 0.88) + (255,),
            outline=outline,
            width=2,
        )

        # Legs / talons
        leg_y = int(body_cy + ry * 0.85)
        for lx in (cx - int(u * 0.18), cx + int(u * 0.18)):
            draw.line([(lx, leg_y), (lx, leg_y + int(u * 0.28))], fill=(234, 179, 8, 255), width=3)
            draw.line([(lx - 6, leg_y + int(u * 0.28)), (lx + 8, leg_y + int(u * 0.28))], fill=(234, 179, 8, 255), width=3)

        # Plump body + belly patch
        draw.ellipse((cx - rx, body_cy - ry, cx + rx, body_cy + ry), fill=prim + (255,), outline=outline, width=3)
        draw.ellipse((cx - int(rx * 0.62), body_cy - int(ry * 0.3), cx + int(rx * 0.68), body_cy + int(ry * 0.82)), fill=sec + (255,))

        # Front wing gesture
        draw.polygon(
            [
                (cx - int(rx * 0.3), body_cy - int(u * 0.08)),
                (cx - rx - int(u * 0.38), body_cy - int(flap)),
                (cx - int(rx * 0.15), body_cy + int(u * 0.38)),
            ],
            fill=lighten(prim, 0.15) + (255,),
            outline=outline,
        )

        # Crest feathers
        draw.polygon(
            [(cx - 6, body_cy - ry + 4), (cx + 4, body_cy - ry - int(u * 0.28)), (cx + 16, body_cy - ry + 6)],
            fill=acc + (255,),
            outline=outline,
        )

        # Expressive eyes
        ey = body_cy - int(ry * 0.32)
        for ex in (cx - int(u * 0.16), cx + int(u * 0.22)):
            er = int(u * (0.16 if species == "owl" else 0.12))
            if blinking:
                draw.line([(ex - er, ey), (ex + er, ey)], fill=outline, width=3)
            else:
                draw.ellipse((ex - er, ey - er, ex + er, ey + er), fill=(255, 255, 255, 255), outline=outline, width=2)
                pr = max(3, int(er * 0.55))
                draw.ellipse((ex - pr + 2, ey - pr, ex + pr + 2, ey + pr), fill=eye_col + (255,))
                draw.ellipse((ex + 1, ey - pr + 1, ex + 4, ey - pr + 4), fill=(255, 255, 255, 255))
            if app.accessory == "glasses":
                gr = er + 3
                draw.ellipse((ex - gr, ey - gr, ex + gr, ey + gr), outline=(245, 158, 11, 255), width=2)

        # Animated two-part beak synced to viseme
        bx = cx + int(u * 0.42)
        by = body_cy - int(ry * 0.08)
        open_amt = 0 if viseme in ("X", "A") else (int(u * 0.18) if viseme == "D" else int(u * 0.10))
        draw.polygon([(bx - 8, by - 7), (bx + int(u * 0.28), by - 2 - open_amt // 2), (bx - 8, by + 2)], fill=(250, 204, 21, 255), outline=outline)
        draw.polygon([(bx - 8, by + 1), (bx + int(u * 0.24), by + 5 + open_amt), (bx - 8, by + 9 + open_amt // 2)], fill=(234, 138, 8, 255), outline=outline)

    else:
        # Humanoid / Biped Cartoon Animal Rig (human, cat, dog, fox, rabbit, robot)
        hip_y = int(foot_y - u * 0.95 - bounce)
        torso_h = int(u * 0.92)
        shoulder_y = hip_y - torso_h
        head_r = int(u * (0.58 if anime_stylized else 0.54))
        head_tilt = int(math.sin(t * 2.6) * 3) if is_speaking else 0
        head_cy = shoulder_y - head_r + int(u * 0.06)
        hx = cx + head_tilt

        # Leg swing angles
        swing = 0.0
        if act in ("walk", "run"):
            swing = math.sin(phase) * (0.58 if act == "run" else 0.38)
        elif act == "jump":
            swing = 0.28

        leg_len = u * 0.92
        pant_col = sec + (255,)
        shoe_col = darken(sec, 0.55) + (255,)

        # Optional animal tail behind torso
        if species in ("cat", "dog", "fox", "rabbit", "lion", "monkey", "dragon", "dinosaur", "bear", "unicorn"):
            wag = math.sin(t * 5.2) * u * 0.24
            if species == "rabbit":
                draw.ellipse((cx - int(u * 0.42), hip_y - int(u * 0.18), cx - int(u * 0.14), hip_y + int(u * 0.10)), fill=(255, 255, 255, 255), outline=outline, width=2)
            else:
                pts_tail = [
                    (cx - int(u * 0.2), hip_y - int(u * 0.1)),
                    (cx - int(u * 0.65), hip_y - int(u * 0.35 + wag * 0.5)),
                    (cx - int(u * 0.85), hip_y - int(u * 0.72 - wag)),
                ]
                draw.line(pts_tail, fill=skin + (255,), width=max(6, int(u * 0.15)), joint="curve")
                if species == "lion":
                    draw.ellipse(
                        (pts_tail[-1][0] - int(u * 0.11), pts_tail[-1][1] - int(u * 0.11),
                         pts_tail[-1][0] + int(u * 0.11), pts_tail[-1][1] + int(u * 0.11)),
                        fill=hair + (255,), outline=outline, width=2,
                    )
                elif species == "dragon":
                    for k in range(3):
                        bx0 = cx - int(u * (0.35 + 0.14 * k))
                        by0 = hip_y - int(u * (0.30 + 0.11 * k + wag * 0.02))
                        draw.polygon(
                            [(bx0 - 5, by0 + 6), (bx0, by0 - int(u * 0.13)), (bx0 + 7, by0 + 4)],
                            fill=acc + (255,),
                        )

        # Back Backpack accessory
        if app.accessory == "backpack":
            draw.rounded_rectangle(
                (cx - int(u * 0.46), shoulder_y + 4, cx - int(u * 0.12), hip_y - 4),
                radius=8,
                fill=acc + (255,),
                outline=outline,
                width=2,
            )

        # Left & Right Legs (2-segment articulated hip -> knee -> ankle -> shoe)
        for side, angle in ((-1, -swing), (1, swing)):
            hip_x = cx + side * int(u * 0.15)
            if act == "sit":
                knee_x = hip_x + int(u * 0.34)
                knee_y = hip_y + int(u * 0.12)
                ank_x = knee_x + int(u * 0.08)
                ank_y = knee_y + int(u * 0.42)
            else:
                knee_x = hip_x + int(math.sin(angle) * leg_len * 0.5)
                knee_y = hip_y + int(math.cos(angle) * leg_len * 0.5)
                knee_bend = max(0.0, -side * math.cos(phase) * 0.28) if act in ("walk", "run") else 0.0
                ank_x = knee_x + int(math.sin(angle - knee_bend) * leg_len * 0.5)
                ank_y = knee_y + int(math.cos(angle - knee_bend) * leg_len * 0.5)

            limb_w = max(6, int(u * 0.18))
            draw.line([(hip_x, hip_y), (knee_x, knee_y)], fill=pant_col, width=limb_w)
            draw.line([(knee_x, knee_y), (ank_x, ank_y)], fill=pant_col, width=limb_w)
            draw.ellipse((ank_x - int(u * 0.12), ank_y - int(u * 0.08), ank_x + int(u * 0.22), ank_y + int(u * 0.11)), fill=shoe_col, outline=outline, width=2)

        # Back Arm
        arm_len = u * 0.80
        back_arm_ang = -swing * 0.9 if act in ("walk", "run") else math.sin(t * 2.0) * 0.08
        sh_back_x = cx - int(u * 0.26)
        elb_bx = sh_back_x + int(math.sin(back_arm_ang) * arm_len * 0.52)
        elb_by = shoulder_y + int(u * 0.12) + int(math.cos(back_arm_ang) * arm_len * 0.52)
        hand_bx = elb_bx + int(math.sin(back_arm_ang + 0.2) * arm_len * 0.48)
        hand_by = elb_by + int(math.cos(back_arm_ang + 0.2) * arm_len * 0.48)
        arm_w = max(5, int(u * 0.15))
        draw.line([(sh_back_x, shoulder_y + int(u * 0.12)), (elb_bx, elb_by), (hand_bx, hand_by)], fill=darken(prim, 0.85) + (255,), width=arm_w, joint="curve")
        draw.ellipse((hand_bx - int(u * 0.09), hand_by - int(u * 0.09), hand_bx + int(u * 0.09), hand_by + int(u * 0.09)), fill=skin + (255,), outline=outline, width=2)

        # Torso Jacket / Tunic
        torso_w = int(u * 0.36)
        draw.rounded_rectangle(
            (cx - torso_w, shoulder_y, cx + torso_w, hip_y + 6),
            radius=12,
            fill=prim + (255,),
            outline=outline,
            width=3,
        )
        # Center stripe / collar accent
        draw.rectangle((cx - int(torso_w * 0.22), shoulder_y + 4, cx + int(torso_w * 0.22), hip_y + 2), fill=lighten(prim, 0.25) + (255,))

        if app.accessory == "scarf":
            draw.rounded_rectangle((cx - torso_w - 2, shoulder_y - 4, cx + torso_w + 2, shoulder_y + int(u * 0.18)), radius=6, fill=acc + (255,), outline=outline, width=2)
        elif app.accessory == "bowtie":
            draw.polygon([(cx, shoulder_y + 10), (cx - 12, shoulder_y + 3), (cx - 12, shoulder_y + 17)], fill=acc + (255,), outline=outline)
            draw.polygon([(cx, shoulder_y + 10), (cx + 12, shoulder_y + 3), (cx + 12, shoulder_y + 17)], fill=acc + (255,), outline=outline)

        # Neck
        draw.rectangle((cx - int(u * 0.10), shoulder_y - int(u * 0.12), cx + int(u * 0.10), shoulder_y + 5), fill=skin + (255,))

        # Ears for animal species (drawn behind/above head)
        if species in ("cat", "fox"):
            for side in (-1, 1):
                ex0 = cx + side * int(head_r * 0.55)
                draw.polygon(
                    [(ex0 - side * 14, head_cy - int(head_r * 0.65)), (ex0 + side * 6, head_cy - int(head_r * 1.38)), (ex0 + side * 18, head_cy - int(head_r * 0.55))],
                    fill=skin + (255,),
                    outline=outline,
                )
                draw.polygon(
                    [(ex0 - side * 7, head_cy - int(head_r * 0.72)), (ex0 + side * 4, head_cy - int(head_r * 1.18)), (ex0 + side * 11, head_cy - int(head_r * 0.65))],
                    fill=(251, 146, 60, 255),
                )
        elif species == "rabbit":
            for side in (-1, 1):
                ear_sway = int(math.sin(t * 3.1 + side) * 4)
                ex0 = cx + side * int(head_r * 0.38)
                draw.ellipse(
                    (ex0 - int(u * 0.13) + ear_sway, head_cy - int(head_r * 1.95), ex0 + int(u * 0.13) + ear_sway, head_cy - int(head_r * 0.55)),
                    fill=skin + (255,),
                    outline=outline,
                    width=2,
                )
                draw.ellipse(
                    (ex0 - int(u * 0.06) + ear_sway, head_cy - int(head_r * 1.75), ex0 + int(u * 0.06) + ear_sway, head_cy - int(head_r * 0.70)),
                    fill=(244, 114, 182, 220),
                )
        elif species == "dog":
            for side in (-1, 1):
                ex0 = cx + side * int(head_r * 0.78)
                draw.ellipse((ex0 - int(u * 0.14), head_cy - int(head_r * 0.35), ex0 + int(u * 0.14), head_cy + int(head_r * 0.55)), fill=hair + (255,), outline=outline, width=2)
        elif species == "bear":
            for side in (-1, 1):
                ex0 = cx + side * int(head_r * 0.72)
                draw.ellipse((ex0 - int(head_r * 0.34), head_cy - int(head_r * 1.10), ex0 + int(head_r * 0.34), head_cy - int(head_r * 0.42)), fill=skin + (255,), outline=outline, width=2)
                draw.ellipse((ex0 - int(head_r * 0.18), head_cy - int(head_r * 0.95), ex0 + int(head_r * 0.18), head_cy - int(head_r * 0.58)), fill=darken(skin, 0.72) + (255,))
        elif species == "lion":
            # Shaggy mane ring behind the head
            for ang_i in range(14):
                ang = 2 * math.pi * ang_i / 14
                mx0 = cx + int(math.cos(ang) * head_r * 0.96)
                my0 = head_cy + int(math.sin(ang) * head_r * 0.96)
                draw.ellipse((mx0 - int(u * 0.17), my0 - int(u * 0.17), mx0 + int(u * 0.17), my0 + int(u * 0.17)), fill=hair + (255,), outline=outline, width=1)
            for side in (-1, 1):
                ex0 = cx + side * int(head_r * 0.66)
                draw.ellipse((ex0 - int(head_r * 0.24), head_cy - int(head_r * 1.02), ex0 + int(head_r * 0.24), head_cy - int(head_r * 0.55)), fill=darken(hair, 0.85) + (255,), outline=outline, width=2)
        elif species == "monkey":
            for side in (-1, 1):
                ex0 = cx + side * int(head_r * 0.92)
                draw.ellipse((ex0 - int(head_r * 0.32), head_cy - int(head_r * 0.55), ex0 + int(head_r * 0.32), head_cy + int(head_r * 0.34)), fill=skin + (255,), outline=outline, width=2)
                draw.ellipse((ex0 - int(head_r * 0.17), head_cy - int(head_r * 0.30), ex0 + int(head_r * 0.17), head_cy + int(head_r * 0.18)), fill=darken(skin, 0.80) + (255,))
        elif species == "elephant":
            for side in (-1, 1):
                ex0 = cx + side * int(head_r * 0.92)
                draw.ellipse((ex0 - int(head_r * 0.52), head_cy - int(head_r * 0.62), ex0 + int(head_r * 0.52), head_cy + int(head_r * 0.52)), fill=darken(skin, 0.90) + (255,), outline=outline, width=2)
            # Curling trunk with gentle sway
            trunk_sway = math.sin(t * 2.2) * u * 0.05
            draw.line(
                [(hx + int(head_r * 0.05), head_cy + int(head_r * 0.45)),
                 (hx + int(head_r * 0.18) + int(trunk_sway), head_cy + int(head_r * 1.02)),
                 (hx - int(head_r * 0.10) + int(trunk_sway), head_cy + int(head_r * 1.42))],
                fill=skin + (255,), width=max(6, int(u * 0.13)), joint="curve",
            )
        elif species == "penguin":
            draw.ellipse((hx - int(head_r * 0.72), head_cy - int(head_r * 0.42), hx + int(head_r * 0.72), head_cy + int(head_r * 0.80)), fill=(248, 250, 252, 255), outline=outline, width=2)
        elif species == "frog":
            for side in (-1, 1):
                ex0 = cx + side * int(head_r * 0.58)
                draw.ellipse((ex0 - int(head_r * 0.40), head_cy - int(head_r * 1.28), ex0 + int(head_r * 0.40), head_cy - int(head_r * 0.48)), fill=(255, 255, 255, 255), outline=outline, width=2)
                draw.ellipse((ex0 - int(head_r * 0.18), head_cy - int(head_r * 1.02), ex0 + int(head_r * 0.18), head_cy - int(head_r * 0.66)), fill=eye_col + (255,))
        elif species == "fish":
            fin_wag = math.sin(t * 5.5) * head_r * 0.16
            draw.polygon(
                [(cx - int(head_r * 0.30), head_cy + int(head_r * 0.20)), (cx - int(head_r * 0.30) - int(u * 0.30), head_cy + int(head_r * 0.05) + int(fin_wag)), (cx - int(head_r * 0.30), head_cy + int(head_r * 0.58))],
                fill=acc + (235,), outline=outline,
            )
            draw.ellipse((cx - int(head_r * 1.02), head_cy - int(head_r * 0.46), cx + int(head_r * 1.02), head_cy + int(head_r * 0.50)), fill=skin + (255,), outline=outline, width=2)
        elif species in ("dragon", "dinosaur"):
            spike_col = acc + (255,)
            for k in (-1, 0, 1):
                sx0 = hx + int(k * head_r * 0.46)
                draw.polygon(
                    [(sx0 - int(head_r * 0.16), head_cy - int(head_r * 0.78)), (sx0, head_cy - int(head_r * (1.42 if k == 0 else 1.18))), (sx0 + int(head_r * 0.16), head_cy - int(head_r * 0.78))],
                    fill=spike_col, outline=outline,
                )
            if species == "dragon":
                for side in (-1, 1):
                    draw.polygon(
                        [(cx + side * int(head_r * 0.55), shoulder_y + int(u * 0.05)),
                         (cx + side * int(head_r * 1.70), shoulder_y + int(u * 0.24)),
                         (cx + side * int(head_r * 0.70), shoulder_y + int(u * 0.52))],
                        fill=sec + (215,), outline=outline,
                    )
        elif species == "unicorn":
            draw.polygon(
                [(hx - int(head_r * 0.13), head_cy - int(head_r * 0.88)), (hx + int(head_r * 0.03), head_cy - int(head_r * 1.92)), (hx + int(head_r * 0.17), head_cy - int(head_r * 0.86))],
                fill=(250, 204, 21, 255), outline=outline,
            )
            for side in (-1, 1):
                ex0 = cx + side * int(head_r * 0.70)
                draw.polygon(
                    [(ex0 - int(head_r * 0.20), head_cy - int(head_r * 0.62)), (ex0 + side * int(head_r * 0.16), head_cy - int(head_r * 1.18)), (ex0 + int(head_r * 0.20), head_cy - int(head_r * 0.58))],
                    fill=skin + (255,), outline=outline,
                )
        elif species == "insect":
            ant_sway = int(math.sin(t * 7.0) * 4)
            for side in (-1, 1):
                draw.line([(cx + side * int(head_r * 0.28), head_cy - int(head_r * 0.88)), (cx + side * int(head_r * 0.62) + ant_sway, head_cy - int(head_r * 1.55))], fill=outline, width=3)
                draw.ellipse((cx + side * int(head_r * 0.62) + ant_sway - 5, head_cy - int(head_r * 1.55) - 5, cx + side * int(head_r * 0.62) + ant_sway + 5, head_cy - int(head_r * 1.55) + 5), fill=acc + (255,))
            # Translucent fluttering wings
            wing_flap = abs(math.sin(t * 9.5)) * u * 0.30
            for side in (-1, 1):
                draw.ellipse(
                    (cx + side * int(head_r * 0.30), shoulder_y - int(u * 0.10) - int(wing_flap * 0.5),
                     cx + side * (int(head_r * 0.30) + int(u * 0.62)), shoulder_y + int(u * 0.62)),
                    fill=(255, 255, 255, 95), outline=(56, 189, 248, 190), width=2,
                )
        elif species in ("sun", "moon", "star", "cloud"):
            glow_col = {"sun": (251, 191, 36), "moon": (226, 232, 240), "star": (165, 180, 252), "cloud": (241, 245, 249)}[species]
            pulse = int(head_r * (0.34 + 0.05 * math.sin(t * 3.0)))
            draw.ellipse((hx - head_r - pulse, head_cy - head_r - pulse, hx + head_r + pulse, head_cy + head_r + pulse), fill=glow_col + (55,))
            if species == "star":
                for ang_i in range(5):
                    ang = -math.pi / 2 + 2 * math.pi * ang_i / 5
                    draw.polygon(
                        [(hx, head_cy), (hx + int(math.cos(ang - 0.35) * head_r * 1.7), head_cy + int(math.sin(ang - 0.35) * head_r * 1.7)), (hx + int(math.cos(ang + 0.35) * head_r * 1.7), head_cy + int(math.sin(ang + 0.35) * head_r * 1.7))],
                        fill=glow_col + (120,),
                    )
            elif species == "sun":
                for ang_i in range(8):
                    ang = 2 * math.pi * ang_i / 8 + t * 0.4
                    draw.line(
                        [(hx + int(math.cos(ang) * head_r * 1.15), head_cy + int(math.sin(ang) * head_r * 1.15)),
                         (hx + int(math.cos(ang) * head_r * 1.58), head_cy + int(math.sin(ang) * head_r * 1.58))],
                        fill=(250, 204, 21, 225), width=4,
                    )
        elif species == "tree":
            for k in range(5):
                ang = math.pi + (math.pi * k / 4.0)
                sway = math.sin(t * 2.4 + k) * head_r * 0.10
                leaf_x = hx + int(math.cos(ang) * head_r * 0.80) + int(sway)
                leaf_y = head_cy - int(head_r * 0.55) + int(math.sin(ang) * head_r * 0.55)
                draw.ellipse((leaf_x - int(head_r * 0.34), leaf_y - int(head_r * 0.34), leaf_x + int(head_r * 0.34), leaf_y + int(head_r * 0.34)), fill=(34, 197, 94, 235), outline=outline, width=1)
        elif species == "vehicle":
            draw.rounded_rectangle((cx - int(u * 0.46), hip_y - int(u * 0.40), cx + int(u * 0.46), hip_y + int(u * 0.10)), radius=10, fill=prim + (255,), outline=outline, width=3)
            for side in (-1, 1):
                draw.ellipse((cx + side * int(u * 0.26) - int(u * 0.12), hip_y + int(u * 0.02), cx + side * int(u * 0.26) + int(u * 0.12), hip_y + int(u * 0.26)), fill=(30, 41, 59, 255), outline=outline, width=2)
        elif species == "food":
            draw.arc((hx - head_r, head_cy - int(head_r * 0.30), hx + head_r, head_cy + int(head_r * 0.90)), start=200, end=340, fill=darken(prim, 0.7) + (255,), width=4)

        elif species == "robot":
            # Antenna + glowing signal tip
            ant_sway = int(math.sin(t * 6.0) * 5)
            draw.line([(cx, head_cy - head_r), (cx + ant_sway, head_cy - head_r - int(u * 0.42))], fill=(148, 163, 184, 255), width=4)
            draw.ellipse((cx + ant_sway - 7, head_cy - head_r - int(u * 0.42) - 7, cx + ant_sway + 7, head_cy - head_r - int(u * 0.42) + 7), fill=(34, 211, 238, 255), outline=outline, width=2)

        # Back hair for long/bun styles
        if species == "human" and app.hairStyle == "long":
            draw.rounded_rectangle((cx - head_r - 4, head_cy - int(head_r * 0.4), cx + head_r + 4, shoulder_y + int(u * 0.35)), radius=14, fill=hair + (255,), outline=outline, width=2)
        elif species == "human" and app.hairStyle == "bun":
            br = int(head_r * 0.38)
            draw.ellipse((cx - head_r - br // 2, head_cy - head_r - br // 2, cx - head_r + int(br * 1.5), head_cy - head_r + int(br * 1.5)), fill=hair + (255,), outline=outline, width=2)

        # Head base
        if species == "robot":
            draw.rounded_rectangle((hx - head_r, head_cy - int(head_r * 0.85), hx + head_r, head_cy + int(head_r * 0.85)), radius=14, fill=(203, 213, 225, 255), outline=outline, width=3)
            # Glowing LED visor band
            draw.rounded_rectangle((hx - int(head_r * 0.78), head_cy - int(head_r * 0.32), hx + int(head_r * 0.78), head_cy + int(head_r * 0.16)), radius=8, fill=(15, 23, 42, 245), outline=acc + (220,), width=2)
        elif anime_stylized and species == "human":
            # Distinct anime V-chin jawline + cel-shadow rim
            jaw_pts = [
                (hx - head_r, head_cy - int(head_r * 0.25)),
                (hx - int(head_r * 0.82), head_cy + int(head_r * 0.58)),
                (hx + int(head_r * 0.05), head_cy + int(head_r * 1.04)),
                (hx + int(head_r * 0.86), head_cy + int(head_r * 0.55)),
                (hx + head_r, head_cy - int(head_r * 0.25)),
            ]
            draw.chord((hx - head_r, head_cy - head_r, hx + head_r, head_cy + int(head_r * 0.55)), start=180, end=360, fill=skin + (255,), outline=outline, width=3)
            draw.polygon(jaw_pts, fill=skin + (255,), outline=outline)
            # Cel-shade shadow crescent along left cheek
            draw.polygon(
                [(hx - head_r + 3, head_cy - int(head_r * 0.15)), (hx - int(head_r * 0.55), head_cy + int(head_r * 0.50)), (hx - int(head_r * 0.80), head_cy + int(head_r * 0.55))],
                fill=darken(skin, 0.86) + (185,),
            )
        else:
            draw.ellipse((hx - head_r, head_cy - head_r, hx + head_r, head_cy + head_r), fill=skin + (255,), outline=outline, width=3)

        # Hair top for human characters
        if species == "human":
            draw.chord((hx - head_r - 2, head_cy - head_r - 6, hx + head_r + 2, head_cy + int(head_r * 0.35)), start=175, end=5, fill=hair + (255,), outline=outline, width=2)
            if anime_stylized or app.hairStyle == "spiky":
                wind_sway = int(math.sin(t * 4.5) * 4)
                for sp in (-24, -10, 4, 18, 28):
                    draw.polygon([(hx + sp - 9, head_cy - head_r + 6), (hx + sp + 3 + wind_sway, head_cy - head_r - 22), (hx + sp + 11, head_cy - head_r + 8)], fill=hair + (255,), outline=outline)
                # Anime glossy hair highlight band
                draw.arc((hx - int(head_r * 0.7), head_cy - int(head_r * 0.78), hx + int(head_r * 0.7), head_cy - int(head_r * 0.25)), start=200, end=340, fill=lighten(hair, 0.45) + (210,), width=3)
            elif app.hairStyle == "curly":
                for sp in (-22, -8, 8, 22):
                    draw.ellipse((hx + sp - 9, head_cy - head_r - 8, hx + sp + 9, head_cy - head_r + 10), fill=hair + (255,))
            if app.accessory == "hat":
                draw.chord((hx - head_r - 4, head_cy - head_r - 10, hx + head_r + 4, head_cy - int(head_r * 0.2)), start=180, end=0, fill=acc + (255,), outline=outline, width=2)
                draw.line([(hx - head_r, head_cy - int(head_r * 0.55)), (hx + head_r + 16, head_cy - int(head_r * 0.55))], fill=acc + (255,), width=5)
            elif app.accessory == "crown":
                draw.polygon(
                    [
                        (hx - int(head_r * 0.55), head_cy - head_r + 2),
                        (hx - int(head_r * 0.45), head_cy - head_r - 20),
                        (hx - int(head_r * 0.15), head_cy - head_r - 8),
                        (hx, head_cy - head_r - 24),
                        (hx + int(head_r * 0.15), head_cy - head_r - 8),
                        (hx + int(head_r * 0.45), head_cy - head_r - 20),
                        (hx + int(head_r * 0.55), head_cy - head_r + 2),
                    ],
                    fill=(250, 204, 21, 255),
                    outline=outline,
                )

        # Cheek blush
        for side in (-1, 1):
            bx = hx + side * int(head_r * 0.52) + 4
            by = head_cy + int(head_r * 0.18)
            draw.ellipse((bx - 8, by - 5, bx + 8, by + 5), fill=(251, 113, 133, 95))

        # Eyes + Eyebrows
        eye_y = head_cy - int(head_r * 0.08)
        for idx_e, ex_off in enumerate((-int(head_r * 0.28), int(head_r * 0.38))):
            ex = hx + ex_off
            er = int(head_r * (0.22 if anime_stylized else 0.17))

            # Eyebrow articulation by emotion
            brow_lift = -6 if expression in ("surprised", "excited") else (3 if expression in ("determined", "sad") else -2)
            brow_tilt = (4 if idx_e == 0 else -4) if expression == "determined" else ((-3 if idx_e == 0 else 3) if expression == "sad" else 0)
            draw.line([(ex - er, eye_y - er - 5 + brow_lift + brow_tilt), (ex + er, eye_y - er - 5 + brow_lift - brow_tilt)], fill=darken(hair, 0.7) + (255,), width=3)

            if blinking:
                draw.arc((ex - er, eye_y - 3, ex + er, eye_y + 5), start=10, end=170, fill=outline, width=3)
            elif species == "robot":
                draw.ellipse((ex - er, eye_y - er // 2, ex + er, eye_y + er // 2), fill=(34, 211, 238, 255))
            elif anime_stylized:
                # Large shimmering multi-highlight Anime iris
                er_y = int(er * 1.18)
                draw.rounded_rectangle((ex - er, eye_y - er_y, ex + er, eye_y + er_y), radius=6, fill=(255, 255, 255, 255), outline=outline, width=2)
                draw.line([(ex - er - 2, eye_y - er_y), (ex + er + 2, eye_y - er_y)], fill=outline, width=4)
                ir = max(4, int(er * 0.75))
                draw.ellipse((ex - ir + 1, eye_y - ir + 2, ex + ir + 1, eye_y + ir + 2), fill=eye_col + (255,))
                draw.ellipse((ex - ir // 2 + 1, eye_y - ir // 2 + 2, ex + ir // 2 + 1, eye_y + ir // 2 + 2), fill=darken(eye_col, 0.45) + (255,))
                # Dual anime specular starlight glints
                draw.ellipse((ex - ir + 2, eye_y - ir + 2, ex - ir + 2 + max(3, ir // 2), eye_y - ir + 2 + max(3, ir // 2)), fill=(255, 255, 255, 255))
                draw.ellipse((ex + 2, eye_y + 2, ex + 5, eye_y + 5), fill=(255, 255, 255, 235))
            else:
                draw.ellipse((ex - er, eye_y - er, ex + er, eye_y + er), fill=(255, 255, 255, 255), outline=outline, width=2)
                pr = max(3, int(er * 0.58))
                look_dx = 2
                draw.ellipse((ex - pr + look_dx, eye_y - pr, ex + pr + look_dx, eye_y + pr), fill=eye_col + (255,))
                draw.ellipse((ex + look_dx, eye_y - pr + 1, ex + look_dx + max(2, pr // 2), eye_y - pr + 1 + max(2, pr // 2)), fill=(255, 255, 255, 255))

            if species in ("sun", "moon", "star", "cloud", "tree", "vehicle", "food"):
                # Cosmic / object rigs use friendly dot-eyes instead of full sclera
                draw.ellipse((ex - er, eye_y - er, ex + er, eye_y + er), fill=(255, 255, 255, 255), outline=outline, width=2)
                draw.ellipse((ex - max(2, er // 2), eye_y - max(2, er // 2), ex + max(2, er // 2), eye_y + max(2, er // 2)), fill=eye_col + (255,))

            if app.accessory == "glasses":
                gr = er + 4
                draw.ellipse((ex - gr, eye_y - gr, ex + gr, eye_y + gr), outline=(30, 41, 59, 255), width=2)

        if app.accessory == "glasses":
            draw.line([(hx - int(head_r * 0.08), eye_y), (hx + int(head_r * 0.16), eye_y)], fill=(30, 41, 59, 255), width=2)

        # Whiskers / Cute nose for cat/dog/rabbit
        if species in ("cat", "dog", "fox", "rabbit", "lion", "monkey", "dragon", "bear", "unicorn", "elephant"):
            nx, ny = hx + int(head_r * 0.08), head_cy + int(head_r * 0.12)
            draw.polygon([(nx - 5, ny - 3), (nx + 5, ny - 3), (nx, ny + 4)], fill=(30, 27, 75, 255))
            if species == "cat":
                for wy_off in (-3, 3):
                    draw.line([(hx - int(head_r * 0.45), ny + wy_off), (hx - int(head_r * 0.88), ny + wy_off * 2)], fill=outline, width=2)
                    draw.line([(hx + int(head_r * 0.52), ny + wy_off), (hx + int(head_r * 0.92), ny + wy_off * 2)], fill=outline, width=2)

        # Phoneme-synchronized Viseme Mouth!
        _draw_viseme_mouth(draw, hx + int(head_r * 0.06), head_cy + int(head_r * 0.42), u, viseme, expression)

        # Foreground Gesture Arm (waves, points, talks with expressive hand gestures, or swings when walking)
        sh_fg_x = cx + int(u * 0.24)
        sh_fg_y = shoulder_y + int(u * 0.14)
        if act == "wave":
            wave_ang = -2.2 + math.sin(t * 8.0) * 0.38
            elb_fx = sh_fg_x + int(u * 0.34)
            elb_fy = sh_fg_y - int(u * 0.18)
            hand_fx = elb_fx + int(math.cos(wave_ang) * arm_len * 0.55)
            hand_fy = elb_fy + int(math.sin(wave_ang) * arm_len * 0.55)
        elif act == "point" or (is_speaking and act == "talk"):
            gest = math.sin(t * 5.2) * 0.18
            elb_fx = sh_fg_x + int(u * 0.26)
            elb_fy = sh_fg_y + int(u * 0.22)
            hand_fx = elb_fx + int(u * 0.46)
            hand_fy = elb_fy - int(u * (0.18 + gest))
        else:
            fg_ang = swing * 0.95 if act in ("walk", "run") else math.sin(t * 2.0 + 1.0) * 0.08
            elb_fx = sh_fg_x + int(math.sin(fg_ang) * arm_len * 0.52)
            elb_fy = sh_fg_y + int(math.cos(fg_ang) * arm_len * 0.52)
            hand_fx = elb_fx + int(math.sin(fg_ang + 0.25) * arm_len * 0.48)
            hand_fy = elb_fy + int(math.cos(fg_ang + 0.25) * arm_len * 0.48)

        draw.line([(sh_fg_x, sh_fg_y), (elb_fx, elb_fy), (hand_fx, hand_fy)], fill=prim + (255,), width=arm_w, joint="curve")
        draw.ellipse((hand_fx - int(u * 0.09), hand_fy - int(u * 0.09), hand_fx + int(u * 0.09), hand_fy + int(u * 0.09)), fill=skin + (255,), outline=outline, width=2)

    if flip_x:
        sprite = sprite.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    paste_x = int(x_px - sprite_w // 2)
    paste_y = int(ground_y_px - foot_y)
    canvas.alpha_composite(sprite, dest=(paste_x, paste_y))


def _iter_cartoon_scene_frames(
    scene: SceneSpec,
    chars_by_id: dict[str, CharacterDefinition],
    width: int,
    height: int,
    fps: int,
    actual_duration: float,
    visemes_by_speaker: dict[str, list[dict[str, Any]]],
    subtitles: list[dict[str, Any]],
    subtitles_enabled: bool,
    anime_stylized: bool = False,
) -> Iterator[np.ndarray]:
    total_frames = max(1, int(round(actual_duration * fps)))
    unit_px = height * 0.135

    # Ensure every character in scene has an action spec
    actions = list(scene.actions)
    if not actions and scene.characters:
        for idx_c, cid in enumerate(scene.characters):
            actions.append(
                scene.actions[0]
                if scene.actions
                else type("Act", (), {
                    "characterId": cid,
                    "action": "walk" if idx_c == 0 else "wave",
                    "expression": "happy",
                    "startX": 0.28 + idx_c * 0.42,
                    "endX": 0.34 + idx_c * 0.34,
                    "y": 0.77,
                    "flipX": idx_c > 0,
                })()
            )

    title_font = get_font(max(15, int(height * 0.028)), bold=True)

    for f_idx in range(total_frames):
        t = f_idx / float(fps)
        progress = min(1.0, t / max(0.01, actual_duration))
        # Smooth cosine ease
        ease = 0.5 - 0.5 * math.cos(math.pi * progress)

        pan_x = scene.camera.panXStart + (scene.camera.panXEnd - scene.camera.panXStart) * ease
        zoom = scene.camera.zoomStart + (scene.camera.zoomEnd - scene.camera.zoomStart) * ease

        frame_img = render_multiplane_background(width, height, scene.background, t, pan_x=pan_x).convert("RGBA")

        for act_spec in actions:
            char = chars_by_id.get(act_spec.characterId)
            if not char:
                continue
            # Interpolate horizontal movement smoothly during entrance / walk phase
            move_prog = min(1.0, t / max(1.5, actual_duration * 0.55))
            move_ease = 0.5 - 0.5 * math.cos(math.pi * move_prog)
            cur_x_norm = act_spec.startX + (act_spec.endX - act_spec.startX) * move_ease
            x_px = int((cur_x_norm - pan_x * 0.5) * width)
            y_px = int(act_spec.y * height)

            spk_visemes = visemes_by_speaker.get(char.characterId, [])
            vis = viseme_at_time(spk_visemes, t)

            # Switch from walk/run to talk/idle once character reaches target spot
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
                anime_stylized=anime_stylized,
            )

        # Subtle camera zoom crop if zoom > 1.01
        if abs(zoom - 1.0) > 0.012:
            cw = max(64, int(width / zoom))
            ch = max(64, int(height / zoom))
            x0 = max(0, (width - cw) // 2)
            y0 = max(0, (height - ch) // 2)
            frame_img = frame_img.crop((x0, y0, x0 + cw, y0 + ch)).resize((width, height), Image.Resampling.BILINEAR)

        # Brief scene chapter badge during first 2.2 seconds
        if t < 2.2 and scene.title:
            alpha = int(215 * min(1.0, (2.2 - t) / 0.5))
            draw_ov = ImageDraw.Draw(frame_img, "RGBA")
            badge_txt = f"  {scene.title}  "
            bb = draw_ov.textbbox((0, 0), badge_txt, font=title_font)
            bw = bb[2] - bb[0] + 20
            bh = bb[3] - bb[1] + 14
            draw_ov.rounded_rectangle((24, 22, 24 + bw, 22 + bh), radius=10, fill=(15, 23, 42, int(alpha * 0.82)))
            draw_ov.text((34, 28), badge_txt, font=title_font, fill=(248, 250, 252, alpha))

        if subtitles_enabled:
            draw_subtitle_overlay(frame_img, subtitles, t)

        # Gentle fade-in on first scene & fade-out at end of scene transition
        if scene.index == 0 and t < 0.45:
            factor = t / 0.45
            arr = (np.asarray(frame_img.convert("RGB"), dtype=np.float32) * factor).astype(np.uint8)
            yield arr
        else:
            yield np.asarray(frame_img.convert("RGB"), dtype=np.uint8)


def render_cartoon_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    anime_stylized: bool = False,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    """Render a single 2D cartoon scene (audio + visemes + skeletal animation + MP4 stream)."""
    width, height = parse_resolution(plan.project.resolution, plan.project.aspectRatio)
    fps = plan.project.fps
    chars_by_id = {c.characterId: c for c in plan.characters}
    if not chars_by_id:
        default_c = DEFAULT_CHARACTER_LIBRARY[0]
        chars_by_id[default_c.characterId] = default_c

    voices_map: dict[str, VoiceProfile] = {"narrator": VoiceProfile(voiceId="en-us-narrator")}
    for cid, cdef in chars_by_id.items():
        voices_map[cid] = cdef.voice

    audio_bundle = build_scene_audio_track(
        scene_dir=scene_work_dir,
        narration=scene.narration,
        dialogue=[d.model_dump() for d in scene.dialogue],
        voices_by_character=voices_map,
        target_duration=scene.duration,
        music_mood=scene.audio.musicMood,
        music_volume=scene.audio.musicVolume,
        sfx_list=scene.audio.sfx,
        music_enabled=plan.project.musicEnabled,
    )

    actual_dur = float(audio_bundle["actualDuration"])
    frames = _iter_cartoon_scene_frames(
        scene=scene,
        chars_by_id=chars_by_id,
        width=width,
        height=height,
        fps=fps,
        actual_duration=actual_dur,
        visemes_by_speaker=audio_bundle["visemesBySpeaker"],
        subtitles=audio_bundle["subtitles"],
        subtitles_enabled=plan.project.subtitlesEnabled,
        anime_stylized=anime_stylized,
    )

    enc_res = encode_frames_to_scene_mp4(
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
    enc_res["subtitles"] = audio_bundle["subtitles"]
    return enc_res
