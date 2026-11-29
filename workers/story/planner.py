"""Prompt-to-Story & Scene Breakdown Engine (Ollama Local LLM + Prompt-Faithful Offline Planner).

Priority order
--------------
1. **Local Ollama LLM** (if running) — highest-quality free-form storyboard, validated & normalised.
2. **Prompt-faithful offline planner** — parses *your* prompt (`workers.story.prompt_analysis`) to derive
   the title, subject, characters (species + colours + names + roles), biome, time of day, weather,
   tone, topic family and a real narrative arc, then writes per-scene beats grounded in your own words.

The offline planner never falls back to generic filler: every sentence, character and location is derived
from the user's prompt, and the chosen `category` / `style` is respected (anime stays anime, 3D stays 3D,
realistic stays realistic) because all seven engines now ship built-in renderers.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from typing import Any, Optional

from workers.common.config import (
    BackgroundSpec,
    CameraSpec,
    CharacterAction,
    CharacterAppearance,
    CharacterDefinition,
    DialogueLine,
    InfographicsSpec,
    ProjectMeta,
    PromptBriefSummary,
    SceneAudioSpec,
    SceneSpec,
    StoryProductionPlan,
    VoiceProfile,
    get_logger,
)
from workers.story.prompt_analysis import (
    BIOMES,
    PromptBrief,
    analyse_prompt,
    prompt_fidelity_report,
    synthesise_beats,
)

logger = get_logger("workers.story")

# ---------------------------------------------------------------------------
# Category / style -> engine routing (honest: every engine has a built-in renderer)
# ---------------------------------------------------------------------------

CATEGORY_TO_ENGINE: dict[str, str] = {
    "2d-cartoon": "cartoon-2d",
    "anime": "anime-ai",
    "3d-cartoon": "blender-3d",
    "3d-realistic": "blender-3d",
    "realistic-ai": "realistic-ai",
    "educational": "explainer-2d",
    "explainer": "explainer-2d",
    "storytelling": "cartoon-2d",
    "kids-stories": "cartoon-2d",
    "talking-avatar": "talking-avatar",
    "promotional": "explainer-2d",
    "motion-graphics": "explainer-2d",
    "cinematic": "realistic-ai",
    "presentation": "explainer-2d",
    "image-to-video": "image-to-video",
    "text-to-video": "cartoon-2d",
    "music-visualization": "explainer-2d",
}

# Styles that should override a category's default engine when explicitly chosen.
STYLE_TO_ENGINE: dict[str, str] = {
    "anime": "anime-ai",
    "anime-cel": "anime-ai",
    "3d-stylized": "blender-3d",
    "3d-cartoon": "blender-3d",
    "3d-realistic": "blender-3d",
    "realistic": "realistic-ai",
    "cinematic": "realistic-ai",
    "photorealistic": "realistic-ai",
    "explainer": "explainer-2d",
    "motion-graphics": "explainer-2d",
    "talking-avatar": "talking-avatar",
    "2d-cartoon": "cartoon-2d",
}

# Engines that must never be silently swapped away (all have built-in renderers now).
BUILT_IN_ENGINES = {"cartoon-2d", "explainer-2d", "talking-avatar", "image-to-video", "anime-ai", "blender-3d", "realistic-ai"}

THEME_PALETTES: dict[str, dict[str, str]] = {
    "forest": {"skyTop": "#0F3D3E", "skyBottom": "#6EE7B7", "groundColor": "#14532D", "accentColor": "#34D399", "weather": "fireflies"},
    "garden": {"skyTop": "#0284C7", "skyBottom": "#BAE6FD", "groundColor": "#15803D", "accentColor": "#86EFAC", "weather": "clear"},
    "meadow": {"skyTop": "#0369A1", "skyBottom": "#E0F2FE", "groundColor": "#16A34A", "accentColor": "#FDE047", "weather": "clouds"},
    "classroom": {"skyTop": "#1E293B", "skyBottom": "#334155", "groundColor": "#475569", "accentColor": "#38BDF8", "weather": "grid"},
    "laboratory": {"skyTop": "#0F172A", "skyBottom": "#1E3A8A", "groundColor": "#1E293B", "accentColor": "#22D3EE", "weather": "grid"},
    "city": {"skyTop": "#1E1B4B", "skyBottom": "#6366F1", "groundColor": "#334155", "accentColor": "#F59E0B", "weather": "clear"},
    "cyberpunk": {"skyTop": "#0B0618", "skyBottom": "#3B0764", "groundColor": "#1E1B4B", "accentColor": "#F472B6", "weather": "rain"},
    "space": {"skyTop": "#030712", "skyBottom": "#1E1B4B", "groundColor": "#111827", "accentColor": "#A855F7", "weather": "sparkles"},
    "ocean": {"skyTop": "#082F49", "skyBottom": "#0EA5E9", "groundColor": "#0369A1", "accentColor": "#2DD4BF", "weather": "sparkles"},
    "beach": {"skyTop": "#0EA5E9", "skyBottom": "#FDE68A", "groundColor": "#FCD34D", "accentColor": "#FB7185", "weather": "clear"},
    "desert": {"skyTop": "#7C2D12", "skyBottom": "#FDBA74", "groundColor": "#D97706", "accentColor": "#FACC15", "weather": "clear"},
    "snow": {"skyTop": "#1E3A8A", "skyBottom": "#E0F2FE", "groundColor": "#E2E8F0", "accentColor": "#BAE6FD", "weather": "snow"},
    "mountain": {"skyTop": "#1E293B", "skyBottom": "#94A3B8", "groundColor": "#475569", "accentColor": "#CBD5E1", "weather": "clouds"},
    "castle": {"skyTop": "#312E81", "skyBottom": "#A5B4FC", "groundColor": "#4C1D95", "accentColor": "#FBBF24", "weather": "sparkles"},
    "stadium": {"skyTop": "#064E3B", "skyBottom": "#34D399", "groundColor": "#047857", "accentColor": "#FACC15", "weather": "clear"},
    "home": {"skyTop": "#451A03", "skyBottom": "#92400E", "groundColor": "#78350F", "accentColor": "#FBBF24", "weather": "clear"},
    "studio": {"skyTop": "#111827", "skyBottom": "#1F2937", "groundColor": "#0F172A", "accentColor": "#38BDF8", "weather": "clear"},
    "office": {"skyTop": "#0F172A", "skyBottom": "#334155", "groundColor": "#1E293B", "accentColor": "#60A5FA", "weather": "clear"},
    "cafe": {"skyTop": "#3B2A1A", "skyBottom": "#A16207", "groundColor": "#713F12", "accentColor": "#FBBF24", "weather": "clear"},
    "library": {"skyTop": "#2C1810", "skyBottom": "#92400E", "groundColor": "#451A03", "accentColor": "#FCD34D", "weather": "clear"},
    "city-night": {"skyTop": "#0B1026", "skyBottom": "#312E81", "groundColor": "#1E293B", "accentColor": "#F59E0B", "weather": "clear"},
}

CATEGORY_DEFAULT_STYLE: dict[str, str] = {
    "image-to-video": "cinematic",
    "kids-stories": "2d-cartoon",
    "storytelling": "2d-cartoon",
    "text-to-video": "2d-cartoon",
    "music-visualization": "motion-graphics",
    "anime": "anime",
    "3d-cartoon": "3d-stylized",
    "3d-realistic": "3d-realistic",
    "realistic-ai": "realistic",
    "cinematic": "cinematic",
    "educational": "explainer",
    "explainer": "explainer",
    "presentation": "explainer",
    "promotional": "explainer",
    "motion-graphics": "explainer",
    "talking-avatar": "talking-avatar",
}

# Style keywords that users put inside prompts (not just the dropdown).
PROMPT_STYLE_HINTS: list[tuple[str, str]] = [
    (r"\b(anime|manga|cel[- ]?shad\w*|shonen|ghibli)\b", "anime"),
    (r"\b(3d|three[- ]dimensional|pixar|claymation|voxel|blender)\b", "3d-stylized"),
    (r"\b(photoreal\w*|realistic|realism|live[- ]action|35mm|cinematic|documentary)\b", "cinematic"),
    (r"\b(explainer|infographic|motion graphic\w*|whiteboard|slides?)\b", "explainer"),
    (r"\b(avatar|podcast|talking head|interview)\b", "talking-avatar"),
    (r"\b(cartoon|2d|hand[- ]drawn|comic)\b", "2d-cartoon"),
]


# Categories whose intent is explicit enough that prompt keywords must not override them.
GENERIC_CATEGORIES = {"text-to-video", "storytelling", "", "auto", "default"}


def detect_engine_from_intent(category: str, style: str, prompt: str, engine_id: Optional[str]) -> str:
    """
    Resolve the engine with this precedence:
      1. an explicit engine choice,
      2. the chosen category (a user picking "Anime" always gets the anime engine),
      3. the chosen visual style,
      4. style words inside the prompt — only for generic categories like "text-to-video".
    """
    if engine_id and engine_id in BUILT_IN_ENGINES:
        return engine_id

    cat = (category or "").strip().lower()
    category_engine = CATEGORY_TO_ENGINE.get(cat)
    if category_engine and cat not in GENERIC_CATEGORIES:
        return category_engine

    style_key = (style or "").strip().lower()
    if style_key in STYLE_TO_ENGINE:
        return STYLE_TO_ENGINE[style_key]

    low = (prompt or "").lower()
    for pattern, mapped_style in PROMPT_STYLE_HINTS:
        if re.search(pattern, low):
            eng = STYLE_TO_ENGINE.get(mapped_style)
            if eng:
                return eng

    return category_engine or "cartoon-2d"


def select_best_engine(
    category: str,
    prompt: str,
    available_engines: Optional[set[str]] = None,
    style: str = "",
) -> str:
    """
    Route category + style + prompt to a working engine.

    All seven engines ship built-in renderers, so a preferred engine is only swapped when the caller
    explicitly reports it as unavailable (e.g. the user disabled it in Settings).
    """
    preferred = detect_engine_from_intent(category, style, prompt, None)
    if available_engines is None or preferred in available_engines:
        return preferred
    # Only the *built-in* renderers can be swapped between; a disabled engine gets a sibling.
    for alt in ("cartoon-2d", "explainer-2d", "image-to-video", "talking-avatar"):
        if alt in available_engines:
            return alt
    return preferred


# ---------------------------------------------------------------------------
# Optional local LLM (Ollama) storyboard generation
# ---------------------------------------------------------------------------

def _try_ollama_generation(
    prompt: str,
    duration: float,
    category: str,
    style: str,
    num_scenes: int,
) -> Optional[dict[str, Any]]:
    """Query local Ollama (`http://127.0.0.1:11434`) for a structured JSON storyboard if running."""
    ollama_url = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    try:
        from workers.hardware.detector import fast_tcp_port_open

        if not fast_tcp_port_open(ollama_url, timeout=0.15):
            return None

        import httpx

        with httpx.Client(timeout=1.5) as probe:
            tags_resp = probe.get(f"{ollama_url}/api/tags")
            if tags_resp.status_code >= 400:
                return None
            models = [m.get("name") for m in tags_resp.json().get("models", []) if m.get("name")]
            if not models:
                return None
            chosen_model = os.environ.get("OLLAMA_MODEL") or models[0]

        sys_prompt = (
            "You are a Storyboard & Animation Director. Output ONLY valid JSON (no markdown fences, no code execution) "
            f"for a {int(duration)}-second '{style}' video with exactly {num_scenes} scenes. "
            "Required top-level keys: title (string), characters (array of {characterId, name, role, species, primaryColor, voiceId}), "
            "scenes (array of {title, duration, location, visualSummary, narration, dialogue:[{speakerId, speakerName, text, emotion}], "
            "bulletPoints:[string], action}). Ensure scene durations sum to total duration. "
            "Stay strictly faithful to the user's specific topic, characters, and setting."
        )
        with httpx.Client(timeout=45.0) as client:
            res = client.post(
                f"{ollama_url}/api/generate",
                json={
                    "model": chosen_model,
                    "system": sys_prompt,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                    "options": {"temperature": 0.5, "num_predict": 2048},
                },
            )
            if res.status_code < 400:
                raw_text = res.json().get("response", "")
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict) and parsed.get("scenes"):
                    parsed["_model"] = f"ollama:{chosen_model}"
                    return parsed
    except Exception as exc:
        logger.info("Ollama unavailable or skipped (%s); using built-in prompt-faithful story engine.", exc)
    return None


# ---------------------------------------------------------------------------
# Characters
# ---------------------------------------------------------------------------

SPECIES_VOICE: dict[str, dict[str, Any]] = {
    "human": {"gender": "masculine", "pitch": 50, "rate": 164, "timbre": "warm"},
    "cat": {"gender": "masculine", "pitch": 58, "rate": 160, "timbre": "warm"},
    "bird": {"gender": "feminine", "pitch": 84, "rate": 178, "timbre": "bright"},
    "owl": {"gender": "masculine", "pitch": 36, "rate": 148, "timbre": "deep"},
    "dog": {"gender": "masculine", "pitch": 54, "rate": 168, "timbre": "warm"},
    "fox": {"gender": "feminine", "pitch": 70, "rate": 172, "timbre": "bright"},
    "rabbit": {"gender": "feminine", "pitch": 80, "rate": 174, "timbre": "bright"},
    "robot": {"gender": "neutral", "pitch": 44, "rate": 158, "timbre": "crisp"},
    "bear": {"gender": "masculine", "pitch": 34, "rate": 146, "timbre": "deep"},
    "frog": {"gender": "neutral", "pitch": 66, "rate": 168, "timbre": "child"},
    "fish": {"gender": "neutral", "pitch": 72, "rate": 168, "timbre": "child"},
    "dragon": {"gender": "masculine", "pitch": 30, "rate": 142, "timbre": "deep"},
    "dinosaur": {"gender": "masculine", "pitch": 28, "rate": 140, "timbre": "deep"},
    "elephant": {"gender": "masculine", "pitch": 32, "rate": 144, "timbre": "deep"},
    "lion": {"gender": "masculine", "pitch": 34, "rate": 146, "timbre": "deep"},
    "monkey": {"gender": "neutral", "pitch": 70, "rate": 176, "timbre": "bright"},
    "penguin": {"gender": "neutral", "pitch": 74, "rate": 164, "timbre": "child"},
    "unicorn": {"gender": "feminine", "pitch": 76, "rate": 166, "timbre": "bright"},
    "insect": {"gender": "neutral", "pitch": 82, "rate": 182, "timbre": "child"},
    "sun": {"gender": "neutral", "pitch": 62, "rate": 158, "timbre": "bright"},
    "moon": {"gender": "feminine", "pitch": 56, "rate": 150, "timbre": "crisp"},
    "star": {"gender": "feminine", "pitch": 64, "rate": 156, "timbre": "crisp"},
    "cloud": {"gender": "neutral", "pitch": 52, "rate": 152, "timbre": "warm"},
    "tree": {"gender": "masculine", "pitch": 40, "rate": 148, "timbre": "deep"},
    "vehicle": {"gender": "neutral", "pitch": 46, "rate": 162, "timbre": "crisp"},
    "food": {"gender": "neutral", "pitch": 68, "rate": 170, "timbre": "child"},
    "object": {"gender": "neutral", "pitch": 50, "rate": 160, "timbre": "warm"},
}

SPECIES_SCALE: dict[str, float] = {
    "bird": 0.70, "owl": 0.78, "rabbit": 0.80, "cat": 0.86, "fox": 0.88, "dog": 0.86, "insect": 0.62,
    "frog": 0.72, "fish": 0.74, "penguin": 0.74, "monkey": 0.84, "robot": 0.98, "bear": 1.10, "lion": 1.06,
    "dragon": 1.14, "dinosaur": 1.16, "elephant": 1.18, "unicorn": 1.04, "human": 1.0, "sun": 1.02,
    "moon": 1.0, "star": 0.92, "cloud": 1.0, "tree": 1.12, "vehicle": 0.94, "food": 0.9, "object": 0.95,
}

SPECIES_ACCESSORY: dict[str, str] = {
    "owl": "glasses", "robot": "helmet", "unicorn": "crown", "dragon": "cape",
}


def _voice_for_species(species: str, index: int, role: str) -> VoiceProfile:
    base = SPECIES_VOICE.get(species, SPECIES_VOICE["human"])
    voices = ["en-us-narrator", "en-us-storyteller", "en-gb-presenter", "en-us-boy", "en-us-girl"]
    gender = str(base["gender"])
    if role in ("mentor", "educator"):
        gender = "masculine" if gender != "feminine" else "feminine"
    return VoiceProfile(
        voiceId=voices[index % len(voices)],
        gender=gender,  # type: ignore[arg-type]
        pitch=int(base["pitch"]),
        rate=int(base["rate"]),
        timbre=str(base["timbre"]),  # type: ignore[arg-type]
    )


def _descriptor_sentence(name: str, species: str, descriptor: str, subject: str, role: str) -> str:
    bits = []
    if descriptor:
        bits.append(descriptor)
    bits.append(species)
    who = " ".join(bits)
    role_text = {
        "protagonist": f"leads the story of {subject}",
        "companion": f"joins {name} through {subject}",
        "mentor": f"guides the journey through {subject}",
        "antagonist": f"stands in the way during {subject}",
        "curious-learner": f"asks the questions that drive {subject}",
    }.get(role, f"explores {subject}")
    return f"A {who} named {name} who {role_text}."


def build_characters(brief: PromptBrief, engine_id: str) -> list[CharacterDefinition]:
    """Cast characters directly from the prompt; only invent a host when the prompt names nobody."""
    chars: list[CharacterDefinition] = []

    for idx, pc in enumerate(brief.creatures):
        style_key = pc.species
        accessory = SPECIES_ACCESSORY.get(style_key, "none")
        if idx == 0 and len(brief.creatures) > 1:
            accessory = "scarf" if accessory == "none" and pc.species != "robot" else accessory
        hair_style = "ears" if pc.species in ("cat", "dog", "fox", "rabbit", "bear", "lion", "monkey", "elephant", "unicorn") else (
            "crest" if pc.species in ("bird", "owl", "dragon", "dinosaur") else ("none" if pc.species in ("robot", "fish", "food", "vehicle", "object") else "short")
        )
        chars.append(
            CharacterDefinition(
                characterId=f"char-{pc.species}-{idx + 1}",
                name=pc.name,
                role=pc.role,
                description=_descriptor_sentence(pc.name, pc.species, pc.descriptor, brief.topic, pc.role),
                appearance=CharacterAppearance(
                    species=pc.species,  # type: ignore[arg-type]
                    skinColor=pc.color_primary,
                    hairColor=pc.color_secondary,
                    hairStyle=hair_style,  # type: ignore[arg-type]
                    primaryColor=pc.color_primary,
                    secondaryColor=pc.color_secondary,
                    accentColor="#F59E0B" if idx == 0 else "#38BDF8",
                    eyeColor="#1F2937",
                    accessory=accessory,  # type: ignore[arg-type]
                    scale=SPECIES_SCALE.get(pc.species, 1.0),
                ),
                voice=_voice_for_species(pc.species, idx, pc.role),
            )
        )

    if not chars:
        # Topic-only prompt: cast a focused host + a curious learner for dialogue chemistry.
        host_species = "robot" if "technology" == brief.topic_family else "human"
        chars.append(
            CharacterDefinition(
                characterId="char-host",
                name="Dr. Maya" if brief.is_educational else "Maya",
                role="educator" if brief.is_educational else "protagonist",
                description=_descriptor_sentence("Maya", host_species if host_species == "robot" else "human", "curious", brief.topic, "protagonist"),
                appearance=CharacterAppearance(
                    species="human",
                    skinColor="#E8B490",
                    hairColor="#1E1B4B",
                    hairStyle="bun" if brief.is_educational else "long",
                    primaryColor="#0D9488" if brief.is_educational else "#3B82F6",
                    secondaryColor="#115E59" if brief.is_educational else "#1D4ED8",
                    accentColor="#F59E0B",
                    eyeColor="#0F172A",
                    accessory="glasses" if brief.is_educational else "scarf",
                    scale=1.0,
                ),
                voice=_voice_for_species("human", 2, "educator"),
            )
        )
        chars.append(
            CharacterDefinition(
                characterId="char-learner",
                name="Sam",
                role="curious-learner",
                description=_descriptor_sentence("Sam", "human", "young", brief.topic, "curious-learner"),
                appearance=CharacterAppearance(
                    species="human",
                    skinColor="#F5CBA7",
                    hairColor="#7C2D12",
                    hairStyle="curly",
                    primaryColor="#4F46E5",
                    secondaryColor="#312E81",
                    accentColor="#22C55E",
                    eyeColor="#1F2937",
                    accessory="backpack",
                    scale=0.88,
                ),
                voice=_voice_for_species("human", 3, "curious-learner"),
            )
        )
    return chars


# ---------------------------------------------------------------------------
# Prompt-faithful offline scene construction
# ---------------------------------------------------------------------------

# Accent colours used for particle weather (sparkles/fireflies). They must stay pale: these accents are
# painted as small glowing motes over a dark scene, so a saturated accent reads as a rendering artefact.
_PARTICLE_ACCENTS = {
    "space": "#C4B5FD",
    "ocean": "#A7F3D0",
    "castle": "#FDE68A",
    "forest": "#BBF7D0",
}


def _palette_for(biome: str, time_of_day: str, weather: str) -> dict[str, str]:
    pal = dict(THEME_PALETTES.get(biome) or THEME_PALETTES["meadow"])
    if weather in ("sparkles", "fireflies"):
        pal["accentColor"] = _PARTICLE_ACCENTS.get(biome, "#FDE68A")
    if time_of_day == "sunset":
        pal["skyTop"] = "#7C2D12"
        pal["skyBottom"] = "#FDBA74"
    elif time_of_day == "night":
        pal["skyTop"] = "#0B1120"
        pal["skyBottom"] = "#1E293B"
    elif time_of_day == "morning":
        pal["skyTop"] = "#1E40AF"
        pal["skyBottom"] = "#FDE68A"
    elif time_of_day == "studio":
        pal["skyTop"] = "#0F172A"
        pal["skyBottom"] = "#334155"
    if weather in ("rain", "clouds"):
        pal["skyBottom"] = "#94A3B8" if weather == "rain" else pal["skyBottom"]
    return pal


VALID_WEATHER = {"clear", "sparkles", "fireflies", "clouds", "rain", "snow", "grid"}


def _safe_weather(weather: str, biome: str) -> str:
    if weather in VALID_WEATHER:
        return weather
    return BIOMES.get(biome, {}).get("weather", "clear") if biome in BIOMES else "clear"


def _fit_narration(text: str, seconds: float) -> str:
    """Trim narration to roughly fit a scene's duration (≈2.6 spoken words per second)."""
    if not text:
        return text
    budget = max(6, int(round(seconds * 2.6)))
    words = text.split()
    if len(words) <= budget:
        return text
    trimmed = " ".join(words[:budget])
    # Prefer ending on a sentence/clause boundary.
    for sep in (". ", "; ", ", "):
        cut = trimmed.rfind(sep)
        if cut > len(trimmed) * 0.55:
            return trimmed[: cut + len(sep)].strip()
    return trimmed.rstrip(".,;: ") + "."


