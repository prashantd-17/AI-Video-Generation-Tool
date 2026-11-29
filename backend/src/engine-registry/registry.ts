import {
  EngineTelemetry,
  GenerationCallbacks,
  GenerationConfig,
  GenerationResult,
  GenerationStatus,
  ValidationResult,
  VideoGenerationEngine,
} from './interfaces';
import { PythonWorkerClient } from '../services/worker-client';
import { toMediaUrl } from '../services/paths';
import { StudioDatabase } from '../database/sqlite';

export type CatalogFetcher = () => Promise<EngineTelemetry[]>;

class WorkerBackedVideoEngine implements VideoGenerationEngine {
  constructor(
    public readonly id: string,
    public readonly name: string,
    public readonly category: string,
    private readonly worker: PythonWorkerClient,
    private readonly db: StudioDatabase,
    private readonly fetchCatalog: CatalogFetcher,
    private readonly fallbackEngineId?: string
  ) {}

  async getTelemetry(): Promise<EngineTelemetry> {
    const settings = this.db.getSettings();
    const disabled: string[] = Array.isArray(settings.disabledEngines) ? settings.disabledEngines : [];
    const engines = await this.fetchCatalog();
    const found = engines.find((e) => e.id === this.id);
    if (!found) {
      return {
        id: this.id,
        name: this.name,
        category: this.category,
        installed: false,
        available: false,
        hardwareCompatible: false,
        requiredVramMb: 0,
        requiredRamMb: 2048,
        supportedResolutions: ['1280x720'],
        supportedMethods: [],
        limitations: ['Engine not reported by worker'],
        status: 'unavailable',
        reason: 'Not reported by worker',
      };
    }
    if (disabled.includes(this.id)) {
      return {
        ...found,
        available: false,
        status: 'unavailable',
        reason: 'Disabled in Studio Settings by user.',
      };
    }
    return found;
  }

  async detectAvailability(): Promise<boolean> {
    const tel = await this.getTelemetry();
    return Boolean(tel.available && tel.hardwareCompatible);
  }

  async validateRequirements(config: GenerationConfig): Promise<ValidationResult> {
    const tel = await this.getTelemetry();
    const warnings: string[] = [];
    const errors: string[] = [];

    if (!tel.available) {
      errors.push(`Engine '${this.name}' (${this.id}) is unavailable: ${tel.reason}`);
    }
    if (!tel.hardwareCompatible) {
      errors.push(`Hardware incompatible with '${this.name}': ${tel.reason}`);
    }

    const duration = Number(config.plan?.project?.duration || 60);
    if (duration > 300) {
      warnings.push(
        `Long-duration video (${duration}s): Sequential single-scene streaming is enabled so RAM usage stays constant.`
      );
    }

    return {
      valid: errors.length === 0,
      warnings,
      errors,
      recommendedFallbackEngineId: errors.length > 0 ? this.fallbackEngineId : undefined,
    };
  }

  async generate(config: GenerationConfig, callbacks: GenerationCallbacks): Promise<GenerationResult> {
    const validation = await this.validateRequirements(config);
    if (!validation.valid) {
      throw new Error(validation.errors.join(' | '));
    }

    const planWithEngine = {
      ...config.plan,
      project: {
        ...(config.plan.project || {}),
        engineId: this.id,
      },
    };

    callbacks.onLog('info', `Submitting job ${config.jobId} to Python worker engine '${this.id}'`);
    await this.worker.postJson('/jobs/start', {
      jobId: config.jobId,
      plan: planWithEngine,
      onlySceneId: config.onlySceneId,
      sourceImagePath: config.sourceImagePath,
      customAudioPath: config.customAudioPath,
      codec: config.codec || 'libx264',
    });

    let lastMsg = '';
    let consecutivePollErrors = 0;

    // Poll local worker status at 550ms intervals with transient timeout resilience during heavy CPU encode
    while (true) {
      await new Promise((r) => setTimeout(r, 550));
      let statusResp: any;
      try {
        statusResp = await this.worker.getJson<any>(`/jobs/${config.jobId}`, 30000);
        consecutivePollErrors = 0;
      } catch (pollErr: any) {
        consecutivePollErrors += 1;
        if (consecutivePollErrors >= 6) {
          throw pollErr;
        }
        continue;
      }

      const genStatus: GenerationStatus = {
        jobId: config.jobId,
        projectId: config.projectId,
        engineId: this.id,
        stage: statusResp.stage,
        progress: Number(statusResp.progress || 0),
        message: String(statusResp.message || ''),
        currentSceneIndex: statusResp.currentSceneIndex,
        totalScenes: statusResp.totalScenes,
        error: statusResp.error,
        updatedAt: Number(statusResp.updatedAt || Date.now() / 1000),
      };

      if (genStatus.message && genStatus.message !== lastMsg) {
        lastMsg = genStatus.message;
        callbacks.onLog('info', genStatus.message);
      }
      callbacks.onProgress(genStatus);

      if (statusResp.stage === 'completed' && statusResp.result) {
        const r = statusResp.result;
        return {
          ...r,
          outputVideoUrl: toMediaUrl(r.outputVideoPath) || '',
          subtitleUrl: toMediaUrl(r.subtitlePath),
          thumbnailUrl: toMediaUrl(r.thumbnailPath),
        };
      }
      if (statusResp.stage === 'failed') {
        throw new Error(statusResp.error || statusResp.message || 'Engine generation failed');
      }
      if (statusResp.stage === 'cancelled') {
        throw new Error('Generation cancelled by user.');
      }
    }
  }

