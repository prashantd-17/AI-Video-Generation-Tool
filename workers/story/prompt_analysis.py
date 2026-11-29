"""
Semantic Prompt Understanding for Local AI Video Studio.

This module is the brain of prompt fidelity: it turns ANY natural-language prompt into a structured,
faithful production brief — title, subject/topic, characters (with species, colours, roles, names),
biome/location, time of day, weather, time-period, audience, narrative arc and per-scene beats.

Design goals
------------
* 100 % offline & deterministic (no LLM required) but expressive: hundreds of vocabulary stems,
  compound-noun detection, plural/singular normalisation and colour adjective binding.
* Never generic: every returned field is derived from the user's own words. When a field genuinely
  cannot be inferred it is left as an explicit, neutral default *and flagged*, so the caller can decide.
* Pure Python (no heavy imports) so the planner stays fast and testable.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Vocabulary tables
# ---------------------------------------------------------------------------

# species -> (display noun, synonyms, default palette colours, default voice timbre)
CREATURES: dict[str, dict[str, Any]] = {
    "human": {"synonyms": ["human", "person", "people", "man", "woman", "boy", "girl", "kid", "child",
                           "kid", "teen", "teenager", "adult", "hero", "heroine", "explorer", "scientist",
                           "teacher", "student", "astronaut", "pirate", "knight", "princess", "prince",
                           "wizard", "witch", "farmer", "chef", "doctor", "engineer", "artist", "athlete",
                           "detective", "pilot", "singer", "dancer", "grandma", "grandpa", "baby",
                           "brother", "sister", "queen", "king", "lighthouse keeper", "keeper",
                           "narrator", "presenter", "host", "coach", "captain", "monk", "ninja",
                           "samurai", "cowboy", "diver", "climber", "ranger", "mayor", "inventor"],
             "colors": [("#3B82F6", "#1E40AF")], "timbre": "warm"},
    "cat": {"synonyms": ["cat", "cats", "kitten", "kittens", "kitty", "tabby", "tomcat"], "colors": [("#F97316", "#C2410C"), ("#94A3B8", "#475569"), ("#1F2937", "#111827"), ("#FDE68A", "#D97706")], "timbre": "warm"},
    "bird": {"synonyms": ["bird", "birds", "sparrow", "robin", "parrot", "songbird", "chick", "chickadee", "hummingbird", "swallow"], "colors": [("#0EA5E9", "#0284C7"), ("#F43F5E", "#BE123C"), ("#FACC15", "#CA8A04")], "timbre": "bright"},
    "dog": {"synonyms": ["dog", "dogs", "puppy", "pup", "puppies", "retriever", "husky", "beagle", "corgi", "poodle"], "colors": [("#D97706", "#92400E"), ("#A16207", "#713F12"), ("#E5E7EB", "#9CA3AF")], "timbre": "warm"},
    "fox": {"synonyms": ["fox", "foxes", "vixen", "cub", "animal", "animals", "creature", "creatures", "critter", "critters", "beast"], "colors": [("#EA580C", "#9A3412"), ("#F97316", "#C2410C")], "timbre": "bright"},
    "rabbit": {"synonyms": ["rabbit", "rabbits", "bunny", "bunnies", "hare", "jackrabbit"], "colors": [("#F8FAFC", "#CBD5E1"), ("#D8B4FE", "#A855F7")], "timbre": "bright"},
    "owl": {"synonyms": ["owl", "owls", "barn owl", "hoot"], "colors": [("#B45309", "#78350F"), ("#E7E5E4", "#A8A29E")], "timbre": "deep"},
    "robot": {"synonyms": ["robot", "robots", "android", "bot", "droid", "machine", "ai", "automaton"], "colors": [("#38BDF8", "#0EA5E9"), ("#94A3B8", "#475569")], "timbre": "crisp"},
    "bear": {"synonyms": ["bear", "bears", "panda", "cub"], "colors": [("#78350F", "#451A03"), ("#F5F5F4", "#A8A29E")], "timbre": "deep"},
    "frog": {"synonyms": ["frog", "frogs", "toad", "tadpole"], "colors": [("#65A30D", "#3F6212")], "timbre": "child"},
    "fish": {"synonyms": ["fish", "fishes", "shark", "whale", "dolphin", "octopus", "crab", "turtle", "seal", "jellyfish"], "colors": [("#22D3EE", "#0E7490"), ("#F59E0B", "#B45309")], "timbre": "child"},
    "dragon": {"synonyms": ["dragon", "dragons", "wyvern", "drake"], "colors": [("#16A34A", "#14532D"), ("#A855F7", "#6B21A8"), ("#DC2626", "#7F1D1D")], "timbre": "deep"},
    "dinosaur": {"synonyms": ["dinosaur", "dinosaurs", "dino", "t-rex", "trex", "raptor", "brontosaurus", "triceratops"], "colors": [("#65A30D", "#365314"), ("#0D9488", "#115E59")], "timbre": "deep"},
    "elephant": {"synonyms": ["elephant", "elephants"], "colors": [("#9CA3AF", "#4B5563")], "timbre": "deep"},
    "lion": {"synonyms": ["lion", "lions", "lioness", "tiger", "leopard", "cheetah", "panther"], "colors": [("#F59E0B", "#B45309"), ("#EA580C", "#9A3412")], "timbre": "deep"},
    "monkey": {"synonyms": ["monkey", "monkeys", "ape", "gorilla", "chimp"], "colors": [("#A16207", "#713F12")], "timbre": "bright"},
    "penguin": {"synonyms": ["penguin", "penguins"], "colors": [("#0F172A", "#1E293B")], "timbre": "child"},
    "unicorn": {"synonyms": ["unicorn", "unicorns", "pegasus", "pony", "horse", "horses", "zebra"], "colors": [("#F9A8D4", "#DB2777"), ("#E9D5FF", "#A855F7")], "timbre": "bright"},
    "insect": {"synonyms": ["bee", "bees", "ant", "ants", "butterfly", "butterflies", "ladybug", "caterpillar",
                            "spider", "dragonfly", "firefly", "cricket", "moth", "worm"], "colors": [("#FACC15", "#CA8A04")], "timbre": "child"},
    "sun": {"synonyms": ["sun", "sunlight", "sunshine", "sol", "day star"], "colors": [("#F59E0B", "#B45309")], "timbre": "bright"},
    "moon": {"synonyms": ["moon", "luna", "moonlight"], "colors": [("#E2E8F0", "#94A3B8")], "timbre": "calm"},
    "star": {"synonyms": ["star", "stars", "comet", "meteor", "constellation", "galaxy", "nebula"], "colors": [("#A5B4FC", "#4F46E5")], "timbre": "calm"},
    "cloud": {"synonyms": ["cloud", "clouds", "storm cloud", "raincloud"], "colors": [("#E2E8F0", "#94A3B8")], "timbre": "calm"},
    "tree": {"synonyms": ["tree", "trees", "oak", "oak tree", "sapling", "seedling", "bamboo", "cactus", "plant", "flower", "rose", "sunflower", "fern", "mushroom"], "colors": [("#16A34A", "#14532D"), ("#22C55E", "#15803D")], "timbre": "warm"},
    "car": {"synonyms": ["car", "cars", "truck", "bus", "train", "bike", "bicycle", "motorcycle", "plane",
                         "airplane", "rocket", "ship", "boat", "submarine", "helicopter"], "colors": [("#EF4444", "#991B1B"), ("#3B82F6", "#1D4ED8")], "timbre": "crisp"},
    "food": {"synonyms": ["pizza", "pasta", "cake", "bread", "cookie", "soup", "ice cream", "chocolate",
                          "apple", "banana", "orange", "carrot", "tomato", "potato", "rice", "noodle"], "colors": [("#FBBF24", "#D97706")], "timbre": "child"},
    "book": {"synonyms": ["book", "books", "library", "diary", "notebook", "newspaper", "letter"], "colors": [("#F59E0B", "#92400E")], "timbre": "warm"},
}

# biome / environment vocabulary -> theme key used by renderers
BIOMES: dict[str, dict[str, Any]] = {
    "forest": {"synonyms": ["forest", "woods", "woodland", "jungle", "rainforest", "grove", "thicket", "pine", "pinewood", "magical forest", "enchanted forest"], "weather": "fireflies", "label": "Enchanted Forest"},
    "garden": {"synonyms": ["garden", "backyard", "flowerbed", "greenhouse", "orchard", "park", "botanical garden", "rose garden"], "weather": "clear", "label": "Garden"},
    "meadow": {"synonyms": ["meadow", "field", "grassland", "prairie", "hill", "hillside", "countryside", "farm", "farmland", "valley", "glade", "plain", "savanna", "savannah"], "weather": "clouds", "label": "Meadow"},
    "city": {"synonyms": ["city", "town", "street", "downtown", "neighborhood", "village", "market", "skyscraper",
                           "traffic", "subway", "cafe", "shop", "office", "schoolyard", "playground"], "weather": "clear", "label": "City"},
    "cyberpunk": {"synonyms": ["cyberpunk", "neon", "future city", "futuristic city", "sci-fi city", "dystopia", "hologram", "megacity"], "weather": "rain", "label": "Neon City"},
    "space": {"synonyms": ["space", "outer space", "galaxy", "cosmos", "universe", "planet", "orbit", "moon",
                            "mars", "saturn", "jupiter", "asteroid", "nebula", "spacecraft", "spaceship", "rocket", "nasa", "solar system"], "weather": "sparkles", "label": "Cosmos"},
    "ocean": {"synonyms": ["ocean", "sea", "underwater", "coral reef", "reef", "deep sea", "lagoon", "harbor",
                            "harbour", "lake", "river", "pond", "waterfall", "wave", "waves", "aquarium", "seabed"], "weather": "clear", "label": "Ocean"},
    "beach": {"synonyms": ["beach", "shore", "coast", "seaside", "sand", "island", "tropical", "sunny beach"], "weather": "clear", "label": "Beach"},
    "desert": {"synonyms": ["desert", "dune", "dunes", "sahara", "canyon", "badlands", "arid", "oasis", "mesa"], "weather": "clear", "label": "Desert"},
    "snow": {"synonyms": ["snow", "snowy", "winter", "arctic", "antarctic", "glacier", "ice", "icy", "frozen",
                           "iceberg", "polar", "tundra", "blizzard", "christmas", "north pole"], "weather": "snow", "label": "Snowfields"},
    "mountain": {"synonyms": ["mountain", "mountains", "peak", "ridge", "cliff", "alps", "himalaya", "summit",
                               "highland", "volcano", "canyon"], "weather": "clear", "label": "Mountains"},
    "castle": {"synonyms": ["castle", "palace", "fortress", "kingdom", "throne", "dungeon", "tower", "knight's hall", "royal"], "weather": "sparkles", "label": "Castle"},
    "classroom": {"synonyms": ["classroom", "school", "class", "lecture", "lesson", "blackboard", "chalkboard",
                                "whiteboard", "podium", "lecture hall", "university", "college"], "weather": "grid", "label": "Classroom"},
    "laboratory": {"synonyms": ["laboratory", "lab", "experiment", "microscope", "beaker", "chemistry", "physics",
                                 "biology", "bacteria", "cell", "dna", "atom", "molecule", "anatomy", "body",
                                 "digestive", "stomach", "intestine", "blood", "heart", "brain", "lung",
                                 "immune", "virus", "body system"], "weather": "grid", "label": "Laboratory"},
    "stadium": {"synonyms": ["stadium", "arena", "football", "soccer", "cricket", "basketball", "race track",
                              "racetrack", "athletics", "olympics", "tournament", "match", "track", "gym"], "weather": "clear", "label": "Stadium"},
    "home": {"synonyms": ["home", "house", "kitchen", "bedroom", "living room", "livingroom", "living-room", "indoors",
                           "couch", "sofa", "hearth", "fireplace", "attic", "garage", "apartment", "cozy room"], "weather": "clear", "label": "Home"},
}

TIME_OF_DAY: dict[str, list[str]] = {
    "morning": ["morning", "dawn", "sunrise", "early morning", "breakfast"],
    "day": ["day", "daytime", "noon", "afternoon", "midday", "sunny day", "bright day"],
    "sunset": ["sunset", "dusk", "golden hour", "evening", "twilight", "sundown", "orange sky"],
    "night": ["night", "midnight", "moonlit", "dark", "starry", "late night", "nocturnal", "after dark"],
    "studio": ["studio", "stage", "set", "broadcast", "podcast", "interview", "webinar", "greenscreen", "green screen"],
}

WEATHER: dict[str, list[str]] = {
    "rain": ["rain", "raining", "rainy", "rainstorm", "downpour", "storm", "stormy", "thunder", "drizzle"],
    "snow": ["snow", "snowing", "snowy", "blizzard", "flurries", "snowfall"],
    "fog": ["fog", "foggy", "mist", "misty", "haze", "hazy"],
    "clouds": ["cloud", "clouds", "cloudy", "overcast"],
    "sparkles": ["magic", "magical", "sparkle", "sparkles", "glow", "glowing", "enchanted", "fairy", "miracle"],
    "fireflies": ["firefly", "fireflies", "glowworm", "bioluminescent", "twinkling"],
    "wind": ["wind", "windy", "breeze", "gust", "hurricane", "cyclone"],
}

# Colour adjectives -> hex palettes (primary, secondary). Applied to the nearest detected creature.
COLOR_WORDS: dict[str, tuple[str, str]] = {
    "red": ("#EF4444", "#991B1B"),
    "crimson": ("#DC2626", "#7F1D1D"),
    "scarlet": ("#EF4444", "#B91C1C"),
    "orange": ("#F97316", "#C2410C"),
    "amber": ("#F59E0B", "#B45309"),
    "yellow": ("#FACC15", "#CA8A04"),
    "gold": ("#F5C242", "#B8860B"),
    "golden": ("#F5C242", "#B8860B"),
    "green": ("#22C55E", "#15803D"),
    "emerald": ("#10B981", "#047857"),
    "olive": ("#84CC16", "#4D7C0F"),
    "teal": ("#14B8A6", "#0F766E"),
    "cyan": ("#22D3EE", "#0E7490"),
    "blue": ("#3B82F6", "#1D4ED8"),
    "navy": ("#1E3A8A", "#172554"),
    "indigo": ("#6366F1", "#4338CA"),
    "purple": ("#A855F7", "#6B21A8"),
    "violet": ("#8B5CF6", "#5B21B6"),
    "lavender": ("#C4B5FD", "#8B5CF6"),
    "pink": ("#F472B6", "#BE185D"),
    "magenta": ("#EC4899", "#9D174D"),
    "rose": ("#FB7185", "#BE123C"),
    "white": ("#F8FAFC", "#CBD5E1"),
    "silver": ("#E2E8F0", "#94A3B8"),
    "grey": ("#9CA3AF", "#4B5563"),
    "gray": ("#9CA3AF", "#4B5563"),
    "black": ("#1F2937", "#0B1220"),
    "dark": ("#1F2937", "#0B1220"),
    "brown": ("#A16207", "#713F12"),
    "tan": ("#D2B48C", "#8B6F47"),
    "turquoise": ("#2DD4BF", "#0F766E"),
    "rainbow": ("#F472B6", "#3B82F6"),
}

# Emotional / tonal adjectives derived from prompt -> music mood + lighting
TONES: list[tuple[str, list[str], str]] = [
    ("calm", ["calm", "peaceful", "gentle", "quiet", "serene", "relaxing", "soft", "sleep", "lullaby", "yoga", "meditation"], "calm"),
    ("epic", ["epic", "dramatic", "cinematic", "intense", "battle", "fight", "war", "thrilling", "suspense", "mysterious", "dark"], "cinematic"),
    ("upbeat", ["fun", "funny", "energetic", "exciting", "adventure", "party", "dance", "playful", "silly", "joyful", "happy"], "upbeat"),
    ("magical", ["magic", "magical", "wonder", "fairytale", "fairy tale", "dream", "enchanted", "fantasy", "mythical"], "magical"),
    ("educational", ["explain", "how", "why", "science", "learn", "lesson", "tutorial", "guide", "education", "facts", "step by step"], "educational"),
]

# Topic families used for story arcs (kept intentionally broad; detected from prompt nouns)
TOPIC_FAMILIES: list[tuple[str, list[str], str, str]] = [
    ("natural_process", ["grow", "growth", "photosynthesis", "seed", "germination", "life cycle", "water cycle",
                         "evaporation", "pollination", "metamorphosis", "caterpillar", "tadpole", "sprout",
                         "rain", "erosion", "volcano", "earthquake", "tide", "season"], "nature-documentary", "cycle"),
    ("biology", ["digestive", "digestion", "stomach", "intestine", "blood", "heart", "brain", "neuron", "lung",
                 "kidney", "muscle", "bone", "cell", "dna", "immune", "virus", "bacteria", "vaccine", "organ",
                 "respiratory", "circulatory", "nervous", "skeleton", "hormone"], "anatomy-lesson", "process"),
    ("space_science", ["solar system", "planet", "galaxy", "black hole", "star", "comet", "gravity", "orbit",
                       "astronaut", "rocket", "nasa", "mars", "moon landing", "telescope", "astronomy", "universe"], "space-documentary", "exploration"),
    ("physics_chem", ["physics", "chemistry", "atom", "molecule", "reaction", "gravity", "electricity", "magnet",
                      "energy", "force", "light", "sound", "wave", "temperature", "experiment"], "lab-explainer", "mechanism"),
    ("technology", ["ai", "artificial intelligence", "robot", "computer", "internet", "algorithm", "software",
                    "coding", "programming", "machine learning", "blockchain", "smartphone", "battery", "solar",
                    "renewable", "engine", "satellite", "data"], "tech-explainer", "process"),
    ("history_social", ["history", "ancient", "medieval", "revolution", "civilization", "empire", "pyramid",
                        "egypt", "rome", "greek", "war", "freedom", "migration", "culture", "festival", "tradition"], "history-documentary", "timeline"),
    ("business_marketing", ["product", "brand", "startup", "business", "marketing", "advertise", "advertisement",
                            "promo", "sale", "customer", "app launch", "pitch", "investor", "service", "offer"], "promo-arc", "pitch"),
    ("wellness", ["health", "exercise", "nutrition", "diet", "meditation", "mental health", "sleep", "habit",
                  "fitness", "mindfulness", "stress", "breathing"], "wellness-guide", "practice"),
    ("story_adventure", ["adventure", "journey", "quest", "explore", "discover", "treasure", "mystery", "rescue",
                         "escape", "travel", "expedition", "map", "island", "hidden"], "quest-arc", "journey"),
    ("friendship", ["friend", "friendship", "friends", "befriend", "befriends", "befriended", "teamwork",
                    "kindness", "belong", "bully", "companionship", "make up", "forgive"],
     "relationship-arc", "bond"),
    ("academic_lesson", ["math", "mathematics", "algebra", "geometry", "grammar", "language", "vocabulary",
                         "reading", "writing", "history", "geography", "exam", "study", "homework"], "lesson-plan", "curriculum"),
    ("food_cooking", ["recipe", "cook", "cooking", "bake", "baking", "kitchen", "chef", "dough", "ingredient",
                      "pizza", "cake", "soup"], "how-to", "recipe"),
    ("music_arts", ["music", "song", "melody", "beat", "dance", "paint", "painting", "draw", "art", "poem",
                    "story", "instrument", "guitar", "piano", "sing"], "performance-arc", "rhythm"),
]

ROLE_HINTS: list[tuple[str, list[str], str]] = [
    ("mentor", ["wise", "old", "teacher", "guide", "mentor", "coach", "professor", "elder", "grandma", "grandpa", "master"], "mentor"),
    ("friend", ["friend", "buddy", "companion", "pal", "teammate", "sidekick", "helper"], "companion"),
    ("rival", ["rival", "villain", "enemy", "bully", "thief", "monster", "dragon", "antagonist"], "antagonist"),
    ("learner", ["student", "learner", "child", "kid", "boy", "girl", "beginner", "curious", "newcomer"], "curious-learner"),
]

STOPWORD_SET = {
    "a", "an", "the", "and", "or", "but", "with", "without", "into", "onto", "from", "for", "of", "in", "on",
    "at", "to", "by", "as", "is", "are", "was", "were", "be", "been", "being", "that", "this", "these", "those",
    "create", "make", "generate", "produce", "build", "render", "video", "videos", "clip", "film", "movie",
    "second", "seconds", "minute", "minutes", "min", "mins", "sec", "secs", "long", "about", "explain",
    "explaining", "explains", "explanation", "show", "showing", "tell", "story", "cartoon", "animation",
    "animated", "style", "quality", "high", "using", "use", "please", "want", "need", "can", "should",
    "where", "when", "what", "who", "how", "why", "which", "will", "would", "our", "your", "their", "its",
    "it", "he", "she", "they", "we", "you", "i", "me", "my", "us", "them", "his", "her", "there", "here",
    "then", "than", "also", "so", "very", "really", "just", "some", "any", "all", "one", "two", "three",
    "第", "as", "up", "down", "over", "under", "while", "during", "after", "before", "between", "through",
    "educational", "explainer", "cinematic", "realistic", "3d", "2d", "anime", "funny", "cute", "full",
    "multiple", "several", "different", "various", "including", "based", "like", "who", "whom", "whose",
}


# ---------------------------------------------------------------------------
# Small regex/string helpers
# ---------------------------------------------------------------------------

_DURATION_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:-|\s)?\s*(second|seconds|sec|secs|minute|minutes|min|mins|hour|hours|hr|hrs)\b",
    re.IGNORECASE,
)


def parse_duration_from_prompt(prompt: str) -> Optional[float]:
    """Extract an explicit duration mentioned inside the prompt (e.g. '60-second', '3 minute')."""
    m = _DURATION_RE.search(prompt or "")
    if not m:
        return None
    value = float(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("hour") or unit in ("hr", "hrs"):
        return value * 3600.0
    if unit.startswith("min"):
        return value * 60.0
    return value


def _singular(word: str) -> str:
    w = word.lower()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ses") or w.endswith("xes") or w.endswith("ches") or w.endswith("shes"):
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def title_case(text: str) -> str:
    minor = {"a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "with", "by", "from", "as"}
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    out: list[str] = []
    for i, w in enumerate(words):
        low = w.lower()
        if i not in (0, len(words) - 1) and low in minor:
            out.append(low)
        elif w.isupper() and len(w) > 1:
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class PromptCreature:
    """A character implied by the prompt (explicitly named or clearly referenced)."""

    species: str
    name: str
    role: str
    color_primary: str
    color_secondary: str
    mention_index: int
    adjectives: list[str] = field(default_factory=list)
    descriptor: str = ""
    timbre: str = "warm"

    @property
    def display(self) -> str:
        return self.name


@dataclass
class PromptBrief:
    """The structured, prompt-faithful production brief extracted from free text."""

    raw_prompt: str
    title: str
    topic: str
    subject_phrase: str
    creatures: list[PromptCreature]
    biome: str
    biome_confidence: float
    time_of_day: str
    weather: str
    tone: str
    music_mood: str
    topic_family: str
    arc_kind: str
    audience: str
    keywords: list[str]
    key_phrases: list[str]
    is_educational: bool
    is_comparison: bool
    is_list: bool
    explicit_duration: Optional[float]
    # Optional explicit shape override (e.g. "scene" for scenic prompts, "bond" for two-hander stories).
    arc_shape: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def hero_phrase(self) -> str:
        """A short, natural noun phrase for narration (e.g. 'a shy girl and a fox spirit')."""
        if len(self.creatures) >= 2:
            parts = []
            for c in self.creatures[:2]:
                if c.species == "human":
                    parts.append(f"{c.name}" if c.name else "a traveller")
                else:
                    parts.append(f"a {c.species}" if not c.descriptor else f"a {c.species}")
            return " and ".join(parts)
        if len(self.creatures) == 1:
            return self.creatures[0].name
        words = self.topic.split()
        return " ".join(words[:6]) if words else self.topic


# ---------------------------------------------------------------------------
# Detection helpers
# ---------------------------------------------------------------------------

def _find_all_vocab(text: str, table: dict[str, list[str]]) -> list[tuple[str, int, str]]:
    """Find all vocabulary hits: (key, char_index, matched_word). Longest match wins per position."""
    low = text.lower()
    hits: list[tuple[str, int, str]] = []
    taken: list[tuple[int, int]] = []
    # Sort synonyms by length so multi-word synonyms match before their sub-words
    flat: list[tuple[str, str]] = []
    for key, words in table.items():
        for w in words:
            flat.append((key, w))
    flat.sort(key=lambda kv: -len(kv[1]))
    for key, word in flat:
        for m in re.finditer(r"(?<![a-z])" + re.escape(word) + r"(?:s|es)?(?![a-z])", low):
            span = (m.start(), m.end())
            if any(not (span[1] <= s or span[0] >= e) for s, e in taken):
                continue
            taken.append(span)
            hits.append((key, m.start(), m.group(0)))
    hits.sort(key=lambda h: h[1])
    return hits


def _detect_biome(prompt_low: str) -> tuple[str, float]:
    hits = _find_all_vocab(prompt_low, {k: v["synonyms"] for k, v in BIOMES.items()})
    if not hits:
        return "", 0.0
    # Weight earlier mentions higher: users usually put the setting early.
    scores: dict[str, float] = {}
    for idx, (key, pos, word) in enumerate(hits):
        scores[key] = scores.get(key, 0.0) + (1.6 if pos < len(prompt_low) * 0.45 else 1.0) + len(word) * 0.02
    best = max(scores.items(), key=lambda kv: kv[1])[0]
    total = sum(scores.values()) or 1.0
    return best, min(1.0, scores[best] / total + 0.35)


def _detect_time_of_day(prompt_low: str, biome: str) -> str:
    hits = _find_all_vocab(prompt_low, TIME_OF_DAY)
    if hits:
        return hits[0][0]
    if biome == "space":
        return "night"
    if biome == "classroom" or biome == "laboratory":
        return "studio"
    return "day"


def _detect_weather(prompt_low: str, biome: str) -> str:
    hits = _find_all_vocab(prompt_low, WEATHER)
    if hits:
        key = hits[0][0]
        mapping = {"rain": "rain", "snow": "snow", "fog": "clouds", "clouds": "clouds",
                   "sparkles": "sparkles", "fireflies": "fireflies", "wind": "clouds"}
        return mapping.get(key, "clear")
    if biome:
        # Some biomes are synthetic (inferred from the category, e.g. "studio"), so never assume a table entry.
        return BIOMES.get(biome, {}).get("weather", "clear")
    return "clear"


def _detect_tone(prompt_low: str) -> tuple[str, str]:
    for tone, words, mood in TONES:
        if any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?:s|es|ed|ing)?(?![a-z])", prompt_low) for w in words):
            return tone, mood
    return "balanced", "cheerful"


def _detect_topic_family(prompt_low: str, category: str) -> tuple[str, str, str]:
    best: tuple[str, int, str, str] = ("general", 0, "general-arc", "overview")
    for family, words, arc, kind in TOPIC_FAMILIES:
        score = sum(1 for w in words if re.search(r"(?<![a-z])" + re.escape(w) + r"(?:s|es|ed|ing)?(?![a-z])", prompt_low))
        if score > best[1]:
            best = (family, score, arc, kind)
    if best[0] == "general" and category in ("educational", "explainer", "presentation"):
        return "academic_lesson", 1, "lesson-plan", "curriculum"
    return best[0], best[1], best[2], best[3]


def _detect_audience(prompt_low: str, category: str) -> str:
    if any(w in prompt_low for w in ("kids", "children", "toddler", "preschool", "nursery", "baby", "5 year", "6 year", "7 year")):
        return "children"
    if any(w in prompt_low for w in ("teen", "teenager", "high school", "student")):
        return "teens"
    if any(w in prompt_low for w in ("expert", "professional", "engineer", "developer", "scientist", "medical", "doctor")):
        return "professionals"
    if category in ("educational", "explainer", "presentation"):
        return "general-learners"
    return "general"


def _extract_keywords(prompt: str, limit: int = 12) -> list[str]:
    tokens = re.findall(r"[A-Za-z][A-Za-z'\-]+", prompt or "")
    out: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        low = tok.lower()
        if len(low) < 3 or low in STOPWORD_SET:
            continue
        if low in seen:
            continue
        seen.add(low)
        out.append(tok)
        if len(out) >= limit:
            break
    return out


def _extract_key_phrases(prompt: str, limit: int = 8) -> list[str]:
    """Extract meaningful 2–4 word noun phrases (bounded by stopwords & punctuation)."""
    text = re.sub(r"[\.\!\?\;\:\n\r]+", " | ", prompt or "")
    chunks = [c.strip() for c in text.split("|") if c.strip()]
    phrases: list[str] = []
    for chunk in chunks:
        words = re.findall(r"[A-Za-z][A-Za-z'\-]*", chunk)
        cur: list[str] = []
        for w in words + ["|"]:
            if w == "|" or w.lower() in STOPWORD_SET:
                if len(cur) >= 2:
                    phrases.append(" ".join(cur))
                    cur = []
                elif len(cur) == 1:
                    cur = []
                continue
            cur.append(w)
        if len(phrases) >= limit:
            break
    # De-duplicate while preserving order
    seen: set[str] = set()
    uniq: list[str] = []
    for p in phrases:
        k = p.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq[:limit]


_CAPITAL_NAME_RE = re.compile(r"(?<![.!?]\s)(?<![A-Za-z])[A-Z][a-z]{2,15}\b")


def _extract_proper_names(prompt: str) -> list[tuple[str, int]]:
    """Find likely character names: capitalised words that are not sentence-initial stopwords."""
    names: list[tuple[str, int]] = []
    for m in _CAPITAL_NAME_RE.finditer(prompt):
        word = m.group(0)
        low = word.lower()
        if low in STOPWORD_SET or low in ("the", "create", "make", "video", "explain"):
            continue
        # Skip if it's a known vocabulary word used generically (e.g., "Forest")
        is_vocab = any(
            re.fullmatch(re.escape(w), low)
            for tbl in CREATURES.values()
            for w in tbl["synonyms"]
        ) or any(re.fullmatch(re.escape(w), low) for tbl in BIOMES.values() for w in tbl["synonyms"])
        if is_vocab:
            continue
        names.append((word, m.start()))
    return names[:4]


def _nearest_color(prompt_low: str, position: int, window: int = 22) -> Optional[tuple[str, str]]:
    """Return the colour palette nearest (before, else after) a creature mention."""
    best: Optional[tuple[int, tuple[str, str]]] = None
    for word, pal in COLOR_WORDS.items():
        for m in re.finditer(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", prompt_low):
            dist = position - m.start()
            if -window <= dist <= window:
                # Colour usually precedes the noun ("a *blue* bird")
                weight = abs(dist) - (10 if dist > 0 else 0)
                if best is None or weight < best[0]:
                    best = (weight, pal)
    return best[1] if best else None


def _cream_species_from_mentions(prompt: str, prompt_low: str) -> list[PromptCreature]:
    """Build characters from the creatures explicitly mentioned in the prompt."""
    hits = _find_all_vocab(prompt_low, {k: v["synonyms"] for k, v in CREATURES.items()})
    if not hits:
        return []

    props = _extract_proper_names(prompt)
    creatures: list[PromptCreature] = []
    used_species: list[str] = []

    for key, pos, word in hits:
        if key == "human" and word.lower() in ("friend", "family", "people", "villager"):
            continue
        if key in used_species and len(creatures) >= 1:
            # Allow a second individual of the same species only if the prompt implies plurality
            if not re.search(r"(two|three|a pair of|friends|group|team|both)\b", prompt_low):
                continue
        pal = _nearest_color(prompt_low, pos) or CREATURES[key]["colors"][len(creatures) % len(CREATURES[key]["colors"])]

        # Name: a proper name close to this mention, else derive a friendly name
        name = ""
        for nm, npos in props:
            if abs(npos - pos) < 55 and nm.lower() not in [c.name.lower() for c in creatures]:
                name = nm
                break
        if not name:
            name = _derive_name(key, word, len(creatures))

        # Adjective descriptors directly preceding the noun (cosy window)
        pre = prompt_low[max(0, pos - 45):pos]
        adjs = [w for w in re.findall(r"[a-z]{3,}", pre) if w in COLOR_WORDS or w in (
            "little", "tiny", "big", "giant", "brave", "shy", "clever", "curious", "wise", "old", "young",
            "happy", "lonely", "magical", "glowing", "friendly", "grumpy", "sleepy", "energetic", "kind",
            "talking", "dancing", "singing", "flying", "lost", "hungry", "scared", "determined", "musical",
        )]
        descriptor = " ".join(adjs[-3:])

        role = "protagonist" if not creatures else "companion"
        for r_name, r_words, r_role in ROLE_HINTS:
            if any(w in prompt_low for w in r_words):
                if r_role == "antagonist" and role == "protagonist":
                    role = "antagonist"
                elif r_role == "mentor" and len(creatures) == 1:
                    role = "mentor"
                elif r_role == "curious-learner" and len(creatures) == 1:
                    role = "curious-learner"
                break

        creatures.append(
            PromptCreature(
                species=key,
                name=name,
                role=role,
                color_primary=pal[0],
                color_secondary=pal[1],
                mention_index=pos,
                adjectives=adjs,
                descriptor=descriptor,
                timbre=CREATURES[key]["timbre"],
            )
        )
        used_species.append(key)
        if len(creatures) >= 3:
            break

    return creatures


_NAME_POOL = {
    "human": ["Aria", "Milo", "Nova", "Leo", "Ivy", "Kai", "Sara", "Theo"],
    "cat": ["Whiskers", "Mittens", "Pepper", "Ginger", "Shadow"],
    "bird": ["Pip", "Chirpy", "Skye", "Wren", "Robin"],
    "dog": ["Buddy", "Biscuit", "Rex", "Ziggy"],
    "fox": ["Rusty", "Ember", "Vixen"],
    "rabbit": ["Clover", "Thumper", "Juniper"],
    "owl": ["Barnaby", "Hoot", "Olive"],
    "robot": ["Bolt", "Circuit", "Gizmo", "Nova-9"],
    "bear": ["Bruno", "Honey", "Misha"],
    "frog": ["Splash", "Ribbit"],
    "fish": ["Bubbles", "Coral", "Finn"],
    "dragon": ["Emberwing", "Spark", "Zephyr"],
    "dinosaur": ["Rex", "Spike", "Tiny"],
    "elephant": ["Ellie", "Tusk"],
    "lion": ["Leo", "Simba"],
    "monkey": ["Momo", "Coco"],
    "penguin": ["Waddles", "Pip"],
    "unicorn": ["Luna", "Star"],
    "insect": ["Buzz", "Dot", "Flutter"],
    "sun": ["Sol", "Sunny"],
    "moon": ["Luna", "Selene"],
    "star": ["Stella", "Twinkle"],
    "cloud": ["Nimbus", "Fluff"],
    "tree": ["Sprout", "Oakley", "Willow"],
    "car": ["Zoom", "Dash"],
    "food": ["Yum", "Crumb"],
    "book": ["Page", "Ink"],
}


def _derive_name(species: str, word: str, index: int) -> str:
    pool = _NAME_POOL.get(species) or _NAME_POOL["human"]
    return pool[index % len(pool)]


_LEAD_NOISE = re.compile(
    r"^(?:please\s+)?(?:create|make|generate|build|produce|render|write|show|design|film|animate|give\s+me)"
    r"\s+(?:me\s+|us\s+)?(?:a\s+|an\s+|the\s+)?",
    re.IGNORECASE,
)
_STYLE_NOISE = re.compile(
    r"^(?:very\s+)?(?:short\s+)?(?:educational\s+|explainer\s+|animated\s+|live[- ]action\s+|"
    r"photorealistic\s+|realistic\s+|cinematic\s+|documentary\s+|anime\s+|manga\s+|3d\s+|2d\s+|"
    r"cartoon\s+|pixar\s*style\s+|hand[- ]drawn\s+|drone\s+shot\s+of\s+|promotional\s+|promo\s+|"
    r"advert\w*\s+|kinetic\s+|motion\s+graphics?\s+|video\s+|film\s+|clip\s+|animation\s+|"
    r"story\s+|tale\s+|documentary\s+about\s+|commercial\s+)",
    re.IGNORECASE,
)
_FORMAT_NOISE = re.compile(
    r"^(?:an?\s+)?(?:(?:short|animated|full-length|feature)\s+)?"
    r"(?:(?:story|tale|journey|adventure|cartoon|video|film|clip|animation|documentary|commercial|"
    r"promo|promotional\s+video|short)(?:\s+(?:story|video|film|clip|animation))?)"
    r"\s+(?:about|of|on|for|featuring|that\s+shows|which\s+shows)\s+",
    re.IGNORECASE,
)
# "short about X", "3D cartoon adventure about X" — leading format/adventure words without a verb glue
_ADVENTURE_NOISE = re.compile(r"^(?:an?\s+)?(?:[a-z0-9'-]+\s+){0,4}about\s+", re.IGNORECASE)
# "<format words> about" is only stripped when every leading word is a format/style noun, so real
# sentences ("a girl about to fly a kite") are never clipped.
_FORMAT_WORD_RE = re.compile(
    r"^(?:short|animated|full-length|feature|3d|2d|cartoon|anime|manga|pixar|cinematic|realistic|"
    r"photorealistic|story|tale|adventure|journey|quest|clip|video|film|movie|animation|documentary|"
    r"commercial|promo|promotional|explainer|educational|fantasy|sci-fi|scifi|kids|childrens?|musical|"
    r"horror|comedy|drama|thriller|romance|nature|drone|of|the|a|an)$",
    re.IGNORECASE,
)
_DURATION_NOISE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:-|\s)?\s*(?:second|seconds|sec|secs|minute|minutes|min|mins)s?\b",
    re.IGNORECASE,
)


def _clean_subject(prompt: str) -> str:
    """Strip leading directives, art-style words, durations and trailing format words from a prompt."""
    text = (prompt or "").strip()
    prev = None
    while prev != text:
        prev = text
        text = _DURATION_NOISE.sub(" ", text)
        text = _LEAD_NOISE.sub("", text)
        text = _STYLE_NOISE.sub("", text)
        adv = _ADVENTURE_NOISE.match(text)
        if adv:
            head = [w for w in text[: adv.end()].lower().replace("about", "").split() if w not in ("a", "an", "the")]
            if head and all(_FORMAT_WORD_RE.match(w) for w in head):
                text = text[adv.end():]
        text = _FORMAT_NOISE.sub("", text)
        text = re.sub(
            r"^(?:explain|explaining|describe|tell me about|teach me about|teach|about|of|on|for|regarding|"
            r"that shows|which shows|showing|featuring)\s+",
            "", text, flags=re.IGNORECASE,
        )
        text = re.sub(r"^\d+(?:\.\d+)?\s*-?\s*(?:second|seconds|sec|secs|minute|minutes|min|mins)?s?\s+",
                      "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\b(?:in\s+)?(?:a\s+)?(?:\d+(?:\.\d+)?\s*-?\s*)?(?:second|seconds|minute|minutes|min|sec)s?\b",
                  " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:in|as)\s+(?:an?\s+)?(?:educational|explainer|cinematic|anime|3d|2d|"
                  r"promotional|motion[- ]graphics?)\s+(?:video|cartoon|animation|short|film|clip)\b",
                  " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:video|cartoon|animation|clip|film|story|short)\s*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(" .,:;!-—")
    if not text:
        text = "an original story"
    return text


def _build_subject_phrase(prompt: str, keywords: list[str], creatures: list[PromptCreature]) -> str:
    """A human-readable noun phrase describing exactly what the video is about (keeps relative clauses)."""
    text = _clean_subject(prompt)
    words = text.split()
    if len(words) > 26:
        text = " ".join(words[:26]).rstrip(",")
    return text


def _fix_article(sentence: str) -> str:
    return re.sub(r"\b([Aa])\s+([aeiouAEIOU])", lambda m: f"{m.group(1)}n {m.group(2)}", sentence)


def _short_problem_title(subject: str) -> str:
    """Title-case the leading clause of a subject, trimmed to a readable length."""
    first_clause = re.split(
        r"(?:,\s|;|\bbut\b|\band then\b|\baimed at\b|\btargeted at\b|"
        r"\bdesigned for\b|\bmeant for\b|\bfor our\b|\bwho\b(?=.{60,}))",
        subject, maxsplit=1,
    )[0]
    words = first_clause.split()
    preps = {"in", "at", "on", "under", "over", "across", "into", "through", "near", "inside", "beside",
             "during", "after", "before", "with", "for", "to", "of", "from", "by", "as", "within"}
    cut = None
    if len(words) > 11:
        # Prefer a natural stopping point before the cap rather than a mid-phrase truncation.
        for idx in range(min(12, len(words)) - 1, 5, -1):
            if words[idx].lower().strip(".,:;!-") in preps:
                cut = idx
                break
        words = words[: (cut if cut else 12)]
    dangling = {"a", "an", "the", "and", "or", "with", "of", "in", "on", "at", "to", "for", "by", "as",
                "from", "into", "across", "over", "under", "through", "till", "until", "then"}
    while words and words[-1].lower().strip(".,:;!-") in dangling:
        words.pop()
    while words and words[0].lower().strip(".,:;!-") in {"and", "or", "with", "of", "in", "on", "at", "to"}:
        words.pop(0)
    return title_case(" ".join(words).strip(" .,:;!-"))


def _build_title(subject: str, brief_hints: dict[str, Any], creatures: list[PromptCreature],
                 topic_family: str, biome: str = "", is_educational: bool = False,
                 named_cast: bool = False) -> str:
    """Compose a title strictly from the prompt's own words (plus a short, family-relevant tail)."""
    core = _short_problem_title(subject) or "An Original Animated Story"

    educational_suffix = {
        "natural_process": "How It Works, Step by Step",
        "biology": "How It Works Inside the Body",
        "space_science": "A Journey Into Deep Space",
        "physics_chem": "The Science Behind It",
        "technology": "How It Really Works",
        "history_social": "A Story From the Past",
        "business_marketing": "What Makes It Different",
        "wellness": "A Practical Everyday Guide",
        "academic_lesson": "A Clear, Simple Lesson",
        "food_cooking": "A Step-by-Step Recipe",
        "music_arts": "A Creative Journey",
    }
    story_suffix = {
        "friendship": "A Story of Friendship",
        "story_adventure": "An Adventure Story",
        "space_science": "A Space Adventure",
    }

    def _overlaps(a: str, b: str) -> bool:
        stop = {"how", "it", "works", "the", "a", "an", "of", "in", "inside", "step", "by", "really",
                "your", "and", "to", "for", "story", "guide", "with"}
        wa = {w for w in re.findall(r"[a-z]+", a.lower()) if w not in stop and len(w) > 2}
        wb = {w for w in re.findall(r"[a-z]+", b.lower()) if w not in stop and len(w) > 2}
        return bool(wa & wb)

    if is_educational:
        suffix = educational_suffix.get(topic_family, "")
        starts_how = bool(re.match(r"^(how|why|what)\b", core, re.IGNORECASE))
        if suffix and not starts_how and not _overlaps(core, suffix) and suffix.lower() not in core.lower():
            return f"{core} — {suffix}"[:118]
        return core[:118]

    if len(creatures) >= 2:
        cast = " & ".join(c.name for c in creatures[:2])
        suffix = story_suffix.get(topic_family, "")
        title = f"{cast}: {core}" if core.lower() not in cast.lower() else cast
        setting = BIOMES.get(biome, {}).get("label", "") if biome else ""
        if setting and len(title.split()) <= 6 and setting.split()[0].lower() not in title.lower():
            title = f"{title} in the {setting}"
        if suffix and suffix.lower() not in title.lower() and len(title.split()) <= 8:
            title = f"{title} — {suffix}"
        return title[:118]

    if len(creatures) == 1:
        if named_cast:
            return f"{core} — Starring {creatures[0].name}"[:118]
        setting = BIOMES.get(biome, {}).get("label", "") if biome else ""
        if setting and setting.split()[0].lower() not in core.lower():
            return f"{core} — A {setting} Story"[:118]
        return core[:118]

    return core[:118]


