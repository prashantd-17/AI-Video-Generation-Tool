# Local AI Video Studio — System Architecture & Technical Design

## 1. High-Level System Topology

Local AI Video Studio uses a **three-tier local-first desktop architecture** designed to keep the UI responsive at 60 FPS while isolating CPU/GPU-bound video rendering and AI model execution into sequential background workers:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                   FRONTEND — Angular 20 Desktop Studio UI                   │
│  Standalone Components • Signals • RxJS • Live WebSocket Telemetry          │
│  Dashboard | Wizard | Storyboard | Characters | Assets | Timeline | Queue   │
└───────────────────────────────┬──────────────────────────┬──────────────────┘
                                │ REST API (/api/*)        │ WebSocket (/ws)
                                ▼                          ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                 BACKEND — Node.js + Express + TypeScript                    │
│  • Engine Registry & Intelligent Pipeline Router (17 Categories → 7 Engines)│
│  • Sequential Job Queue & Worker Orchestrator (Cancel / Retry / Resume)     │
│  • SQLite Metadata Store (node:sqlite WAL mode — zero native build issues)  │
│  • Static Media Streaming (Range requests for MP4 preview, thumbnails, WAV) │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │ Local HTTP / Subprocess IPC (127.0.0.1:8765)
                                ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│               AI & RENDERING WORKER SERVICE — Python 3.11 + FastAPI         │
│  • Hardware Detector (Windows WMI/DXDiag + Linux /proc + GPU/VRAM/Backend)  │
│  • Story & Scene Planner (Ollama Local LLM + Validated Offline Story Engine)│
│  • Engine 1: 2D Cartoon Skeletal Animator (Reusable Rigs + Lip-Sync)        │
│  • Engine 5: Explainer & Educational Motion Graphics Renderer               │
│  • Engine 6: Talking Characters & Multi-Speaker Lip-Sync Avatar Renderer    │
│  • Engine 7: Image-to-Video 2.5D Depth-Parallax & ComfyUI Bridge            │
│  • Engine 2/4: ComfyUI Anime & Realistic AI Workflow Adapters (VRAM-gated)  │
│  • Engine 3: Blender 3D Headless Python Scene Generator & Renderer          │
│  • Audio Engine: Piper ONNX + eSpeak-NG Ctypes TTS + Visemes + Music + SFX  │
│  • Video Compositor: FFmpeg Multi-Scene Stitching, Transitions, SRT, H.264  │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Adaptive Hardware & Memory Governance

Targeting an **AMD Ryzen 5 5500 + 4 GB VRAM AMD GPU on Windows** (and scaling gracefully down to zero-GPU CPU machines):

1. **Hardware Probe (`workers/hardware/detector.py`):**
   - **Windows:** Queries `powershell Get-CimInstance Win32_VideoController` and `Win32_Processor`, inspects `AdapterRAM` / registry `HardwareInformation.qwMemorySize` (avoiding the 4 GB 32-bit WMI cap bug), detects DirectML, Vulkan, ROCm, or CUDA providers, and checks disk free space.
   - **Linux / Cross-Platform:** Queries `psutil`, `/proc/cpuinfo`, `lspci`/`nvidia-smi`/`rocm-smi`, ONNX Runtime providers, and binary availability (`ffmpeg`, `ollama`, `blender`, ComfyUI endpoint).
2. **Performance Profiles:**
   - `low-resource`: Sequential 1-scene-at-a-time rendering, 854x480 or 1280x720 @ 20–24 FPS, CPU/int8 ONNX execution, immediate frame buffer streaming directly to FFmpeg stdin pipe (zero uncompressed frame explosion on disk or RAM), explicit `gc.collect()` between scenes.
   - `balanced`: 1280x720 @ 24 FPS, multi-threaded NumPy/OpenCV compositing, hardware acceleration where verified.
   - `quality`: 1920x1080 @ 30 FPS, supersampled anti-aliased character rigs, rich ambient particles, high-bitrate H.264 (`crf 18`).
3. **Zero Memory Explosion Guarantee for Long Videos (5+ Minutes):**
   - Scenes are rendered **strictly sequentially** (`scene-001.mp4`, `scene-002.mp4`, ...).
   - Within each scene, individual RGB frames are piped directly into an `ffmpeg` subprocess via `stdin` (`-f rawvideo -pix_fmt rgb24`), so a 5-minute (7,200-frame) HD video holds only **1 single frame (~2.7 MB)** in Python RAM at any instant!

---

## 3. Multi-Engine Contract (`VideoGenerationEngine`)

All 7 engines implement the common TypeScript contract in `backend/src/engine-registry/interfaces.ts` and mirror worker handlers in `workers/`:

- `detectAvailability()`: Live check of binaries, Python modules, local ports (`11434` Ollama, `8188` ComfyUI), and model files.
- `validateRequirements(config)`: Validates requested resolution, duration, and VRAM/RAM against the live `HardwareReport`. Never claims compatibility when hardware or runtime dependencies are missing.
- `generate(config, callbacks)`: Streams real per-scene progress (`0% -> 100%`), stage transitions (`story -> audio -> scene-render -> composition -> export`), logs, and preview thumbnails over WebSockets.
- `cancel(jobId)`: Signals cooperative cancellation token + terminates active subprocesses cleanly.
- `getStatus(jobId)`: Returns real-time job state, elapsed time, and ETA.

---

## 4. Category-to-Engine Intelligent Routing

All **17 supported video categories** map automatically to the optimal installed engine (with manual override allowed in the UI):

| Video Category | Default Local Engine | Backup / Alternative Engine |
| :--- | :--- | :--- |
| 1. 2D Cartoon Animation | `cartoon-2d` | `anime-ai` |
| 2. Anime Animation | `anime-ai` (if ComfyUI online) → `cartoon-2d` (Anime Cel Style) | `cartoon-2d` |
| 3. 3D Cartoon Animation | `blender-3d` (if Blender installed) → `cartoon-2d` (2.5D Shaded Style) | `cartoon-2d` |
| 4. 3D Realistic Animation | `blender-3d` | `image-to-video` |
| 5. Realistic AI Video | `realistic-ai` (Hardware & ComfyUI gated) | `image-to-video` |
| 6. Educational Videos | `explainer-2d` | `cartoon-2d` |
| 7. Explainer Videos | `explainer-2d` | `talking-avatar` |
| 8. Storytelling & Short Films | `cartoon-2d` | `image-to-video` |
| 9. Kids' Stories & Nursery Stories | `cartoon-2d` | `talking-avatar` |
| 10. Talking Characters & Avatars | `talking-avatar` | `cartoon-2d` |
| 11. Promotional & Advertisement | `explainer-2d` | `image-to-video` |
| 12. Motion Graphics | `explainer-2d` | `image-to-video` |
| 13. Cinematic Videos | `image-to-video` | `realistic-ai` |
| 14. Presentation & Infographic | `explainer-2d` | `talking-avatar` |
| 15. Image-to-Video Animation | `image-to-video` | `realistic-ai` |
| 16. Text-to-Video Generation | `cartoon-2d` / `explainer-2d` (prompt-classified) | `realistic-ai` |
| 17. Music & Audio Visualizations | `explainer-2d` (Audio Spectrum & Reactive Canvas mode) | `image-to-video` |
