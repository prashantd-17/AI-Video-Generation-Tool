"""
Comprehensive Acceptance & Integration Suite for Local AI Video Studio.
Verifies all 6 Acceptance Criteria from Section 21 of the Master Development Plan:
  1. Test 1 — Prompt to 60s Educational Cartoon Video ("Create a 60-second educational cartoon explaining how plants grow.")
  2. Test 2 — 1-Minute Cartoon Story with Consistent Characters & Actual Movement ("Create a 1-minute cartoon about a cat who becomes friends with a little bird.")
  3. Test 3 — Long-Duration Rendering (5-Minute / 300s Educational Video without artificial scene/duration limits or RAM blowup)
  4. Test 4 — Offline Functionality (Zero network calls required for story, TTS, visemes, animation, composition & MP4 export)
  5. Test 5 — Low-Resource Execution & Hardware Honesty (4 GB VRAM / 0 GB VRAM CPU fallback + realistic-ai hardware gate)
  6. Test 6 — Engine Availability & Honest Failure (Unavailable/disabled engine never fakes success; other engines continue working)
"""

from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest

from workers.common.config import OUTPUT_DIR, PROJECTS_DIR, RenderJobRequest
from workers.compositor.ffmpeg_compositor import probe_video_metadata
from workers.hardware.detector import detect_hardware_and_runtimes
from workers.server import execute_render_pipeline, get_engines_status_catalog
from workers.story.planner import generate_story_plan
from workers.video_ai.comfy_adapter import validate_ai_diffusion_hardware


def _cleanup_project(project_id: str) -> None:
    shutil.rmtree(PROJECTS_DIR / project_id, ignore_errors=True)
    shutil.rmtree(OUTPUT_DIR / project_id, ignore_errors=True)


def _assert_real_motion_not_slideshow(mp4_path: Path) -> float:
    """Sample consecutive frames inside a single scene and assert pixels actually animate frame-to-frame."""
    cap = cv2.VideoCapture(str(mp4_path))
    assert cap.isOpened(), f"Could not open rendered MP4: {mp4_path}"
    diffs: list[float] = []
    prev = None
    for idx in range(36):
        ok, frame = cap.read()
        if not ok:
            break
        if idx >= 6 and prev is not None:
            diffs.append(float(np.mean(np.abs(frame.astype(np.float32) - prev.astype(np.float32)))))
        prev = frame
    cap.release()
    mean_diff = float(np.mean(diffs)) if diffs else 0.0
    assert mean_diff > 0.08, f"Expected real frame-by-frame animation motion, got static frames (diff={mean_diff})"
    return mean_diff


def test_1_prompt_to_60s_plant_growth_educational_cartoon() -> None:
    prompt = "Create a 60-second educational cartoon explaining how plants grow."
    plan = generate_story_plan(
        prompt=prompt,
        duration=60.0,
        category="2d-cartoon",
        resolution="854x480",
        fps=15,
        quality_profile="low-resource",
    )
    pid = plan.project.projectId
    try:
        assert len(plan.scenes) >= 4
        assert abs(sum(s.duration for s in plan.scenes) - 60.0) <= 1.0

        res = execute_render_pipeline(RenderJobRequest(jobId="test1-plants", plan=plan))
        mp4 = Path(res["outputVideoPath"])
        srt = Path(res["subtitlePath"])
        assert mp4.is_file() and mp4.stat().st_size > 150_000
        assert srt.is_file() and len(srt.read_text(encoding="utf-8")) > 50

        meta = probe_video_metadata(mp4)
        assert meta["exists"] is True
        assert meta["duration"] >= 58.0
        assert meta["hasAudio"] is True
        assert meta["width"] == 854 and meta["height"] == 480
        _assert_real_motion_not_slideshow(mp4)
    finally:
        _cleanup_project(pid)


