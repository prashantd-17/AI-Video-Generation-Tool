import crypto from 'node:crypto';
import { EventEmitter } from 'node:events';
import type { JobRow, NewProjectRow, StudioDb } from '@mrs/database';
import type { JobStatus, WorkflowType } from '@mrs/shared';

export interface JobEventPayload {
  jobId: string;
  projectId: string;
  status: JobStatus;
  progress: number;
  stage: string;
  message?: string;
}

export class JobQueue extends EventEmitter {
  constructor(private db: StudioDb) {
    super();
  }

  enqueue(projectId: string, workflow: WorkflowType, config: Record<string, unknown>): JobRow {
    const now = new Date().toISOString();
    const id = `job_${crypto.randomBytes(6).toString('hex')}`;
    const row: JobRow = {
      id,
      projectId,
      workflow,
      status: 'queued',
      progress: 0,
      currentStage: 'queued',
      completedStagesJson: '[]',
      configJson: JSON.stringify(config),
      errorMessage: null,
      retryCount: 0,
      maxRetries: 3,
      workerId: null,
      startedAt: null,
      completedAt: null,
      createdAt: now,
      updatedAt: now,
    };
    this.db.insertJob(row);
    this.log(id, 'info', 'queued', `Job enqueued for workflow ${workflow}`);
    return row;
  }

  claimNext(workerId: string): JobRow | null {
    const job = this.db.findNextQueuedJob();
    if (!job) return null;
    const now = new Date().toISOString();

    this.db.updateJob(job.id, {
      status: 'analyzing',
      workerId,
      startedAt: job.startedAt ?? now,
      updatedAt: now,
    });

    return this.get(job.id);
  }

  get(jobId: string): JobRow | null {
    return this.db.getJob(jobId);
  }

  list(limit = 50): JobRow[] {
    return this.db.listJobs(limit);
  }

  updateProgress(
    jobId: string,
    status: JobStatus,
    stage: string,
    progress: number,
    message?: string
  ): void {
    const now = new Date().toISOString();
    const job = this.get(jobId);
    if (!job) return;

    this.db.updateJob(jobId, {
      status,
      currentStage: stage,
      progress: Math.min(100, Math.max(0, progress)),
      updatedAt: now,
      ...(status === 'completed' ? { completedAt: now } : {}),
    });

    if (message) {
      this.log(jobId, 'info', stage, message);
    }

    this.emit('progress', {
      jobId,
      projectId: job.projectId,
      status,
      progress,
      stage,
      message,
    } satisfies JobEventPayload);
  }

  markStageCompleted(jobId: string, stage: string): void {
    const job = this.get(jobId);
    if (!job) return;
    const list = JSON.parse(job.completedStagesJson || '[]') as string[];
    if (!list.includes(stage)) {
      list.push(stage);
      this.db.updateJob(jobId, {
        completedStagesJson: JSON.stringify(list),
        updatedAt: new Date().toISOString(),
      });
    }
  }

  fail(jobId: string, stage: string, errorMessage: string): void {
    const now = new Date().toISOString();
    const job = this.get(jobId);
    if (!job) return;

    this.db.updateJob(jobId, {
      status: 'failed',
      currentStage: stage,
      errorMessage,
      updatedAt: now,
    });

    this.log(jobId, 'error', stage, errorMessage);
    this.emit('progress', {
      jobId,
      projectId: job.projectId,
      status: 'failed',
      progress: job.progress,
      stage,
      message: errorMessage,
    } satisfies JobEventPayload);
  }

  retry(jobId: string): JobRow | null {
    const job = this.get(jobId);
    if (!job) return null;
    const now = new Date().toISOString();

    this.db.updateJob(jobId, {
      status: 'queued',
      errorMessage: null,
      retryCount: job.retryCount + 1,
      updatedAt: now,
    });

    this.log(jobId, 'info', 'retry', `Job re-queued for resume (attempt #${job.retryCount + 1})`);
    return this.get(jobId);
  }

  cancel(jobId: string): JobRow | null {
    const job = this.get(jobId);
    if (!job) return null;
    const now = new Date().toISOString();

    this.db.updateJob(jobId, {
      status: 'cancelled',
      updatedAt: now,
    });

    this.log(jobId, 'warn', 'cancelled', 'Job cancelled by user');
    return this.get(jobId);
  }

  log(jobId: string, level: 'info' | 'warn' | 'error', stage: string, message: string): void {
    this.db.insertJobLog({
      jobId,
      level,
      stage,
      message,
      createdAt: new Date().toISOString(),
    });
  }

  getLogs(jobId: string) {
    return this.db.listJobLogs(jobId, 200);
  }

  getCache<T>(key: string): T | null {
    const row = this.db.getCache(key);
    if (!row) return null;
    try {
      return JSON.parse(row.payloadJson) as T;
    } catch {
      return null;
    }
  }

  setCache(key: string, stage: string, payload: unknown): void {
    this.db.setCache(key, stage, JSON.stringify(payload), new Date().toISOString());
  }

  updateProject(projectId: string, patch: Partial<NewProjectRow>): void {
    this.db.updateProject(projectId, { ...patch, updatedAt: new Date().toISOString() });
  }
}
