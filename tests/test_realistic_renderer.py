"""
Regression tests for the realistic / cinematic renderer.

These cover the failure modes that used to be obvious defects in the rendered plates:
  * colour wrap — a negative float cast to uint8 wrapped to a saturated colour (forest floors were
    speckled with pure-red "gravel");
  * dead camera — the 2.5D parallax offset was sub-pixel, so a "moving shot" was a still frame.
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from workers.story.planner import generate_story_plan
from workers.video_ai import realistic_renderer as R

PLATES = {
    "forest": "Cinematic shot of fireflies drifting through an enchanted forest at night.",
    "mountain": "Cinematic drone shot over dramatic mountain ridges at sunrise.",
    "ocean": "Cinematic drone shot gliding low over a turquoise ocean at sunset.",
    "desert": "Cinematic drone shot over golden desert dunes at golden sunset.",
    "snow": "Cinematic sunrise over snowy mountains.",
}


def _plate(prompt: str, width: int = 480, height: int = 270):
    plan = generate_story_plan(
        prompt=prompt, duration=10.0, category="cinematic", style="cinematic",
        resolution=f"{width}x{height}", fps=12, quality_profile="low-resource",
    )
    scene = plan.scenes[0]
    chars = {c.characterId: c for c in plan.characters}
    return plan, scene, R.build_cinematic_plate(scene, width, height, chars)


@pytest.mark.parametrize("name", sorted(PLATES))
def test_plate_has_no_colour_wrap_artifacts(name: str) -> None:
    """No pixel may be a saturated colour that the palette never contained (uint8 wraparound)."""
    _, _, plate = _plate(PLATES[name])
    rgb = plate.astype(np.int16)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    # Warm sunset/accent colours are legitimate; a near-pure red with almost no green or blue is not.
    wrap = (r > 150) & (g < 40) & (b < 40)
    assert int(wrap.sum()) == 0, f"{name} plate has {int(wrap.sum())} colour-wrap pixels"


@pytest.mark.parametrize("name", ["forest", "mountain"])
def test_camera_motion_is_visible(name: str) -> None:
    """Frames must actually move: parallax/zoom was previously sub-pixel and looked static."""
    plan, scene, plate = _plate(PLATES[name])
    depth = R._landscape_depth(plate.shape[0], plate.shape[1], 0.46)
    frames = []
    for i, frame in enumerate(
        R._iter_cinematic_frames(plate, depth, scene, plate.shape[1], plate.shape[0], 12, 1.0, [], False, True)
    ):
        frames.append(frame.astype(np.float32))
        if i >= 20:
            break
    assert len(frames) > 6
    motion = float(
        np.mean([np.mean(np.abs(frames[i + 1] - frames[i])) for i in range(len(frames) - 1)])
    )
    assert motion > 0.4, f"{name} frames barely change (mean abs diff {motion:.3f})"


def test_distant_ridges_are_separated_by_value() -> None:
    """Four stacked mountain ridges must differ in brightness, or they read as one flat mass."""
    _, _, plate = _plate(PLATES["mountain"], 640, 360)
    h, w = plate.shape[:2]
    band = plate[int(h * 0.25):int(h * 0.60), :, :].astype(np.float32).mean(axis=2)
    rows = band.mean(axis=1)
    assert rows.max() - rows.min() > 12.0, "mountain ridges are not separated by value"
