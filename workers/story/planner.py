"""Prompt-to-Story & Scene Breakdown Engine (Ollama Local LLM + Validated Offline Story Engine)."""

from __future__ import annotations

import json
import math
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
    SceneAudioSpec,
    SceneSpec,
    StoryProductionPlan,
    VoiceProfile,
    get_logger,
)

logger = get_logger("workers.story")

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
    "cinematic": "image-to-video",
    "presentation": "explainer-2d",
    "image-to-video": "image-to-video",
    "text-to-video": "cartoon-2d",
    "music-visualization": "explainer-2d",
}

THEME_PALETTES: dict[str, dict[str, str]] = {
    "forest": {"skyTop": "#0F3D3E", "skyBottom": "#6EE7B7", "groundColor": "#14532D", "accentColor": "#34D399", "weather": "sparkles"},
    "garden": {"skyTop": "#0284C7", "skyBottom": "#BAE6FD", "groundColor": "#15803D", "accentColor": "#86EFAC", "weather": "clear"},
    "meadow": {"skyTop": "#0369A1", "skyBottom": "#E0F2FE", "groundColor": "#16A34A", "accentColor": "#FDE047", "weather": "clouds"},
    "classroom": {"skyTop": "#1E293B", "skyBottom": "#334155", "groundColor": "#475569", "accentColor": "#38BDF8", "weather": "grid"},
    "laboratory": {"skyTop": "#0F172A", "skyBottom": "#1E3A8A", "groundColor": "#1E293B", "accentColor": "#22D3EE", "weather": "grid"},
    "city": {"skyTop": "#1E1B4B", "skyBottom": "#6366F1", "groundColor": "#334155", "accentColor": "#F59E0B", "weather": "clear"},
    "space": {"skyTop": "#030712", "skyBottom": "#1E1B4B", "groundColor": "#111827", "accentColor": "#A855F7", "weather": "sparkles"},
    "ocean": {"skyTop": "#082F49", "skyBottom": "#0EA5E9", "groundColor": "#0369A1", "accentColor": "#2DD4BF", "weather": "sparkles"},
    "home": {"skyTop": "#451A03", "skyBottom": "#92400E", "groundColor": "#78350F", "accentColor": "#FBBF24", "weather": "clear"},
}


def select_best_engine(category: str, prompt: str, available_engines: Optional[set[str]] = None) -> str:
    """Intelligently route category + prompt to the best working local engine."""
    cat = (category or "2d-cartoon").strip().lower()
    preferred = CATEGORY_TO_ENGINE.get(cat, "cartoon-2d")
    p_low = (prompt or "").lower()
    if cat in ("educational", "explainer") and ("cartoon" in p_low or "character" in p_low or "boy" in p_low or "cat" in p_low):
        preferred = "cartoon-2d"
    elif cat == "text-to-video" and any(k in p_low for k in ("explain", "how ", "diagram", "chart", "system", "science")):
        preferred = "explainer-2d"

    if available_engines is not None and preferred not in available_engines:
        # Honest hardware/installation-aware fallback to built-in engines
        if preferred in ("anime-ai", "blender-3d"):
            return "cartoon-2d"
        if preferred == "realistic-ai":
            return "image-to-video"
        return "explainer-2d"
    return preferred


def _try_ollama_generation(
    prompt: str,
    duration: float,
    category: str,
    style: str,
    num_scenes: int,
) -> Optional[dict[str, Any]]:
    """Query local Ollama (`http://127.0.0.1:11434`) for structured JSON storyboard if running."""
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
            "bulletPoints:[string], action}). Ensure scene durations sum to total duration."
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
        logger.info("Ollama unavailable or skipped (%s); using built-in deterministic story engine.", exc)
    return None


def _detect_topic_domain(prompt: str, category: str) -> str:
    p = prompt.lower()
    if any(w in p for w in ("plant", "seed", "photosynthesis", "sprout", "flower", "leaf", "grow")):
        return "plants"
    if any(w in p for w in ("digestive", "stomach", "intestine", "nutrient", "digestion", "human body")):
        return "digestion"
    if any(w in p for w in ("cat", "bird", "kitten", "sparrow", "robin", "pet")):
        return "cat_and_bird"
    if any(w in p for w in ("magical forest", "talking animal", "little boy", "forest", "woods", "fox", "owl")):
        return "magical_forest"
    if any(w in p for w in ("solar", "planet", "space", "galaxy", "rocket", "astronaut", "universe")):
        return "space"
    if category in ("educational", "explainer", "presentation", "promotional", "motion-graphics"):
        return "educational_general"
    return "story_general"


