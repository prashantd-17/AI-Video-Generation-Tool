"""
Prompt fidelity & multi-category/engine test suite.

Verifies the three upgrades requested by the studio owner:
  1. **Prompt fidelity** — every prompt produces its own title, characters (species/colours), biome,
     time of day and per-scene narration; no two very different prompts share the same storyboard.
  2. **Category & style fidelity** — each of the 7 engines is `ready`, every video category routes to a
     visual style/renderer that actually reflects the choice (anime stays anime, 3D stays 3D, etc.).
  3. **Engine reliability** — all 7 engines render a real animated MP4 (with audio) out of the box on a
     CPU-only / 4 GB VRAM machine, with no unavailable-engine failures and honest accelerator reporting.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest

from workers.common.config import OUTPUT_DIR, PROJECTS_DIR, RenderJobRequest
from workers.compositor.ffmpeg_compositor import probe_video_metadata
from workers.server import execute_render_pipeline, get_engines_status_catalog
from workers.story.planner import CATEGORY_TO_ENGINE, generate_story_plan
from workers.story.prompt_analysis import analyse_prompt, parse_duration_from_prompt


def _cleanup(project_id: str) -> None:
    shutil.rmtree(PROJECTS_DIR / project_id, ignore_errors=True)
    shutil.rmtree(OUTPUT_DIR / project_id, ignore_errors=True)


def _motion(mp4: Path, samples: int = 30) -> float:
    cap = cv2.VideoCapture(str(mp4))
    assert cap.isOpened(), f"cannot open {mp4}"
    prev = None
    diffs: list[float] = []
    for i in range(samples):
        ok, frame = cap.read()
        if not ok:
            break
        if prev is not None and i > 4:
            diffs.append(float(np.mean(np.abs(frame.astype(np.float32) - prev.astype(np.float32)))))
        prev = frame
    cap.release()
    return float(np.mean(diffs)) if diffs else 0.0


# ---------------------------------------------------------------------------
# 1. Prompt fidelity
# ---------------------------------------------------------------------------

PROMPTS = {
    "plants": "Create a 60-second educational cartoon explaining how plants grow.",
    "cat_bird": "Create a 1-minute cartoon about a cat who becomes friends with a little bird.",
    "anime_fox": "Make an anime short about a shy girl with silver hair who befriends a fox spirit in a neon city at night.",
    "robot_dragon": "A 3D cartoon adventure about a brave blue robot and a golden dragon crossing snowy mountains.",
    "storm_ocean": "Cinematic drone shot of a thunderstorm rolling across the ocean at sunset with a lonely lighthouse keeper.",
    "toothbrush": "A promotional video for our new eco-friendly bamboo toothbrush startup aimed at young families.",
    "pizza": "A story about a pink unicorn and a tiny green frog who bake a giant pizza together in a cozy kitchen.",
    "volcano": "how volcanoes erupt",
}


def test_prompt_analysis_is_specific_per_prompt() -> None:
    briefs = {k: analyse_prompt(v) for k, v in PROMPTS.items()}

    # Titles are unique and derived from the prompt.
    titles = [b.title for b in briefs.values()]
    assert len(set(titles)) == len(titles), f"titles must be prompt-specific, got {titles}"
    assert "Plants" in briefs["plants"].title or "plant" in briefs["plants"].title.lower()
    assert "Volcano" in briefs["volcano"].title
    assert "Toothbrush" in briefs["toothbrush"].title

    # Biome / time-of-day / weather extraction.
    assert briefs["anime_fox"].biome == "cyberpunk"
    assert briefs["anime_fox"].time_of_day == "night"
    assert briefs["storm_ocean"].biome == "ocean"
    assert briefs["storm_ocean"].time_of_day == "sunset"
    assert briefs["robot_dragon"].biome == "mountain"
    assert briefs["pizza"].biome == "home"
    assert briefs["volcano"].biome == "mountain"

    # Characters are taken from the prompt with species + colours honoured.
    assert {c.species for c in briefs["cat_bird"].creatures} >= {"cat", "bird"}
    robot_species = [c.species for c in briefs["robot_dragon"].creatures]
    assert "robot" in robot_species and "dragon" in robot_species
    assert briefs["robot_dragon"].creatures[0].color_primary.lower() in ("#3b82f6", "#2563eb", "#1d4ed8", "#60a5fa")
    assert "fox" in [c.species for c in briefs["anime_fox"].creatures]
    unicorn_colors = [c.color_primary for c in briefs["pizza"].creatures if c.species == "unicorn"]
    assert unicorn_colors and unicorn_colors[0] in ("#F472B6", "#EC4899")

    # Topic families differ per prompt.
    families = {k: b.topic_family for k, b in briefs.items()}
    assert families["volcano"] == "natural_process"
    assert families["anime_fox"] == "friendship"
    assert families["toothbrush"] == "business_marketing"


def test_scene_narratives_are_prompt_specific() -> None:
    plans = {
        k: generate_story_plan(prompt=v, duration=20.0, category="2d-cartoon")
        for k, v in PROMPTS.items()
    }
    narratives = [" ".join(s.narration for s in p.scenes) for p in plans.values()]
    assert len(set(narratives)) == len(narratives), "each prompt must produce a unique narration set"

    # The prompt's own subject/characters appear in the script.
    cat_bird = " ".join(
        s.narration + " ".join(d.text for d in s.dialogue) for s in plans["cat_bird"].scenes
    ).lower()
    assert "cat" in cat_bird or "bird" in cat_bird
    assert "meadow" in cat_bird

    anime = " ".join(s.narration for s in plans["anime_fox"].scenes).lower()
    # The narrator speaks natural prose ("the neon city under a night sky"), not the internal theme key.
    assert "neon city" in anime and "night" in anime

    # Scene counts scale with duration (no artificial 5-scene cap) and durations sum correctly.
    long_plan = generate_story_plan(prompt=PROMPTS["volcano"], duration=300.0, category="educational")
    assert len(long_plan.scenes) >= 14
    assert abs(sum(s.duration for s in long_plan.scenes) - 300.0) <= 1.0


def test_prompt_duration_parsing() -> None:
    assert parse_duration_from_prompt("Create a 60-second cartoon") == 60.0
    assert parse_duration_from_prompt("a 3 minute explainer") == 180.0
    assert parse_duration_from_prompt("make a 2-minute cartoon") == 120.0
    assert parse_duration_from_prompt("a quick story") is None
    # Explicit in-prompt duration is honoured when the caller leaves the default.
    plan = generate_story_plan(prompt="Create a 45-second cartoon about a lighthouse.", duration=60.0)
    assert abs(sum(s.duration for s in plan.scenes) - 45.0) <= 1.0


# ---------------------------------------------------------------------------
# 2. Category & style fidelity
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "category,style,expected_engine,expected_style",
    [
        ("2d-cartoon", "2d-cartoon", "cartoon-2d", "2d-cartoon"),
        ("anime", "", "anime-ai", "anime"),
        ("anime", "anime", "anime-ai", "anime"),
        ("3d-cartoon", "", "blender-3d", "3d-stylized"),
        ("3d-cartoon", "3d-stylized", "blender-3d", "3d-stylized"),
        ("3d-realistic", "", "blender-3d", "3d-realistic"),
        ("realistic-ai", "realistic", "realistic-ai", "realistic"),
        ("cinematic", "cinematic", "realistic-ai", "cinematic"),
        ("educational", "", "explainer-2d", "explainer"),
        ("talking-avatar", "", "talking-avatar", "talking-avatar"),
        ("image-to-video", "", "image-to-video", "cinematic"),
    ],
)
def test_category_routes_to_matching_engine_and_style(
    category: str, style: str, expected_engine: str, expected_style: str
) -> None:
    plan = generate_story_plan(
        prompt="A curious explorer discovers a hidden waterfall in a lush green valley.",
        duration=12.0,
        category=category,
        style=style,
    )
    assert plan.project.engineId == expected_engine, f"{category}/{style} routed to {plan.project.engineId}"
    assert plan.project.style == expected_style, f"{category}/{style} style became {plan.project.style}"


def test_every_category_has_an_engine_and_never_collapses_to_cartoon() -> None:
    assert len(CATEGORY_TO_ENGINE) >= 17
    for category, engine in CATEGORY_TO_ENGINE.items():
        plan = generate_story_plan(
            prompt="A short cinematic scene about a glowing forest at night.",
            duration=10.0,
            category=category,
        )
        assert plan.project.engineId == engine, f"category {category} routed to {plan.project.engineId}"
        assert len(plan.scenes) >= 1


# ---------------------------------------------------------------------------
# 3. Engine reliability — all 7 engines render real video out of the box
# ---------------------------------------------------------------------------

def test_all_seven_engines_report_ready() -> None:
    catalog = {e["id"]: e for e in get_engines_status_catalog()}
    assert len(catalog) == 7
    for engine_id, info in catalog.items():
        assert info["status"] == "ready", f"{engine_id} is not ready: {info['status']} / {info['reason']}"
        assert info["available"] is True, f"{engine_id} is not available: {info['reason']}"
        assert info["hardwareCompatible"] is True
        assert info["requiredVramMb"] <= 4096, f"{engine_id} must run on 4 GB VRAM machines"


@pytest.mark.parametrize(
    "engine_id,category,style,prompt",
    [
        ("cartoon-2d", "2d-cartoon", "2d-cartoon", "A brave little rabbit crosses a sunny meadow to find a lost kite."),
        ("anime-ai", "anime", "anime", "An anime short about a girl with silver hair meeting a fox spirit in a neon city at night."),
        ("blender-3d", "3d-cartoon", "3d-stylized", "A 3D cartoon robot and a golden dragon cross snowy mountains."),
        ("realistic-ai", "realistic-ai", "realistic", "Cinematic storm rolling across the ocean at sunset."),
        ("explainer-2d", "educational", "explainer", "Explain how volcanoes erupt in a short educational video."),
        ("talking-avatar", "talking-avatar", "talking-avatar", "Two hosts discuss renewable solar energy in a studio."),
        ("image-to-video", "image-to-video", "cinematic", "Cinematic sunrise over emerald forest hills."),
    ],
)
def test_every_engine_renders_real_animated_video(
    engine_id: str, category: str, style: str, prompt: str
) -> None:
    plan = generate_story_plan(
        prompt=prompt,
        duration=8.0,
        category=category,
        style=style,
        engine_id=engine_id,
        resolution="640x360",
        fps=12,
        quality_profile="low-resource",
    )
    assert plan.project.engineId == engine_id
    try:
        res = execute_render_pipeline(RenderJobRequest(jobId=f"engine-{engine_id}", plan=plan))
        mp4 = Path(res["outputVideoPath"])
        assert mp4.is_file() and mp4.stat().st_size > 60_000
        meta = probe_video_metadata(mp4)
        assert meta["exists"] is True
        assert meta["width"] == 640 and meta["height"] == 360
        assert meta["hasAudio"] is True, f"{engine_id} produced a video without audio"
        assert meta["duration"] >= 5.0
        assert _motion(mp4) > 0.08, f"{engine_id} produced a near-static slideshow"
    finally:
        _cleanup(plan.project.projectId)


def test_engines_are_visually_distinct() -> None:
    """Sanity check that the 2D, anime and 3D renderers produce clearly different frames."""
    frames: dict[str, np.ndarray] = {}
    specs = [
        ("cartoon-2d", "2d-cartoon", "2d-cartoon"),
        ("anime-ai", "anime", "anime"),
        ("blender-3d", "3d-cartoon", "3d-stylized"),
    ]
    plans = []
    for engine_id, category, style in specs:
        plan = generate_story_plan(
            prompt="A hero crosses a wide meadow under a bright sky.",
            duration=6.0,
            category=category,
            style=style,
            engine_id=engine_id,
            resolution="480x270",
            fps=12,
            quality_profile="low-resource",
        )
        plans.append(plan)
        res = execute_render_pipeline(RenderJobRequest(jobId=f"distinct-{engine_id}", plan=plan))
        cap = cv2.VideoCapture(res["outputVideoPath"])
        ok, frame = cap.read()
        cap.release()
        assert ok
        frames[engine_id] = cv2.resize(frame, (160, 90)).astype(np.float32)

    diffs = {
        "2d_vs_anime": float(np.mean(np.abs(frames["cartoon-2d"] - frames["anime-ai"]))),
        "2d_vs_3d": float(np.mean(np.abs(frames["cartoon-2d"] - frames["blender-3d"]))),
        "anime_vs_3d": float(np.mean(np.abs(frames["anime-ai"] - frames["blender-3d"]))),
    }
    for plan in plans:
        _cleanup(plan.project.projectId)
    assert all(v > 6.0 for v in diffs.values()), f"renderers look too similar: {diffs}"


# ---------------------------------------------------------------------------
# 4. A scenic shot has no cast; a named story always casts its actors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "prompt,expect_cast",
    [
        ("Cinematic drone shot over dramatic mountain ridges at sunrise with low clouds in the valleys.", False),
        ("Cinematic drone shot gliding low over a turquoise ocean at sunset, waves catching golden light.", False),
        ("A time-lapse of a storm rolling across open water at sunset.", False),
        ("Cinematic drone shot of a thunderstorm rolling across the ocean at sunset with a lonely lighthouse keeper.", True),
        ("A curious fox named Finn and a shy owl named Hoot explore a glowing forest together.", True),
        ("A little cloud named Nimbus learns to make rain.", True),
    ],
)
def test_scenic_shots_have_no_cast(prompt: str, expect_cast: bool) -> None:
    """Scenery nouns are not characters, and a landscape must not be staged with a placeholder figure."""
    brief = analyse_prompt(prompt, "cinematic", "cinematic")
    plan = generate_story_plan(
        prompt=prompt, duration=10.0, category="cinematic", style="cinematic",
        resolution="480x270", fps=12, quality_profile="low-resource",
    )
    cast_names = [c.name for c in plan.characters]
    if expect_cast:
        assert cast_names, f"expected a cast for: {prompt}"
        assert plan.scenes[0].actions, "a cast member must be staged in at least one scene"
    else:
        assert brief.arc_shape == "scene"
        assert not cast_names, f"landscape prompt was given a cast: {cast_names}"
        for scene in plan.scenes:
            assert scene.characters == [] and scene.actions == [] and scene.dialogue == []
        # The place still has to carry the story, so narration is still written.
        assert all(scene.narration.strip() for scene in plan.scenes)
