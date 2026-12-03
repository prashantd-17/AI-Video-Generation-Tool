# Architecture — Movie Recap Studio

## Monorepo Layout

- `apps/web`: React 19 + TypeScript + Vite + Tailwind CSS + TanStack Query dark cinematic production UI.
- `apps/server`: Fastify REST API + WebSocket live job stream + multipart upload + HTTP Range video streaming + security headers & rate limiting.
- `apps/worker`: Independent persistent worker process polling the SQLite job queue with configurable concurrency (`WORKER_CONCURRENCY=1` default for 8GB RAM machines).
- `packages/shared`: Shared Zod schemas, TypeScript types, 5 editing presets, quality presets, word-boundary-aware Hindi gaali validator, character name mapper, and secret redaction.
- `packages/database`: Drizzle ORM + `better-sqlite3` (WAL mode) default local database with PostgreSQL-compatible schema.
- `packages/media-engine`: Direct `child_process.spawn` FFmpeg/FFprobe wrapper (zero shell interpolation), media inspection, scene/black-frame detection, keyframe extraction, contact sheets, and MP4 verification.
- `packages/ai-providers`: Capability-based provider registry (Gemini, Groq, Local Whisper, Edge TTS, VoiceStudio, Fish Audio, VoxCPM2) with honest availability checks and offline fallbacks.
- `packages/story-engine`: Visual frame analysis, chronological story map builder, original recap script generator & validator, and multi-factor scene-to-narration matcher.
- `packages/narration-engine`: Per-block speech synthesis, bounded pitch-preserving `atempo` timing (enforcing VoxCPM2 >= 0.90x floor, never applying a second whole-track speed-up), and Hindi/Devanagari rewriting.
- `packages/editing-engine`: Deterministic `EditingTimeline` builder & validator, SRT/ASS subtitle generator with karaoke highlighting, chunked FFmpeg clip rendering, ambient BGM ducking, and `loudnorm` + `alimiter` audio mastering.
- `packages/job-engine`: Persistent job queue, stage checkpointing, retry/resume, cancellation, and full execution pipelines for all 3 workflows.
