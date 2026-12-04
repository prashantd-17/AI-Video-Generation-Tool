# Architecture — Movie Recap Studio v2

- `apps/web`: React 19 + TypeScript + Vite + Tailwind CSS + TanStack Query dark cinematic UI with 8 pages (Dashboard, Movie Recap Studio, Shorts Studio, Change Short Voice, Saved Projects, Processing History, Provider Settings, Application Settings).
- `apps/server`: Fastify REST + WebSocket API, multipart upload with FFprobe validation, HTTP Range MP4 streaming, protected downloads, provider connection testing, and persistent app settings.
- `apps/worker`: Independent persistent worker process polling the SQLite job queue with configurable concurrency (`WORKER_CONCURRENCY=1` default for 8 GB RAM / CPU-only machines).
- `packages/shared`: Zod schemas, types, 5 editing presets, quality presets, word-boundary-aware Hindi gaali validator, character-name mapper, and secret redaction.
- `packages/database`: Node.js 22 `node:sqlite` (WAL mode) with Drizzle ORM schema definitions for PostgreSQL compatibility.
- `packages/media-engine`: Direct `child_process.spawn` FFmpeg/FFprobe wrapper, inspection, scene/black-frame detection, keyframe extraction, contact sheets, and measured output verification.
- `packages/ai-providers`: Strict capability-based adapters for Gemini, Groq, Local Whisper, Edge TTS, VoiceStudio, Fish Audio, and VoxCPM2 with explicit `testConnection()` checks and zero silent substitution.
- `packages/story-engine`: Vision frame analysis, chronological story mapping, original recap script generation & validation, and multi-factor scene-to-narration matching.
- `packages/narration-engine`: Real TTS orchestration, bounded pitch-preserving `atempo` timing (`>= 0.90x` VoxCPM2 floor), and Devanagari Hindi rewriting.
- `packages/editing-engine`: Deterministic timeline builder, real FFmpeg motion filters (`zoompan`, animated `crop` pan, `punch-in`), fades, SRT/ASS karaoke captions, and `sidechaincompress` BGM ducking with `loudnorm` + `alimiter`.
- `packages/job-engine`: Persistent SQLite job queue, stage checkpointing, retry/resume, cancellation, and all 3 workflow pipelines.