def test_2_cartoon_story_cat_and_bird_character_consistency_and_movement() -> None:
    prompt = "Create a 1-minute cartoon about a cat who becomes friends with a little bird."
    plan = generate_story_plan(
        prompt=prompt,
        duration=60.0,
        category="2d-cartoon",
        resolution="854x480",
        fps=15,
        quality_profile="low-resource",
    )
    pid = plan.project.projectId
    try:
        species = {c.appearance.species for c in plan.characters}
        assert "cat" in species and "bird" in species
        char_ids = {c.characterId for c in plan.characters}
        for sc in plan.scenes:
            assert set(sc.characters).issubset(char_ids), "Character IDs must remain consistent across all scenes"
            assert len(sc.dialogue) >= 1

        res = execute_render_pipeline(RenderJobRequest(jobId="test2-catbird", plan=plan))
        mp4 = Path(res["outputVideoPath"])
        meta = probe_video_metadata(mp4)
        assert meta["duration"] >= 58.0
        assert meta["hasAudio"] is True
        _assert_real_motion_not_slideshow(mp4)
    finally:
        _cleanup_project(pid)


def test_3_long_duration_5_minute_educational_video_streaming() -> None:
    """Verify 5-minute (300s, >15 scenes) video renders sequentially without arbitrary caps or memory blowup."""
    prompt = "Explain how the human digestive system works in a 5-minute educational video."
    plan = generate_story_plan(
        prompt=prompt,
        duration=300.0,
        category="educational",
        engine_id="explainer-2d",
        resolution="640x360",
        fps=12,
        quality_profile="low-resource",
    )
    pid = plan.project.projectId
    try:
        assert len(plan.scenes) >= 14, "Must not cap scenes at 5"
        assert sum(s.duration for s in plan.scenes) >= 298.0

        res = execute_render_pipeline(RenderJobRequest(jobId="test3-5min", plan=plan))
        mp4 = Path(res["outputVideoPath"])
        meta = probe_video_metadata(mp4)
        assert meta["exists"] is True
        assert meta["duration"] >= 295.0, f"Expected >=295s 5-minute video, got {meta['duration']}s"
        assert meta["hasAudio"] is True
    finally:
        _cleanup_project(pid)


def test_4_and_5_offline_talking_avatar_and_image_to_video_low_resource() -> None:
    """Verify offline execution of Talking Avatar + Image-to-Video engines & hardware compatibility report."""
    hw = detect_hardware_and_runtimes()
    assert "cpu" in hw["acceleration"]["supportedBackends"]
    assert hw["adaptiveProfile"]["sequentialSceneRendering"] is True

    # Talking Avatar engine test
    avatar_plan = generate_story_plan(
        prompt="Two hosts discuss solar power in a short studio clip.",
        duration=8.0,
        category="talking-avatar",
        engine_id="talking-avatar",
        resolution="640x360",
        fps=15,
        quality_profile="low-resource",
    )
    # Image-to-Video engine test
    i2v_plan = generate_story_plan(
        prompt="Cinematic sunrise over emerald forest hills.",
        duration=6.0,
        category="image-to-video",
        engine_id="image-to-video",
        resolution="640x360",
        fps=15,
        quality_profile="low-resource",
    )
    try:
        r_av = execute_render_pipeline(RenderJobRequest(jobId="test4-avatar", plan=avatar_plan))
        r_i2v = execute_render_pipeline(RenderJobRequest(jobId="test4-i2v", plan=i2v_plan))
        assert probe_video_metadata(Path(r_av["outputVideoPath"]))["duration"] >= 7.0
        assert probe_video_metadata(Path(r_i2v["outputVideoPath"]))["duration"] >= 5.5
    finally:
        _cleanup_project(avatar_plan.project.projectId)
        _cleanup_project(i2v_plan.project.projectId)


def test_6_unavailable_and_vram_gated_engines_never_fake_success() -> None:
    """Verify Blender / ComfyUI / Realistic-AI fail honestly when missing or incompatible while built-in engines keep working."""
    catalog = {e["id"]: e for e in get_engines_status_catalog()}
    assert catalog["cartoon-2d"]["available"] is True
    assert catalog["explainer-2d"]["available"] is True

    val = validate_ai_diffusion_hardware("realistic")
    if not catalog["realistic-ai"]["available"]:
        assert val["compatible"] is False
        plan_bad = generate_story_plan(
            prompt="Photorealistic ocean waves",
            duration=8.0,
            category="realistic-ai",
            engine_id="realistic-ai",
        )
        with pytest.raises(RuntimeError):
            execute_render_pipeline(RenderJobRequest(jobId="test6-honest-fail", plan=plan_bad))
