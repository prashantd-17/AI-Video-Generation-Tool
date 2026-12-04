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

## Free / Local AI Setup

The application can run its media analysis and transcription locally, without per-request cloud charges:
- **Transcription:** Faster-Whisper on CPU (recommended for local quota-independent use). On an 8 GB RAM machine start with `base` + `int8`; `small` may be slower and use more memory.
- **Vision:** Gemini is the default; Groq Qwen vision can be selected as an alternative and batches up to three scene frames per request. The story engine automatically tries other configured providers when a selected provider fails.
- **Story/script text:** Gemini is the default with Groq as a configured fallback.
- **Speech:** Edge TTS remains the default online TTS. It is a free community CLI integration, not a guaranteed unlimited or contractual service. **Piper TTS** is available as an optional local/offline provider; install `python -m pip install piper-tts`, download a Hindi Piper `.onnx` voice model, and set `PIPER_MODEL_PATH`.

Cloud provider free quotas are account-specific and can change. This project does not claim unlimited hosted API access; local Faster-Whisper avoids hosted transcription quotas.

Install Faster-Whisper (recommended):
```bash
python -m pip install faster-whisper
```
Then set `WHISPER_MODEL=base`, `WHISPER_COMPUTE=int8`, and `PYTHON_PATH=python` in `.env`. The OpenAI Whisper CLI is supported as a slower fallback.

## Quick Local Start

```bash
pnpm install
pnpm run setup
# Configure GEMINI_API_KEY and/or GROQ_API_KEY in .env.
# Install Faster-Whisper separately if local transcription is desired.
pnpm dev
```

Production build & start:
```bash
pnpm build
pnpm start
```