def build_scenes_from_beats(
    brief: PromptBrief,
    chars: list[CharacterDefinition],
    num_scenes: int,
    per_scene_duration: float,
    engine_id: str,
) -> list[SceneSpec]:
    """Translate the prompt-faithful beats into renderable SceneSpec objects."""
    names = [c.name for c in chars]
    is_scenic = brief.arc_shape == "scene" or not chars
    beats = synthesise_beats(brief, num_scenes, names, plan_categories=brief.topic_family,
                             words_per_scene=max(6.0, per_scene_duration * 2.4))
    transitions = ["fade", "dissolve", "wipeleft", "slideleft", "circleopen"]
    music_mood = brief.music_mood
    if engine_id == "explainer-2d":
        music_mood = "educational"
    elif engine_id in ("blender-3d", "realistic-ai"):
        music_mood = "cinematic" if brief.tone in ("epic", "calm") else brief.music_mood

    scenes: list[SceneSpec] = []
    for idx, beat in enumerate(beats):
        biome = beat.location if beat.location in THEME_PALETTES else brief.biome
        tod = beat.time_of_day if beat.time_of_day in ("day", "morning", "sunset", "night", "studio") else brief.time_of_day
        weather = _safe_weather(beat.weather, biome)
        pal = _palette_for(biome, tod, weather)

        speaker_ids = {c.name: c.characterId for c in chars}
        if not chars:
            # Scenic shot: nobody is on stage, so there is no one to speak a line.
            beat.dialogue = []
        # Keep spoken lines within the scene's time budget (≈2.6 words/second of speech).
        max_lines = 2 if per_scene_duration >= 6.0 else 1
        dialogue_src = beat.dialogue[:max_lines]
        dialogue = [
            DialogueLine(
                speakerId=speaker_ids.get(d["speaker"], chars[0].characterId if chars else ""),
                speakerName=d["speaker"],
                text=d["text"],
                emotion=d.get("emotion", "happy"),
            )
            for d in dialogue_src
            if d.get("text") and chars
        ]

        active_chars = [chars[0].characterId] if chars else []
        actions = [] if not chars else [
            CharacterAction(
                characterId=chars[0].characterId,
                action=beat.primary_action,  # type: ignore[arg-type]
                expression=dialogue[0].emotion if dialogue else "happy",
                startX=0.20 if beat.primary_action in ("walk", "run") else 0.28,
                endX=0.38 if beat.primary_action in ("walk", "run") else 0.31,
                y=0.78,
            )
        ]
        if is_scenic and not chars:
            pass
        elif len(chars) > 1:
            partner = chars[1 + (idx % (len(chars) - 1))]
            active_chars.append(partner.characterId)
            small = partner.appearance.species in ("bird", "owl", "insect", "fish", "rabbit", "frog", "penguin")
            actions.append(
                CharacterAction(
                    characterId=partner.characterId,
                    action=beat.secondary_action,  # type: ignore[arg-type]
                    expression="excited" if idx % 2 == 0 else "happy",
                    startX=0.78 if beat.secondary_action in ("walk", "run") else 0.70,
                    endX=0.64 if beat.secondary_action in ("walk", "run") else 0.68,
                    y=0.66 if small else 0.78,
                    flipX=True,
                )
            )
        if len(chars) > 2 and idx % 3 == 2:
            third = chars[2]
            active_chars.append(third.characterId)
            actions.append(
                CharacterAction(
                    characterId=third.characterId,
                    action="idle",
                    expression="curious",
                    startX=0.48,
                    endX=0.50,
                    y=0.72,
                    flipX=False,
                )
            )

        # Spoken narration is the story itself. The scene's setting already lives in `background` (theme,
        # timeOfDay, weather) and in the on-screen caption, so it must not be read aloud as a bracketed aside.
        narration_text = _fit_narration(beat.narration, per_scene_duration)

        scenes.append(
            SceneSpec(
                sceneId=f"scene-{idx + 1:03d}",
                index=idx,
                title=beat.title,
                duration=max(2.5, round(per_scene_duration, 2)),
                location=biome,
                visualSummary=beat.visual_summary,
                narration=narration_text,
                characters=active_chars,
                dialogue=dialogue,
                actions=actions,
                camera=CameraSpec(
                    shot=beat.shot,  # type: ignore[arg-type]
                    zoomStart=1.0,
                    zoomEnd=1.09 if idx % 2 == 0 else 1.04,
                    panXStart=-0.03 if idx % 2 == 1 else 0.0,
                    panXEnd=0.03 if idx % 2 == 1 else 0.0,
                ),
                background=BackgroundSpec(
                    theme=biome,
                    timeOfDay=tod,  # type: ignore[arg-type]
                    skyTop=pal["skyTop"],
                    skyBottom=pal["skyBottom"],
                    groundColor=pal["groundColor"],
                    accentColor=pal["accentColor"],
                    weather=weather,  # type: ignore[arg-type]
                ),
                infographics=InfographicsSpec(
                    heading=beat.title,
                    bulletPoints=beat.bullets,
                    chartType="bar" if idx % 2 == 1 else ("cycle" if idx == len(beats) - 1 else "steps"),
                    chartLabels=beat.labels,
                    chartValues=[round(v, 1) for v in beat.values],
                    highlightStat=beat.stat,
                ),
                audio=SceneAudioSpec(
                    musicMood=music_mood,  # type: ignore[arg-type]
                    musicVolume=0.16,
                    sfx=["chime"] if idx == 0 else (["bird"] if biome in ("forest", "garden", "meadow") else ["whoosh"]),
                ),
                transition=transitions[idx % len(transitions)],  # type: ignore[arg-type]
            )
        )
    return scenes


