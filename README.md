# Movie Recap Studio (v2 Greenfield Rebuild)

A clean, authoritative, production-ready AI movie recap production suite with three independent workflows:

1. **Movie Recap Studio** — 10-stage pipeline (FFprobe inspection, scene detection, vision AI movie understanding, chronological story mapping, original recap script generation & manual review, scene-to-narration matching, real TTS voiceover, deterministic FFmpeg editing timeline with real motion/captions/sidechain ducking, and FFprobe output verification).
2. **Shorts Studio** — Independent 9:16 vertical short-form recap engine enforcing 60s, 70s, 100s, or Automatic duration ceilings.
3. **Change Short Voice** — Independent voice-replacement workflow with Shorts & Movie Explanation tabs, Clean / Mild Desi / Masaledar Desi Devanagari Hindi styles, word-boundary-aware gaali validation (default OFF), character-name mapping, and VoxCPM2 `>= 0.90x` bounded tempo adjustment.

## Strict Integrity Guarantees

- Zero fake movie analysis or fabricated story events (fails cleanly if vision/text AI is unconfigured).
- Zero synthetic sine-wave narration or sine-wave background music (requires real TTS and optional real local royalty-free music tracks in `storage/assets/music/`).
- Zero silent provider substitution; explicit connection verification via `POST /api/providers/:id/test`.
- All verification metrics are measured directly from FFprobe/FFmpeg output.

## Quick Local Start

```bash
pnpm install
pnpm run setup
# Configure real provider keys in .env (GEMINI_API_KEY, GROQ_API_KEY, etc.)
pnpm dev
```

Production build & start:
```bash
pnpm build
pnpm start
```
