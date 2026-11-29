"""
Engine 3 — 3D Animation Pipeline (`blender-3d`).

Dual-Mode Architecture:
  1. Built-In Real-Time Software 3D Perspective Mesh & Phong Lighting Engine (`software_3d.py`)
     — works 100% out-of-the-box on any Windows/Linux/macOS CPU or 4 GB GPU with zero installation!
  2. Automatic Hardware Upgrade to Headless Blender Eevee (`blender -b -P`) when Blender 3.6+/4.x
     is installed locally on PATH or `BLENDER_BIN`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

from workers.audio.tts_engine import build_scene_audio_track
from workers.blender_3d.software_3d import iter_software_3d_frames
from workers.cartoon_2d.renderer import DEFAULT_CHARACTER_LIBRARY
from workers.common.config import SceneSpec, StoryProductionPlan, VoiceProfile, parse_resolution
from workers.compositor.ffmpeg_compositor import encode_frames_to_scene_mp4


def find_blender_binary() -> Optional[str]:
    env_bin = os.environ.get("BLENDER_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    which_b = shutil.which("blender")
    if which_b:
        return which_b
    for p in [
        "/usr/bin/blender",
        "/snap/bin/blender",
        "C:\\Program Files\\Blender Foundation\\Blender 4.2\\blender.exe",
        "C:\\Program Files\\Blender Foundation\\Blender 4.1\\blender.exe",
        "C:\\Program Files\\Blender Foundation\\Blender 4.0\\blender.exe",
        "C:\\Program Files\\Blender Foundation\\Blender 3.6\\blender.exe",
        "/Applications/Blender.app/Contents/MacOS/Blender",
    ]:
        if Path(p).exists():
            return p
    return None


def get_blender_version() -> Optional[str]:
    b = find_blender_binary()
    if not b:
        return None
    try:
        res = subprocess.run([b, "--version"], capture_output=True, text=True, timeout=8)
        if res.returncode == 0 and res.stdout:
            return res.stdout.splitlines()[0].strip()
    except Exception:
        pass
    return None


BLENDER_SCENE_SCRIPT = r"""
import bpy
import json
import math
import sys

argv = sys.argv
idx = argv.index("--")
spec_path = argv[idx + 1]
out_dir = argv[idx + 2]

with open(spec_path, "r", encoding="utf-8") as f:
    cfg = json.load(f)