_NON_SENTIENT = ("vehicle", "food", "object", "tree", "sun", "moon", "star", "cloud", "fish", "insect")


def creatures_hint_from_subject(prompt: str) -> list[PromptCreature]:
    """Last-resort cast: find a profession/role noun (keeper, pilot, diver...) as the protagonist."""
    low = prompt.lower()
    ordered = [k for k in CREATURES if k not in _NON_SENTIENT] + [k for k in _NON_SENTIENT if k in ("tree",)]
    for spec_key in ordered:
        table = CREATURES[spec_key]
        for syn in table["synonyms"]:
            if len(syn) > 3 and re.search(r"(?<![a-z])" + re.escape(syn) + r"(?![a-z])", low):
                pal = table["colors"][0]
                return [PromptCreature(spec_key, _derive_name(spec_key, syn, 0), "protagonist", pal[0], pal[1], 0, [], "", str(table["timbre"]))]
    return []


def analyse_prompt(prompt: str, category: str = "2d-cartoon", style: str = "2d-cartoon") -> PromptBrief:
    """Turn a natural-language prompt into a structured, prompt-faithful production brief."""
    raw = (prompt or "").strip() or "Create an engaging animated story"
    low = raw.lower()
    notes: list[str] = []

    creatures = _cream_species_from_mentions(raw, low)
    biome, biome_conf = _detect_biome(low)
    if not biome:
        # Infer a sensible setting from the category & subject when the prompt has no explicit place.
        if category == "promotional":
            biome = "studio"
        elif category in ("educational", "explainer", "presentation", "motion-graphics"):
            biome = "classroom"
        elif category == "talking-avatar":
            biome = "home"
        elif category in ("3d-cartoon", "3d-realistic"):
            biome = "meadow"
        elif category == "cinematic":
            biome = "mountain"
        elif category == "realistic-ai":
            biome = "ocean"
        elif category == "anime":
            biome = "city"
        else:
            biome = "meadow"
        notes.append(f"No explicit location in the prompt; using '{biome}' implied by category '{category}'.")
        biome_conf = 0.35

    # Topic family & educational intent are needed before casting (they decide the host type).
    family_pre, fscore_pre, arc_pre, arc_kind_pre = _detect_topic_family(low, category)
    _edu_language = bool(re.search(
        r"\b(explain\w*|how|why|learn|lesson|tutorial|guide|facts?|science|educational|education|"
        r"step by step|teach|understand|documentary|infographic)\b",
        low,
    ))
    is_edu_category = category in ("educational", "explainer", "presentation", "promotional", "motion-graphics")
    _edu_families = ("biology", "physics_chem", "space_science", "academic_lesson", "natural_process",
                     "technology", "history_social", "wellness", "food_cooking")
    is_edu_hint = is_edu_category or (_edu_language and family_pre in _edu_families)
    _dialogue_format = bool(re.search(
        r"\b(podcast|interview|webinar|talk show|two hosts?|two-host|co-?host|panel|debate|conversation|dialogue)\b", low
    )) or category == "talking-avatar"
    keywords = _extract_keywords(raw)
    phrases = _extract_key_phrases(raw)
    subject = _build_subject_phrase(raw, keywords, creatures)

    is_comparison = any(w in low for w in ("compare", "comparison", "versus", "vs ", "difference between", "pros and cons"))
    is_educational = is_edu_hint
    # A landscape prompt is about the place: no figure to frame. Judged here because the cast and the
    # scene arc must agree — a scenic shot with a character standing in it, or a character story whose
    # scene arc has nobody in it, are both wrong.
    _scenic_words = ("drone", "timelapse", "time-lapse", "aerial", "landscape", "scenery", "establishing shot",
                     "b-roll", "ambience", "atmosphere", "weather", "storm", "sunrise", "sunset", "waves",
                     "rolling", "sweeping", "panorama", "vista", "open water", "horizon")
    # A named cast, a stated "a fox named Finn", or a speech verb means the story is about someone.
    _casts_actor = bool(_extract_proper_names(raw)) or bool(re.search(
        r"\b(named|called|starring|who|together|friends?|meets?|journey|quest|adventure|learns?|discovers?)\b", low
    )) or bool(re.search(
        r"\b(keeper|man|woman|person|people|child|boy|girl|figure|traveler|traveller|wanderer|explorer|captain|"
        r"pilot|diver|climber|farmer|artist|musician|dancer|soldier|astronaut|surfer|wizard|knight|king|queen)\b", low
    ))
    is_scenic = (
        not is_educational
        and not is_comparison
        and sum(1 for w in _scenic_words if w in low) >= 1
        and not _casts_actor
        and not _dialogue_format
    )

    if not creatures:
        # Cast a prompt-specific subject character so the video is never populated by strangers.
        subject_is_thing = any(
            w in low for w in ("process", "system", "cycle", "mechanism", "storm", "ocean", "wave", "sunrise",
                               "city", "mountain", "product", "brand", "service", "app", "software", "data")
        )
        if _dialogue_format:
            creatures = [
                PromptCreature("human", "Ava", "presenter", "#3B82F6", "#1D4ED8", 0, ["warm"], "warm host", "warm"),
                PromptCreature("human", "Noah", "co-host", "#F97316", "#C2410C", 0, ["energetic"], "energetic co-host", "bright"),
            ]
        elif is_scenic:
            # Let the place carry the shot. A drone pass over empty ocean with a figure standing on the
            # water is the fastest way to make a cinematic render look broken.
            creatures = []
            notes.append("Prompt describes a landscape or scenic shot; no figure is framed.")
        elif subject_is_thing and not (is_edu_category or is_edu_hint):
            creatures = [
                PromptCreature("human", "Aria", "protagonist", "#E2E8F0", "#94A3B8", 0,
                               [], "silhouetted figure", "warm"),
            ]
            notes.append("Prompt describes a scene rather than a character; framing a lone human figure.")
        elif (
            subject_is_thing or is_edu_category or is_edu_hint
            or re.match(r"^(how|why|what|when|where|the\b)", low)
            or family_pre in ("business_marketing", "wellness", "academic_lesson", "history_social")
        ):
            creatures = [
                PromptCreature("human", "Dr. Maya", "educator", "#0D9488", "#115E59", 0, ["curious"], "science host", "crisp"),
            ]
        elif creatures_hint_from_subject(raw):
            creatures = creatures_hint_from_subject(raw)
        else:
            theme_cast = {
                "space": ("robot", "Nova-9"), "ocean": ("fish", "Finn"), "beach": ("bird", "Skye"),
                "snow": ("penguin", "Waddles"), "mountain": ("unicorn", "Luna"), "desert": ("fox", "Ember"),
                "forest": ("fox", "Ember"), "garden": ("rabbit", "Clover"), "city": ("human", "Aria"),
                "cyberpunk": ("robot", "Bolt"), "castle": ("dragon", "Spark"), "stadium": ("human", "Kai"),
                "home": ("cat", "Whiskers"), "classroom": ("human", "Sam"), "laboratory": ("robot", "Circuit"),
                "meadow": ("rabbit", "Clover"),
            }
            sp, nm = theme_cast.get(biome, ("human", "Aria"))
            creatures = [PromptCreature(sp, nm, "protagonist", "#3B82F6", "#1D4ED8", 0, [], "", "warm")]

    # Props and scenery (pizza, kite, tree) are not characters when the prompt names real ones.
    if len(creatures) >= 2:
        sentient = [c for c in creatures if c.species not in _NON_SENTIENT]
        if len(sentient) >= 2 and len(sentient) != len(creatures):
            creatures = sentient
            notes.append("Props in the prompt are treated as scenery, not as extra characters.")

    if _dialogue_format:
        if len(creatures) < 2 or all(c.species in _NON_SENTIENT for c in creatures):
            creatures = [
                PromptCreature("human", "Ava", "presenter", "#0D9488", "#115E59", 0, ["warm"], "warm host", "warm"),
                PromptCreature("human", "Noah", "co-host", "#F97316", "#C2410C", 0, ["energetic"], "energetic co-host", "bright"),
            ]
            notes.append("Dialogue/podcast format detected: cast two human hosts.")

    # Business / promo / wellness / tech explainers should be presented by a person, not a plant or prop.
    _narrator_families = ("business_marketing", "wellness", "technology", "academic_lesson", "history_social")
    _non_sentient = ("tree", "food", "vehicle", "object", "sun", "moon", "star", "cloud")
    if creatures and family_pre in _narrator_families and all(c.species in _non_sentient for c in creatures):
        creatures = [
            PromptCreature("human", "Maya", "presenter", "#0D9488", "#115E59", 0,
                           ["confident"], "presenter", "crisp"),
            PromptCreature("human", "Sam", "co-presenter", "#4F46E5", "#312E81", 0,
                           ["curious"], "co-presenter", "warm"),
        ]
        notes.append("Recast the presentation with a human presenter (the prompt names a product/topic, not a character).")

    time_of_day = _detect_time_of_day(low, biome)
    # Only a weather word actually present in the prompt can force weather; otherwise the biome's natural
    # default is used (so "a fox spirit in a neon city" is not turned into a rainstorm).
    weather = _detect_weather(low, biome)
    tone, mood = _detect_tone(low)
    family, fscore, arc, arc_kind = _detect_topic_family(low, category)
    audience = _detect_audience(low, category)
    subject = _build_subject_phrase(raw, keywords, creatures)
    title = _fix_article(_build_title(
        subject, {}, creatures, family, biome, is_edu_hint,
        named_cast=bool(_extract_proper_names(raw)),
    ))
    if not creatures:
        # Derive a subject-character from the topic when no creature is named at all.
        if any(w in low for w in ("system", "process", "cycle", "mechanism", "how ")):
            notes.append("Prompt is about a process/concept; presenting with an educator host.")
        else:
            notes.append("No explicit character in the prompt; casting a neutral narrator-host.")


    # A scenic prompt (drone shot, timelapse, "storm rolling across the ocean") is about the place and the
    # light, not about a character arc — give it its own visual arc instead of a journey/pitch template.
    if is_scenic:
        # "Low clouds in the valleys" is weather, not a supporting character: scenery nouns must never
        # turn into a cast member with dialogue.
        _scenery = {"cloud", "sun", "moon", "star", "tree"}
        creatures = [c for c in creatures if c.species not in _scenery]

    arc_shape = ""
    _cast_size = len(creatures)
    if is_scenic:
        arc_shape = "scene"
    elif not is_educational and _cast_size >= 2 and not _dialogue_format:
        # Two or more named characters = a character story, whatever topic words happen to be in the prompt.
        # (A robot and a dragon are a cast, not a technology explainer.)
        if family == "friendship" or any(
            w in low for w in ("friend", "befriend", "together", "team", "meet", "meets", "meeting", "bond")
        ):
            arc_shape = "bond"
        else:
            arc_shape = "journey"
    elif not is_educational and family in ("story_adventure", "general") and arc_kind == "overview":
        arc_shape = "journey"
    is_list = bool(re.search(r"\b(\d+)\s+(ways|tips|steps|reasons|ideas|facts|examples|benefits)\b", low))

    return PromptBrief(
        raw_prompt=raw,
        title=title,
        topic=subject,
        subject_phrase=subject,
        creatures=creatures,
        biome=biome,
        biome_confidence=biome_conf,
        time_of_day=time_of_day,
        weather=weather,
        tone=tone,
        music_mood=mood,
        topic_family=family if fscore > 0 else "general",
        arc_kind=arc_kind,
        arc_shape=arc_shape,
        audience=audience,
        keywords=keywords,
        key_phrases=phrases,
        is_educational=is_educational,
        is_comparison=is_comparison,
        is_list=is_list,
        explicit_duration=parse_duration_from_prompt(raw),
        notes=notes,
    )


