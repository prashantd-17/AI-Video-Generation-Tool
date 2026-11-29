import path from 'node:path';
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { DatabaseSync } = require('node:sqlite');
import { DATA_DIR, toMediaUrl } from '../services/paths';

export interface ProjectRow {
  id: string;
  title: string;
  prompt: string;
  category: string;
  engineId: string;
  duration: number;
  resolution: string;
  aspectRatio: string;
  qualityProfile: string;
  status: string;
  planJson: string;
  outputVideoPath: string | null;
  thumbnailPath: string | null;
  subtitlePath: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface JobRow {
  id: string;
  projectId: string;
  engineId: string;
  status: string;
  progress: number;
  stage: string;
  message: string;
  logsJson: string;
  resultJson: string | null;
  error: string | null;
  createdAt: string;
  updatedAt: string;
}

export class StudioDatabase {
  private db: any;

  constructor(dbFilePath?: string) {
    const file = dbFilePath || path.join(DATA_DIR, 'studio.db');
    this.db = new DatabaseSync(file);
    this.db.exec('PRAGMA journal_mode = WAL;');
    this.db.exec('PRAGMA foreign_keys = ON;');
    this.migrate();
  }

  private migrate(): void {
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        prompt TEXT NOT NULL,
        category TEXT NOT NULL,
        engineId TEXT NOT NULL,
        duration REAL NOT NULL DEFAULT 60,
        resolution TEXT NOT NULL DEFAULT '1280x720',
        aspectRatio TEXT NOT NULL DEFAULT '16:9',
        qualityProfile TEXT NOT NULL DEFAULT 'balanced',
        status TEXT NOT NULL DEFAULT 'draft',
        planJson TEXT NOT NULL,
        outputVideoPath TEXT,
        thumbnailPath TEXT,
        subtitlePath TEXT,
        createdAt TEXT NOT NULL,
        updatedAt TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY,
        projectId TEXT NOT NULL,
        engineId TEXT NOT NULL,
        status TEXT NOT NULL,
        progress REAL NOT NULL DEFAULT 0,
        stage TEXT NOT NULL DEFAULT 'queued',
        message TEXT NOT NULL DEFAULT '',
        logsJson TEXT NOT NULL DEFAULT '[]',
        resultJson TEXT,
        error TEXT,
        createdAt TEXT NOT NULL,
        updatedAt TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS assets (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        type TEXT NOT NULL,
        filePath TEXT NOT NULL,
        sizeBytes INTEGER NOT NULL DEFAULT 0,
        createdAt TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        valueJson TEXT NOT NULL
      );
    `);

    const defaultSettings = this.getSettings();
    if (!defaultSettings.performanceMode) {
      this.saveSettings({
        performanceMode: 'balanced',
        computeDevice: 'auto',
        defaultResolution: '1280x720',
        defaultAspectRatio: '16:9',
        defaultFps: 24,
        ollamaEndpoint: 'http://127.0.0.1:11434',
        comfyUiEndpoint: 'http://127.0.0.1:8188',
        blenderPath: '',
        disabledEngines: [],
      });
    }
  }

  private enrichProject(row: ProjectRow | undefined): Record<string, any> | null {
    if (!row) return null;
    let plan: Record<string, any> = {};
    try {
      plan = JSON.parse(row.planJson);
      if (Array.isArray(plan.scenes)) {
        plan.scenes = plan.scenes.map((sc: Record<string, any>) => ({
          ...sc,
          renderedClipUrl: toMediaUrl(sc.renderedClipPath),
          thumbnailUrl: toMediaUrl(sc.thumbnailPath),
        }));
      }
    } catch {
      plan = {};
    }
    return {
      ...row,
      plan,
      outputVideoUrl: toMediaUrl(row.outputVideoPath),
      thumbnailUrl: toMediaUrl(row.thumbnailPath),
      subtitleUrl: toMediaUrl(row.subtitlePath),
    };
  }

  listProjects(): Record<string, any>[] {
    const rows = this.db.prepare('SELECT * FROM projects ORDER BY updatedAt DESC').all() as ProjectRow[];
    return rows.map((r) => this.enrichProject(r)!);
  }

  getProject(id: string): Record<string, any> | null {
    const row = this.db.prepare('SELECT * FROM projects WHERE id = ?').get(id) as ProjectRow | undefined;
    return this.enrichProject(row);
  }

  upsertProjectFromPlan(plan: Record<string, any>, status = 'storyboard-ready'): Record<string, any> {
    const meta = plan.project || {};
    const id = String(meta.projectId || `proj-${Date.now()}`);
    const now = new Date().toISOString();
    const existing = this.db.prepare('SELECT createdAt, outputVideoPath, thumbnailPath, subtitlePath FROM projects WHERE id = ?').get(id) as any;

    this.db
      .prepare(
        `INSERT INTO projects (
          id, title, prompt, category, engineId, duration, resolution, aspectRatio,
          qualityProfile, status, planJson, outputVideoPath, thumbnailPath, subtitlePath, createdAt, updatedAt
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          title = excluded.title,
          prompt = excluded.prompt,
          category = excluded.category,
          engineId = excluded.engineId,
          duration = excluded.duration,
          resolution = excluded.resolution,
          aspectRatio = excluded.aspectRatio,
          qualityProfile = excluded.qualityProfile,
          status = excluded.status,
          planJson = excluded.planJson,
          updatedAt = excluded.updatedAt`
      )
      .run(
        id,
        String(meta.title || 'Untitled Video'),
        String(meta.prompt || ''),
        String(meta.category || '2d-cartoon'),
        String(meta.engineId || 'cartoon-2d'),
        Number(meta.duration || 60),
        String(meta.resolution || '1280x720'),
        String(meta.aspectRatio || '16:9'),
        String(meta.qualityProfile || 'balanced'),
        status,
        JSON.stringify(plan),
        existing?.outputVideoPath ?? null,
        existing?.thumbnailPath ?? null,
        existing?.subtitlePath ?? null,
        existing?.createdAt ?? now,
        now
      );

    return this.getProject(id)!;
  }

  markProjectCompleted(
    projectId: string,
    outputVideoPath: string,
    thumbnailPath: string | null,
    subtitlePath: string | null,
    updatedPlan: Record<string, any>
  ): void {
    const now = new Date().toISOString();
    this.db
      .prepare(
        `UPDATE projects
         SET status = 'completed', outputVideoPath = ?, thumbnailPath = ?, subtitlePath = ?, planJson = ?, updatedAt = ?
         WHERE id = ?`
      )
      .run(outputVideoPath, thumbnailPath, subtitlePath, JSON.stringify(updatedPlan), now, projectId);
  }

  deleteProject(id: string): void {
    this.db.prepare('DELETE FROM projects WHERE id = ?').run(id);
  }

  createJob(job: { id: string; projectId: string; engineId: string; message?: string }): Record<string, any> {
    const now = new Date().toISOString();
    const initialLogs = JSON.stringify([`[${now}] Job ${job.id} created for engine ${job.engineId}`]);
    this.db
      .prepare(
        `INSERT INTO jobs (id, projectId, engineId, status, progress, stage, message, logsJson, createdAt, updatedAt)
         VALUES (?, ?, ?, 'queued', 0, 'queued', ?, ?, ?, ?)`
      )
      .run(job.id, job.projectId, job.engineId, job.message || 'Queued for rendering', initialLogs, now, now);
    return this.getJob(job.id)!;
  }

  updateJob(
    id: string,
    patch: {
      status?: string;
      progress?: number;
      stage?: string;
      message?: string;
      appendLog?: string;
      result?: Record<string, any>;
      error?: string | null;
    }
  ): Record<string, any> | null {
    const row = this.db.prepare('SELECT * FROM jobs WHERE id = ?').get(id) as JobRow | undefined;
    if (!row) return null;
    const logs: string[] = JSON.parse(row.logsJson || '[]');
    if (patch.appendLog) {
      logs.push(`[${new Date().toISOString().slice(11, 19)}] ${patch.appendLog}`);
      if (logs.length > 200) logs.splice(0, logs.length - 200);
    }
    const now = new Date().toISOString();
    this.db
      .prepare(
        `UPDATE jobs SET
          status = ?, progress = ?, stage = ?, message = ?, logsJson = ?, resultJson = ?, error = ?, updatedAt = ?
         WHERE id = ?`
      )
      .run(
        patch.status ?? row.status,
        patch.progress ?? row.progress,
        patch.stage ?? row.stage,
        patch.message ?? row.message,
        JSON.stringify(logs),
        patch.result ? JSON.stringify(patch.result) : row.resultJson,
        patch.error !== undefined ? patch.error : row.error,
        now,
        id
      );
    return this.getJob(id);
  }

  getJob(id: string): Record<string, any> | null {
    const row = this.db.prepare('SELECT * FROM jobs WHERE id = ?').get(id) as JobRow | undefined;
    if (!row) return null;
    return {
      ...row,
      logs: JSON.parse(row.logsJson || '[]'),
      result: row.resultJson ? JSON.parse(row.resultJson) : null,
    };
  }

  listJobs(): Record<string, any>[] {
    const rows = this.db.prepare('SELECT * FROM jobs ORDER BY createdAt DESC LIMIT 100').all() as JobRow[];
    return rows.map((r) => ({
      ...r,
      logs: JSON.parse(r.logsJson || '[]'),
      result: r.resultJson ? JSON.parse(r.resultJson) : null,
    }));
  }

  addAsset(asset: { id: string; name: string; type: string; filePath: string; sizeBytes: number }): Record<string, any> {
    const now = new Date().toISOString();
    this.db
      .prepare('INSERT OR REPLACE INTO assets (id, name, type, filePath, sizeBytes, createdAt) VALUES (?, ?, ?, ?, ?, ?)')
      .run(asset.id, asset.name, asset.type, asset.filePath, asset.sizeBytes, now);
    return { ...asset, url: toMediaUrl(asset.filePath), createdAt: now };
  }

  listAssets(): Record<string, any>[] {
    const rows = this.db.prepare('SELECT * FROM assets ORDER BY createdAt DESC').all() as any[];
    return rows.map((r) => ({ ...r, url: toMediaUrl(r.filePath) }));
  }

  deleteAsset(id: string): void {
    this.db.prepare('DELETE FROM assets WHERE id = ?').run(id);
  }

  getSettings(): Record<string, any> {
    const row = this.db.prepare("SELECT valueJson FROM settings WHERE key = 'studio'").get() as { valueJson: string } | undefined;
    if (!row) return {};
    try {
      return JSON.parse(row.valueJson);
    } catch {
      return {};
    }
  }

  saveSettings(settings: Record<string, any>): Record<string, any> {
    const merged = { ...this.getSettings(), ...settings };
    this.db
      .prepare("INSERT INTO settings (key, valueJson) VALUES ('studio', ?) ON CONFLICT(key) DO UPDATE SET valueJson = excluded.valueJson")
      .run(JSON.stringify(merged));
    return merged;
  }
}
