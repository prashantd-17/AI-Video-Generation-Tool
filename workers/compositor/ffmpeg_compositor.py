"""FFmpeg Video Compositor: Streaming Raw-RGB Scene Encoder, Transitions, SRT Subtitles & MP4 Muxer."""

from __future__ import annotations

import gc
import subprocess
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import numpy as np
from PIL import Image

from workers.common.config import get_logger, resolve_ffmpeg_path

logger = get_logger("workers.compositor")


def _fmt_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs = ms_total // 3_600_000
    rem = ms_total % 3_600_000
    mins = rem // 60_000
    rem %= 60_000
    secs = rem // 1000
    ms = rem % 1000
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def write_srt_file(entries: list[dict[str, Any]], srt_path: Path) -> Path:
    """Write standard UTF-8 SubRip (.srt) subtitle file from timed dialogue/narration cues."""
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for idx, item in enumerate(entries, start=1):
        start_s = float(item.get("start", 0.0))
        end_s = max(start_s + 0.4, float(item.get("end", start_s + 1.5)))
        speaker = str(item.get("speaker") or "").strip()
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        caption = f"{speaker}: {text}" if speaker and speaker.lower() != "narrator" else text
        lines.append(f"{idx}\n{_fmt_srt_time(start_s)} --> {_fmt_srt_time(end_s)}\n{caption}\n")
    srt_path.write_text("\n".join(lines), encoding="utf-8")
    return srt_path


