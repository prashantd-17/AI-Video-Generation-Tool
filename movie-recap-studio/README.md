# Movie Recap Studio

A production-ready, AI-powered movie recap production studio with three independent workflows:

1. **Movie Recap Studio** — Full 10-stage pipeline (media inspection, scene detection, visual analysis, chronological story mapping, original recap script generation & review, scene-to-narration matching, speech synthesis, deterministic editing timeline, FFmpeg rendering with captions & audio ducking, and automated MP4 verification).
2. **Shorts Studio** — Independent vertical short-form recap engine supporting 60s, 70s, 100s, and Automatic duration with strict configurable duration ceilings, hooks, and karaoke-highlighted captions.
3. **Change Short Voice** — Independent voice-replacement studio with Shorts and Movie Explanation tabs, Devanagari Hindi styles (`Clean Hindi`, `Mild Desi Hindi`, `Masaledar Desi Hindi`), word-boundary-aware gaali validation (default OFF), consistent character-name mapping, and bounded pitch-preserving tempo adjustment (VoxCPM2 >= 0.90x floor).

## Quick Local Start

1. Install **Node.js 22+** and **pnpm** (`npm install -g pnpm`). FFmpeg/FFprobe are auto-detected from your system PATH or bundled automatically.
2. Install dependencies & initialize workspace:
   ```bash
   pnpm install
   pnpm setup
   ```
3. Configure optional API keys in `.env` (see `.env.example`). No paid APIs, GPU, PostgreSQL, or Redis are required for local operation.
4. Start development servers (API + Worker + Web UI):
   ```bash
   pnpm dev
   ```
5. Open `http://localhost:5173` in your browser.

## Production Build & Packaging

```bash
pnpm build
pnpm start
pnpm test
pnpm package
```

See `docs/ARCHITECTURE.md`, `docs/DEPLOYMENT.md`, and `docs/TERMUX.md` for full documentation.