# ---------------------------------------------------------------------------
# Scene-beat synthesis (prompt-faithful, non-generic)
# ---------------------------------------------------------------------------

@dataclass
class BeatPlan:
    title: str
    location: str
    narration: str
    dialogue: list[dict[str, str]]
    visual_summary: str
    bullets: list[str]
    labels: list[str]
    values: list[float]
    stat: str
    primary_action: str
    secondary_action: str
    time_of_day: str
    weather: str
    shot: str


_ARC_SHAPES: dict[str, list[str]] = {
    "cycle": ["setup", "stage-1", "stage-2", "stage-3", "payoff"],
    "process": ["question", "step-1", "step-2", "step-3", "recap"],
    "exploration": ["launch", "discovery", "challenge", "revelation", "return"],
    "mechanism": ["wonder", "first-principle", "interaction", "result", "takeaway"],
    "timeline": ["before", "catalyst", "change", "aftermath", "legacy"],
    "pitch": ["hook", "problem", "solution", "proof", "call-to-action"],
    "practice": ["why", "how", "habit", "result", "encouragement"],
    "journey": ["departure", "obstacle", "helper", "breakthrough", "arrival"],
    "bond": ["meeting", "misunderstanding", "kindness", "trust", "friendship"],
    "curriculum": ["objective", "concept", "example", "practice", "summary"],
    "recipe": ["ingredients", "prep", "cook", "plate", "taste"],
    "rhythm": ["spark", "build", "expression", "climax", "resolve"],
    "overview": ["intro", "context", "detail", "example", "conclusion"],
    "scene": ["establishing", "movement", "focus", "atmosphere", "release"],
}

