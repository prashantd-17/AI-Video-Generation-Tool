"""Python AI & Rendering Worker Service (FastAPI on 127.0.0.1:8765 + Direct Orchestrator API)."""

from __future__ import annotations

import gc
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from workers.audio.tts_engine import list_available_voices, synthesize_speech_with_visemes
from workers.anime.renderer import render_anime_scene
from workers.blender_3d.adapter import find_blender_binary, get_blender_version, render_blender_3d_scene
from workers.blender_3d.renderer import resolve_blender_binary
from workers.cartoon_2d.renderer import (
    load_character_library,
    render_cartoon_scene,
    save_character_library,
)
from workers.common.config import (
    ASSETS_DIR,
    CharacterDefinition,
    OUTPUT_DIR,
    PROJECTS_DIR,
    RenderJobRequest,
    StoryProductionPlan,
    VoiceProfile,
    get_logger,
    resolve_ffmpeg_path,
)
from workers.compositor.ffmpeg_compositor import (
    concat_scene_clips_to_master,
    probe_video_metadata,
    write_srt_file,
)
from workers.explainer.renderer import render_explainer_scene
from workers.hardware.detector import detect_hardware_and_runtimes
from workers.image_to_video.renderer import render_image_to_video_scene
from workers.story.planner import generate_story_plan
from workers.talking_avatar.renderer import render_talking_avatar_scene
from workers.video_ai.comfy_adapter import (
    check_comfyui_status,
    render_comfyui_diffusion_scene,
    validate_ai_diffusion_hardware,
)
from workers.video_ai.realistic_renderer import render_realistic_scene

logger = get_logger("workers.server")

app = FastAPI(title="Local AI Video Studio — Python Worker Service", version="1.0.0")

_JOBS_LOCK = threading.Lock()
_ACTIVE_JOBS: dict[str, dict[str, Any]] = {}
_CANCELLED_JOBS: set[str] = set()


