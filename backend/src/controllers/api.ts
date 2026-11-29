import { Router, Request, Response } from 'express';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import multer from 'multer';
import { StudioDatabase } from '../database/sqlite';
import { PythonWorkerClient } from '../services/worker-client';
import { EngineRegistry } from '../engine-registry/registry';
import { JobQueueOrchestrator } from '../jobs/queue';
import { ASSETS_DIR, MODELS_DIR, OUTPUT_DIR, PROJECTS_DIR, toMediaUrl } from '../services/paths';

const uploadStorage = multer.diskStorage({
  destination: (_req, _file, cb) => {
    const dest = path.join(ASSETS_DIR, 'uploads');
    fs.mkdirSync(dest, { recursive: true });
    cb(null, dest);
  },
  filename: (_req, file, cb) => {
    const ext = path.extname(file.originalname) || '.bin';
    const safeBase = path.basename(file.originalname, ext).replace(/[^a-zA-Z0-9_-]/g, '_').slice(0, 40);
    cb(null, `${safeBase}_${Date.now()}${ext}`);
  },
});

const upload = multer({ storage: uploadStorage, limits: { fileSize: 250 * 1024 * 1024 } });

function computeDirBytes(dirPath: string): number {
  if (!fs.existsSync(dirPath)) return 0;
  let total = 0;
  for (const entry of fs.readdirSync(dirPath, { withFileTypes: true })) {
    const full = path.join(dirPath, entry.name);
    if (entry.isDirectory()) {
      total += computeDirBytes(full);
    } else if (entry.isFile()) {
      total += fs.statSync(full).size;
    }
  }
  return total;
}

