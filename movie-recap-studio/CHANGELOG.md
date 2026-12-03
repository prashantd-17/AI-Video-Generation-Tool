# Changelog

## v1.0.0 (2026-12-03)

- Initial greenfield monorepo release of **Movie Recap Studio**.
- Implemented all three independent workflows: Movie Recap Studio, Shorts Studio, and Change Short Voice.
- Added SQLite + Drizzle ORM persistent database & job queue with retry/resume and stage checkpointing.
- Built direct FFmpeg/FFprobe media engine with scene detection, keyframe extraction, contact sheets, and 10-check MP4 verification.
- Built AI provider registry supporting Gemini, Groq, Local Whisper, Edge TTS, VoiceStudio, Fish Audio, and VoxCPM2 with free-first offline fallbacks.
- Built deterministic editing engine with 5 presets, SRT/ASS captions with karaoke word highlighting, and narration-first audio ducking + loudness normalization.
- Built dark cinematic React + Tailwind CSS studio UI with in-browser MP4 Range streaming and artifact downloads.
- Added unit tests, real FFmpeg end-to-end integration tests, Docker/Compose production configs, and clean ZIP packaging.