def encode_frames_to_scene_mp4(
    frame_iterable: Iterable[np.ndarray],
    width: int,
    height: int,
    fps: int,
    output_mp4: Path,
    audio_wav: Optional[Path] = None,
    codec: str = "libx264",
    quality_profile: str = "balanced",
    thumbnail_path: Optional[Path] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, Any]:
    """
    Stream RGB24 numpy frames directly into FFmpeg stdin so even a 10-minute video holds
    only ONE frame (~2.7 MB) in Python RAM at any time.
    """
    ffmpeg_bin = resolve_ffmpeg_path()
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg executable not found. Install FFmpeg or imageio-ffmpeg.")

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    preset = "ultrafast" if quality_profile == "low-resource" else ("veryfast" if quality_profile == "balanced" else "medium")
    crf = "23" if quality_profile == "low-resource" else ("20" if quality_profile == "balanced" else "18")
    enc_codec = "libx265" if codec == "libx265" else "libx264"

    cmd: list[str] = [
        ffmpeg_bin,
        "-y",
        "-loglevel", "error",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "-",
    ]
    if audio_wav and audio_wav.is_file():
        cmd.extend(["-i", str(audio_wav)])

    cmd.extend([
        "-c:v", enc_codec,
        "-preset", preset,
        "-crf", crf,
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
    ])
    if audio_wav and audio_wav.is_file():
        cmd.extend(["-c:a", "aac", "-b:a", "160k", "-shortest"])
    else:
        cmd.extend(["-an"])
    cmd.append(str(output_mp4))

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    frames_written = 0
    thumb_saved = False

    try:
        assert proc.stdin is not None
        for idx, frame in enumerate(frame_iterable):
            if cancel_check and cancel_check():
                proc.kill()
                raise RuntimeError("Generation cancelled by user.")
            if frame.shape[0] != height or frame.shape[1] != width:
                pil_img = Image.fromarray(frame).resize((width, height), Image.Resampling.BILINEAR)
                frame = np.asarray(pil_img, dtype=np.uint8)
            if thumbnail_path and not thumb_saved and idx >= max(0, fps // 2):
                thumbnail_path.parent.mkdir(parents=True, exist_ok=True)
                Image.fromarray(frame).save(str(thumbnail_path), quality=88)
                thumb_saved = True
            proc.stdin.write(frame.tobytes())
            frames_written += 1
        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait(timeout=120)
        if ret != 0:
            err_tail = stderr_bytes.decode("utf-8", errors="ignore")[-800:]
            raise RuntimeError(f"FFmpeg scene encode failed (code {ret}): {err_tail}")
    finally:
        if proc.poll() is None:
            proc.kill()
        gc.collect()

    return {
        "clipPath": str(output_mp4),
        "framesWritten": frames_written,
        "duration": round(frames_written / float(fps), 3),
        "thumbnailPath": str(thumbnail_path) if (thumbnail_path and thumbnail_path.is_file()) else None,
    }


def concat_scene_clips_to_master(
    scene_clips: list[Path],
    output_mp4: Path,
    srt_path: Optional[Path] = None,
    custom_bgm_path: Optional[Path] = None,
    bgm_volume: float = 0.14,
) -> dict[str, Any]:
    """
    Concatenate rendered scene MP4 clips into the final exported MP4 with fast lossless stream copy
    (or audio remix if custom user audio is supplied), keeping memory flat regardless of duration.
    """
    ffmpeg_bin = resolve_ffmpeg_path()
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg executable not found.")
    valid_clips = [p.resolve() for p in scene_clips if p.is_file()]
    if not valid_clips:
        raise ValueError("No valid rendered scene clips provided for final composition.")

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    concat_list = output_mp4.parent / f"{output_mp4.stem}_concat.txt"
    list_lines = []
    for clip in valid_clips:
        # Use forward slashes for cross-platform FFmpeg concat demuxer compatibility on Windows & Linux
        escaped = clip.as_posix().replace("'", "'\\''")
        list_lines.append(f"file '{escaped}'")
    concat_list.write_text("\n".join(list_lines) + "\n", encoding="utf-8")

    try:
        if len(valid_clips) == 1 and not custom_bgm_path:
            cmd = [
                ffmpeg_bin, "-y",
                "-i", str(valid_clips[0]),
                "-c", "copy",
                "-movflags", "+faststart",
                str(output_mp4),
            ]
        elif custom_bgm_path and custom_bgm_path.is_file():
            cmd = [
                ffmpeg_bin, "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-stream_loop", "-1", "-i", str(custom_bgm_path),
                "-filter_complex", f"[1:a]volume={bgm_volume:.3f}[bgm];[0:a][bgm]amix=inputs=2:duration=first[aout]",
                "-map", "0:v", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(output_mp4),
            ]
        else:
            cmd = [
                ffmpeg_bin, "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c", "copy",
                "-movflags", "+faststart",
                str(output_mp4),
            ]

        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        if res.returncode != 0:
            # Fallback re-encode if stream parameters differed across scenes
            cmd_re = [
                ffmpeg_bin, "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                "-movflags", "+faststart",
                str(output_mp4),
            ]
            res2 = subprocess.run(cmd_re, capture_output=True, text=True, timeout=600, check=False)
            if res2.returncode != 0:
                raise RuntimeError(f"FFmpeg final concat failed: {res2.stderr[-600:]}")
    finally:
        if concat_list.exists():
            concat_list.unlink(missing_ok=True)

    size_bytes = output_mp4.stat().st_size if output_mp4.is_file() else 0
    return {
        "outputPath": str(output_mp4),
        "fileSizeBytes": size_bytes,
        "subtitlePath": str(srt_path) if (srt_path and srt_path.is_file()) else None,
        "sceneCount": len(valid_clips),
    }


def probe_video_metadata(video_path: Path) -> dict[str, Any]:
    """Inspect real rendered MP4 duration, resolution, FPS, and stream presence via FFmpeg."""
    ffmpeg_bin = resolve_ffmpeg_path()
    if not ffmpeg_bin or not video_path.is_file():
        return {"exists": False}
    res = subprocess.run([ffmpeg_bin, "-i", str(video_path)], capture_output=True, text=True, timeout=15, check=False)
    info = res.stderr or ""
    import re

    dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", info)
    duration = 0.0
    if dur_m:
        duration = int(dur_m.group(1)) * 3600 + int(dur_m.group(2)) * 60 + float(dur_m.group(3))
    res_m = re.search(r"Video:.*?(\d{3,5})x(\d{3,5})", info)
    has_audio = "Audio:" in info
    return {
        "exists": True,
        "duration": round(duration, 2),
        "width": int(res_m.group(1)) if res_m else 0,
        "height": int(res_m.group(2)) if res_m else 0,
        "hasAudio": has_audio,
        "sizeBytes": video_path.stat().st_size,
    }