def get_engines_status_catalog() -> list[dict[str, Any]]:
    """Return honest live availability, hardware requirements, and capabilities for all 7 engines."""
    hw = detect_hardware_and_runtimes()
    ffmpeg_ok = bool(resolve_ffmpeg_path())
    comfy = check_comfyui_status()
    blender_bin = resolve_blender_binary()
    vram_mb = int(hw["gpu"].get("vramMb") or 0)
    ram_mb = int(hw["memory"].get("totalMb") or 0)
    realistic_val = validate_ai_diffusion_hardware("realistic", hw=hw, comfy=comfy)

    return [
        {
            "id": "cartoon-2d",
            "name": "2D Cartoon Skeletal Animation Engine",
            "category": "2d-cartoon",
            "installed": ffmpeg_ok,
            "available": ffmpeg_ok,
            "hardwareCompatible": True,
            "requiredVramMb": 0,
            "requiredRamMb": 1536,
            "supportedResolutions": ["854x480", "1280x720", "1920x1080", "720x1280", "1080x1080"],
            "supportedMethods": ["prompt-to-story", "skeletal-rig", "lip-sync", "parallax-camera", "character-reuse"],
            "limitations": ["Procedural 2D vector/rig style; not photorealistic footage."],
            "status": "ready" if ffmpeg_ok else "missing-ffmpeg",
            "reason": "Ready (Built-in offline 2D skeletal character & lip-sync animator)" if ffmpeg_ok else "FFmpeg binary missing",
        },
        {
            "id": "explainer-2d",
            "name": "Explainer, Educational & Motion-Graphics Engine",
            "category": "explainer",
            "installed": ffmpeg_ok,
            "available": ffmpeg_ok,
            "hardwareCompatible": True,
            "requiredVramMb": 0,
            "requiredRamMb": 1536,
            "supportedResolutions": ["854x480", "1280x720", "1920x1080", "720x1280", "1080x1080"],
            "supportedMethods": ["kinetic-typography", "animated-charts", "diagrams", "voice-narration", "subtitles"],
            "limitations": ["Designed for structured educational, presentation, and infographic videos."],
            "status": "ready" if ffmpeg_ok else "missing-ffmpeg",
            "reason": "Ready (Zero-GPU vector charts, kinetic cards, and lip-synced presenter)" if ffmpeg_ok else "FFmpeg binary missing",
        },
        {
            "id": "talking-avatar",
            "name": "Talking Characters & Multi-Speaker Avatar Engine",
            "category": "talking-avatar",
            "installed": ffmpeg_ok,
            "available": ffmpeg_ok,
            "hardwareCompatible": True,
            "requiredVramMb": 0,
            "requiredRamMb": 1024,
            "supportedResolutions": ["854x480", "1280x720", "1920x1080", "720x1280", "1080x1080"],
            "supportedMethods": ["multi-voice-tts", "phoneme-viseme-lipsync", "eye-blink", "dialogue-split-screen"],
            "limitations": ["Uses stylized 2D character avatars rather than deepfake face warping."],
            "status": "ready" if ffmpeg_ok else "missing-ffmpeg",
            "reason": "Ready (Offline Piper/eSpeak TTS + 9-viseme lip synchronization)" if ffmpeg_ok else "FFmpeg binary missing",
        },
        {
            "id": "image-to-video",
            "name": "Image-to-Video (2.5D Depth Parallax + Optional AI)",
            "category": "image-to-video",
            "installed": ffmpeg_ok,
            "available": ffmpeg_ok,
            "hardwareCompatible": True,
            "requiredVramMb": 0,
            "requiredRamMb": 1536,
            "supportedResolutions": ["854x480", "1280x720", "1920x1080", "720x1280", "1080x1080"],
            "supportedMethods": ["depth-parallax", "camera-pan-zoom", "uploaded-image-motion", "comfyui-i2v-optional"],
            "limitations": ["Procedural 2.5D parallax works on any CPU; full diffusion I2V requires local ComfyUI."],
            "status": "ready" if ffmpeg_ok else "missing-ffmpeg",
            "reason": "Ready (OpenCV depth-heuristic 2.5D parallax & smooth camera motion)" if ffmpeg_ok else "FFmpeg binary missing",
        },
        {
            "id": "anime-ai",
            "name": "Anime Cel-Shaded Animation Engine",
            "category": "anime",
            "installed": ffmpeg_ok,
            "available": ffmpeg_ok,
            "hardwareCompatible": True,
            "requiredVramMb": 0,
            "requiredRamMb": 2048,
            "supportedResolutions": ["854x480", "1280x720", "1920x1080", "720x1280"],
            "supportedMethods": [
                "built-in-anime-cel-shader", "layered-anime-iris", "manga-speedlines", "sakura-particles",
                "widescreen-letterbox-bloom", "comfyui-animatediff-optional",
            ],
            "accelerator": (
                f"ComfyUI AnimateDiff connected ({len(comfy['checkpoints'])} checkpoints)"
                if (comfy["available"] and comfy["checkpoints"])
                else f"Built-in renderer active (ComfyUI not running at {comfy['endpoint']})"
            ),
            "limitations": [
                "Built-in renderer uses procedural cel-shaded vector animation; full diffusion AnimeDiff needs local ComfyUI.",
            ],
            "status": "ready" if ffmpeg_ok else "missing-ffmpeg",
            "reason": (
                "Ready (Built-in Anime Cel-Shading, Speedline & Bloom engine"
                + (", ComfyUI upgrade available)" if (comfy["available"] and comfy["checkpoints"]) else ")")
                if ffmpeg_ok
                else "FFmpeg binary missing"
            ),
        },
        {
            "id": "blender-3d",
            "name": "3D Animation Engine (Software 3D + Optional Blender)",
            "category": "3d-cartoon",
            "installed": ffmpeg_ok,
            "available": ffmpeg_ok,
            "hardwareCompatible": True,
            "requiredVramMb": 0,
            "requiredRamMb": 2048,
            "supportedResolutions": ["854x480", "1280x720", "1920x1080", "1080x1080"],
            "supportedMethods": [
                "built-in-software-3d", "perspective-projection", "phong-directional-lighting",
                "depth-sorted-meshes", "projected-ground-shadows", "orbiting-3d-camera", "blender-eevee-optional",
            ],
            "accelerator": (
                f"Blender detected: {get_blender_version() or blender_bin}" if blender_bin else "Built-in software 3D renderer active (Blender not installed)"
            ),
            "limitations": [
                "Built-in renderer is a real-time software 3D projection engine; installing Blender 3.6+/4.x enables Eevee path-traced shading.",
            ],
            "status": "ready" if ffmpeg_ok else "missing-ffmpeg",
            "reason": (
                "Ready (Built-in Software 3D Perspective & Phong Lighting engine"
                + (f"; headless Blender available at {blender_bin})" if blender_bin else ")")
                if ffmpeg_ok
                else "FFmpeg binary missing"
            ),
        },
        {
            "id": "realistic-ai",
            "name": "Cinematic Realistic Video Engine (Procedural + Optional Diffusion)",
            "category": "realistic-ai",
            "installed": ffmpeg_ok,
            "available": ffmpeg_ok,
            "hardwareCompatible": True,
            "requiredVramMb": 0,
            "requiredRamMb": 2048,
            "supportedResolutions": ["854x480", "1280x720", "1920x1080", "1280x720"],
            "supportedMethods": [
                "built-in-cinematic-renderer", "rayleigh-atmosphere", "volumetric-god-rays",
                "animated-water-specular", "procedural-cityscape-nebula", "depth-of-field-bokeh",
                "35mm-film-grain-aces-grade", "comfyui-diffusion-optional",
            ],
            "accelerator": (
                f"ComfyUI diffusion connected ({len(comfy['checkpoints'])} checkpoints)"
                if (comfy["available"] and comfy["checkpoints"])
                else f"Built-in cinematic renderer active (ComfyUI offline at {comfy['endpoint']})"
            ),
            "limitations": [
                "Built-in renderer produces photoreal-styled procedural cinematography (sky, terrain, water, city, space, volumetrics) on any CPU; photoreal diffusion video requires local ComfyUI with >=6 GB VRAM.",
            ],
            "status": "ready" if ffmpeg_ok else "missing-ffmpeg",
            "reason": (
                "Ready (Built-in Cinematic Procedural Volumetric renderer"
                + ("; ComfyUI diffusion upgrade available)" if (comfy["available"] and comfy["checkpoints"]) else ")")
                if ffmpeg_ok
                else "FFmpeg binary missing"
            ),
        },
    ]