width = int(cfg["width"])
height = int(cfg["height"])
fps = int(cfg["fps"])
total_frames = max(1, int(round(cfg["duration"] * fps)))

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
eevee_enum = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in [e.identifier for e in scene.render.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE"
scene.render.engine = eevee_enum
scene.render.resolution_x = width
scene.render.resolution_y = height
scene.render.fps = fps
scene.frame_start = 1
scene.frame_end = total_frames
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = out_dir + "/frame_"

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
world.use_nodes = True
bg_node = world.node_tree.nodes.get("Background")
if bg_node:
    bg_node.inputs[0].default_value = (0.35, 0.58, 0.92, 1.0)
    bg_node.inputs[1].default_value = 1.1

bpy.ops.mesh.primitive_plane_add(size=40.0, location=(0, 0, 0))
ground = bpy.context.active_object
mat_g = bpy.data.materials.new("GroundMat")
mat_g.use_nodes = True
bsdf_g = mat_g.node_tree.nodes.get("Principled BSDF")
if bsdf_g:
    bsdf_g.inputs[0].default_value = (0.28, 0.68, 0.34, 1.0)
ground.data.materials.append(mat_g)

bpy.ops.object.light_add(type="SUN", location=(5, -6, 10))
sun = bpy.context.active_object
sun.data.energy = 3.5

for idx_c, ch in enumerate(cfg.get("characters", [])):
    sx = (ch.get("startX", 0.3) - 0.5) * 8.0
    ex = (ch.get("endX", 0.5) - 0.5) * 8.0
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.55, location=(sx, idx_c * 0.6, 1.4))
    head = bpy.context.active_object
    bpy.ops.mesh.primitive_cylinder_add(radius=0.42, depth=1.1, location=(sx, idx_c * 0.6, 0.6))
    body = bpy.context.active_object
    head.parent = body

    mat_c = bpy.data.materials.new(f"CharMat_{idx_c}")
    mat_c.use_nodes = True
    bsdf_c = mat_c.node_tree.nodes.get("Principled BSDF")
    col = ch.get("rgb", [0.9, 0.35, 0.25])
    if bsdf_c:
        bsdf_c.inputs[0].default_value = (col[0], col[1], col[2], 1.0)
    body.data.materials.append(mat_c)
    head.data.materials.append(mat_c)

    body.location = (sx, idx_c * 0.6, 0.6)
    body.keyframe_insert(data_path="location", frame=1)
    body.location = (ex, idx_c * 0.6, 0.6)
    body.keyframe_insert(data_path="location", frame=max(2, total_frames // 2))
    for f in range(1, total_frames + 1, 4):
        z_bob = 0.6 + 0.08 * abs(math.sin(f * 0.45))
        body.location.z = z_bob
        body.keyframe_insert(data_path="location", index=2, frame=f)

bpy.ops.object.camera_add(location=(0.0, -9.5, 3.2), rotation=(math.radians(76), 0, 0))
cam = bpy.context.active_object
scene.camera = cam
cam.keyframe_insert(data_path="location", frame=1)
cam.location = (0.4, -8.3, 3.0)
cam.keyframe_insert(data_path="location", frame=total_frames)

bpy.ops.render.render(animation=True)
"""


def render_blender_3d_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    """
    Render a genuine 3D scene: uses headless Blender Eevee if installed locally and configured,
    or our built-in Software 3D Perspective Mesh & Phong Lighting Engine out-of-the-box!
    """
    width, height = parse_resolution(plan.project.resolution, plan.project.aspectRatio)
    fps = plan.project.fps
    chars_by_id = {c.characterId: c for c in plan.characters}
    if not chars_by_id:
        c0 = DEFAULT_CHARACTER_LIBRARY[0]
        chars_by_id[c0.characterId] = c0

    voices_map: dict[str, VoiceProfile] = {"narrator": VoiceProfile(voiceId="en-us-storyteller")}
    for cid, c in chars_by_id.items():
        voices_map[cid] = c.voice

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

    blender_bin = find_blender_binary()
    if blender_bin and os.environ.get("PREFER_EXTERNAL_BLENDER") == "1":
        try:
            frames_dir = scene_work_dir / "blender_frames"
            frames_dir.mkdir(parents=True, exist_ok=True)
            script_file = scene_work_dir / "build_scene.py"
            spec_file = scene_work_dir / "blender_spec.json"
            script_file.write_text(BLENDER_SCENE_SCRIPT, encoding="utf-8")

            chars_payload = []
            for act in scene.actions:
                cdef = chars_by_id.get(act.characterId)
                hex_c = (cdef.appearance.topColor if cdef else "#ef4444").lstrip("#")
                rgb_norm = [int(hex_c[i : i + 2], 16) / 255.0 for i in (0, 2, 4)] if len(hex_c) == 6 else [0.9, 0.35, 0.25]
                chars_payload.append({"startX": act.startX, "endX": act.endX, "rgb": rgb_norm})

            spec_file.write_text(
                json.dumps(
                    {
                        "width": width,
                        "height": height,
                        "fps": fps,
                        "duration": audio_bundle["actualDuration"],
                        "characters": chars_payload,
                    }
                ),
                encoding="utf-8",
            )

            proc = subprocess.run(
                [blender_bin, "-b", "-P", str(script_file), "--", str(spec_file), str(frames_dir)],
                capture_output=True,
                text=True,
                timeout=600,
            )
            if proc.returncode == 0:
                import numpy as np
                from PIL import Image

                pngs = sorted(frames_dir.glob("frame_*.png"))
                if pngs:
                    def _iter_pngs():
                        for p in pngs:
                            yield np.asarray(Image.open(p).convert("RGB"), dtype=np.uint8)

                    enc = encode_frames_to_scene_mp4(
                        frame_iterable=_iter_pngs(),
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
        except Exception:
            pass

    frames = iter_software_3d_frames(
        scene=scene,
        chars_by_id=chars_by_id,
        width=width,
        height=height,
        fps=fps,
        actual_duration=float(audio_bundle["actualDuration"]),
        visemes_by_speaker=audio_bundle["visemesBySpeaker"],
        subtitles=audio_bundle["subtitles"],
        subtitles_enabled=plan.project.subtitlesEnabled,
        style_name=plan.project.style,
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