export function createApiRouter(deps: {
  db: StudioDatabase;
  worker: PythonWorkerClient;
  registry: EngineRegistry;
  queue: JobQueueOrchestrator;
}): Router {
  const { db, worker, registry, queue } = deps;
  const router = Router();

  router.get('/health', async (_req: Request, res: Response) => {
    const workerHealthy = await worker.isHealthy();
    res.json({
      status: 'ok',
      backend: 'online',
      worker: workerHealthy ? 'online' : 'starting',
      timestamp: new Date().toISOString(),
    });
  });

  router.get('/dashboard/summary', async (_req: Request, res: Response) => {
    try {
      const [hardware, engines] = await Promise.all([
        worker.getJson('/hardware'),
        registry.listTelemetry(),
      ]);
      const projects = db.listProjects();
      const jobs = db.listJobs();
      const outputBytes = computeDirBytes(OUTPUT_DIR);
      const projectsBytes = computeDirBytes(PROJECTS_DIR);
      const assetsBytes = computeDirBytes(ASSETS_DIR);

      res.json({
        hardware,
        engines,
        recentProjects: projects.slice(0, 6),
        recentJobs: jobs.slice(0, 8),
        counts: {
          projects: projects.length,
          completedVideos: projects.filter((p) => p.status === 'completed').length,
          readyEngines: engines.filter((e) => e.available).length,
          totalEngines: engines.length,
          activeJobs: jobs.filter((j) => j.status === 'running' || j.status === 'queued').length,
        },
        storageUsage: {
          outputMb: Math.round((outputBytes / (1024 * 1024)) * 10) / 10,
          projectsMb: Math.round((projectsBytes / (1024 * 1024)) * 10) / 10,
          assetsMb: Math.round((assetsBytes / (1024 * 1024)) * 10) / 10,
          totalMb: Math.round(((outputBytes + projectsBytes + assetsBytes) / (1024 * 1024)) * 10) / 10,
        },
      });
    } catch (err: any) {
      res.status(500).json({ error: err.message });
    }
  });

  router.get('/hardware', async (_req: Request, res: Response) => {
    try {
      const hw = await worker.getJson('/hardware');
      res.json(hw);
    } catch (err: any) {
      res.status(500).json({ error: err.message });
    }
  });

  router.get('/engines', async (_req: Request, res: Response) => {
    try {
      const engines = await registry.listTelemetry();
      res.json({ engines });
    } catch (err: any) {
      res.status(500).json({ error: err.message });
    }
  });

  router.post('/engines/:id/toggle', async (req: Request, res: Response) => {
    const engineId = String(req.params.id);
    const enabled = Boolean(req.body?.enabled);
    const settings = db.getSettings();
    const disabled = new Set<string>(Array.isArray(settings.disabledEngines) ? settings.disabledEngines : []);
    if (enabled) {
      disabled.delete(engineId);
    } else {
      disabled.add(engineId);
    }
    db.saveSettings({ disabledEngines: Array.from(disabled) });
    const engines = await registry.listTelemetry();
    res.json({ engines });
  });

  router.get('/voices', async (_req: Request, res: Response) => {
    try {
      const voices = await worker.getJson('/voices');
      res.json(voices);
    } catch (err: any) {
      res.status(500).json({ error: err.message });
    }
  });

  router.post('/audio/preview', async (req: Request, res: Response) => {
    try {
      const result = await worker.postJson<any>('/audio/preview', req.body);
      res.json({ ...result, audioUrl: toMediaUrl(result.path) });
    } catch (err: any) {
      res.status(500).json({ error: err.message });
    }
  });

  // Character Studio endpoints
  router.get('/characters', async (_req: Request, res: Response) => {
    try {
      const chars = await worker.getJson('/characters');
      res.json(chars);
    } catch (err: any) {
      res.status(500).json({ error: err.message });
    }
  });

  router.post('/characters', async (req: Request, res: Response) => {
    try {
      const chars = await worker.postJson('/characters', req.body);
      res.json(chars);
    } catch (err: any) {
      res.status(400).json({ error: err.message });
    }
  });

  router.delete('/characters/:id', async (req: Request, res: Response) => {
    try {
      const chars = await worker.deleteJson(`/characters/${encodeURIComponent(String(req.params.id))}`);
      res.json(chars);
    } catch (err: any) {
      res.status(400).json({ error: err.message });
    }
  });

  // Story & Project Management
  router.get('/projects', (_req: Request, res: Response) => {
    res.json({ projects: db.listProjects() });
  });

  router.get('/projects/:id', (req: Request, res: Response) => {
    const proj = db.getProject(String(req.params.id));
    if (!proj) {
      res.status(404).json({ error: 'Project not found' });
      return;
    }
    res.json(proj);
  });

  router.post('/projects/generate-story', async (req: Request, res: Response) => {
    try {
      // Forward only the fields the worker's StoryRequestModel accepts (extra keys are rejected by Pydantic v2).
      const body = req.body || {};
      const payload = {
        prompt: String(body.prompt || ''),
        duration: Number(body.duration) || 60,
        category: String(body.category || '2d-cartoon'),
        style: String(body.style || '2d-cartoon'),
        resolution: String(body.resolution || '1280x720'),
        aspectRatio: String(body.aspectRatio || '16:9'),
        fps: Number(body.fps) || 24,
        qualityProfile: String(body.qualityProfile || 'balanced'),
        engineId: body.engineId ? String(body.engineId) : undefined,
        projectId: body.projectId ? String(body.projectId) : undefined,
      };
      const plan = await worker.postJson<Record<string, any>>('/story/plan', payload, 90000);
      const saved = db.upsertProjectFromPlan(plan, 'storyboard-ready');
      res.status(201).json(saved);
    } catch (err: any) {
      res.status(500).json({ error: err.message });
    }
  });

  router.put('/projects/:id/plan', (req: Request, res: Response) => {
    const existing = db.getProject(String(req.params.id));
    if (!existing) {
      res.status(404).json({ error: 'Project not found' });
      return;
    }
    const incomingPlan = req.body?.plan || req.body;
    incomingPlan.project = {
      ...(incomingPlan.project || {}),
      projectId: String(req.params.id),
    };
    if (Array.isArray(incomingPlan.scenes)) {
      const sumDur = incomingPlan.scenes.reduce((acc: number, s: any) => acc + Number(s.duration || 5), 0);
      incomingPlan.project.duration = Math.round(sumDur * 100) / 100;
    }
    const updated = db.upsertProjectFromPlan(incomingPlan, existing.status === 'completed' ? 'edited' : existing.status);
    res.json(updated);
  });

  router.delete('/projects/:id', (req: Request, res: Response) => {
    db.deleteProject(String(req.params.id));
    res.json({ deleted: true });
  });

  // Generation Queue & Rendering
  router.get('/jobs', (_req: Request, res: Response) => {
    res.json({ jobs: db.listJobs() });
  });

  router.get('/jobs/:id', (req: Request, res: Response) => {
    const job = db.getJob(String(req.params.id));
    if (!job) {
      res.status(404).json({ error: 'Job not found' });
      return;
    }
    res.json(job);
  });

  router.post('/jobs', async (req: Request, res: Response) => {
    try {
      const job = await queue.enqueue({
        projectId: String(req.body?.projectId || ''),
        engineId: req.body?.engineId,
        onlySceneId: req.body?.onlySceneId,
        sourceImagePath: req.body?.sourceImagePath,
        customAudioPath: req.body?.customAudioPath,
        codec: req.body?.codec,
      });
      res.status(202).json(job);
    } catch (err: any) {
      res.status(err.statusCode || 400).json({
        error: err.message,
        recommendedFallbackEngineId: err.recommendedFallbackEngineId,
        job: err.job,
      });
    }
  });

  router.post('/jobs/:id/cancel', async (req: Request, res: Response) => {
    const updated = await queue.cancelJob(String(req.params.id));
    res.json({ job: updated });
  });

  router.post('/jobs/:id/retry', async (req: Request, res: Response) => {
    try {
      const retried = await queue.retryJob(String(req.params.id));
      res.status(202).json(retried);
    } catch (err: any) {
      res.status(400).json({ error: err.message });
    }
  });

  // Asset Manager (upload images, audio, backgrounds)
  router.get('/assets', (_req: Request, res: Response) => {
    res.json({ assets: db.listAssets() });
  });

  router.post('/assets/upload', upload.single('file'), (req: Request, res: Response) => {
    if (!req.file) {
      res.status(400).json({ error: 'No file provided' });
      return;
    }
    const ext = path.extname(req.file.originalname).toLowerCase();
    let assetType = String(req.body?.type || 'file');
    if (assetType === 'file') {
      if (['.png', '.jpg', '.jpeg', '.webp'].includes(ext)) assetType = 'image';
      else if (['.wav', '.mp3', '.ogg', '.m4a'].includes(ext)) assetType = 'audio';
      else if (['.mp4', '.webm'].includes(ext)) assetType = 'video';
    }
    const saved = db.addAsset({
      id: `asset-${crypto.randomBytes(5).toString('hex')}`,
      name: req.body?.name || req.file.originalname,
      type: assetType,
      filePath: req.file.path,
      sizeBytes: req.file.size,
    });
    res.status(201).json(saved);
  });

  router.delete('/assets/:id', (req: Request, res: Response) => {
    db.deleteAsset(String(req.params.id));
    res.json({ deleted: true });
  });

  // Local Model Manager Catalog & Inspection
  router.get('/models', async (_req: Request, res: Response) => {
    const hw = await worker.getJson<any>('/hardware');
    const localFiles: Array<{ name: string; sizeMb: number; path: string }> = [];
    if (fs.existsSync(MODELS_DIR)) {
      for (const entry of fs.readdirSync(MODELS_DIR, { withFileTypes: true })) {
        if (entry.isFile() && entry.name !== '.gitkeep') {
          const full = path.join(MODELS_DIR, entry.name);
          localFiles.push({
            name: entry.name,
            sizeMb: Math.round((fs.statSync(full).size / (1024 * 1024)) * 10) / 10,
            path: full,
          });
        }
      }
    }

    const catalog = [
      {
        id: 'builtin-espeak-dsp',
        name: 'eSpeak-NG + Studio Formant DSP + Viseme Extractor',
        category: 'Voice & Lip-Sync',
        license: 'MIT / GPL-3.0',
        sizeMb: 12,
        vramRequiredMb: 0,
        installed: Boolean(hw.runtimes?.piperEspeakTts?.available),
        compatibleWithCurrentHardware: true,
        setupCommand: 'Bundled automatically with piper-tts in .venv',
      },
      {
        id: 'piper-amy-low-onnx',
        name: 'Piper Neural Voice (en_US-amy-low ONNX)',
        category: 'Neural Offline TTS',
        license: 'MIT',
        sizeMb: 63,
        vramRequiredMb: 0,
        installed: fs.existsSync(path.join(MODELS_DIR, 'piper')) && fs.readdirSync(path.join(MODELS_DIR, 'piper')).some((f) => f.endsWith('.onnx')),
        compatibleWithCurrentHardware: true,
        setupCommand: 'python -m piper.download_voices en_US-amy-low --download-dir models/piper',
      },
      {
        id: 'ollama-qwen25-3b',
        name: 'Qwen 2.5 3B Instruct (Q4_K_M Local Story LLM)',
        category: 'Story & Scene Planning',
        license: 'Apache-2.0',
        sizeMb: 1930,
        vramRequiredMb: 0,
        installed: Array.isArray(hw.runtimes?.ollama?.models) && hw.runtimes.ollama.models.length > 0,
        compatibleWithCurrentHardware: Number(hw.memory?.totalMb || 0) >= 3500,
        setupCommand: 'ollama pull qwen2.5:3b',
      },
      {
        id: 'animatediff-lightning-sd15',
        name: 'AnimateDiff-Lightning 4-Step (SD 1.5 Anime Motion)',
        category: 'Anime AI Video',
        license: 'Apache-2.0',
        sizeMb: 940,
        vramRequiredMb: 4096,
        installed: Boolean(hw.runtimes?.comfyui?.available),
        compatibleWithCurrentHardware: Number(hw.gpu?.vramMb || 0) >= 3800,
        setupCommand: 'Place checkpoint in ComfyUI/models/checkpoints & launch ComfyUI with --directml --lowvram',
      },
      {
        id: 'blender-4-lts',
        name: 'Blender 4.x LTS Headless 3D Engine',
        category: '3D Cartoon & Realistic',
        license: 'GPL-3.0',
        sizeMb: 340,
        vramRequiredMb: 1024,
        installed: Boolean(hw.runtimes?.blender?.available),
        compatibleWithCurrentHardware: Number(hw.memory?.totalMb || 0) >= 3500,
        setupCommand: 'winget install BlenderFoundation.Blender',
      },
    ];

    res.json({ catalog, localFiles, modelsDir: MODELS_DIR });
  });

  // Studio Settings
  router.get('/settings', (_req: Request, res: Response) => {
    res.json(db.getSettings());
  });

  router.put('/settings', (req: Request, res: Response) => {
    const saved = db.saveSettings(req.body || {});
    if (saved.ollamaEndpoint) process.env.OLLAMA_HOST = String(saved.ollamaEndpoint);
    if (saved.comfyUiEndpoint) process.env.COMFYUI_URL = String(saved.comfyUiEndpoint);
    if (saved.blenderPath) process.env.BLENDER_PATH = String(saved.blenderPath);
    registry.invalidateCache();
    res.json(saved);
  });

  return router;
}