# Sentence frames per arc beat. {noun} is always used in object position so any noun phrase reads correctly.
_BEAT_FRAMES: dict[str, list[str]] = {
    "setup": ["Everything begins quietly, and {hero} is right at the centre of it.",
              "This is where the story of {hero} opens, and everything is about to change."],
    "stage-1": ["The first stage is easy to miss, but nothing later works without it.",
                "Watch what happens first — it sets up everything that follows."],
    "stage-2": ["With that in place, everything picks up real momentum.",
                "Now the pieces connect, and the pattern underneath becomes visible."],
    "stage-3": ["This is the stage doing the heavy lifting, and the change is unmistakable.",
                "Here the transformation is fully underway."],
    "payoff": ["By the end, the whole picture has shifted, and it finally makes sense.",
               "Everything comes together, and it finally makes complete sense.",
               "This is the payoff — every earlier step made it possible."],
    "question": ["So what is really happening here? That question drives the whole story.",
                 "It all starts with the simplest possible question."],
    "step-1": ["The first piece of the answer sits right in front of us.",
               "Start with the part that everything else depends on."],
    "step-2": ["Next, the pieces connect into something bigger.",
               "Follow the connection, and the mechanism starts to make sense."],
    "step-3": ["Here is the detail that surprises almost everyone.",
               "And this is where the real answer becomes clear."],
    "recap": ["Put the pieces back together, and the whole idea finally clicks.",
              "Seen end to end, this is far simpler than it first looked."],
    "launch": ["{hero} sets out, and a much larger world opens up.",
               "The journey starts, and nothing looks the same from here."],
    "discovery": ["Then comes the discovery — it was never what it first seemed.",
                  "What {hero} finds changes the direction of everything."],
    "challenge": ["The difficult moment arrives, and it matters more than expected.",
                  "This is where {hero} has to decide what to do next."],
    "revelation": ["Suddenly the answer is clear, and it was there the whole time.",
                   "One detail flips the entire situation."],
    "return": ["Coming back with that understanding changes everything for {hero}.",
               "The way home looks different now."],
    "wonder": ["Look closer, and the whole scene becomes fascinating.",
               "The more you notice, the more there is to notice."],
    "first-principle": ["Strip it back to first principles and it becomes easy to follow.",
                        "Start from the simplest rule and build outward."],
    "interaction": ["Follow one piece into the next, and the pattern appears.",
                    "Nothing here works alone — everything connects."],
    "result": ["Here is the outcome, and it is measurable and real.",
               "The result shows up clearly, in everyday life."],
    "takeaway": ["The takeaway is simple, and it ties everything together.",
                 "One idea is worth carrying away from all of this."],
    "before": ["Before any of this happened, the world already had its own rhythm.",
               "This is what things looked like before the change."],
    "catalyst": ["Then a turning point arrives, and everything shifts.",
                 "One moment sets the entire change in motion."],
    "change": ["From that moment on, nothing stays where it was.",
               "The transformation moves from possibility to fact."],
    "aftermath": ["Look at what remains afterwards, and the story is written there.",
                  "The consequences are quieter than the change itself."],
    "legacy": ["What lasts is carried forward long after the moment has passed.",
               "Some changes outlive the moment that created them."],
    "hook": ["Start with the one detail that makes this impossible to ignore.",
             "Here is the thing that grabs attention immediately."],
    "problem": ["The problem is real, and it shows up where it hurts most.",
                "This is the friction worth solving."],
    "solution": ["Here is the fix, explained in one clear step.",
                 "A clean answer, without the noise."],
    "proof": ["The proof is right here, doing exactly what it promises.",
              "Evidence beats adjectives every single time."],
    "call-to-action": ["That is the invitation, and it starts right now.",
                       "One small next step is all it takes."],
    "why": ["It matters because it touches everyday life more than it seems.",
            "Here is why this is worth your attention."],
    "how": ["Start small, and do the first step properly.",
            "The method is simpler than it looks."],
    "habit": ["Repeat it until it becomes second nature.",
              "Consistency is the real mechanism here."],
    "encouragement": ["Keep going — it gets easier every single time.",
                      "Progress is quieter than perfection."],
    "departure": ["The journey begins, and the first landmark appears on the way.",
                  "The road out is longer than it looked on the map."],
    "obstacle": ["An obstacle appears, and it is harder than expected.",
                 "This is where the plan meets reality."],
    "helper": ["Help arrives from an unexpected direction.",
               "Unexpected help changes the odds completely."],
    "breakthrough": ["Then comes the breakthrough, and it was worth the wait.",
                     "Everything that did not work makes this moment possible."],
    "arrival": ["They arrive at last, and it is worth every step.",
                "The goal is finally within reach."],
    "meeting": ["{lead} and {partner} meet for the first time, and everything grows from there.",
                "The first meeting is cautious, and everything grows from there.",
                "Two worlds notice each other for the first time."],
    "misunderstanding": ["A small misunderstanding turns an easy moment into a problem.",
                         "One wrong assumption changes the mood completely."],
    "kindness": ["One small act of kindness changes the whole equation.",
                 "A gentle gesture speaks louder than any explanation."],
    "trust": ["Slowly, trust builds where there was none.",
              "Confidence returns one small moment at a time."],
    "friendship": ["What grows from all of this is something neither of them expected.",
                   "By the end, they are simply friends."],
    "objective": ["First, the goal is stated clearly: this is what success looks like.",
                  "Set the target before taking a single step."],
    "concept": ["Here is the core idea, in plain language.",
                "One concept makes the rest of this easy to follow."],
    "example": ["Let's try it with a concrete example.",
                "An example makes the abstract suddenly obvious."],
    "practice": ["Now it is your turn to try it.",
                 "Practice turns understanding into skill."],
    "summary": ["Quick recap, and the essentials are all here.",
                "Three ideas, and the whole subject fits together."],
    "ingredients": ["Gather everything first — the quality starts here.",
                    "Preparation decides most of the outcome."],
    "prep": ["Prep comes next, and this is where the flavour starts.",
             "A few careful minutes here save a lot later."],
    "cook": ["Into the pan it goes, and the kitchen fills with warmth.",
             "Heat, patience, and a little attention do the rest."],
    "plate": ["Plating time — it finally looks the way it tastes.",
              "Presentation is the last step, not the first."],
    "taste": ["One taste, and it proves it was worth the effort.",
              "The finish is simple and satisfying."],
    "spark": ["The first spark arrives, and it is small but unmistakable.",
              "Every performance begins with one honest moment."],
    "build": ["Layer by layer, it builds toward something bigger.",
              "Each part adds pressure, texture, and shape."],
    "expression": ["This is where technique becomes expression.",
                   "Now it is about feeling, not just execution."],
    "climax": ["The climax arrives, and everything is on the line.",
               "All the built-up energy releases at once."],
    "resolve": ["Then it resolves, and it lands exactly right.",
                "The ending is earned, not forced."],
    "intro": ["Start here — this is the doorway into the whole subject.",
              "A quick orientation before the details."],
    "context": ["A little context first, because nothing makes sense without it.",
                "Background turns confusing details into an obvious pattern."],
    "detail": ["Zooming in shows why this behaves the way it does.",
               "The detail is where the real answer lives."],
    "conclusion": ["To close, this is the piece worth remembering.",
                   "One idea to take away from everything above."],
    "establishing": ["The scene opens wide, and the whole landscape announces itself.",
                     "First impressions carry the entire mood of this place."],
    "movement": ["Then everything starts to move, slowly at first and then all at once.",
                 "Nothing here sits still — the whole frame is in motion."],
    "focus": ["Look closer, and one detail carries the entire mood.",
              "The camera settles, and suddenly the small things matter most."],
    "atmosphere": ["Light and weather do the rest of the storytelling here.",
                   "The air itself feels like part of the scene."],
    "release": ["And then it lets go, leaving only the afterglow.",
                "The moment passes, and what remains is the feeling of it."],
}

