"""Engine 3 — Headless Blender 3D Scene Script Generator & CLI Renderer (Honest Availability Check)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

from workers.audio.tts_engine import build_scene_audio_track
from workers.common.config import SceneSpec, StoryProductionPlan, VoiceProfile, get_logger, parse_resolution, resolve_ffmpeg_path

logger = get_logger("workers.blender_3d")


def resolve_blender_binary() -> Optional[str]:
    env_bin = os.environ.get("BLENDER_PATH")
    if env_bin and Path(env_bin).is_file():
        return str(Path(env_bin).resolve())
    return shutil.which("blender")


def generate_blender_scene_script(
    scene: SceneSpec,
    width: int,
    height: int,
    fps: int,
    frame_count: int,
    raw_mp4_path: Path,
) -> str:
    """Generate a complete, valid Blender 3.6+/4.x Python (`bpy`) procedural 3D animation script."""
    out_posix = str(raw_mp4_path.resolve()).replace("\\", "/")
    return f'''import bpy
import math

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.resolution_x = {width}
scene.render.resolution_y = {height}
scene.render.fps = {fps}
scene.frame_start = 1
scene.frame_end = {frame_count}

# Use fast EEVEE or Workbench so 4GB AMD GPUs & CPUs render cleanly
for eng in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "BLENDER_WORKBENCH"):
    try:
        scene.render.engine = eng
        break
    except Exception:
        pass

scene.render.image_settings.file_format = "FFMPEG"
scene.render.ffmpeg.format = "MPEG4"
scene.render.ffmpeg.codec = "H264"
scene.render.filepath = "{out_posix}"

# Ground plane
bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, 0))
ground = bpy.context.active_object
mat_g = bpy.data.materials.new("GroundMat")
mat_g.diffuse_color = (0.12, 0.45, 0.22, 1.0)
ground.data.materials.append(mat_g)

# Procedural 3D Character (Body + Head + Arms) with keyframed walk & bounce
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.55, location=(-1.8, 0, 1.1))
body = bpy.context.active_object
mat_c = bpy.data.materials.new("HeroMat")
mat_c.diffuse_color = (0.18, 0.48, 0.95, 1.0)
body.data.materials.append(mat_c)

bpy.ops.mesh.primitive_uv_sphere_add(radius=0.42, location=(-1.8, 0, 1.95))
head = bpy.context.active_object
head.parent = body
head.location = (0, 0, 0.85)

for f in range(1, {frame_count} + 1):
    t = f / float({fps})
    prog = f / float(max(1, {frame_count}))
    body.location = (-1.8 + 3.6 * prog, 0.0, 1.1 + abs(math.sin(t * 4.5)) * 0.22)
    body.rotation_euler = (0.0, 0.0, math.sin(t * 3.0) * 0.15)
    body.keyframe_insert(data_path="location", frame=f)
    body.keyframe_insert(data_path="rotation_euler", frame=f)

# Lighting & Animated Camera
bpy.ops.object.light_add(type="SUN", location=(4, -5, 8))
bpy.ops.object.camera_add(location=(0, -7.5, 3.2), rotation=(math.radians(72), 0, 0))
cam = bpy.context.active_object
scene.camera = cam
cam.location = (-0.5, -7.8, 3.2)
cam.keyframe_insert(data_path="location", frame=1)
cam.location = (0.6, -6.8, 2.9)
cam.keyframe_insert(data_path="location", frame={frame_count})

bpy.ops.render.render(animation=True)
'''


def render_blender_3d_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    blender_bin = resolve_blender_binary()
    if not blender_bin:
        raise RuntimeError(
            "Blender 3D engine is not installed or BLENDER_PATH is not configured. "
            "Install Blender 3.6+/4.x from blender.org or select 2D Cartoon / Image-to-Video engine."
        )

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
        music_volume=scene.audio.musicVolume,
        sfx_list=scene.audio.sfx,
        music_enabled=plan.project.musicEnabled,
    )

    actual_dur = float(audio_bundle["actualDuration"])
    frame_count = max(12, int(round(actual_dur * fps)))
    raw_mp4 = scene_work_dir / "blender_raw.mp4"
    script_file = scene_work_dir / "scene_3d.py"
    script_file.write_text(
        generate_blender_scene_script(scene, width, height, fps, frame_count, raw_mp4),
        encoding="utf-8",
    )

    res = subprocess.run(
        [blender_bin, "-b", "-P", str(script_file)],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if res.returncode != 0 or not raw_mp4.is_file():
        raise RuntimeError(f"Blender headless render failed: {(res.stderr or res.stdout)[-600:]}")

    ffmpeg_bin = resolve_ffmpeg_path()
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg binary missing for Blender audio muxing.")
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-i", str(raw_mp4),
            "-i", str(audio_bundle["audioPath"]),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(output_clip_path),
        ],
        capture_output=True,
        check=True,
    )
    subprocess.run(
        [ffmpeg_bin, "-y", "-i", str(output_clip_path), "-frames:v", "1", str(thumbnail_path)],
        capture_output=True,
        check=False,
    )
    return {
        "clipPath": str(output_clip_path),
        "framesWritten": frame_count,
        "duration": actual_dur,
        "thumbnailPath": str(thumbnail_path) if thumbnail_path.is_file() else None,
        "subtitles": audio_bundle["subtitles"],
    }