def _scenes_from_ollama(raw: dict[str, Any], chars: list[CharacterDefinition], per_dur: float) -> list[SceneSpec]:
    """Normalise an LLM storyboard into validated SceneSpecs (LLM output is untrusted)."""
    scenes: list[SceneSpec] = []
    name_to_id = {c.name: c.characterId for c in chars}
    for idx, rs in enumerate(raw.get("scenes") or []):
        if not isinstance(rs, dict):
            continue
        loc_raw = str(rs.get("location") or "").lower()
        biome = next((k for k in THEME_PALETTES if k in loc_raw), "")
        if not biome:
            hit = next((k for k, v in BIOMES.items() if any(w in loc_raw for w in v["synonyms"])), "")
            biome = hit if hit in THEME_PALETTES else "meadow"
        pal = THEME_PALETTES[biome]
        dialogue: list[DialogueLine] = []
        for d_i, dl in enumerate(rs.get("dialogue") or []):
            if isinstance(dl, dict) and dl.get("text"):
                speaker = str(dl.get("speakerName") or "")
                target = name_to_id.get(speaker) or chars[d_i % len(chars)].characterId
                dialogue.append(
                    DialogueLine(
                        speakerId=target,
                        speakerName=speaker or next(c.name for c in chars if c.characterId == target),
                        text=str(dl["text"])[:400],
                        emotion=str(dl.get("emotion") or "happy"),
                    )
                )
        scenes.append(
            SceneSpec(
                sceneId=f"scene-{idx + 1:03d}",
                index=idx,
                title=str(rs.get("title") or f"Scene {idx + 1}")[:120],
                duration=max(3.0, min(180.0, float(rs.get("duration") or per_dur))),
                location=biome,
                visualSummary=str(rs.get("visualSummary") or rs.get("narration") or "")[:400],
                narration=str(rs.get("narration") or "")[:900],
                characters=[c.characterId for c in chars[:2]],
                dialogue=dialogue,
                actions=[
                    CharacterAction(characterId=chars[0].characterId, action="walk" if idx % 2 == 0 else "talk", expression="happy", startX=0.22, endX=0.34),
                    CharacterAction(characterId=chars[-1].characterId, action="wave" if idx % 2 == 0 else "idle", expression="curious", startX=0.72, endX=0.68, flipX=True),
                ],
                camera=CameraSpec(
                    shot="zoom-in" if idx % 2 == 0 else "pan-right",
                    zoomStart=1.0,
                    zoomEnd=1.07,
                    panXStart=-0.02 if idx % 2 == 1 else 0.0,
                    panXEnd=0.03 if idx % 2 == 1 else 0.0,
                ),
                background=BackgroundSpec(
                    theme=biome,
                    skyTop=pal["skyTop"],
                    skyBottom=pal["skyBottom"],
                    groundColor=pal["groundColor"],
                    accentColor=pal["accentColor"],
                    weather=pal["weather"],  # type: ignore[arg-type]
                ),
                infographics=InfographicsSpec(
                    heading=str(rs.get("title") or f"Key Point {idx + 1}"),
                    bulletPoints=[str(b)[:120] for b in (rs.get("bulletPoints") or [])[:4]] or [str(rs.get("title") or "Overview")],
                    chartType="bar" if idx % 2 == 1 else "steps",
                    chartLabels=["Stage A", "Stage B", "Stage C"],
                    chartValues=[75.0, 88.0, 95.0],
                ),
                audio=SceneAudioSpec(musicMood="educational" if "explain" in str(raw.get("title", "")).lower() else "cheerful", sfx=["chime"]),
                transition="fade" if idx == 0 else ("wipeleft" if idx % 2 == 1 else "dissolve"),
            )
        )
    return scenes


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_story_plan(
    prompt: str,
    duration: float = 60.0,
    category: str = "2d-cartoon",
    style: str = "2d-cartoon",
    resolution: str = "1280x720",
    aspect_ratio: str = "16:9",
    fps: int = 24,
    quality_profile: str = "balanced",
    engine_id: Optional[str] = None,
    project_id: Optional[str] = None,
    available_engines: Optional[set[str]] = None,
) -> StoryProductionPlan:
    """
    Convert any natural-language prompt and any target duration (no artificial 30 s or 5-scene cap)
    into a validated, prompt-faithful `StoryProductionPlan` ready for storyboard editing and rendering.
    """
    clean_prompt = (prompt or "").strip() or "Create an engaging animated story"
    target_dur = max(4.0, float(duration or 60.0))

    # An explicit duration inside the prompt wins when the caller left the default in place.
    pre = analyse_prompt(clean_prompt, category, style)
    if pre.explicit_duration and abs(target_dur - 60.0) < 0.01:
        target_dur = max(4.0, min(3600.0, pre.explicit_duration))

    # No artificial caps: each story beat needs ~5–8 s to read on screen, and the minimum duration is 4 s,
    # so the scene count is driven by the requested duration alone.
    scene_len = 6.0 if target_dur <= 60 else (10.0 if target_dur <= 150 else 16.0)
    num_scenes = max(1, int(round(target_dur / scene_len)))
    per_scene = round(target_dur / num_scenes, 2)

    chosen_engine = detect_engine_from_intent(category, style, clean_prompt, engine_id)
    if available_engines is not None and chosen_engine not in available_engines:
        chosen_engine = select_best_engine(category, clean_prompt, available_engines, style)

    # Normalise the style so the renderers receive an exact, recognised value.
    effective_style = (style or "").strip().lower()
    if not effective_style or effective_style in ("auto", "default"):
        effective_style = CATEGORY_DEFAULT_STYLE.get((category or "").strip().lower(), "2d-cartoon")
    if (category or "").strip().lower() == "anime":
        effective_style = "anime"
    if (category or "").strip().lower() in ("3d-cartoon", "3d-realistic") and effective_style in ("2d-cartoon", "explainer"):
        effective_style = "3d-stylized" if category == "3d-cartoon" else "3d-realistic"

    pid = project_id or f"proj-{uuid.uuid4().hex[:10]}"
    brief = analyse_prompt(clean_prompt, category, effective_style)
    chars = build_characters(brief, chosen_engine)
    if brief.arc_shape == "scene":
        # A scenic shot is about the place, so the caster must not leave a "lone human figure" placeholder
        # on stage — a drone pass over a mountain range with two people standing in it reads as a bug.
        # (Decided in prompt_analysis so the narrator's phrasing and the cast stay in agreement.)
        chars = []
        brief.creatures = []

    ollama_raw = _try_ollama_generation(clean_prompt, target_dur, category, effective_style, num_scenes)
    notes: list[str] = list(prompt_fidelity_report(brief))

    if ollama_raw and isinstance(ollama_raw.get("scenes"), list) and ollama_raw["scenes"]:
        title = str(ollama_raw.get("title") or brief.title)
        generator_used = str(ollama_raw.get("_model", "ollama"))
        scenes = _scenes_from_ollama(ollama_raw, chars, per_scene)
        if scenes:
            notes.append(f"Storyboard written by local LLM '{generator_used}'.")
        else:
            scenes = build_scenes_from_beats(brief, chars, num_scenes, per_scene, chosen_engine)
            generator_used = "offline-prompt-faithful-planner"
    else:
        title = brief.title
        generator_used = "offline-prompt-faithful-planner"
        scenes = build_scenes_from_beats(brief, chars, num_scenes, per_scene, chosen_engine)

    # Guarantee exact total duration.
    current_sum = sum(s.duration for s in scenes)
    if current_sum > 0 and abs(current_sum - target_dur) > 0.05:
        ratio = target_dur / current_sum
        for s in scenes:
            s.duration = round(max(2.5, s.duration * ratio), 2)
        drift = round(target_dur - sum(s.duration for s in scenes), 2)
        if drift and scenes:
            scenes[-1].duration = round(max(2.5, scenes[-1].duration + drift), 2)

    q_prof = quality_profile if quality_profile in ("low-resource", "balanced", "quality") else "balanced"
    meta = ProjectMeta(
        projectId=pid,
        title=title,
        prompt=clean_prompt,
        category=category,
        engineId=chosen_engine,
        duration=round(sum(s.duration for s in scenes), 2),
        style=effective_style,
        resolution=resolution,
        aspectRatio=aspect_ratio,
        fps=int(fps),
        qualityProfile=q_prof,  # type: ignore[arg-type]
    )

    return StoryProductionPlan(
        project=meta,
        characters=chars,
        scenes=scenes,
        brief=PromptBriefSummary(
            topic=brief.topic,
            subjectPhrase=brief.subject_phrase,
            biome=brief.biome,
            timeOfDay=brief.time_of_day,
            weather=brief.weather,
            tone=brief.tone,
            topicFamily=brief.topic_family,
            arcKind=brief.arc_kind,
            audience=brief.audience,
            isEducational=brief.is_educational,
            characters=[f"{c.species}:{c.name}" for c in brief.creatures],
            keyPhrases=list(brief.key_phrases)[:8],
        ),
        generatorUsed=generator_used,
        notes=[
            f"Generated {len(scenes)} sequential scenes totalling {meta.duration}s via {generator_used}.",
            f"Selected primary engine: {chosen_engine} (category '{category}', style '{effective_style}').",
            *notes,
        ],
    )
