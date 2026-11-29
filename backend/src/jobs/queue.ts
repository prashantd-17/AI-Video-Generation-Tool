import crypto from 'node:crypto';
import { StudioDatabase } from '../database/sqlite';
import { EngineRegistry } from '../engine-registry/registry';
import { GenerationConfig } from '../engine-registry/interfaces';
import { StudioWsHub } from '../websocket/hub';

interface QueuedTask {
  config: GenerationConfig;
  engineId: string;
}

/**
 * Sequential Job Queue Orchestrator:
 * Ensures multiple heavy AI/video tasks never overload a 4 GB VRAM / low-RAM desktop simultaneously.
 */
export class JobQueueOrchestrator {
  private readonly queue: QueuedTask[] = [];
  private activeJobId: string | null = null;
  private processing = false;

  constructor(
    private readonly db: StudioDatabase,
    private readonly registry: EngineRegistry,
    private readonly ws: StudioWsHub
  ) {}

  async enqueue(params: {
    projectId: string;
    engineId?: string;
    onlySceneId?: string;
    sourceImagePath?: string;
    customAudioPath?: string;
    codec?: 'libx264' | 'libx265';
  }): Promise<Record<string, any>> {
    const project = this.db.getProject(params.projectId);
    if (!project) {
      throw new Error(`Project '${params.projectId}' does not exist.`);
    }

    const engineId = params.engineId || project.engineId || project.plan?.project?.engineId || 'cartoon-2d';
    const engine = this.registry.get(engineId);
    if (!engine) {
      throw new Error(`Engine '${engineId}' is not registered.`);
    }

    const jobId = `job-${crypto.randomBytes(5).toString('hex')}`;
    const config: GenerationConfig = {
      jobId,
      projectId: params.projectId,
      plan: project.plan,
      onlySceneId: params.onlySceneId,
      sourceImagePath: params.sourceImagePath,
      customAudioPath: params.customAudioPath,
      codec: params.codec || 'libx264',
    };

    // Validate honestly BEFORE accepting into queue so unavailable engines never return fake success
    const validation = await engine.validateRequirements(config);
    if (!validation.valid) {
      const errMsg = validation.errors.join(' ');
      const failedRow = this.db.createJob({ id: jobId, projectId: params.projectId, engineId, message: errMsg });
      this.db.updateJob(jobId, { status: 'failed', stage: 'failed', message: errMsg, error: errMsg, appendLog: errMsg });
      this.ws.broadcast('job:updated', this.db.getJob(jobId));
      const err: any = new Error(errMsg);
      err.statusCode = 422;
      err.recommendedFallbackEngineId = validation.recommendedFallbackEngineId;
      err.job = failedRow;
      throw err;
    }

    const jobRow = this.db.createJob({
      id: jobId,
      projectId: params.projectId,
      engineId,
      message: params.onlySceneId ? `Queued scene ${params.onlySceneId}` : 'Queued full video render',
    });

    this.queue.push({ config, engineId });
    this.ws.broadcast('job:created', jobRow);
    void this.pump();
    return jobRow;
  }

  async cancelJob(jobId: string): Promise<Record<string, any> | null> {
    const queuedIdx = this.queue.findIndex((q) => q.config.jobId === jobId);
    if (queuedIdx >= 0) {
      this.queue.splice(queuedIdx, 1);
      const updated = this.db.updateJob(jobId, {
        status: 'cancelled',
        stage: 'cancelled',
        message: 'Cancelled while in queue',
        appendLog: 'Cancelled by user before execution.',
      });
      this.ws.broadcast('job:updated', updated);
      return updated;
    }

    const job = this.db.getJob(jobId);
    if (job && this.activeJobId === jobId) {
      const eng = this.registry.get(job.engineId);
      if (eng) {
        await eng.cancel(jobId);
      }
      const updated = this.db.updateJob(jobId, {
        status: 'cancelled',
        stage: 'cancelled',
        message: 'Cancellation requested',
        appendLog: 'Cancellation signal sent to active worker.',
      });
      this.ws.broadcast('job:updated', updated);
      return updated;
    }
    return job;
  }

  async retryJob(jobId: string): Promise<Record<string, any>> {
    const oldJob = this.db.getJob(jobId);
    if (!oldJob) {
      throw new Error(`Job '${jobId}' not found.`);
    }
    return this.enqueue({
      projectId: oldJob.projectId,
      engineId: oldJob.engineId,
    });
  }

  private async pump(): Promise<void> {
    if (this.processing) return;
    this.processing = true;

    while (this.queue.length > 0) {
      const next = this.queue.shift()!;
      const { config, engineId } = next;
      const engine = this.registry.get(engineId);
      if (!engine) continue;

      this.activeJobId = config.jobId;
      const runningJob = this.db.updateJob(config.jobId, {
        status: 'running',
        stage: 'initializing',
        progress: 1,
        message: `Starting generation on ${engine.name}`,
        appendLog: `Started on ${engine.name}`,
      });
      this.ws.broadcast('job:updated', runningJob);

      try {
        const result = await engine.generate(config, {
          onProgress: (st) => {
            const updated = this.db.updateJob(config.jobId, {
              status: 'running',
              stage: st.stage,
              progress: st.progress,
              message: st.message,
            });
            this.ws.broadcast('job:progress', updated);
          },
          onLog: (_lvl, line) => {
            const updated = this.db.updateJob(config.jobId, { appendLog: line });
            this.ws.broadcast('job:log', { jobId: config.jobId, line, job: updated });
          },
        });

        this.db.markProjectCompleted(
          config.projectId,
          result.outputVideoPath,
          result.thumbnailPath || null,
          result.subtitlePath || null,
          result.updatedPlan || config.plan
        );

        const doneJob = this.db.updateJob(config.jobId, {
          status: 'completed',
          stage: 'completed',
          progress: 100,
          message: `Completed (${result.durationSeconds}s MP4)`,
          result: result as unknown as Record<string, any>,
          appendLog: `Exported ${result.outputVideoUrl} (${Math.round(result.fileSizeBytes / 1024)} KB)`,
        });
        this.ws.broadcast('job:completed', {
          job: doneJob,
          project: this.db.getProject(config.projectId),
        });
      } catch (err: any) {
        const msg = err?.message || String(err);
        const isCancelled = msg.toLowerCase().includes('cancel');
        const failedJob = this.db.updateJob(config.jobId, {
          status: isCancelled ? 'cancelled' : 'failed',
          stage: isCancelled ? 'cancelled' : 'failed',
          message: msg,
          error: isCancelled ? null : msg,
          appendLog: `Error: ${msg}`,
        });
        this.ws.broadcast('job:failed', failedJob);
      } finally {
        this.activeJobId = null;
      }
    }

    this.processing = false;
  }
}