_PLACEHOLDER_NOUNS = {
    "story", "video", "cartoon", "animation", "clip", "film", "short", "shy", "lonely", "brave", "little",
    "tiny", "giant", "drone", "shot", "adventure", "journey",
}

_DEEP_CLAUSES = (
    "This is the part most people skip past.",
    "Every detail here earns its place.",
    "Watch how the pieces line up.",
    "Nothing here happens by accident.",
)

_EDU_GENERIC = (
    "Everything here starts with one simple rule.",
    "Follow that rule and the next step becomes obvious.",
    "This is the part that ties the whole idea together.",
    "Once you see it this way, it is hard to unsee it.",
    "Here is where the separate pieces finally click together.",
    "The detail matters more than the headline.",
)

_DEEP_TEMPLATES = (
    "Look closer at {noun} — this is where it gets interesting.",
    "There is more to {noun} than first appears.",
    "Zoom in on {noun}, and the whole picture sharpens.",
    "This part of {noun} is easy to overlook, and it matters most.",
)


def _beat_label(shape_key: str) -> str:
    return shape_key.split("-deep")[0].replace("-", " ").title()


def _arc_shapes_for(kind: str, family: str, want: int, is_educational: bool = True,
                    shape_override: str = "") -> list[str]:
    """
    Expand an arc to exactly `want` beats.

    * Fewer beats than the arc -> sample the arc evenly (both ends preserved).
    * More beats than the arc -> keep the arc's order and closing beat, distributing the extra
      "-deepN" beats as evenly as possible *between* the original beats.
    """
    if shape_override and shape_override in _ARC_SHAPES:
        kind = shape_override
    elif kind == "overview" and not is_educational:
        kind = "bond" if family == "friendship" else "journey"
    base = _ARC_SHAPES.get(kind) or _ARC_SHAPES["overview"]
    if family == "friendship" and kind not in ("bond", "scene") and want >= 3:
        base = _ARC_SHAPES["bond"]

    if want <= len(base):
        if want == 1:
            return [base[0]]
        idxs = [round(i * (len(base) - 1) / (want - 1)) for i in range(want)]
        return [base[i] for i in idxs]

    extras = want - len(base)
    slots = len(base) - 1  # the closing beat never gets extra beats after it
    per_slot = [0] * len(base)
    for k in range(extras):
        per_slot[k % slots] += 1

    out: list[str] = []
    for j, key in enumerate(base):
        out.append(key)
        for d in range(per_slot[j]):
            out.append(f"{key}-deep{d + 1}")
    return out[:want]