def execute_render_pipeline(
    req: RenderJobRequest,
    progress_cb: Optional[Callable[[dict[str, Any]], None]] = None,
) -> dict[str, Any]:
    """
    Execute a complete multi-scene video generation job sequentially with strict memory cleanup
    between scenes, SRT subtitle generation, and final MP4 composition.
    """
    job_id = req.jobId
    plan = req.plan
    engine_id = plan.project.engineId

    # Verify engine availability honestly before starting (the Node queue also validates first).
    catalog = {e["id"]: e for e in get_engines_status_catalog()}
    eng_info = catalog.get(engine_id)
    if not eng_info:
        raise ValueError(f"Unknown engine '{engine_id}'.")
    if not eng_info["available"]:
        raise RuntimeError(f"Engine '{engine_id}' is unavailable: {eng_info['reason']}")
    if not plan.scenes:
        raise ValueError("Project plan contains zero scenes to render.")

    project_dir = PROJECTS_DIR / plan.project.projectId
    work_dir = project_dir / "renders" / job_id
    out_project_dir = OUTPUT_DIR / plan.project.projectId
    work_dir.mkdir(parents=True, exist_ok=True)
    out_project_dir.mkdir(parents=True, exist_ok=True)

    scenes_to_render = [
        s for s in plan.scenes if (not req.onlySceneId or s.sceneId == req.onlySceneId)
    ]
    if not scenes_to_render:
        raise ValueError("Project plan contains zero scenes to render.")

    def _emit(stage: str, pct: float, message: str, extra: Optional[dict[str, Any]] = None) -> None:
        state = {
            "jobId": job_id,
            "projectId": plan.project.projectId,
            "engineId": engine_id,
            "stage": stage,
            "progress": round(pct, 1),
            "message": message,
            "updatedAt": time.time(),
            **(extra or {}),
        }
        with _JOBS_LOCK:
            _ACTIVE_JOBS[job_id] = state
        if progress_cb:
            progress_cb(state)

    def _is_cancelled() -> bool:
        return job_id in _CANCELLED_JOBS

    t_start = time.time()
    _emit("initializing", 2.0, f"Preparing {len(scenes_to_render)} scene(s) on engine '{engine_id}'...")

    rendered_clips: list[Path] = []
    global_subtitles: list[dict[str, Any]] = []
    time_cursor = 0.0
    first_thumb: Optional[str] = None

    total_n = len(scenes_to_render)
    for idx, scene in enumerate(scenes_to_render):
        if _is_cancelled():
            raise RuntimeError("Generation cancelled by user.")

        scene_pct_base = 5.0 + (idx / total_n) * 82.0
        _emit(
            "rendering-scene",
            scene_pct_base,
            f"Rendering scene {idx + 1}/{total_n}: {scene.title}",
            {"currentSceneIndex": idx + 1, "totalScenes": total_n, "sceneId": scene.sceneId},
        )

        s_dir = work_dir / scene.sceneId
        clip_path = out_project_dir / f"{scene.sceneId}.mp4"
        thumb_path = out_project_dir / f"{scene.sceneId}_thumb.jpg"

        if engine_id == "cartoon-2d":
            res = render_cartoon_scene(
                plan=plan,
                scene=scene,
                scene_work_dir=s_dir,
                output_clip_path=clip_path,
                thumbnail_path=thumb_path,
                anime_stylized=(
                    plan.project.style in ("anime", "anime-cel")
                    or plan.project.category == "anime"
                ),
                cancel_check=_is_cancelled,
            )
        elif engine_id == "explainer-2d":
            res = render_explainer_scene(
                plan=plan,
                scene=scene,
                scene_work_dir=s_dir,
                output_clip_path=clip_path,
                thumbnail_path=thumb_path,
                cancel_check=_is_cancelled,
            )
        elif engine_id == "talking-avatar":
            res = render_talking_avatar_scene(
                plan=plan,
                scene=scene,
                scene_work_dir=s_dir,
                output_clip_path=clip_path,
                thumbnail_path=thumb_path,
                cancel_check=_is_cancelled,
            )
        elif engine_id == "image-to-video":
            res = render_image_to_video_scene(
                plan=plan,
                scene=scene,
                scene_work_dir=s_dir,
                output_clip_path=clip_path,
                thumbnail_path=thumb_path,
                source_image_path=req.sourceImagePath,
                cancel_check=_is_cancelled,
            )
        elif engine_id == "blender-3d":
            res = render_blender_3d_scene(
                plan=plan,
                scene=scene,
                scene_work_dir=s_dir,
                output_clip_path=clip_path,
                thumbnail_path=thumb_path,
                cancel_check=_is_cancelled,
            )
        elif engine_id == "anime-ai":
            res = render_anime_scene(
                plan=plan,
                scene=scene,
                scene_work_dir=s_dir,
                output_clip_path=clip_path,
                thumbnail_path=thumb_path,
                cancel_check=_is_cancelled,
            )
        elif engine_id == "realistic-ai":
            res = render_realistic_scene(
                plan=plan,
                scene=scene,
                scene_work_dir=s_dir,
                output_clip_path=clip_path,
                thumbnail_path=thumb_path,
                cancel_check=_is_cancelled,
            )
        else:
            raise ValueError(f"Unsupported engine '{engine_id}'")

        rendered_clips.append(Path(res["clipPath"]))
        scene.renderedClipPath = str(res["clipPath"])
        scene.thumbnailPath = res.get("thumbnailPath")
        if not first_thumb and scene.thumbnailPath:
            first_thumb = scene.thumbnailPath

        for sub in res.get("subtitles", []):
            global_subtitles.append(
                {
                    "start": round(time_cursor + float(sub["start"]), 3),
                    "end": round(time_cursor + float(sub["end"]), 3),
                    "speaker": sub.get("speaker", ""),
                    "text": sub.get("text", ""),
                }
            )
        time_cursor += float(res.get("duration") or scene.duration)
        gc.collect()

    _emit("compositing", 90.0, "Composing final MP4 video & writing sidecar SRT subtitles...")

    srt_file = out_project_dir / f"{plan.project.projectId}.srt"
    write_srt_file(global_subtitles, srt_file)

    if req.onlySceneId and len(rendered_clips) == 1:
        final_mp4 = rendered_clips[0]
        comp_meta = {
            "outputPath": str(final_mp4),
            "fileSizeBytes": final_mp4.stat().st_size,
            "subtitlePath": str(srt_file),
            "sceneCount": 1,
        }
    else:
        final_mp4 = out_project_dir / f"{plan.project.projectId}_master.mp4"
        custom_audio = Path(req.customAudioPath) if (req.customAudioPath and Path(req.customAudioPath).is_file()) else None
        comp_meta = concat_scene_clips_to_master(
            scene_clips=rendered_clips,
            output_mp4=final_mp4,
            srt_path=srt_file,
            custom_bgm_path=custom_audio,
        )

    probe = probe_video_metadata(Path(comp_meta["outputPath"]))
    elapsed = round(time.time() - t_start, 2)

    result_payload = {
        "jobId": job_id,
        "projectId": plan.project.projectId,
        "engineId": engine_id,
        "status": "completed",
        "outputVideoPath": comp_meta["outputPath"],
        "subtitlePath": comp_meta["subtitlePath"],
        "thumbnailPath": first_thumb,
        "durationSeconds": probe.get("duration", round(time_cursor, 2)),
        "width": probe.get("width", 0),
        "height": probe.get("height", 0),
        "hasAudio": probe.get("hasAudio", True),
        "fileSizeBytes": comp_meta["fileSizeBytes"],
        "sceneClips": [str(p) for p in rendered_clips],
        "elapsedSeconds": elapsed,
        "updatedPlan": plan.model_dump(),
    }
    _emit("completed", 100.0, f"Exported MP4 ({result_payload['durationSeconds']}s) in {elapsed}s", {"result": result_payload})
    return result_payload


