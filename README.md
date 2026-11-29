# Local AI Video Studio

**Free, Open-Source, Local-First Multi-Engine AI Video Generation Studio**

Local AI Video Studio transforms natural-language prompts into complete, narrated, lip-synced, and subtitled **MP4 videos** entirely on your local computer—with **zero paid APIs, zero subscriptions, zero mandatory cloud GPUs, zero watermarks, and no artificial duration or scene caps**.

Engineered specifically to run smoothly on consumer Windows hardware such as an **AMD Ryzen 5 5500 + 4 GB VRAM AMD GPU** (and scaling cleanly down to pure CPU-only machines), the platform intelligently routes **17 video categories** across **7 interchangeable local engines**.

---

## Key Capabilities

- **Multi-Engine Registry (`VideoGenerationEngine` Contract):**
  1. **`cartoon-2d` — 2D Cartoon Skeletal Animation Engine (Built-In, Zero GPU Required):** Reusable Character Library (`human`, `cat`, `bird`, `owl`, `rabbit`, `dog`), articulated limb kinematics (`walk`, `run`, `jump`, `sit`, `wave`, `point`, `talk`), 8 facial expressions, eye blinking, multi-plane parallax environments, and phoneme-accurate lip synchronization.
  2. **`explainer-2d` — Explainer, Educational & Motion-Graphics Engine (Built-In, Zero GPU Required):** Animated typography, staggered bullet cards, dynamic proportional bar & cycle diagrams, lip-synced educator character, voiceover narration, and subtitles.
  3. **`talking-avatar` — Talking Characters & Avatars Engine (Built-In, Zero GPU Required):** Solo presenter or dual-host podcast split-screen with live voice waveform indicators and 9-viseme Preston-Blair mouth synchronization.
  4. **`image-to-video` — Image-to-Video Motion Engine (Built-In 2.5D Parallax + Optional ComfyUI):** Computes OpenCV focus/saliency pseudo-depth maps on uploaded or generated artwork for smooth 2.5D parallax displacement, camera pan/zoom, music, and narration.
  5. **`anime-ai` — Anime Video Engine (Optional Local ComfyUI + AnimateDiff Adapter):** Connects to `127.0.0.1:8188` when ComfyUI is running locally.
  6. **`blender-3d` — 3D Animation Engine (Optional Headless Blender `bpy` Adapter):** Generates procedural Python 3D character/camera/lighting scripts and renders via EEVEE/Workbench when Blender is installed.
  7. **`realistic-ai` — Realistic AI Video Engine (Hardware-Gated ComfyUI Adapter):** Strictly inspects local VRAM/RAM and refuses to fake availability or silently call cloud services on 4 GB VRAM hardware.
- **Prompt-to-Story & Editable Storyboard:** Integrates **Ollama** (`127.0.0.1:11434`) when running locally and seamlessly falls back to a deterministic offline Narrative & Scene Planner. Edit scenes, dialogue, durations, transitions, and characters before rendering.
- **100% Offline Audio, Lip-Sync & Soundtrack:** Embedded `piper-tts` / `espeak-ng` Ctypes speech synthesis with exact millisecond phoneme-to-viseme (`X, A–H`) extraction, procedural multi-mood chord/arpeggio background music, sound effects, and `.srt` subtitle generation.
- **RAM-Bounded Long-Form Rendering:** Streams raw RGB frames directly into **FFmpeg** (`libx264` / `libx265`) scene-by-scene so a 5-minute+ video holds only a single frame in Python RAM at any moment.
- **Angular 20 Desktop Studio UI:** Dark cinematic interface with 11 dedicated workspaces: *Dashboard, Create Video Wizard, Projects, Storyboard Editor, Character Studio, Asset Manager, Multi-Track Timeline Editor, Live Generation Queue (WebSockets), AI Engines, Model Manager,* and *Settings*.

---

## Quick Start (Windows — One-Click Launcher)

1. **Prerequisites:** Install free [Node.js 20+ LTS](https://nodejs.org/) and [Python 3.10+](https://www.python.org/downloads/). *(FFmpeg is bundled automatically via `imageio-ffmpeg` if not already on `PATH`.)*
2. **First-Time Install:** Double-click `installer\install-windows.bat`
3. **Launch Studio:** Double-click `start-studio.bat` — automatically starts the Node.js API + WebSocket server, spawns the Python AI/Rendering worker, and opens `http://localhost:3000`.

## Quick Start (Linux / macOS)

```bash
chmod +x scripts/start-studio.sh
./scripts/start-studio.sh
```

### Development Mode (Separate Frontend Dev Server + Proxy)

```bash
# Terminal 1: Start Node.js Backend (auto-spawns Python FastAPI worker on 127.0.0.1:8765)
cd backend && npm run dev

# Terminal 2: Start Angular 20 Dev Server on 0.0.0.0:4200 (proxied to :3000)
cd frontend && npm start
```

---

## Running Automated Tests

```bash
# Python Acceptance Suite (Tests 1–6: 60s Plant Cartoon, 60s Cat & Bird Story, 5-Min Long Video, Offline & Hardware Gates)
PYTHONPATH=. .venv/bin/pytest tests/test_acceptance_suite.py -v

# Full-Stack Node.js + SQLite + Python Worker API Integration Test
cd backend && npx tsx --test src/api.integration.test.ts
```

---

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Three-tier architecture, memory governance, and category routing.
- [`docs/ENGINE_COMPATIBILITY.md`](docs/ENGINE_COMPATIBILITY.md) — Open-source repository research, license audit, and AMD 4 GB VRAM hardware matrix.