_BIO_PHRASES = [
    "human digestive system", "digestive system", "nervous system", "circulatory system", "respiratory system",
    "immune system", "solar system", "water cycle", "life cycle", "carbon cycle", "food chain", "black hole",
    "photosynthesis", "climate change", "machine learning", "artificial intelligence", "supply chain",
]

_APPEARANCE_WORDS = {
    "hair", "eyes", "silver", "golden", "blue", "green", "red", "pink", "purple", "black", "white",
    "brave", "shy", "lonely", "little", "tiny", "giant", "young", "old", "wise", "curious", "happy",
}


def _subject_entity(topic: str, brief_biome: str = "") -> str:
    """Extract the single named entity the video is about (e.g. 'the human digestive system')."""
    low = topic.lower()
    for phrase in _BIO_PHRASES:
        if phrase in low:
            # Uncountable concepts take no article: "photosynthesis", not "the photosynthesis".
            return phrase if phrase in _UNCOUNTABLE else f"the {phrase}"
    text = re.sub(r"^\s*(?:how|why|what|when|where)\s+(?:the\s+|a\s+|an\s+)?", "", topic, flags=re.IGNORECASE)
    text = re.sub(r"^(?:the|a|an)\s+", "", text, flags=re.IGNORECASE)
    # Cut relative clauses / prepositional tails.
    text = re.split(r"\s+(?:who|which|that|with|and|in|at|near|during|while|because|aimed)\s+", text, maxsplit=1)[0]
    # Drop a trailing verb ("plants grow" -> "plants") only when the head noun is short.
    words = [w for w in text.split() if w]
    _verbs = {"grow", "grows", "work", "works", "happen", "happens", "erupt", "erupts", "form", "forms",
              "move", "moves", "change", "changes", "spread", "spreads", "start", "starts", "develop",
              "develops", "function", "functions", "behave", "behaves", "look", "looks", "rotate", "rotates"}
    if len(words) > 1 and words[-1].lower() in _verbs:
        words = words[:-1]
    entity = " ".join(words).strip(" ,.:;")
    if not entity or entity.lower() in _APPEARANCE_WORDS or entity.lower() in _PLACEHOLDER_NOUNS:
        entity = re.sub(r"^\s*(?:a|an|the)\s+", "", topic).strip(" ,.:;")[:48] or "the story"
    return entity


