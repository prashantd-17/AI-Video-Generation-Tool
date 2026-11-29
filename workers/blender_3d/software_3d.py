"""
Engine 3 (`blender-3d`) — Built-In Real-Time Software 3D Perspective Mesh & Lighting Engine.

Provides genuine 3D camera projection, directional Phong/Gouraud shading, 3D checkerboard/grid
perspective terrain, depth-sorted 3D environment architecture/trees/pillars/planets, projected ground
shadows, and articulated 3D capsule/sphere characters with orbiting 3D camera movement—completely
in Python + NumPy + OpenCV with zero external GPU or Blender installation required!
"""

from __future__ import annotations

import math
from typing import Any, Iterator

import cv2
import numpy as np
from PIL import Image

from workers.audio.tts_engine import viseme_at_time
from workers.common.config import CharacterDefinition, SceneSpec
from workers.common.drawing import draw_subtitle_overlay, hex_to_rgb


def _normalize(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-8 else v


def _build_camera_matrix(cam_pos: np.ndarray, target: np.ndarray, up: np.ndarray) -> np.ndarray:
    fwd = _normalize(target - cam_pos)
    right = _normalize(np.cross(fwd, up))
    true_up = np.cross(right, fwd)
    view = np.eye(4, dtype=np.float64)
    view[0, :3] = right
    view[1, :3] = true_up
    view[2, :3] = fwd
    view[0, 3] = -float(np.dot(right, cam_pos))
    view[1, 3] = -float(np.dot(true_up, cam_pos))
    view[2, 3] = -float(np.dot(fwd, cam_pos))
    return view


def _project_point(
    pt_world: tuple[float, float, float],
    view: np.ndarray,
    focal_px: float,
    cx: float,
    cy: float,
) -> tuple[int, int, float] | None:
    vec = np.array([pt_world[0], pt_world[1], pt_world[2], 1.0], dtype=np.float64)
    cam = view @ vec
    z = float(cam[2])
    if z <= 0.25:
        return None
    sx = int(round(cx + (float(cam[0]) / z) * focal_px))
    sy = int(round(cy - (float(cam[1]) / z) * focal_px))
    return sx, sy, z


def _shade_color(
    base_rgb: tuple[int, int, int],
    normal: tuple[float, float, float],
    light_dir: np.ndarray,
    ambient: float = 0.30,
    specular_strength: float = 0.34,
) -> tuple[int, int, int]:
    """Hemispheric ambient + directional diffuse + Blinn-Phong specular (stylised studio look)."""
    n = _normalize(np.array(normal, dtype=np.float64))
    diff = max(0.0, float(np.dot(n, light_dir)))
    # Sky/ground hemispheric ambient: up-facing surfaces pick up cool sky light.
    hemi = 0.5 + 0.5 * float(n[1])
    sky_tint = np.array([0.86, 0.94, 1.06], dtype=np.float64)
    ground_tint = np.array([1.06, 0.98, 0.88], dtype=np.float64)
    hemi_tint = ground_tint * (1 - hemi) + sky_tint * hemi
    half_v = _normalize(light_dir + np.array([0.0, 0.25, -0.95]))
    spec = (max(0.0, float(np.dot(n, half_v))) ** 22) * specular_strength
    mult = ambient + (1.0 - ambient) * (diff ** 0.85)
    base = np.array(base_rgb, dtype=np.float64) * hemi_tint
    lit = base * mult + 250.0 * spec
    return (int(min(255, lit[0])), int(min(255, lit[1])), int(min(255, lit[2])))


def _make_box_faces(
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    color: tuple[int, int, int],
    yaw: float = 0.0,
) -> list[tuple[list[tuple[float, float, float]], tuple[float, float, float], tuple[int, int, int]]]:
    cx, cy, cz = center
    hx, hy, hz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
    c_y, s_y = math.cos(yaw), math.sin(yaw)

    def rot(lx: float, ly: float, lz: float) -> tuple[float, float, float]:
        rx = lx * c_y - lz * s_y
        rz = lx * s_y + lz * c_y
        return (cx + rx, cy + ly, cz + rz)

    def rot_n(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        return (nx * c_y - nz * s_y, ny, nx * s_y + nz * c_y)

    v = [
        rot(-hx, -hy, -hz),
        rot(hx, -hy, -hz),
        rot(hx, hy, -hz),
        rot(-hx, hy, -hz),
        rot(-hx, -hy, hz),
        rot(hx, -hy, hz),
        rot(hx, hy, hz),
        rot(-hx, hy, hz),
    ]
    return [
        ([v[0], v[1], v[2], v[3]], rot_n(0, 0, -1), color),
        ([v[5], v[4], v[7], v[6]], rot_n(0, 0, 1), color),
        ([v[4], v[0], v[3], v[7]], rot_n(-1, 0, 0), color),
        ([v[1], v[5], v[6], v[2]], rot_n(1, 0, 0), color),
        ([v[3], v[2], v[6], v[7]], rot_n(0, 1, 0), color),
        ([v[4], v[5], v[1], v[0]], rot_n(0, -1, 0), color),
    ]


def _draw_shaded_sphere(
    canvas_rgb: np.ndarray,
    sx: int,
    sy: int,
    radius_px: int,
    base_rgb: tuple[int, int, int],
) -> None:
    """Render a smooth 3D Phong-shaded sphere using concentric offset specular rings."""
    if radius_px < 2:
        return
    dark = (int(base_rgb[0] * 0.48), int(base_rgb[1] * 0.48), int(base_rgb[2] * 0.52))
    cv2.circle(canvas_rgb, (sx, sy), radius_px, dark, -1, lineType=cv2.LINE_AA)
    steps = min(8, max(3, radius_px // 4))
    for i in range(1, steps + 1):
        frac = i / float(steps)
        r_i = max(1, int(radius_px * (1.0 - frac * 0.72)))
        ox = int(-radius_px * 0.26 * frac)
        oy = int(-radius_px * 0.28 * frac)
        col = (
            int(min(255, dark[0] + (base_rgb[0] - dark[0]) * frac + 45 * (frac ** 3))),
            int(min(255, dark[1] + (base_rgb[1] - dark[1]) * frac + 45 * (frac ** 3))),
            int(min(255, dark[2] + (base_rgb[2] - dark[2]) * frac + 45 * (frac ** 3))),
        )
        cv2.circle(canvas_rgb, (sx + ox, sy + oy), r_i, col, -1, lineType=cv2.LINE_AA)
    # Crisp 3D specular highlight dot
    spec_r = max(1, radius_px // 5)
    cv2.circle(
        canvas_rgb,
        (sx - int(radius_px * 0.30), sy - int(radius_px * 0.32)),
        spec_r,
        (250, 252, 255),
        -1,
        lineType=cv2.LINE_AA,
    )


def _draw_3d_capsule_limb(
    canvas_rgb: np.ndarray,
    p0: tuple[int, int],
    p1: tuple[int, int],
    thickness_px: int,
    base_rgb: tuple[int, int, int],
) -> None:
    t_main = max(2, thickness_px)
    shadow = (int(base_rgb[0] * 0.55), int(base_rgb[1] * 0.55), int(base_rgb[2] * 0.60))
    bright = (min(255, int(base_rgb[0] * 1.18 + 18)), min(255, int(base_rgb[1] * 1.18 + 18)), min(255, int(base_rgb[2] * 1.18 + 18)))
    cv2.line(canvas_rgb, p0, p1, shadow, t_main, lineType=cv2.LINE_AA)
    cv2.line(canvas_rgb, (p0[0] - 1, p0[1] - 1), (p1[0] - 1, p1[1] - 1), base_rgb, max(1, int(t_main * 0.72)), lineType=cv2.LINE_AA)
    cv2.line(canvas_rgb, (p0[0] - 2, p0[1] - 2), (p1[0] - 2, p1[1] - 2), bright, max(1, int(t_main * 0.32)), lineType=cv2.LINE_AA)


def iter_software_3d_frames(
    scene: SceneSpec,
    chars_by_id: dict[str, CharacterDefinition],
    width: int,
    height: int,
    fps: int,
    actual_duration: float,
    visemes_by_speaker: dict[str, list[dict[str, Any]]],
    subtitles: list[dict[str, Any]],
    subtitles_enabled: bool,
    style_name: str = "3d-cartoon",
) -> Iterator[np.ndarray]:
    total_frames = max(1, int(round(actual_duration * fps)))
    focal_px = width * 0.92
    cx_scr, cy_scr = width * 0.5, height * 0.52
    light_dir = _normalize(np.array([-0.48, 0.78, -0.42], dtype=np.float64))

    theme = (scene.background.theme or "meadow").lower()
    sky_top = np.array(hex_to_rgb(scene.background.skyTop, (30, 64, 175)), dtype=np.float32)
    sky_bot = np.array(hex_to_rgb(scene.background.skyBottom, (125, 211, 252)), dtype=np.float32)
    ground_base = hex_to_rgb(scene.background.groundColor, (52, 168, 83))
    accent_rgb = hex_to_rgb(scene.background.accentColor, (250, 204, 21))

    if theme == "space":
        sky_top = np.array([4, 7, 22], dtype=np.float32)
        sky_bot = np.array([18, 28, 68], dtype=np.float32)
        ground_base = (56, 65, 92)
    elif theme in ("cyberpunk", "city"):
        ground_base = (45, 55, 72)
    elif theme == "desert":
        ground_base = (217, 160, 91)
    elif theme in ("snow", "mountain"):
        ground_base = (226, 238, 248)
    elif theme in ("ocean", "beach"):
        ground_base = (28, 132, 188)

    # Precompute vertical sky gradient
    y_norm = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    sky_grad = np.clip(sky_top * (1.0 - y_norm) + sky_bot * y_norm, 0, 255).astype(np.uint8)
    sky_bg = np.broadcast_to(sky_grad, (height, width, 3)).copy()

    realistic_3d = "realistic" in style_name.lower()

    for f_idx in range(total_frames):
        t = f_idx / float(fps)
        prog = min(1.0, t / max(0.01, actual_duration))
        ease = 0.5 - 0.5 * math.cos(math.pi * prog)

        # Genuine 3D camera orbit + dolly push
        orbit_yaw = -0.20 + 0.40 * ease + (scene.camera.panXEnd - scene.camera.panXStart) * 0.5
        cam_dist = 6.4 - 0.85 * ease
        cam_height = 1.95 + 0.18 * math.sin(t * 0.8)
        cam_pos = np.array([math.sin(orbit_yaw) * cam_dist, cam_height, -math.cos(orbit_yaw) * cam_dist], dtype=np.float64)
        cam_target = np.array([0.0, 1.32, 0.8], dtype=np.float64)
        view = _build_camera_matrix(cam_pos, cam_target, np.array([0.0, 1.0, 0.0], dtype=np.float64))

        canvas = sky_bg.copy()

        # Draw 3D perspective tiled ground floor (-10..10 in X, -3..16 in Z)
        tile_step = 1.5
        g_alt = (
            max(0, int(ground_base[0] * 0.86)),
            max(0, int(ground_base[1] * 0.86)),
            max(0, int(ground_base[2] * 0.88)),
        )
        ground_polys: list[tuple[float, np.ndarray, tuple[int, int, int]]] = []
        for gz_i in range(-2, 9):
            for gx_i in range(-6, 6):
                x0, x1 = gx_i * tile_step, (gx_i + 1) * tile_step
                z0, z1 = gz_i * tile_step, (gz_i + 1) * tile_step
                corners = [(x0, 0.0, z0), (x1, 0.0, z0), (x1, 0.0, z1), (x0, 0.0, z1)]
                proj_pts = [_project_point(c, view, focal_px, cx_scr, cy_scr) for c in corners]
                if any(p is None for p in proj_pts):
                    continue
                pts_2d = np.array([[p[0], p[1]] for p in proj_pts if p is not None], dtype=np.int32)
                avg_z = sum(p[2] for p in proj_pts if p is not None) * 0.25
                checker = (gx_i + gz_i) % 2 == 0
                base_tile = ground_base if checker else g_alt
                # Distance atmospheric fog blend
                fog_f = min(0.65, max(0.0, (avg_z - 6.0) / 18.0))
                fogged = (
                    int(base_tile[0] * (1 - fog_f) + sky_bot[0] * fog_f),
                    int(base_tile[1] * (1 - fog_f) + sky_bot[1] * fog_f),
                    int(base_tile[2] * (1 - fog_f) + sky_bot[2] * fog_f),
                )
                ground_polys.append((avg_z, pts_2d, fogged))

        ground_polys.sort(key=lambda item: item[0], reverse=True)
        outline_col = (0, 0, 0)
        for _, pts_2d, col in ground_polys:
            cv2.fillConvexPoly(canvas, pts_2d, col, lineType=cv2.LINE_AA)
            cv2.polylines(canvas, [pts_2d], True, outline_col, 1, lineType=cv2.LINE_AA)

        # Distant 3D mountain range (true perspective triangles behind the scene)
        if theme in ("mountain", "snow", "desert", "castle", "ocean", "meadow", "forest", "space"):
            ridge_col = (226, 238, 248) if theme in ("snow", "mountain") else (
                (196, 155, 112) if theme == "desert" else ((58, 74, 104) if theme == "space" else (96, 116, 104))
            )
            for mi in range(-5, 6):
                peak_x = mi * 6.5
                peak_h = 5.0 + ((mi * 7) % 5) * 0.9
                base_z = 26.0
                tri = [(peak_x - 5.0, 0.0, base_z + 4.0), (peak_x + 5.0, 0.0, base_z + 4.0), (peak_x, peak_h, base_z)]
                proj = [_project_point(v, view, focal_px, cx_scr, cy_scr) for v in tri]
                if any(p is None for p in proj):
                    continue
                pts = np.array([[p[0], p[1]] for p in proj if p is not None], dtype=np.int32)
                fog_f = 0.55
                fogged = (
                    int(ridge_col[0] * (1 - fog_f) + sky_bot[0] * fog_f),
                    int(ridge_col[1] * (1 - fog_f) + sky_bot[1] * fog_f),
                    int(ridge_col[2] * (1 - fog_f) + sky_bot[2] * fog_f),
                )
                cv2.fillConvexPoly(canvas, pts, fogged, lineType=cv2.LINE_AA)
                # Snow caps on the tallest peaks
                if peak_h > 6.4:
                    cap = [(_project_point((peak_x - 1.5, peak_h * 0.72, base_z + 1.0), view, focal_px, cx_scr, cy_scr)),
                           (_project_point((peak_x + 1.5, peak_h * 0.72, base_z + 1.0), view, focal_px, cx_scr, cy_scr)),
                           (_project_point((peak_x, peak_h, base_z), view, focal_px, cx_scr, cy_scr))]
                    if all(c is not None for c in cap):
                        cv2.fillConvexPoly(canvas, np.array([[c[0], c[1]] for c in cap if c], dtype=np.int32), (248, 251, 255), lineType=cv2.LINE_AA)

        # Build 3D environment meshes (buildings, trees, pillars, crates, space monoliths)
        world_faces: list[tuple[float, np.ndarray, tuple[int, int, int]]] = []
        for idx_p, bx in enumerate((-8.5, -6.4, 6.4, 8.5)):
            bz = 6.0 + (idx_p % 2) * 3.0
            if theme in ("city", "cyberpunk", "stadium"):
                bh = 3.2 + (idx_p % 3) * 1.1
                b_col = (62, 76, 108) if theme != "cyberpunk" else ((34, 185, 215) if idx_p % 2 == 0 else (168, 56, 195))
                faces = _make_box_faces((bx, bh * 0.5, bz), (1.45, bh, 1.45), b_col, yaw=0.12 * idx_p)
            elif theme in ("castle", "classroom", "laboratory", "home"):
                bh = 2.6
                faces = _make_box_faces((bx, bh * 0.5, bz), (1.1, bh, 1.1), (188, 178, 164), yaw=0.0)
            elif theme == "space":
                bob_y = 1.6 + 0.35 * math.sin(t * 1.8 + idx_p)
                faces = _make_box_faces((bx, bob_y, bz), (1.0, 1.0, 1.0), (120, 140, 215), yaw=t * 0.7 + idx_p)
            else:
                # 3D tree trunk box + 3D foliage spheres rendered after
                faces = _make_box_faces((bx, 0.75, bz), (0.38, 1.5, 0.38), (118, 76, 46), yaw=0.2 * idx_p)

            for f_verts, f_norm, f_col in faces:
                p_list = [_project_point(v, view, focal_px, cx_scr, cy_scr) for v in f_verts]
                if any(p is None for p in p_list):
                    continue
                pts_2d = np.array([[p[0], p[1]] for p in p_list if p is not None], dtype=np.int32)
                # Backface check via signed screen area
                area2 = (pts_2d[1][0] - pts_2d[0][0]) * (pts_2d[2][1] - pts_2d[0][1]) - (pts_2d[2][0] - pts_2d[0][0]) * (pts_2d[1][1] - pts_2d[0][1])
                if area2 > 0:
                    continue
                avg_z = sum(p[2] for p in p_list if p is not None) / 4.0
                shaded = _shade_color(f_col, f_norm, light_dir, ambient=0.35 if realistic_3d else 0.46)
                world_faces.append((avg_z, pts_2d, shaded))

        world_faces.sort(key=lambda item: item[0], reverse=True)
        for _, pts_2d, shaded in world_faces:
            cv2.fillConvexPoly(canvas, pts_2d, shaded, lineType=cv2.LINE_AA)

        # Draw 3D foliage canopies for nature biomes
        if theme not in ("city", "cyberpunk", "stadium", "castle", "classroom", "laboratory", "home", "space"):
            canopy_col = (235, 244, 252) if theme in ("snow", "mountain") else ((214, 158, 72) if theme == "desert" else (46, 164, 79))
            pine = theme in ("snow", "mountain", "forest")
            for idx_p, bx in enumerate((-8.5, -6.4, 6.4, 8.5)):
                bz = 6.0 + (idx_p % 2) * 3.0
                top_proj = _project_point((bx, 2.05, bz), view, focal_px, cx_scr, cy_scr)
                if top_proj:
                    rad_px = max(8, int(0.80 * focal_px / top_proj[2]))
                    if pine:
                        # Three stacked 3D cones for a pine tree silhouette
                        for li, (ly, lr) in enumerate(((1.35, 1.15), (2.15, 0.88), (2.85, 0.58))):
                            apex = _project_point((bx, ly + 0.95, bz), view, focal_px, cx_scr, cy_scr)
                            left = _project_point((bx - lr, ly, bz), view, focal_px, cx_scr, cy_scr)
                            right = _project_point((bx + lr, ly, bz), view, focal_px, cx_scr, cy_scr)
                            if apex and left and right:
                                tri = np.array([[apex[0], apex[1]], [left[0], left[1]], [right[0], right[1]]], dtype=np.int32)
                                col_cone = (
                                    min(255, int(canopy_col[0] * (0.72 + 0.12 * li))),
                                    min(255, int(canopy_col[1] * (0.72 + 0.12 * li))),
                                    min(255, int(canopy_col[2] * (0.72 + 0.12 * li))),
                                )
                                cv2.fillConvexPoly(canvas, tri, col_cone, lineType=cv2.LINE_AA)
                                cv2.polylines(canvas, [tri], True, (0, 0, 0), 1, lineType=cv2.LINE_AA)
                    else:
                        _draw_shaded_sphere(canvas, top_proj[0], top_proj[1], rad_px, canopy_col)

        # Render 3D Articulated Characters sorted back-to-front by Z
        char_render_queue: list[tuple[float, Any, CharacterDefinition, float, float]] = []
        for idx_c, act_spec in enumerate(scene.actions):
            char = chars_by_id.get(act_spec.characterId)
            if not char:
                continue
            move_prog = min(1.0, t / max(1.2, actual_duration * 0.55))
            move_ease = 0.5 - 0.5 * math.cos(math.pi * move_prog)
            cur_x_norm = act_spec.startX + (act_spec.endX - act_spec.startX) * move_ease
            wx = (cur_x_norm - 0.5) * 6.4
            wz = (act_spec.y - 0.78) * 8.0 + idx_c * 0.35
            p_root = _project_point((wx, 0.0, wz), view, focal_px, cx_scr, cy_scr)
            if p_root:
                char_render_queue.append((p_root[2], act_spec, char, wx, wz))

        char_render_queue.sort(key=lambda item: item[0], reverse=True)

        for depth_z, act_spec, char, wx, wz in char_render_queue:
            app = char.appearance
            skin = hex_to_rgb(app.skinColor, (244, 194, 159))
            top_col = hex_to_rgb(app.primaryColor, (59, 130, 246))
            bot_col = hex_to_rgb(app.secondaryColor, (30, 41, 59))
            hair_col = hex_to_rgb(app.hairColor, (45, 30, 24))
            scale_h = max(0.75, min(1.25, float(getattr(app, "scale", 1.0))))

            vis = viseme_at_time(visemes_by_speaker.get(char.characterId, []), t)
            cur_action = act_spec.action
            if vis != "X" and cur_action == "idle":
                cur_action = "talk"

            walk_freq = 8.5 if cur_action == "run" else 5.2
            swing = math.sin(t * walk_freq) * (0.45 if cur_action in ("walk", "run") else 0.05)
            bob = abs(math.sin(t * walk_freq)) * 0.12 if cur_action in ("walk", "run") else (0.28 * abs(math.sin(t * 4.2)) if cur_action == "jump" else 0.03 * math.sin(t * 2.5))

            # Projected ground shadow ellipse
            sh_p = _project_point((wx, 0.01, wz), view, focal_px, cx_scr, cy_scr)
            if sh_p:
                sh_rx = max(8, int(0.46 * scale_h * focal_px / sh_p[2]))
                sh_ry = max(4, int(sh_rx * 0.36))
                overlay = canvas.copy()
                cv2.ellipse(overlay, (sh_p[0], sh_p[1]), (sh_rx, sh_ry), 0, 0, 360, (12, 18, 28), -1, lineType=cv2.LINE_AA)
                cv2.addWeighted(overlay, 0.38, canvas, 0.62, 0, canvas)

            hip_y = (0.85 + bob) * scale_h
            shoulder_y = (1.58 + bob) * scale_h
            head_y = (2.02 + bob) * scale_h

            # 3D joint positions
            p_hip_l = _project_point((wx - 0.16 * scale_h, hip_y, wz), view, focal_px, cx_scr, cy_scr)
            p_hip_r = _project_point((wx + 0.16 * scale_h, hip_y, wz), view, focal_px, cx_scr, cy_scr)
            p_foot_l = _project_point((wx - 0.18 * scale_h, max(0.05, bob * 0.5), wz + swing * 0.55), view, focal_px, cx_scr, cy_scr)
            p_foot_r = _project_point((wx + 0.18 * scale_h, max(0.05, bob * 0.5), wz - swing * 0.55), view, focal_px, cx_scr, cy_scr)

            limb_px = max(4, int(0.14 * scale_h * focal_px / depth_z))
            shoe_col_3d = (int(bot_col[0] * 0.35), int(bot_col[1] * 0.35), int(bot_col[2] * 0.40))
            for (p_hip, p_foot) in ((p_hip_l, p_foot_l), (p_hip_r, p_foot_r)):
                if p_hip and p_foot:
                    _draw_3d_capsule_limb(canvas, (p_hip[0], p_hip[1]), (p_foot[0], p_foot[1]), limb_px, bot_col)
            for p_foot in (p_foot_l, p_foot_r):
                if p_foot:
                    shoe_w = max(4, int(limb_px * 0.95))
                    cv2.ellipse(canvas, (p_foot[0], p_foot[1]), (shoe_w, max(3, shoe_w // 2)), 0, 0, 360, shoe_col_3d, -1, lineType=cv2.LINE_AA)

            # 3D Torso box
            torso_faces = _make_box_faces(
                (wx, (hip_y + shoulder_y) * 0.5, wz),
                (0.54 * scale_h, (shoulder_y - hip_y) * 1.05, 0.34 * scale_h),
                top_col,
                yaw=(0.22 if not act_spec.flipX else -0.22) + 0.08 * math.sin(t * 3.0),
            )
            t_drawn: list[tuple[float, np.ndarray, tuple[int, int, int]]] = []
            for fv, fn, fc in torso_faces:
                pl = [_project_point(v, view, focal_px, cx_scr, cy_scr) for v in fv]
                if any(p is None for p in pl):
                    continue
                pts2 = np.array([[p[0], p[1]] for p in pl if p is not None], dtype=np.int32)
                az = sum(p[2] for p in pl if p is not None) * 0.25
                t_drawn.append((az, pts2, _shade_color(fc, fn, light_dir, ambient=0.42)))
            t_drawn.sort(key=lambda item: item[0], reverse=True)
            for _, pts2, sh_c in t_drawn:
                cv2.fillConvexPoly(canvas, pts2, sh_c, lineType=cv2.LINE_AA)
                cv2.polylines(canvas, [pts2], True, (12, 16, 26), 2, lineType=cv2.LINE_AA)

            # 3D Arms
            arm_wave_y = shoulder_y + (0.48 * scale_h if cur_action in ("wave", "celebrate", "point") else -0.35 * scale_h)
            arm_wave_x = 0.46 * scale_h + (0.14 * math.sin(t * 7.5) if cur_action in ("wave", "talk") else 0.0)
            p_sh_l = _project_point((wx - 0.30 * scale_h, shoulder_y - 0.06, wz), view, focal_px, cx_scr, cy_scr)
            p_sh_r = _project_point((wx + 0.30 * scale_h, shoulder_y - 0.06, wz), view, focal_px, cx_scr, cy_scr)
            p_hand_l = _project_point((wx - 0.38 * scale_h, shoulder_y - 0.42 * scale_h, wz - swing * 0.45), view, focal_px, cx_scr, cy_scr)
            p_hand_r = _project_point((wx + arm_wave_x, arm_wave_y, wz + swing * 0.45 - 0.15), view, focal_px, cx_scr, cy_scr)
            arm_px = max(3, int(0.11 * scale_h * focal_px / depth_z))
            if p_sh_l and p_hand_l:
                _draw_3d_capsule_limb(canvas, (p_sh_l[0], p_sh_l[1]), (p_hand_l[0], p_hand_l[1]), arm_px, top_col)
                _draw_shaded_sphere(canvas, p_hand_l[0], p_hand_l[1], max(3, arm_px // 2 + 1), skin)
            if p_sh_r and p_hand_r:
                _draw_3d_capsule_limb(canvas, (p_sh_r[0], p_sh_r[1]), (p_hand_r[0], p_hand_r[1]), arm_px, top_col)
                _draw_shaded_sphere(canvas, p_hand_r[0], p_hand_r[1], max(3, arm_px // 2 + 1), skin)

            # Neck
            p_neck_top = _project_point((wx, head_y - 0.16 * scale_h, wz), view, focal_px, cx_scr, cy_scr)
            p_neck_bot = _project_point((wx, shoulder_y, wz), view, focal_px, cx_scr, cy_scr)
            if p_neck_top and p_neck_bot:
                _draw_3d_capsule_limb(canvas, (p_neck_bot[0], p_neck_bot[1]), (p_neck_top[0], p_neck_top[1]),
                                      max(3, int(limb_px * 0.62)), skin)

            # 3D Phong-shaded Head Sphere + Hair Cap + 3D Facial Features
            p_head = _project_point((wx, head_y, wz), view, focal_px, cx_scr, cy_scr)
            if p_head:
                head_r_px = max(7, int(0.285 * scale_h * focal_px / p_head[2]))
                head_col = (195, 208, 225) if app.species == "robot" else skin
                _draw_shaded_sphere(canvas, p_head[0], p_head[1], head_r_px, head_col)
                # Hair / ears / helmet cap
                if app.species in ("cat", "fox", "rabbit", "dog", "bear"):
                    for side in (-1, 1):
                        ear_r = max(3, head_r_px // 3)
                        _draw_shaded_sphere(canvas, p_head[0] + side * int(head_r_px * 0.68), p_head[1] - int(head_r_px * 0.72), ear_r, hair_col)
                elif app.species == "human":
                    cv2.ellipse(
                        canvas,
                        (p_head[0], p_head[1] - int(head_r_px * 0.25)),
                        (int(head_r_px * 1.02), int(head_r_px * 0.78)),
                        0,
                        180,
                        360,
                        hair_col,
                        -1,
                        lineType=cv2.LINE_AA,
                    )
                # Eyes & lip-synced mouth
                eye_dx = max(3, int(head_r_px * 0.34))
                eye_y = p_head[1] - max(1, int(head_r_px * 0.06))
                eye_r = max(2, int(head_r_px * 0.16))
                for side in (-1, 1):
                    ex = p_head[0] + side * eye_dx
                    cv2.circle(canvas, (ex, eye_y), eye_r, (255, 255, 255), -1, lineType=cv2.LINE_AA)
                    cv2.circle(canvas, (ex + (1 if not act_spec.flipX else -1), eye_y), max(1, int(eye_r * 0.58)), (24, 34, 56), -1, lineType=cv2.LINE_AA)
                mouth_y = p_head[1] + int(head_r_px * 0.36)
                if vis != "X":
                    mh = max(2, int(head_r_px * (0.24 if vis in ("A", "E") else 0.15)))
                    mw = max(3, int(head_r_px * (0.28 if vis != "O" else 0.18)))
                    cv2.ellipse(canvas, (p_head[0], mouth_y), (mw, mh), 0, 0, 360, (135, 32, 48), -1, lineType=cv2.LINE_AA)
                else:
                    cv2.ellipse(canvas, (p_head[0], mouth_y - 2), (max(3, int(head_r_px * 0.26)), max(2, int(head_r_px * 0.12))), 0, 15, 165, (85, 35, 35), 2, lineType=cv2.LINE_AA)

        # Sun disc with layered bloom + subtle lens flare in the sky
        sun_p = (int(width * 0.17), int(height * 0.15))
        disc_r = max(6, int(min(width, height) * 0.032))
        glow = canvas.copy()
        for gr, alpha in ((disc_r * 6, 0.10), (disc_r * 3, 0.16), (int(disc_r * 1.5), 0.30)):
            cv2.circle(glow, sun_p, gr, accent_rgb if theme != "space" else (200, 214, 255), -1, lineType=cv2.LINE_AA)
        cv2.addWeighted(glow, 0.22, canvas, 0.78, 0, canvas)
        cv2.circle(canvas, sun_p, disc_r, (255, 250, 232) if theme != "space" else (226, 234, 255), -1, lineType=cv2.LINE_AA)
        for lf_i, lf_scale in enumerate((2.6, 4.1, 5.6)):
            lf_p = (sun_p[0] + int(width * 0.06 * (lf_i + 1)), sun_p[1] + int(height * 0.05 * (lf_i + 1)))
            cv2.circle(canvas, lf_p, max(2, disc_r // (lf_i + 2)), accent_rgb, -1, lineType=cv2.LINE_AA)

        if subtitles_enabled:
            pil_img = Image.fromarray(canvas).convert("RGBA")
            draw_subtitle_overlay(pil_img, subtitles, t)
            yield np.asarray(pil_img.convert("RGB"), dtype=np.uint8)
        else:
            yield canvas
