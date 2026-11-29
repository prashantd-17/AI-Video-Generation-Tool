"""Engines 2 & 4 — ComfyUI Anime (AnimateDiff) & Realistic AI Video Adapters with Strict 4GB VRAM Gate."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from workers.common.config import SceneSpec, StoryProductionPlan, get_logger
from workers.hardware.detector import detect_hardware_and_runtimes, fast_tcp_port_open

logger = get_logger("workers.comfyui_bridge")

_COMFY_CACHE: Optional[dict[str, Any]] = None
_COMFY_CACHE_TS: float = 0.0
_COMFY_TTL_SECONDS: float = 10.0


def check_comfyui_status(force_refresh: bool = False) -> dict[str, Any]:
    global _COMFY_CACHE, _COMFY_CACHE_TS
    comfy_url = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
    now = time.monotonic()
    if (
        not force_refresh
        and _COMFY_CACHE is not None
        and _COMFY_CACHE.get("endpoint") == comfy_url
        and (now - _COMFY_CACHE_TS) < _COMFY_TTL_SECONDS
    ):
        return _COMFY_CACHE

    if not fast_tcp_port_open(comfy_url, timeout=0.15):
        res = {"available": False, "endpoint": comfy_url, "checkpoints": [], "stats": None}
        _COMFY_CACHE = res
        _COMFY_CACHE_TS = now
        return res

    try:
        with httpx.Client(timeout=0.8) as client:
            r = client.get(f"{comfy_url}/system_stats")
            if r.status_code < 400:
                ckpts = []
                try:
                    obj_info = client.get(f"{comfy_url}/object_info/CheckpointLoaderSimple").json()
                    ckpts = (
                        obj_info.get("CheckpointLoaderSimple", {})
                        .get("input", {})
                        .get("required", {})
                        .get("ckpt_name", [[]])[0]
                    )
                except Exception:
                    pass
                res = {"available": True, "endpoint": comfy_url, "checkpoints": ckpts, "stats": r.json()}
                _COMFY_CACHE = res
                _COMFY_CACHE_TS = now
                return res
    except Exception:
        pass

    res = {"available": False, "endpoint": comfy_url, "checkpoints": [], "stats": None}
    _COMFY_CACHE = res
    _COMFY_CACHE_TS = now
    return res


def validate_ai_diffusion_hardware(
    mode: str = "realistic",
    hw: Optional[dict[str, Any]] = None,
    comfy: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Strictly validate local GPU VRAM, RAM, and ComfyUI checkpoints before claiming AI video diffusion works.
    Never silently falls back to paid cloud APIs!
    """
    hw_data = hw or detect_hardware_and_runtimes()
    comfy_data = comfy or check_comfyui_status()
    vram_mb = int(hw_data["gpu"].get("vramMb") or 0)
    ram_mb = int(hw_data["memory"].get("totalMb") or 0)

    if not comfy_data["available"]:
        return {
            "compatible": False,
            "reason": (
                f"Local ComfyUI server is offline at {comfy_data['endpoint']}. "
                "Start ComfyUI locally (e.g. `python main.py --directml --lowvram`) to enable diffusion workflows."
            ),
            "vramMb": vram_mb,
            "ramMb": ram_mb,
        }

    if mode == "realistic" and vram_mb < 6000 and ram_mb < 16000:
        return {
            "compatible": False,
            "reason": (
                f"Hardware Gate: Detected {vram_mb} MB VRAM and {ram_mb} MB RAM. "
                "Realistic diffusion video models require >=6 GB VRAM (or >=16 GB RAM with quantized GGUF offload). "
                "Use Image-to-Video (2.5D Parallax) or 2D Cartoon Engine on 4 GB VRAM systems."
            ),
            "vramMb": vram_mb,
            "ramMb": ram_mb,
        }

    if not comfy_data["checkpoints"]:
        return {
            "compatible": False,
            "reason": "ComfyUI is running, but no model checkpoints were found in `ComfyUI/models/checkpoints/`.",
            "vramMb": vram_mb,
            "ramMb": ram_mb,
        }

    return {"compatible": True, "endpoint": comfy_data["endpoint"], "checkpoints": comfy_data["checkpoints"], "vramMb": vram_mb}


def render_comfyui_diffusion_scene(
    plan: StoryProductionPlan,
    scene: SceneSpec,
    scene_work_dir: Path,
    output_clip_path: Path,
    thumbnail_path: Path,
    mode: str = "anime",
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    """Submit keyframe workflow to local ComfyUI when available and animate via 2.5D motion compositor."""
    validation = validate_ai_diffusion_hardware(mode=mode)
    if not validation["compatible"]:
        raise RuntimeError(validation["reason"])

    endpoint = validation["endpoint"]
    ckpt = validation["checkpoints"][0]
    style_prefix = (
        "masterpiece anime cel animation, vibrant colors, "
        if mode == "anime"
        else "cinematic photorealistic 35mm film still, natural lighting, "
    )
    prompt_text = f"{style_prefix}{scene.visualSummary or scene.title}, {scene.location}"

    workflow = {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "cfg": 6.5,
                "denoise": 1.0,
                "latent_image": ["5", 0],
                "model": ["4", 0],
                "negative": ["7", 0],
                "positive": ["6", 0],
                "sampler_name": "euler",
                "scheduler": "normal",
                "seed": 1000 + scene.index,
                "steps": 16,
            },
        },
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"batch_size": 1, "height": 512, "width": 512}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["4", 1], "text": prompt_text}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["4", 1], "text": "blurry, watermark, text, deformed, low quality"}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": f"studio_{scene.sceneId}", "images": ["8", 0]}},
    }

    keyframe_img = scene_work_dir / "comfy_keyframe.png"
    with httpx.Client(timeout=180.0) as client:
        resp = client.post(f"{endpoint}/prompt", json={"prompt": workflow})
        resp.raise_for_status()
        prompt_id = resp.json()["prompt_id"]

        for _ in range(180):
            if cancel_check and cancel_check():
                raise RuntimeError("Generation cancelled by user.")
            hist = client.get(f"{endpoint}/history/{prompt_id}").json()
            if prompt_id in hist:
                outputs = hist[prompt_id].get("outputs", {})
                for node_out in outputs.values():
                    imgs = node_out.get("images", [])
                    if imgs:
                        img_meta = imgs[0]
                        view = client.get(
                            f"{endpoint}/view",
                            params={"filename": img_meta["filename"], "subfolder": img_meta.get("subfolder", ""), "type": img_meta.get("type", "output")},
                        )
                        keyframe_img.write_bytes(view.content)
                        break
                break
            time.sleep(1.0)

    if not keyframe_img.is_file():
        raise RuntimeError("ComfyUI did not return an output keyframe within timeout.")

    from workers.image_to_video.renderer import render_image_to_video_scene

    return render_image_to_video_scene(
        plan=plan,
        scene=scene,
        scene_work_dir=scene_work_dir,
        output_clip_path=output_clip_path,
        thumbnail_path=thumbnail_path,
        source_image_path=str(keyframe_img),
        cancel_check=cancel_check,
    )