def _stage_nouns(topic: str, family: str, key_phrases: list[str], creature_species: list[str] | None = None,
                 hero: str = "") -> list[str]:
    """Concrete, grammar-safe beat nouns derived from the prompt (a single subject entity)."""
    # For character-led stories the subject entity is the lead cast, not a scenery noun.
    entity = (hero.strip() if hero and not _hero_is_noise(hero) else "") or _subject_entity(topic)
    process_families = ("natural_process", "biology", "physics_chem", "technology", "academic_lesson", "food_cooking")
    if family not in process_families:
        return [entity]
    support = _family_support(family, topic)
    stage_words = [f"the {label.lower()} stage" for label in support["labels"]]
    return [entity] + stage_words


_HERO_NOISE = {
    "drone shot", "drone", "aerial", "timelapse", "time-lapse", "establishing shot", "the storm", "storm",
    "rain", "sunset", "sunrise", "ocean", "waves", "b-roll", "ambience", "panorama", "landscape", "scenery",
}


def _hero_is_noise(hero: str) -> bool:
    """True when the extracted hero phrase is really scenery/camera language rather than a character."""
    low = hero.lower().strip()
    return low in _HERO_NOISE or any(w in low for w in ("drone", "timelapse", "aerial", "shot of", "b-roll"))


def _family_support(family: str, topic: str) -> dict[str, list[str]]:
    """Family-specific framing vocabulary used to phrase beats *about the user's own topic*."""
    default = {
        "question": "What happens next?",
        "labels": ["Beginning", "Middle", "End"],
        "verbs": ["begins", "develops", "completes"],
    }
    entity = _as_noun(_subject_entity(topic))
    table = {
        "natural_process": {
            "openers": [
                f"There is a fixed sequence behind {entity}, and every stage matters.",
                "Nothing in nature skips a step, and that is the whole story.",
            ],
            "question": f"What makes {topic} happen at all?",
            "labels": ["Trigger", "Growth", "Result"],
            "verbs": ["activates", "builds", "ripens"],
        },
        "biology": {
            "openers": [f"Here is how {entity} works inside the body.",
                        f"Your body runs {entity} every second, without you noticing."],
            "question": f"How does {topic} actually work inside us?",
            "labels": ["Intake", "Processing", "Delivery"],
            "verbs": ["receives", "processes", "delivers"],
        },
        "space_science": {
            "openers": [f"To make sense of {entity}, start with its scale.",
                        f"{entity[:1].upper() + entity[1:]} cannot be visited, so we study it from a distance."],
            "question": f"What would we see out there in {topic}?",
            "labels": ["Distance", "Scale", "Energy"],
            "verbs": ["launches", "travels", "observes"],
        },
        "physics_chem": {
            "openers": [f"One simple rule explains {entity}, and it holds everywhere.",
                        f"Change one variable, and {entity} changes with it."],
            "question": f"What rule of nature explains {topic}?",
            "labels": ["Cause", "Transfer", "Effect"],
            "verbs": ["applies", "transfers", "measures"],
        },
        "technology": {
            "openers": [f"Under the surface, {entity} is a chain of simple decisions.",
                        f"Strip away the polish, and here is how {entity} actually works."],
            "question": f"What is really happening under the hood of {topic}?",
            "labels": ["Input", "Compute", "Output"],
            "verbs": ["captures", "computes", "delivers"],
        },
        "history_social": {
            "openers": [f"To understand {entity}, start where it began.",
                        f"{entity[:1].upper() + entity[1:]} did not appear by accident, and the reasons still matter."],
            "question": f"What were things like before {topic}?",
            "labels": ["Before", "Turning Point", "After"],
            "verbs": ["recalls", "changes", "remembers"],
        },
        "business_marketing": {
            "question": f"What problem does {topic} solve?",
            "labels": ["Problem", "Solution", "Result"],
            "verbs": ["presents", "proves", "invites"],
        },
        "wellness": {
            "question": f"Why does {topic} matter every day?",
            "labels": ["Why", "Practice", "Payoff"],
            "verbs": ["motivates", "practises", "sustains"],
        },
        "story_adventure": {
            "question": f"What is waiting inside {topic}?",
            "labels": ["Setting Out", "Challenge", "Discovery"],
            "verbs": ["explores", "braves", "finds"],
        },
        "friendship": {
            "question": f"How do they find common ground in {topic}?",
            "labels": ["Meeting", "Trust", "Together"],
            "verbs": ["meets", "trusts", "shares"],
        },
        "academic_lesson": {
            "question": f"What is the key idea behind {topic}?",
            "labels": ["Concept", "Example", "Practice"],
            "verbs": ["defines", "demonstrates", "practises"],
        },
        "food_cooking": {
            "question": f"What goes into making {topic}?",
            "labels": ["Ingredients", "Method", "Taste"],
            "verbs": ["gathers", "cooks", "serves"],
        },
        "music_arts": {
            "question": f"What is the feeling at the heart of {topic}?",
            "labels": ["Spark", "Rhythm", "Expression"],
            "verbs": ["feels", "builds", "performs"],
        },
    }
    return table.get(family, default)