# ---------------------------------------------------------------------------
# FastAPI HTTP Endpoints (Called by Node.js Backend)
# ---------------------------------------------------------------------------

class StoryRequestModel(BaseModel):
    prompt: str
    duration: float = 60.0
    category: str = "2d-cartoon"
    style: str = "2d-cartoon"
    resolution: str = "1280x720"
    aspectRatio: str = "16:9"
    fps: int = 24
    qualityProfile: str = "balanced"
    engineId: Optional[str] = None
    projectId: Optional[str] = None


class TtsPreviewRequest(BaseModel):
    text: str
    voiceId: str = "en-us-narrator"
    pitch: int = 50
    rate: int = 165


@app.get("/health")
def health_check() -> dict[str, Any]:
    return {"status": "ok", "service": "local-ai-video-studio-worker", "ffmpeg": bool(resolve_ffmpeg_path())}


@app.get("/hardware")
def get_hardware_report(refresh: bool = False) -> dict[str, Any]:
    return detect_hardware_and_runtimes(force_refresh=refresh)


@app.get("/engines")
def list_engines() -> dict[str, Any]:
    return {"engines": get_engines_status_catalog()}


@app.get("/voices")
def get_voices() -> dict[str, Any]:
    return {"voices": list_available_voices()}


@app.get("/characters")
def get_characters() -> dict[str, Any]:
    return {"characters": [c.model_dump() for c in load_character_library()]}


