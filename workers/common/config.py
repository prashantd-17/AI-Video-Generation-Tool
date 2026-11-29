"""Shared configuration, path resolution, FFmpeg lookup, and Pydantic schemas."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECTS_DIR = Path(os.environ.get("STUDIO_PROJECTS_DIR", REPO_ROOT / "projects")).resolve()
OUTPUT_DIR = Path(os.environ.get("STUDIO_OUTPUT_DIR", REPO_ROOT / "output")).resolve()
ASSETS_DIR = Path(os.environ.get("STUDIO_ASSETS_DIR", REPO_ROOT / "assets")).resolve()
MODELS_DIR = Path(os.environ.get("STUDIO_MODELS_DIR", REPO_ROOT / "models")).resolve()
ENGINES_DIR = Path(os.environ.get("STUDIO_ENGINES_DIR", REPO_ROOT / "engines")).resolve()

for _d in (PROJECTS_DIR, OUTPUT_DIR, ASSETS_DIR, MODELS_DIR, ASSETS_DIR / "characters", ASSETS_DIR / "backgrounds", ASSETS_DIR / "audio"):
    _d.mkdir(parents=True, exist_ok=True)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s: %(message)s", "%H:%M:%S")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def resolve_ffmpeg_path() -> Optional[str]:
    """Locate FFmpeg binary via env override, system PATH, or imageio-ffmpeg static wheel."""
    env_bin = os.environ.get("FFMPEG_PATH")
    if env_bin and Path(env_bin).is_file():
        return str(Path(env_bin).resolve())
    sys_bin = shutil.which("ffmpeg")
    if sys_bin:
        return sys_bin
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass
    return None


def resolve_font_path(bold: bool = False) -> Optional[str]:
    """Locate a clean TrueType font cross-platform (Windows, Linux, macOS)."""
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    )
    for c in candidates:
        if Path(c).is_file():
            return c
    return None


def parse_resolution(resolution: str, aspect_ratio: str = "16:9") -> tuple[int, int]:
    """Resolve explicit WxH or preset ('720p', '1080p', '480p') + aspect ratio into even dimensions."""
    res = (resolution or "1280x720").strip().lower()
    if "x" in res:
        parts = res.split("x", 1)
        try:
            w, h = int(parts[0]), int(parts[1])
            return max(320, w - (w % 2)), max(240, h - (h % 2))
        except ValueError:
            pass

    base_short = 720
    if "1080" in res:
        base_short = 1080
    elif "480" in res or "low" in res:
        base_short = 480
    elif "540" in res:
        base_short = 540

    ar = (aspect_ratio or "16:9").strip()
    if ar == "9:16":
        w = base_short
        h = int(round(base_short * 16 / 9))
    elif ar == "1:1":
        w = base_short
        h = base_short
    elif ar == "4:3":
        h = base_short
        w = int(round(base_short * 4 / 3))
    else:
        h = base_short
        w = int(round(base_short * 16 / 9))

    return w - (w % 2), h - (h % 2)


# ---------------------------------------------------------------------------
# Structured Production Schema (Story, Characters, Scenes, Generation Config)
# ---------------------------------------------------------------------------

class VoiceProfile(BaseModel):
    voiceId: str = "en-us-narrator"
    gender: Literal["feminine", "masculine", "neutral"] = "neutral"
    pitch: int = Field(default=50, ge=0, le=99)
    rate: int = Field(default=168, ge=90, le=280)
    timbre: Literal["warm", "bright", "deep", "child", "creature", "crisp"] = "warm"


class CharacterAppearance(BaseModel):
    species: Literal[
        "human", "cat", "bird", "dog", "fox", "rabbit", "owl", "robot",
        "bear", "frog", "fish", "dragon", "dinosaur", "elephant", "lion",
        "monkey", "penguin", "unicorn", "insect", "sun", "moon", "star",
        "cloud", "tree", "vehicle", "food", "object",
    ] = "human"
    skinColor: str = "#F4C29F"
    hairColor: str = "#3B2820"
    hairStyle: Literal["short", "long", "curly", "spiky", "bun", "none", "crest", "ears"] = "short"
    primaryColor: str = "#3B82F6"
    secondaryColor: str = "#1E40AF"
    accentColor: str = "#F59E0B"
    eyeColor: str = "#1F2937"
    accessory: Literal[
        "none", "glasses", "hat", "scarf", "backpack", "bowtie", "crown",
        "headphones", "cape", "helmet", "badge", "wings",
    ] = "none"
    scale: float = Field(default=1.0, ge=0.45, le=1.6)


class CharacterDefinition(BaseModel):
    characterId: str
    name: str
    role: str = "protagonist"
    description: str = ""
    appearance: CharacterAppearance = Field(default_factory=CharacterAppearance)
    expressions: list[str] = Field(
        default_factory=lambda: ["neutral", "happy", "excited", "curious", "surprised", "sad", "determined"]
    )
    capabilities: list[str] = Field(
        default_factory=lambda: ["idle", "walk", "run", "talk", "wave", "jump", "sit", "point"]
    )
    voice: VoiceProfile = Field(default_factory=VoiceProfile)
    referenceImage: Optional[str] = None


class DialogueLine(BaseModel):
    speakerId: str
    speakerName: str
    text: str
    emotion: str = "neutral"
    startOffset: float = 0.0
    duration: Optional[float] = None


class CharacterAction(BaseModel):
    characterId: str
    action: Literal["idle", "walk", "run", "talk", "wave", "jump", "sit", "stand", "point"] = "idle"
    expression: str = "neutral"
    startX: float = 0.3
    endX: float = 0.3
    y: float = 0.76
    flipX: bool = False


class CameraSpec(BaseModel):
    shot: Literal["wide", "medium", "closeup", "pan-right", "pan-left", "zoom-in", "zoom-out"] = "wide"
    zoomStart: float = 1.0
    zoomEnd: float = 1.06
    panXStart: float = 0.0
    panXEnd: float = 0.0


class BackgroundSpec(BaseModel):
    theme: str = "forest"
    timeOfDay: Literal["day", "morning", "sunset", "night", "studio"] = "day"
    skyTop: str = "#1E3A8A"
    skyBottom: str = "#60A5FA"
    groundColor: str = "#15803D"
    accentColor: str = "#34D399"
    weather: Literal["clear", "sparkles", "fireflies", "clouds", "rain", "snow", "grid"] = "clear"
    imagePath: Optional[str] = None


class InfographicsSpec(BaseModel):
    heading: str = ""
    bulletPoints: list[str] = Field(default_factory=list)
    chartType: Literal["none", "bar", "steps", "cycle", "comparison", "metrics"] = "steps"
    chartLabels: list[str] = Field(default_factory=list)
    chartValues: list[float] = Field(default_factory=list)
    highlightStat: str = ""


class SceneAudioSpec(BaseModel):
    musicMood: Literal["none", "cheerful", "magical", "educational", "cinematic", "calm", "upbeat"] = "cheerful"
    musicVolume: float = 0.16
    sfx: list[str] = Field(default_factory=list)


class SceneSpec(BaseModel):
    sceneId: str
    index: int = 0
    title: str = "Scene"
    duration: float = Field(default=10.0, ge=2.0, le=180.0)
    location: str = "forest"
    visualSummary: str = ""
    narration: str = ""
    characters: list[str] = Field(default_factory=list)
    dialogue: list[DialogueLine] = Field(default_factory=list)
    actions: list[CharacterAction] = Field(default_factory=list)
    camera: CameraSpec = Field(default_factory=CameraSpec)
    background: BackgroundSpec = Field(default_factory=BackgroundSpec)
    infographics: InfographicsSpec = Field(default_factory=InfographicsSpec)
    audio: SceneAudioSpec = Field(default_factory=SceneAudioSpec)
    transition: Literal["fade", "wipeleft", "slideleft", "circleopen", "dissolve", "cut"] = "fade"
    renderedClipPath: Optional[str] = None
    thumbnailPath: Optional[str] = None


class ProjectMeta(BaseModel):
    projectId: str
    title: str
    prompt: str
    category: str = "2d-cartoon"
    engineId: str = "cartoon-2d"
    duration: float = Field(default=60.0, ge=4.0, le=3600.0)
    style: str = "2d-cartoon"
    resolution: str = "1280x720"
    aspectRatio: str = "16:9"
    fps: int = Field(default=24, ge=12, le=60)
    qualityProfile: Literal["low-resource", "balanced", "quality"] = "balanced"
    language: str = "en-US"
    subtitlesEnabled: bool = True
    musicEnabled: bool = True


class PromptBriefSummary(BaseModel):
    """What the planner understood from the user's prompt, surfaced in the UI for transparency."""

    topic: str = ""
    subjectPhrase: str = ""
    biome: str = ""
    timeOfDay: str = ""
    weather: str = ""
    tone: str = ""
    topicFamily: str = ""
    arcKind: str = ""
    audience: str = ""
    isEducational: bool = False
    characters: list[str] = Field(default_factory=list)
    keyPhrases: list[str] = Field(default_factory=list)


class StoryProductionPlan(BaseModel):
    project: ProjectMeta
    brief: Optional[PromptBriefSummary] = None
    characters: list[CharacterDefinition] = Field(default_factory=list)
    scenes: list[SceneSpec] = Field(default_factory=list)
    generatorUsed: str = "offline-narrative-planner"
    notes: list[str] = Field(default_factory=list)


class RenderJobRequest(BaseModel):
    jobId: str
    plan: StoryProductionPlan
    sourceImagePath: Optional[str] = None
    customAudioPath: Optional[str] = None
    onlySceneId: Optional[str] = None
    outputFormat: Literal["mp4"] = "mp4"
    codec: Literal["libx264", "libx265"] = "libx264"