def _sensation_lines(subject: str, family: str, tone: str, key_phrases: list[str], hero: str = "") -> list[str]:
    """
    Prompt-specific narration openers. Each family gets three distinct lines; no line ever starts with the
    full subject phrase (that is what the title card already says) and no two lines repeat each other.
    """
    extra = (key_phrases[0] if key_phrases else "") or subject
    if len(extra.split()) > 7:
        extra = " ".join(extra.split()[:7])
    hero = hero or subject
    short = " ".join(subject.split()[:8])

    if family == "biology":
        lines = [
            "Inside every one of us, it keeps running without ever stopping to rest.",
            f"Right now, {extra} is working quietly in the background of your own body.",
            f"Once you see how {short} fits together, the whole picture suddenly makes sense.",
        ]
    elif family == "space_science":
        lines = [
            "Out beyond our sky, it unfolds on a scale that is hard to imagine.",
            f"From this vantage point, {extra} no longer looks distant — it looks close enough to touch.",
            f"The more precisely we measure {short}, the stranger and more beautiful it becomes.",
        ]
    elif family == "natural_process":
        lines = [
            "It starts almost invisibly, and then it changes everything around it.",
            f"Watch closely: {extra} is happening right now, in slow motion.",
            f"Nothing here is rushed — every stage depends on the one before it.",
        ]
    elif family == "technology":
        lines = [
            "It feels like magic until you see the simple steps underneath.",
            f"Underneath the surface, {extra} is solving one problem at a time.",
            f"Once the pieces click together, {short} becomes easy to explain.",
        ]
    elif family == "history_social":
        lines = [
            "Long before today, it was already changing the world around it.",
            f"Look closely at the details of {extra} and the past starts to speak.",
            f"What we inherit from {short} still shapes the choices we make now.",
        ]
    elif family == "friendship":
        lines = [
            f"It began with something small, and the bond between {hero} grew from there.",
            f"What began as a cautious first meeting slowly turned into something warmer.",
            "Some friendships are built in a single afternoon, without either of them noticing.",
        ]
    elif family == "business_marketing":
        lines = [
            "Every great product begins with a real problem — and this one is easy to name.",
            f"The difference is visible the moment {extra} enters the picture.",
            f"That is what makes {short} worth talking about.",
        ]
    elif family == "wellness":
        lines = [
            "Small, repeated choices are what make it work.",
            f"Start gently with {extra} and let consistency do the rest.",
            "Nothing here is dramatic — and that is exactly why it lasts.",
        ]
    elif tone == "calm":
        lines = [
            "Take a breath, and let it unfold slowly.",
            f"Nothing needs to hurry — everything here moves at its own pace.",
            f"Stay a moment longer and the details of {short} come into focus.",
        ]
    else:
        lines = [
            f"This is the story of {hero}.",
            f"Everything about this world changes once {extra} is in play.",
            f"And by the end, nothing about {short} looks the same.",
        ]

    # Never repeat the same opener twice in one plan.
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        key = re.sub(r"[^a-z ]", "", line.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(line)
    return out


def synthesise_beats(
    brief: PromptBrief,
    scene_count: int,
    character_names: list[str],
    plan_categories: str = "",
    words_per_scene: float = 0.0,
) -> list[BeatPlan]:
    """Build `scene_count` beats that follow the prompt's own arc, topic and characters."""
    family = brief.topic_family
    support = _family_support(family, brief.topic)
    shapes = _arc_shapes_for(brief.arc_kind, family, max(1, scene_count), brief.is_educational,
                             shape_override=brief.arc_shape)
    names = character_names or ["our host"]
    lead = names[0]
    partner = names[1] if len(names) > 1 else ""
    hero = brief.hero_phrase
    # A two-hander hero phrase ("aria and a fox") is plural, so it can only be used in object position.
    player_cast = " and " in hero
    nouns = _stage_nouns(brief.topic, family, brief.key_phrases, [c.species for c in brief.creatures],
                         hero="" if brief.is_educational else hero)
    if brief.is_educational:
        # The explainer host is on screen, but the script is about the topic itself.
        hero = _subject_entity(brief.topic)
    sensations = _sensation_lines(brief.topic, family, brief.tone, brief.key_phrases, hero)
    short_topic = brief.topic.split(",")[0].strip()
    if len(short_topic.split()) > 7:
        short_topic = " ".join(short_topic.split()[:7])

    beats: list[BeatPlan] = []
    used_narration: set[str] = set()
    for i, shape in enumerate(shapes):
        base_shape = shape.split("-deep")[0]
        deep = "-deep" in shape
        cycle = int(shape.split("-deep")[1]) if deep else 0

        main_noun = nouns[i % len(nouns)]
        frame_pool = list(_BEAT_FRAMES.get(base_shape) or ["{noun} carries the next part of the story."])
        if brief.is_educational:
            # Subject-position {hero} breaks agreement for plural entities ("plants is..."), so explainers
            # only use frames that name the entity in object position.
            safe = [f for f in frame_pool if "{hero}" not in f and "{lead}" not in f and "{partner}" not in f]
            frame_pool = safe + [_EDU_GENERIC[i % len(_EDU_GENERIC)]]
        fmt = dict(topic=short_topic, noun=_as_noun(main_noun), hero=hero, lead=lead, partner=partner or lead)

        # Candidate lines in preference order; the first one not already used becomes the narration.
        candidates = [frame_pool[(i + k) % len(frame_pool)] for k in range(len(frame_pool))]
        if deep:
            candidates += [_DEEP_TEMPLATES[i % len(_DEEP_TEMPLATES)]]
        candidates += [f"{c} {_DEEP_CLAUSES[i % len(_DEEP_CLAUSES)]}" for c in candidates[:2]]

        narration = ""
        for cand in candidates:
            rendered = cand.format(**fmt)
            if rendered.strip() not in used_narration:
                narration = rendered
                break
        if not narration:
            narration = f"{candidates[0].format(**fmt)} {_DEEP_CLAUSES[i % len(_DEEP_CLAUSES)]}"
        used_narration.add(narration.strip())
        _place = BIOMES.get(brief.biome, {}).get("label", brief.biome.replace("-", " ").title())
        _place = _place.lower() if _place.lower() in _PLACE_WITH_THE else _place
        _place_prep = "in the" if _place.lower() in _PLACE_WITH_THE else "in"
        _tod = {"morning": "in the early morning", "sunset": "at golden sunset", "night": "under a night sky",
                "studio": "in a studio", "day": "in full daylight"}.get(brief.time_of_day, "")
        # The setting is written into the opening and closing beats, but only when the scene has room for it
        # (the planner trims narration to the scene's spoken-word budget), otherwise it replaces the frame.
        _budget = max(6, int(round(words_per_scene))) if words_per_scene else 14

        def _with_extra(base: str, extra: str) -> str:
            """Append a prompt-specific clause only when the scene has spoken-word room for it."""
            extra = extra.strip()
            if not extra:
                return base
            if len(base.split()) + len(extra.split()) <= _budget:
                return f"{base} {extra}"
            return base

        entity_for_edu = _as_noun(_subject_entity(brief.topic))
        if brief.is_educational and i == 0:
            # Name the actual subject so two explainers never open with the same sentence.
            opener = (support.get("openers") or [f"This is how {entity_for_edu} works."])[0]
            narration = _with_extra(opener, narration) if len(opener.split()) < _budget else opener
        elif not brief.is_educational and i == 0:
            # The opening line always fixes the place, the light and (for stories) who we are following, so a
            # very short video still shows where it is set instead of dropping the setting to fit the budget.
            if brief.arc_shape == "scene":
                opening = f"The scene opens {_place_prep} {_place} {_tod}.".rstrip(".") + "."
            elif player_cast:
                opening = f"{lead} and {partner} begin the story {_place_prep} {_place} {_tod}."
            else:
                opening = f"{lead} steps into the story {_place_prep} {_place} {_tod}."
            narration = _with_extra(opening, narration)
        elif not brief.is_educational and i == len(shapes) - 1:
            closing = f"It ends where it began — {_place_prep} {_place}."
            narration = _with_extra(narration, closing) if len(narration.split()) + len(closing.split()) <= _budget \
                else f"{narration.split('. ')[0]}. {closing}" if narration.count(". ") else closing
        elif not brief.is_educational and brief.arc_shape != "scene" and i == len(shapes) // 2:
            if player_cast:
                narration = _with_extra(narration, f"In the end, this story belongs to {lead} and {partner}.")
            else:
                detail = _usable_key_phrase(brief.key_phrases)
                if detail:
                    narration = _with_extra(narration, f"Everything here comes back to {detail}.")
                elif hero:
                    narration = _with_extra(narration, f"Everything here comes back to {hero}.")


        if brief.is_educational:
            title_core = f"{_beat_label(base_shape)}: {main_noun}"
        else:
            title_core = f"{_beat_label(base_shape)}: {lead}"
            if len(names) > 1 and i % 2 == 1:
                title_core = f"{_beat_label(base_shape)}: {names[1]}"
        if deep:
            title_core = f"{_beat_label(base_shape)} (Part {cycle + 1}): {title_core.split(': ')[-1]}"

        if i == 0:
            visual = f"Opening wide shot of {brief.biome.replace('-', ' ')} at {brief.time_of_day}, introducing {lead}."
        elif i == len(shapes) - 1:
            visual = f"Closing wide shot of {brief.biome.replace('-', ' ')} with {', '.join(names[:2])}."
        else:
            visual = f"Medium shot in {brief.biome.replace('-', ' ')}, focusing on {_as_noun(main_noun)} and {partner or lead}."

        # Dialogue grounded in the prompt's own subject, setting and characters (never a generic aside).
        dialogue: list[dict[str, str]] = []
        noun_phrase = _as_noun(main_noun)
        presenter_mode = brief.topic_family in ("business_marketing", "wellness", "academic_lesson") or (
            brief.is_educational and brief.topic_family not in ("friendship", "story_adventure")
        )
        if i == 0:
            dialogue.append({
                "speaker": lead,
                "text": (
                    f"So here we are — {_place_prep} {_place}." if presenter_mode
                    else f"So this is where it all starts — {_place_prep} {_place}?"
                ),
                "emotion": "curious",
            })
            if partner:
                dialogue.append({
                    "speaker": partner,
                    "text": f"Exactly. And it all begins with {noun_phrase}.",
                    "emotion": "excited",
                })
        elif i == len(shapes) - 1:
            dialogue.append({
                "speaker": lead,
                "text": "Now the whole picture finally makes sense.",
                "emotion": "happy",
            })
            if partner:
                dialogue.append({
                    "speaker": partner,
                    "text": "And that is the story, start to finish.",
                    "emotion": "happy",
                })
        else:
            dialogue.append({
                "speaker": lead,
                "text": "So what makes the next step possible?",
                "emotion": "curious",
            })
            if partner:
                dialogue.append({
                    "speaker": partner,
                    "text": f"Follow it, and it starts to make sense.",
                    "emotion": "determined",
                })

        labels = list(support["labels"])
        values = [float(58 + ((i * 13) % 38)), float(64 + ((i * 17) % 32)), float(72 + ((i * 11) % 26))]
        stat = f"{support['labels'][min(2, i % 3)]} · {main_noun[:38]}"

        beats.append(
            BeatPlan(
                title=title_core[:90],
                location=brief.biome,
                narration=narration,
                dialogue=dialogue,
                visual_summary=visual,
                bullets=[
                    f"{main_noun[:52]} — {support['labels'][0].lower()}",
                    f"Why it matters for {short_topic[:44]}",
                    f"What {lead} notices next",
                ],
                labels=labels,
                values=values,
                stat=stat,
                primary_action=("walk" if i % 3 == 0 else ("point" if i % 3 == 1 else "talk")),
                secondary_action=("wave" if i % 2 == 0 else "idle"),
                time_of_day=brief.time_of_day if i < len(shapes) - 1 else ("sunset" if brief.time_of_day == "day" else brief.time_of_day),
                weather=brief.weather,
                shot=["wide", "medium", "pan-right", "closeup", "zoom-in", "pan-left"][i % 6],
            )
        )
    return beats


# Places that read naturally with an article ("in the meadow") — everything else takes none ("in cyberpunk").
_PLACE_WITH_THE = {
    "meadow", "garden", "enchanted forest", "forest", "jungle", "city", "ocean", "beach", "desert",
    "snowfields", "mountains", "castle", "classroom", "laboratory", "home", "neon city", "stadium",
    "studio", "office", "cafe", "library",
}


_UNCOUNTABLE = {"photosynthesis", "gravity", "electricity", "energy", "weather", "rain", "snow", "light",
                "sound", "blood", "water", "air", "heat", "steam", "magma", "lava", "music", "data"}


def _is_plural(entity: str) -> bool:
    """Rough plural check for a subject noun phrase (used only to pick 'follow' vs 'follows')."""
    words = entity.split()
    if not words:
        return False
    head = words[-1].lower()
    if head in _UNCOUNTABLE or entity.lower().startswith("the "):
        return False
    return head.endswith("s") and not head.endswith(("ss", "us", "is"))


def _sentence_start(entity: str) -> str:
    """Capitalise the first letter and add a determiner only when the entity is a bare common noun."""
    if not entity:
        return entity
    words = entity.split()
    if words[0].lower() in ("the", "a", "an") or words[0][:1].isupper():
        return entity[:1].upper() + entity[1:]
    if _is_plural(entity) or entity.lower() in _UNCOUNTABLE:
        return entity[:1].upper() + entity[1:]
    return "The " + entity


def _as_noun(phrase: str) -> str:
    """Lower-case a noun phrase for mid-sentence use, but keep capitalised proper names intact."""
    words = phrase.split()
    if not words:
        return phrase
    if words[0][:1].isupper():
        return phrase
    return phrase[0].lower() + phrase[1:]


_TRAILING_ADJECTIVES = {
    "pink", "tiny", "green", "blue", "red", "silver", "golden", "little", "big", "giant", "shy", "brave",
    "lonely", "young", "old", "wise", "curious", "happy", "lost", "sleepy", "grumpy", "kind", "friendly",
}


def _usable_key_phrase(phrases: list[str]) -> str:
    """Pick a key phrase that reads as a noun phrase (not 'tiny green' or a bare adjective) and lower-case it."""
    for phrase in phrases:
        words = phrase.split()
        if len(words) < 2:
            continue
        if words[-1].lower() in _TRAILING_ADJECTIVES:
            continue
        if words[0].lower() in ("the", "a", "an") and len(words) < 3:
            continue
        return phrase.lower()
    return ""


def prompt_fidelity_report(brief: PromptBrief) -> list[str]:
    """Human-readable notes about what was extracted (surfaced in plan.notes for transparency)."""
    parts = [
        f"Prompt analysis: topic='{brief.topic[:60]}'; biome='{brief.biome}' ({brief.biome_confidence:.0%} confidence); "
        f"timeOfDay='{brief.time_of_day}'; weather='{brief.weather}'; tone='{brief.tone}'; family='{brief.topic_family}'.",
    ]
    if brief.creatures:
        parts.append(
            "Characters from prompt: "
            + ", ".join(f"{c.name} ({c.species}, {c.color_primary})" for c in brief.creatures)
            + "."
        )
    else:
        parts.append("Characters: no explicit creature named in the prompt; a topic host was cast.")
    if brief.key_phrases:
        parts.append("Key phrases: " + "; ".join(brief.key_phrases[:5]) + ".")
    parts.extend(brief.notes)
    return parts