@app.post("/characters")
def upsert_character(char: CharacterDefinition) -> dict[str, Any]:
    lib = load_character_library()
    updated = [c for c in lib if c.characterId != char.characterId]
    updated.append(char)
    save_character_library(updated)
    return {"characters": [c.model_dump() for c in updated]}


@app.delete("/characters/{character_id}")
def delete_character(character_id: str) -> dict[str, Any]:
    lib = [c for c in load_character_library() if c.characterId != character_id]
    save_character_library(lib)
    return {"characters": [c.model_dump() for c in lib]}


@app.post("/story/plan")
def create_story_plan(req: StoryRequestModel) -> dict[str, Any]:
    avail = {e["id"] for e in get_engines_status_catalog() if e["available"]}
    plan = generate_story_plan(
        prompt=req.prompt,
        duration=req.duration,
        category=req.category,
        style=req.style,
        resolution=req.resolution,
        aspect_ratio=req.aspectRatio,
        fps=req.fps,
        quality_profile=req.qualityProfile,
        engine_id=req.engineId,
        project_id=req.projectId,
        available_engines=avail,
    )
    return plan.model_dump()


@app.post("/audio/preview")
def preview_tts(req: TtsPreviewRequest) -> dict[str, Any]:
    out_wav = ASSETS_DIR / "audio" / f"preview_{int(time.time() * 1000)}.wav"
    res = synthesize_speech_with_visemes(
        req.text,
        out_wav,
        VoiceProfile(voiceId=req.voiceId, pitch=req.pitch, rate=req.rate),
    )
    return res