def _extract_title(prompt: str, domain: str) -> str:
    titles = {
        "plants": "How Plants Grow: From Tiny Seed to Blooming Life",
        "digestion": "Journey Inside: How the Human Digestive System Works",
        "cat_and_bird": "Whiskers & Wings: The Cat and the Little Bird",
        "magical_forest": "Leo and the Whispering Magical Forest",
        "space": "Voyage Across Our Cosmic Neighborhood",
    }
    if domain in titles:
        return titles[domain]
    cleaned = re.sub(r"^(create|make|generate|build|produce)\s+(a|an)\s+([\d\-]+\s*(second|minute|sec|min)s?\s+)?", "", prompt.strip(), flags=re.I)
    cleaned = re.sub(r"^(cartoon|educational|explainer|anime|3d|video|animation|story)\s+(about|explaining|on|of)?\s*", "", cleaned, flags=re.I)
    words = [w for w in cleaned.split() if w]
    if not words:
        return "Local Studio Original Production"
    title = " ".join(words[:7]).strip(" .!?").title()
    return title or "Local Studio Original Production"


def _build_characters_for_domain(domain: str, prompt: str) -> list[CharacterDefinition]:
    p = prompt.lower()
    if domain == "cat_and_bird":
        return [
            CharacterDefinition(
                characterId="char-milo-cat",
                name="Milo the Cat",
                role="protagonist",
                description="A curious, warm-hearted orange tabby cat with emerald eyes and a blue collar.",
                appearance=CharacterAppearance(
                    species="cat",
                    skinColor="#F97316",
                    hairColor="#C2410C",
                    hairStyle="ears",
                    primaryColor="#EA580C",
                    secondaryColor="#FDBA74",
                    accentColor="#2563EB",
                    eyeColor="#10B981",
                    accessory="bowtie",
                    scale=0.95,
                ),
                voice=VoiceProfile(voiceId="en-us-cat", gender="masculine", pitch=56, rate=160, timbre="warm"),
            ),
            CharacterDefinition(
                characterId="char-pip-bird",
                name="Pip the Little Bird",
                role="deuteragonist",
                description="A cheerful sky-blue songbird with golden wingtips and a lively melody.",
                appearance=CharacterAppearance(
                    species="bird",
                    skinColor="#38BDF8",
                    hairColor="#0284C7",
                    hairStyle="crest",
                    primaryColor="#0EA5E9",
                    secondaryColor="#BAE6FD",
                    accentColor="#FACC15",
                    eyeColor="#0F172A",
                    accessory="none",
                    scale=0.68,
                ),
                voice=VoiceProfile(voiceId="en-us-bird", gender="feminine", pitch=84, rate=178, timbre="bright"),
            ),
        ]

    if domain == "magical_forest":
        return [
            CharacterDefinition(
                characterId="char-leo-boy",
                name="Leo",
                role="protagonist",
                description="An adventurous young boy wearing a cobalt explorer jacket and red backpack.",
                appearance=CharacterAppearance(
                    species="human",
                    skinColor="#F3C6A5",
                    hairColor="#451A03",
                    hairStyle="spiky",
                    primaryColor="#2563EB",
                    secondaryColor="#1E3A8A",
                    accentColor="#EF4444",
                    eyeColor="#1E293B",
                    accessory="backpack",
                    scale=0.92,
                ),
                voice=VoiceProfile(voiceId="en-us-boy", gender="masculine", pitch=70, rate=170, timbre="child"),
            ),
            CharacterDefinition(
                characterId="char-barnaby-owl",
                name="Barnaby Owl",
                role="mentor",
                description="A wise woodland owl wearing brass spectacles who guides forest visitors.",
                appearance=CharacterAppearance(
                    species="owl",
                    skinColor="#92400E",
                    hairColor="#78350F",
                    hairStyle="crest",
                    primaryColor="#B45309",
                    secondaryColor="#FDE68A",
                    accentColor="#F59E0B",
                    eyeColor="#FBBF24",
                    accessory="glasses",
                    scale=0.78,
                ),
                voice=VoiceProfile(voiceId="en-us-wise", gender="masculine", pitch=36, rate=148, timbre="deep"),
            ),
            CharacterDefinition(
                characterId="char-clover-rabbit",
                name="Clover the Rabbit",
                role="companion",
                description="A joyful white-and-lavender forest rabbit with long expressive ears.",
                appearance=CharacterAppearance(
                    species="rabbit",
                    skinColor="#F8FAFC",
                    hairColor="#E2E8F0",
                    hairStyle="ears",
                    primaryColor="#8B5CF6",
                    secondaryColor="#DDD6FE",
                    accentColor="#EC4899",
                    eyeColor="#4C1D95",
                    accessory="scarf",
                    scale=0.76,
                ),
                voice=VoiceProfile(voiceId="en-us-girl", gender="feminine", pitch=78, rate=174, timbre="bright"),
            ),
        ]

    if domain in ("plants", "digestion", "educational_general"):
        return [
            CharacterDefinition(
                characterId="char-maya-host",
                name="Dr. Maya",
                role="educator",
                description="An enthusiastic science communicator in a teal studio blazer with smart glasses.",
                appearance=CharacterAppearance(
                    species="human",
                    skinColor="#E8B490",
                    hairColor="#1E1B4B",
                    hairStyle="bun",
                    primaryColor="#0D9488",
                    secondaryColor="#115E59",
                    accentColor="#F59E0B",
                    eyeColor="#0F172A",
                    accessory="glasses",
                    scale=1.0,
                ),
                voice=VoiceProfile(voiceId="en-gb-presenter", gender="feminine", pitch=56, rate=164, timbre="crisp"),
            ),
            CharacterDefinition(
                characterId="char-sprout-buddy",
                name="Sammy",
                role="curious-learner",
                description="A curious young student asking great questions along the journey.",
                appearance=CharacterAppearance(
                    species="human",
                    skinColor="#F5CBA7",
                    hairColor="#7C2D12",
                    hairStyle="curly",
                    primaryColor="#4F46E5",
                    secondaryColor="#312E81",
                    accentColor="#22C55E",
                    eyeColor="#1F2937",
                    accessory="hat",
                    scale=0.88,
                ),
                voice=VoiceProfile(voiceId="en-us-boy", gender="masculine", pitch=68, rate=170, timbre="child"),
            ),
        ]

    # General story characters extracted from prompt keywords
    has_dog = "dog" in p or "puppy" in p
    return [
        CharacterDefinition(
            characterId="char-alex",
            name="Alex",
            role="protagonist",
            description="A resourceful protagonist with expressive eyes and a vibrant jacket.",
            appearance=CharacterAppearance(
                species="human",
                skinColor="#F1C29B",
                hairColor="#292524",
                hairStyle="short",
                primaryColor="#3B82F6",
                secondaryColor="#1D4ED8",
                accentColor="#F97316",
                accessory="scarf",
                scale=1.0,
            ),
            voice=VoiceProfile(voiceId="en-us-narrator", gender="masculine", pitch=50, rate=164, timbre="warm"),
        ),
        CharacterDefinition(
            characterId="char-companion",
            name="Sunny" if has_dog else "Elena",
            role="companion",
            description="A supportive friend sharing the adventure across every scene.",
            appearance=CharacterAppearance(
                species="dog" if has_dog else "human",
                skinColor="#D97706" if has_dog else "#ECC1A1",
                hairColor="#92400E" if has_dog else "#581C87",
                hairStyle="ears" if has_dog else "long",
                primaryColor="#EC4899",
                secondaryColor="#9D174D",
                accentColor="#38BDF8",
                accessory="bowtie" if has_dog else "headphones",
                scale=0.82 if has_dog else 0.98,
            ),
            voice=VoiceProfile(voiceId="en-us-storyteller", gender="feminine", pitch=60, rate=162, timbre="warm"),
        ),
    ]