  async cancel(jobId: string): Promise<void> {
    await this.worker.postJson(`/jobs/${jobId}/cancel`, {});
  }

  async getStatus(jobId: string): Promise<GenerationStatus> {
    const s = await this.worker.getJson<any>(`/jobs/${jobId}`);
    return {
      jobId,
      projectId: s.projectId,
      engineId: this.id,
      stage: s.stage,
      progress: Number(s.progress || 0),
      message: String(s.message || ''),
      currentSceneIndex: s.currentSceneIndex,
      totalScenes: s.totalScenes,
      error: s.error,
      updatedAt: Number(s.updatedAt || Date.now() / 1000),
    };
  }
}

export class EngineRegistry {
  private readonly engines = new Map<string, VideoGenerationEngine>();
  private cachedCatalog: EngineTelemetry[] | null = null;
  private cachedCatalogAt = 0;
  private inflightCatalog: Promise<EngineTelemetry[]> | null = null;

  constructor(private readonly worker: PythonWorkerClient, private readonly db: StudioDatabase) {
    const definitions: Array<{ id: string; name: string; category: string; fallback?: string }> = [
      { id: 'cartoon-2d', name: '2D Cartoon Skeletal Animation Engine', category: '2d-cartoon', fallback: 'explainer-2d' },
      { id: 'explainer-2d', name: 'Explainer & Educational Motion-Graphics Engine', category: 'explainer', fallback: 'cartoon-2d' },
      { id: 'talking-avatar', name: 'Talking Characters & Avatars Engine', category: 'talking-avatar', fallback: 'cartoon-2d' },
      { id: 'image-to-video', name: 'Image-to-Video 2.5D Parallax Engine', category: 'image-to-video', fallback: 'cartoon-2d' },
      { id: 'anime-ai', name: 'Anime Cel-Shaded Animation Engine', category: 'anime', fallback: 'cartoon-2d' },
      { id: 'blender-3d', name: '3D Animation Engine (Software 3D + Optional Blender)', category: '3d-cartoon', fallback: 'cartoon-2d' },
      { id: 'realistic-ai', name: 'Cinematic Realistic Video Engine', category: 'realistic-ai', fallback: 'image-to-video' },
    ];

    const fetcher: CatalogFetcher = () => this.fetchRawCatalog();

    for (const def of definitions) {
      this.engines.set(
        def.id,
        new WorkerBackedVideoEngine(def.id, def.name, def.category, worker, db, fetcher, def.fallback)
      );
    }
  }

  invalidateCache(): void {
    this.cachedCatalog = null;
    this.cachedCatalogAt = 0;
  }

  private async fetchRawCatalog(forceRefresh = false): Promise<EngineTelemetry[]> {
    const now = Date.now();
    if (!forceRefresh && this.cachedCatalog && now - this.cachedCatalogAt < 5000) {
      return this.cachedCatalog;
    }
    if (this.inflightCatalog) {
      return this.inflightCatalog;
    }
    this.inflightCatalog = (async () => {
      try {
        const data = await this.worker.getJson<{ engines: EngineTelemetry[] }>('/engines');
        this.cachedCatalog = data.engines || [];
        this.cachedCatalogAt = Date.now();
        return this.cachedCatalog;
      } finally {
        this.inflightCatalog = null;
      }
    })();
    return this.inflightCatalog;
  }

  get(engineId: string): VideoGenerationEngine | undefined {
    return this.engines.get(engineId);
  }

  listInstances(): VideoGenerationEngine[] {
    return Array.from(this.engines.values());
  }

  async listTelemetry(forceRefresh = false): Promise<EngineTelemetry[]> {
    if (forceRefresh) {
      this.invalidateCache();
    }
    await this.fetchRawCatalog(forceRefresh);
    const results: EngineTelemetry[] = [];
    for (const eng of this.engines.values()) {
      results.push(await eng.getTelemetry());
    }
    return results;
  }
}