@app.post("/jobs/start")
def start_render_job(req: RenderJobRequest) -> dict[str, Any]:
    job_id = req.jobId
    with _JOBS_LOCK:
        _CANCELLED_JOBS.discard(job_id)
        _ACTIVE_JOBS[job_id] = {
            "jobId": job_id,
            "projectId": req.plan.project.projectId,
            "engineId": req.plan.project.engineId,
            "stage": "queued",
            "progress": 0.0,
            "message": "Queued in Python rendering worker",
            "updatedAt": time.time(),
        }

    def _bg() -> None:
        try:
            execute_render_pipeline(req)
        except Exception as exc:
            logger.exception("Render job %s failed: %s", job_id, exc)
            with _JOBS_LOCK:
                _ACTIVE_JOBS[job_id] = {
                    "jobId": job_id,
                    "projectId": req.plan.project.projectId,
                    "engineId": req.plan.project.engineId,
                    "stage": "failed",
                    "progress": _ACTIVE_JOBS.get(job_id, {}).get("progress", 0.0),
                    "message": str(exc),
                    "error": str(exc),
                    "updatedAt": time.time(),
                }

    t = threading.Thread(target=_bg, daemon=True, name=f"render-{job_id}")
    t.start()
    return {"accepted": True, "jobId": job_id}


@app.get("/jobs/{job_id}")
def get_job_status(job_id: str) -> dict[str, Any]:
    with _JOBS_LOCK:
        st = _ACTIVE_JOBS.get(job_id)
    if not st:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return st


@app.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict[str, Any]:
    with _JOBS_LOCK:
        _CANCELLED_JOBS.add(job_id)
        if job_id in _ACTIVE_JOBS:
            _ACTIVE_JOBS[job_id]["stage"] = "cancelled"
            _ACTIVE_JOBS[job_id]["message"] = "Cancellation requested"
    return {"cancelled": True, "jobId": job_id}


if __name__ == "__main__":
    import uvicorn

    port = int(int(__import__("os").environ.get("WORKER_PORT", "8765")))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