def _domain_beats(domain: str, prompt: str, chars: list[CharacterDefinition]) -> list[dict[str, Any]]:
    c0 = chars[0]
    c1 = chars[1] if len(chars) > 1 else chars[0]
    c2 = chars[2] if len(chars) > 2 else c1

    if domain == "plants":
        return [
            {
                "title": "The Sleeping Seed Underground",
                "location": "garden",
                "narration": "Every towering tree and colorful flower begins life as a tiny seed resting beneath warm soil.",
                "dialogue": [
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "How does such a tiny seed know when to wake up?", "emotion": "curious"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Water and warmth unlock the seed coat in a process called germination!", "emotion": "happy"},
                ],
                "bullets": ["Seed Coat Protection", "Water Absorption (Imbibition)", "Embryo Activation"],
                "labels": ["Moisture", "Warmth", "Oxygen"],
                "values": [85, 78, 90],
                "stat": "Stage 1: Germination",
                "action0": "point",
                "action1": "walk",
            },
            {
                "title": "Roots Anchor & Drink Nutrients",
                "location": "meadow",
                "narration": "First, a tiny radicle grows downward to become roots, anchoring the plant and drinking minerals.",
                "dialogue": [
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Roots act like underground straws pulling water and minerals upward.", "emotion": "excited"},
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "And they hold the young sprout steady against the wind!", "emotion": "happy"},
                ],
                "bullets": ["Root Hairs Absorb Water", "Mineral Transport via Xylem", "Strong Soil Anchor"],
                "labels": ["Water Uptake", "Minerals", "Stability"],
                "values": [92, 80, 95],
                "stat": "Stage 2: Root System",
                "action0": "talk",
                "action1": "jump",
            },
            {
                "title": "Reaching Toward the Sunlight",
                "location": "garden",
                "narration": "Next, the green shoot pushes above the earth and unfolds tender leaves toward the bright sun.",
                "dialogue": [
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Look! The stem bends right toward the morning sunshine!", "emotion": "surprised"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "That smart movement toward light is called phototropism.", "emotion": "happy"},
                ],
                "bullets": ["Stem Elongation", "Phototropism Toward Sun", "First True Leaves Unfold"],
                "labels": ["Stem Growth", "Leaf Area", "Light Capture"],
                "values": [74, 86, 94],
                "stat": "Stage 3: Sprouting",
                "action0": "wave",
                "action1": "point",
            },
            {
                "title": "Photosynthesis: Solar Kitchen",
                "location": "forest",
                "narration": "Inside green chlorophyll cells, leaves combine sunlight, water, and carbon dioxide into sweet glucose.",
                "dialogue": [
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Chlorophyll turns sunlight, water, and carbon dioxide into plant food and fresh oxygen!", "emotion": "excited"},
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "So plants feed themselves and help us breathe at the same time!", "emotion": "excited"},
                ],
                "bullets": ["Sunlight + CO2 + Water", "Chlorophyll Energy Conversion", "Glucose Fuel + Oxygen Release"],
                "labels": ["Sunlight", "CO2 Intake", "Oxygen Output"],
                "values": [98, 88, 96],
                "stat": "Stage 4: Photosynthesis",
                "action0": "point",
                "action1": "talk",
            },
            {
                "title": "Blooming Flowers & New Seeds",
                "location": "meadow",
                "narration": "With steady energy, buds blossom into vibrant flowers that pollinators visit, creating new seeds to repeat the cycle.",
                "dialogue": [
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Bees carry pollen from flower to flower, and new seeds form!", "emotion": "happy"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Nature's life cycle continues—one tiny seed inspiring an entire meadow!", "emotion": "happy"},
                ],
                "bullets": ["Flower Bud Formation", "Pollination by Bees & Wind", "New Seeds Ready to Grow"],
                "labels": ["Flowering", "Pollination", "Seed Renewal"],
                "values": [90, 93, 100],
                "stat": "Stage 5: Life Cycle Complete",
                "action0": "wave",
                "action1": "jump",
            },
        ]

    if domain == "digestion":
        return [
            {
                "title": "Mouth & Salivary Enzymes",
                "location": "laboratory",
                "narration": "Digestion starts the very moment you take a bite. Teeth break food down while saliva begins chemical digestion.",
                "dialogue": [
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Amylase enzymes in saliva start turning starches into simple sugars right away.", "emotion": "happy"},
                ],
                "bullets": ["Mechanical Chewing (Mastication)", "Salivary Amylase Enzymes", "Bolus Formation"],
                "labels": ["Mechanical", "Enzymatic", "Hydration"],
                "values": [90, 72, 84],
                "stat": "Step 1: Oral Cavity",
                "action0": "point",
                "action1": "idle",
            },
            {
                "title": "The Esophagus & Peristalsis",
                "location": "laboratory",
                "narration": "Rhythmic muscle waves called peristalsis gently push food down the esophagus into the stomach.",
                "dialogue": [
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Wait—so muscles move food downward even if we stand upside down?", "emotion": "surprised"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Exactly! Peristalsis works like a coordinated wave.", "emotion": "excited"},
                ],
                "bullets": ["Epiglottis Airway Protection", "Peristaltic Muscle Waves", "Lower Esophageal Valve"],
                "labels": ["Wave Speed", "Coordination", "Safety Valve"],
                "values": [82, 95, 92],
                "stat": "Step 2: Esophagus (~8 sec)",
                "action0": "talk",
                "action1": "point",
            },
            {
                "title": "The Stomach's Acid Mixer",
                "location": "classroom",
                "narration": "Inside the muscular stomach, gastric acid and pepsin churn food into nutrient-rich liquid chyme.",
                "dialogue": [
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Hydrochloric acid breaks apart proteins while mucus protects the stomach wall.", "emotion": "determined"},
                ],
                "bullets": ["Gastric Acid (pH 1.5 - 3.5)", "Pepsin Protein Breakdown", "Protective Mucus Lining"],
                "labels": ["Protein Digest", "Mixing Power", "Wall Shield"],
                "values": [91, 94, 98],
                "stat": "Step 3: Gastric Churning",
                "action0": "point",
                "action1": "talk",
            },
            {
                "title": "Small Intestine Nutrient Absorption",
                "location": "laboratory",
                "narration": "Liver bile and pancreatic juices assist the small intestine, where millions of villi absorb nutrients into the bloodstream.",
                "dialogue": [
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Millions of tiny villi create huge surface area to absorb energy for every cell!", "emotion": "excited"},
                ],
                "bullets": ["Liver Bile Emulsifies Fats", "Pancreatic Enzymes", "Villi Bloodstream Absorption"],
                "labels": ["Carbs", "Proteins", "Lipids & Vitamins"],
                "values": [96, 94, 90],
                "stat": "Step 4: 90% Nutrient Uptake",
                "action0": "wave",
                "action1": "jump",
            },
            {
                "title": "Large Intestine Water Recovery & Microbiome",
                "location": "classroom",
                "narration": "Finally, the large intestine reclaims water and electrolytes while helpful gut bacteria produce essential vitamins.",
                "dialogue": [
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Water returns to keep your body hydrated, completing an amazing biological journey!", "emotion": "happy"},
                ],
                "bullets": ["Water & Electrolyte Recovery", "Beneficial Gut Microbiome", "Clean Energy For Your Day"],
                "labels": ["Hydration", "Microbiome", "Efficiency"],
                "values": [95, 89, 97],
                "stat": "Step 5: Complete Balance",
                "action0": "wave",
                "action1": "jump",
            },
        ]

    if domain == "cat_and_bird":
        return [
            {
                "title": "A Sunny Morning in the Garden",
                "location": "garden",
                "narration": "One golden morning, Milo the orange cat stretched on the garden fence as a tiny blue songbird fluttered onto a blossom branch.",
                "dialogue": [
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Whoa, what a bright song! Who is singing up in the cherry tree?", "emotion": "curious"},
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Careful! I am Pip! Promise you are only here to listen and not pounce?", "emotion": "surprised"},
                ],
                "bullets": ["Milo Discovers a Melody", "Pip Watches Cautiously"],
                "labels": ["Curiosity", "Trust"],
                "values": [90, 45],
                "stat": "Act 1: First Meeting",
                "action0": "walk",
                "action1": "idle",
            },
            {
                "title": "A Gust of Wind & A Helping Paw",
                "location": "meadow",
                "narration": "Suddenly a strong gust shook the branches, knocking Pip's woven twig nest toward a puddle below.",
                "dialogue": [
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Oh no! My little twig nest slipped into the tall grass!", "emotion": "sad"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Hold on, Pip! I can dash over and lift it safely before it gets wet!", "emotion": "determined"},
                ],
                "bullets": ["Sudden Garden Breeze", "Milo Rescues the Nest"],
                "labels": ["Kindness", "Courage"],
                "values": [95, 92],
                "stat": "Act 2: The Rescue",
                "action0": "run",
                "action1": "jump",
            },
            {
                "title": "Rebuilding Together Under the Sun",
                "location": "garden",
                "narration": "Gentle as a whisper, Milo balanced the nest on a sturdy low bough and gathered soft moss to cushion its rim.",
                "dialogue": [
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Here is soft green moss so your home stays cozy even on windy nights.", "emotion": "happy"},
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Thank you, Milo! You have the gentlest paws in the whole neighborhood!", "emotion": "excited"},
                ],
                "bullets": ["Soft Moss Cushion", "Trust Grows Stronger"],
                "labels": ["Teamwork", "Trust"],
                "values": [96, 94],
                "stat": "Act 3: Building Trust",
                "action0": "point",
                "action1": "wave",
            },
            {
                "title": "Best Friends at Golden Sunset",
                "location": "forest",
                "narration": "From that afternoon onward, Pip sang joyful evening tunes right beside Milo's sunny perch—proving true friendship knows no bounds.",
                "dialogue": [
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Ready for our sunset duet, best friend?", "emotion": "happy"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Purr-fect! Sing away, Pip—every afternoon is brighter with you here!", "emotion": "happy"},
                ],
                "bullets": ["Sunset Garden Duet", "Unlikely Friends Forever"],
                "labels": ["Harmony", "Friendship"],
                "values": [100, 100],
                "stat": "Finale: Friends Forever",
                "action0": "sit",
                "action1": "jump",
            },
        ]

    if domain == "magical_forest":
        return [
            {
                "title": "Beyond the Glowing Moss Gate",
                "location": "forest",
                "narration": "At the edge of Whispering Pines, young Leo stepped past two mossy stones where fireflies shimmered in broad daylight.",
                "dialogue": [
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Whoa! Even the ferns are glowing emerald and gold!", "emotion": "surprised"},
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Welcome, young traveler! Only kind hearts hear the voices of Whispering Woods.", "emotion": "happy"},
                ],
                "bullets": ["Leo Enters Whispering Woods", "Barnaby Owl Greets Him"],
                "labels": ["Wonder", "Magic"],
                "values": [88, 92],
                "stat": "Chapter 1: The Entrance",
                "action0": "walk",
                "action1": "wave",
            },
            {
                "title": "Meeting Clover at Crystal Brook",
                "location": "meadow",
                "narration": "Hopping across glowing stepping-stones, Clover the rabbit invited Leo to listen to the singing stream.",
                "dialogue": [
                    {"speakerId": c2.characterId, "speakerName": c2.name, "text": "Hi Leo! Follow me—the Lantern Tree lost its starlight chime!", "emotion": "excited"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Count me in, Clover! Let us find the chime together!", "emotion": "determined"},
                ],
                "bullets": ["Clover Shares the Quest", "Teamwork Across the Stream"],
                "labels": ["Adventure", "Courage"],
                "values": [91, 95],
                "stat": "Chapter 2: The Quest",
                "action0": "run",
                "action1": "jump",
            },
            {
                "title": "Riddle of the Ancient Canopy",
                "location": "forest",
                "narration": "High in the silver branches, Barnaby spotted the chime tangled in ivy, waiting for brave hands and clever teamwork.",
                "dialogue": [
                    {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Lift the willow vine gently, Leo, while Clover steadies the branch below!", "emotion": "determined"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "Got it! Look how brightly the starlight chime rings now!", "emotion": "excited"},
                ],
                "bullets": ["Untangling the Silver Chime", "Forest Light Restored"],
                "labels": ["Wisdom", "Teamwork"],
                "values": [94, 98],
                "stat": "Chapter 3: Starlight Restored",
                "action0": "jump",
                "action1": "point",
            },
            {
                "title": "Celebration Under the Lantern Tree",
                "location": "forest",
                "narration": "Warm golden sparkles danced across the glade as all the talking woodland friends thanked Leo and promised he was always welcome.",
                "dialogue": [
                    {"speakerId": c2.characterId, "speakerName": c2.name, "text": "You saved our evening festival, Leo! Come visit whenever you wish!", "emotion": "happy"},
                    {"speakerId": c0.characterId, "speakerName": c0.name, "text": "This was the best adventure ever—see you soon, my forest friends!", "emotion": "happy"},
                ],
                "bullets": ["Lantern Tree Shines Bright", "Lifelong Woodland Friends"],
                "labels": ["Joy", "Friendship"],
                "values": [100, 100],
                "stat": "Finale: Woodland Harmony",
                "action0": "wave",
                "action1": "jump",
            },
        ]

    # General educational or story arc derived directly from user's prompt words
    topic_clean = _extract_title(prompt, domain)
    keywords = [w.capitalize() for w in re.findall(r"[a-zA-Z]{4,}", prompt) if w.lower() not in {"create", "video", "minute", "second", "about", "explain", "explaining", "cartoon", "with", "that", "from"}][:6]
    while len(keywords) < 4:
        keywords.append(["Discovery", "Foundation", "Transformation", "Mastery"][len(keywords)])

    return [
        {
            "title": f"Introduction to {topic_clean}",
            "location": "classroom" if domain == "educational_general" else "meadow",
            "narration": f"Welcome to {topic_clean}. Let us explore the big picture and see why {keywords[0].lower()} matters right from the start.",
            "dialogue": [
                {"speakerId": c0.characterId, "speakerName": c0.name, "text": f"Today we are diving into {topic_clean} step by step!", "emotion": "excited"},
                {"speakerId": c1.characterId, "speakerName": c1.name, "text": f"Awesome! Let us see how {keywords[0].lower()} begins everything.", "emotion": "curious"},
            ],
            "bullets": [f"Core Focus: {keywords[0]}", "Clear Real-World Context", "Step-by-Step Foundation"],
            "labels": [keywords[0], keywords[1], "Impact"],
            "values": [82, 76, 90],
            "stat": "Part 1: Overview",
            "action0": "wave",
            "action1": "walk",
        },
        {
            "title": f"How {keywords[1]} Drives Momentum",
            "location": "laboratory" if domain == "educational_general" else "forest",
            "narration": f"Once the foundation is in place, {keywords[1].lower()} connects every element into an active, dynamic process.",
            "dialogue": [
                {"speakerId": c0.characterId, "speakerName": c0.name, "text": f"Notice how {keywords[1].lower()} builds directly on what came before.", "emotion": "happy"},
            ],
            "bullets": [f"Mechanism of {keywords[1]}", "Dynamic Interaction", "Measurable Progress"],
            "labels": ["Input", keywords[1], "Output"],
            "values": [78, 89, 93],
            "stat": "Part 2: Core Mechanism",
            "action0": "point",
            "action1": "talk",
        },
        {
            "title": f"Breakthrough Moments with {keywords[2]}",
            "location": "city" if domain == "educational_general" else "garden",
            "narration": f"At the heart of the journey, {keywords[2].lower()} transforms simple beginnings into remarkable results.",
            "dialogue": [
                {"speakerId": c1.characterId, "speakerName": c1.name, "text": f"Seeing {keywords[2].lower()} in action makes the whole story click!", "emotion": "surprised"},
                {"speakerId": c0.characterId, "speakerName": c0.name, "text": "And every stage reinforces the next without wasted energy.", "emotion": "determined"},
            ],
            "bullets": [f"Key Catalyst: {keywords[2]}", "System-Wide Synergy", "Reliable Outcomes"],
            "labels": ["Efficiency", keywords[2], "Growth"],
            "values": [88, 94, 96],
            "stat": "Part 3: Transformation",
            "action0": "talk",
            "action1": "jump",
        },
        {
            "title": f"Bringing {topic_clean} Together",
            "location": "meadow",
            "narration": f"Together, {keywords[0].lower()}, {keywords[1].lower()}, and {keywords[2].lower()} complete the story of {topic_clean}.",
            "dialogue": [
                {"speakerId": c0.characterId, "speakerName": c0.name, "text": f"Now you know the complete story behind {topic_clean}!", "emotion": "happy"},
                {"speakerId": c1.characterId, "speakerName": c1.name, "text": "Thanks for watching and exploring along with us!", "emotion": "happy"},
            ],
            "bullets": ["Complete End-to-End Summary", f"Lasting Impact of {keywords[3]}", "Ready to Apply & Share"],
            "labels": ["Clarity", "Retention", "Mastery"],
            "values": [95, 94, 100],
            "stat": "Finale: Key Takeaways",
            "action0": "wave",
            "action1": "wave",
        },
    ]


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
    Convert any natural-language prompt and arbitrary target duration (no artificial 30s or 5-scene cap!)
    into a validated `StoryProductionPlan` ready for storyboard editing and rendering.
    """
    clean_prompt = (prompt or "Create an engaging animated story").strip()
    target_dur = max(4.0, float(duration or 60.0))

    # Calculate realistic scene count without arbitrary 5-scene cap:
    # ~10–14s per scene for <90s, ~15–20s per scene for 2–10 minute videos.
    ideal_scene_len = 10.0 if target_dur <= 45 else (12.0 if target_dur <= 120 else 18.0)
    num_scenes = max(1, int(round(target_dur / ideal_scene_len)))

    chosen_engine = engine_id or select_best_engine(category, clean_prompt, available_engines)
    pid = project_id or f"proj-{uuid.uuid4().hex[:10]}"
    domain = _detect_topic_domain(clean_prompt, category)

    # Attempt local Ollama first
    ollama_raw = _try_ollama_generation(clean_prompt, target_dur, category, style, num_scenes)
    chars = _build_characters_for_domain(domain, clean_prompt)

    if ollama_raw and isinstance(ollama_raw.get("scenes"), list) and len(ollama_raw["scenes"]) > 0:
        title = str(ollama_raw.get("title") or _extract_title(clean_prompt, domain))
        generator_used = str(ollama_raw.get("_model", "ollama"))
        raw_scenes = ollama_raw["scenes"]
        scenes: list[SceneSpec] = []
        per_dur = round(target_dur / len(raw_scenes), 2)
        for idx, rs in enumerate(raw_scenes):
            loc = str(rs.get("location") or "forest").lower()
            pal_key = next((k for k in THEME_PALETTES if k in loc), "forest")
            pal = THEME_PALETTES[pal_key]
            dlg_list: list[DialogueLine] = []
            for d_i, dl in enumerate(rs.get("dialogue") or []):
                if isinstance(dl, dict) and dl.get("text"):
                    target_c = chars[d_i % len(chars)]
                    dlg_list.append(
                        DialogueLine(
                            speakerId=target_c.characterId,
                            speakerName=str(dl.get("speakerName") or target_c.name),
                            text=str(dl.get("text")),
                            emotion=str(dl.get("emotion") or "happy"),
                        )
                    )
            scenes.append(
                SceneSpec(
                    sceneId=f"scene-{idx + 1:03d}",
                    index=idx,
                    title=str(rs.get("title") or f"Scene {idx + 1}"),
                    duration=max(3.0, float(rs.get("duration") or per_dur)),
                    location=pal_key,
                    visualSummary=str(rs.get("visualSummary") or rs.get("narration") or ""),
                    narration=str(rs.get("narration") or ""),
                    characters=[c.characterId for c in chars[:2]],
                    dialogue=dlg_list,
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
                        theme=pal_key,
                        skyTop=pal["skyTop"],
                        skyBottom=pal["skyBottom"],
                        groundColor=pal["groundColor"],
                        accentColor=pal["accentColor"],
                        weather=pal["weather"],  # type: ignore[arg-type]
                    ),
                    infographics=InfographicsSpec(
                        heading=str(rs.get("title") or f"Key Point {idx + 1}"),
                        bulletPoints=[str(b) for b in (rs.get("bulletPoints") or [])[:4]] or [str(rs.get("title") or "Overview")],
                        chartType="bar" if idx % 2 == 1 else "steps",
                        chartLabels=["Stage A", "Stage B", "Stage C"],
                        chartValues=[75.0, 88.0, 95.0],
                    ),
                    audio=SceneAudioSpec(
                        musicMood="educational" if chosen_engine == "explainer-2d" else "magical",
                        sfx=["chime"] if idx == 0 else (["bird"] if pal_key in ("forest", "garden") else []),
                    ),
                    transition="fade" if idx == 0 else ("wipeleft" if idx % 2 == 1 else "dissolve"),
                )
            )
    else:
        title = _extract_title(clean_prompt, domain)
        generator_used = "offline-narrative-planner"
        base_beats = _domain_beats(domain, clean_prompt, chars)
        scenes = []
        per_dur = round(target_dur / num_scenes, 2)
        transitions = ["fade", "dissolve", "wipeleft", "slideleft", "circleopen"]
        shots = ["zoom-in", "pan-right", "medium", "pan-left", "wide"]

        for idx in range(num_scenes):
            beat = base_beats[idx % len(base_beats)]
            cycle_num = idx // len(base_beats)
            beat_title = beat["title"] if cycle_num == 0 else f"{beat['title']} — Deep Dive {cycle_num + 1}"
            loc = beat["location"]
            pal = THEME_PALETTES.get(loc, THEME_PALETTES["forest"])

            narration_text = beat["narration"]
            if cycle_num > 0:
                narration_text = f"Continuing chapter {idx + 1}: {narration_text}"

            dlg_models = [
                DialogueLine(
                    speakerId=d["speakerId"],
                    speakerName=d["speakerName"],
                    text=d["text"],
                    emotion=d.get("emotion", "happy"),
                )
                for d in (beat["dialogue"] if per_dur >= 6.5 else beat["dialogue"][:1])
            ]

            active_char_ids = [chars[0].characterId]
            actions_list = [
                CharacterAction(
                    characterId=chars[0].characterId,
                    action=beat.get("action0", "walk"),
                    expression=dlg_models[0].emotion if dlg_models else "happy",
                    startX=0.18 if beat.get("action0") in ("walk", "run") else 0.28,
                    endX=0.36 if beat.get("action0") in ("walk", "run") else 0.30,
                    y=0.77,
                    flipX=False,
                )
            ]
            if len(chars) > 1:
                partner = chars[1 + (idx % (len(chars) - 1))]
                active_char_ids.append(partner.characterId)
                actions_list.append(
                    CharacterAction(
                        characterId=partner.characterId,
                        action=beat.get("action1", "wave"),
                        expression="excited" if idx % 2 == 0 else "happy",
                        startX=0.78 if beat.get("action1") in ("walk", "run") else 0.70,
                        endX=0.64 if beat.get("action1") in ("walk", "run") else 0.68,
                        y=0.62 if partner.appearance.species in ("bird", "owl") else 0.77,
                        flipX=True,
                    )
                )

            scenes.append(
                SceneSpec(
                    sceneId=f"scene-{idx + 1:03d}",
                    index=idx,
                    title=beat_title,
                    duration=max(3.0, per_dur),
                    location=loc,
                    visualSummary=f"{beat_title} in {loc} featuring {', '.join(c.name for c in chars[:2])}.",
                    narration=narration_text,
                    characters=active_char_ids,
                    dialogue=dlg_models,
                    actions=actions_list,
                    camera=CameraSpec(
                        shot=shots[idx % len(shots)],  # type: ignore[arg-type]
                        zoomStart=1.0,
                        zoomEnd=1.08 if idx % 2 == 0 else 1.03,
                        panXStart=-0.03 if idx % 2 == 1 else 0.0,
                        panXEnd=0.03 if idx % 2 == 1 else 0.0,
                    ),
                    background=BackgroundSpec(
                        theme=loc,
                        timeOfDay="sunset" if idx == num_scenes - 1 and domain in ("cat_and_bird", "magical_forest") else "day",
                        skyTop="#7C2D12" if (idx == num_scenes - 1 and domain == "cat_and_bird") else pal["skyTop"],
                        skyBottom="#FDBA74" if (idx == num_scenes - 1 and domain == "cat_and_bird") else pal["skyBottom"],
                        groundColor=pal["groundColor"],
                        accentColor=pal["accentColor"],
                        weather=pal["weather"],  # type: ignore[arg-type]
                    ),
                    infographics=InfographicsSpec(
                        heading=beat_title,
                        bulletPoints=list(beat.get("bullets", [])),
                        chartType="bar" if idx % 2 == 1 else ("cycle" if idx == num_scenes - 1 else "steps"),
                        chartLabels=list(beat.get("labels", ["Phase 1", "Phase 2", "Phase 3"])),
                        chartValues=[float(v) for v in beat.get("values", [80, 90, 95])],
                        highlightStat=str(beat.get("stat", f"Scene {idx + 1} of {num_scenes}")),
                    ),
                    audio=SceneAudioSpec(
                        musicMood="educational" if chosen_engine == "explainer-2d" else ("magical" if domain == "magical_forest" else "cheerful"),
                        musicVolume=0.15,
                        sfx=["bird"] if domain in ("cat_and_bird", "magical_forest") and idx % 2 == 0 else ["chime"],
                    ),
                    transition=transitions[idx % len(transitions)],  # type: ignore[arg-type]
                )
            )

    # Normalize exact duration sum so total matches requested duration
    current_sum = sum(s.duration for s in scenes)
    if current_sum > 0 and abs(current_sum - target_dur) > 0.2:
        ratio = target_dur / current_sum
        for s in scenes:
            s.duration = round(max(2.5, s.duration * ratio), 2)

    q_prof = quality_profile if quality_profile in ("low-resource", "balanced", "quality") else "balanced"
    meta = ProjectMeta(
        projectId=pid,
        title=title,
        prompt=clean_prompt,
        category=category,
        engineId=chosen_engine,
        duration=round(sum(s.duration for s in scenes), 2),
        style=style,
        resolution=resolution,
        aspectRatio=aspect_ratio,
        fps=int(fps),
        qualityProfile=q_prof,  # type: ignore[arg-type]
    )

    return StoryProductionPlan(
        project=meta,
        characters=chars,
        scenes=scenes,
        generatorUsed=generator_used,
        notes=[
            f"Generated {len(scenes)} sequential scenes totaling {meta.duration}s via {generator_used}.",
            f"Selected primary engine: {chosen_engine}.",
        ],
    )
