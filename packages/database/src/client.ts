import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import type { JobLogRow, JobRow, NewJobRow, NewProjectRow, ProjectRow } from './schema.js';

export interface StudioDb {
  insertProject(row: NewProjectRow): void;
  getProject(id: string): ProjectRow | null;
  listProjects(limit?: number): ProjectRow[];
  updateProject(id: string, patch: Partial<NewProjectRow>): void;
  deleteProject(id: string): void;

  insertJob(row: NewJobRow): void;
  getJob(id: string): JobRow | null;
  listJobs(limit?: number): JobRow[];
  findNextQueuedJob(): JobRow | null;
  updateJob(id: string, patch: Partial<NewJobRow>): void;

  insertJobLog(entry: { jobId: string; level: string; stage: string; message: string; createdAt: string }): void;
  listJobLogs(jobId: string, limit?: number): JobLogRow[];

  getCache(key: string): { key: string; stage: string; payloadJson: string; createdAt: string } | null;
  setCache(key: string, stage: string, payloadJson: string, createdAt: string): void;

  getSetting(key: string): string | null;
  setSetting(key: string, valueJson: string, updatedAt: string): void;
  listSettings(): Array<{ key: string; valueJson: string; updatedAt: string }>;
}

export interface DatabaseHandle {
  db: StudioDb;
  sqlite: DatabaseSync;
  dbPath: string;
  close: () => void;
}

const MIGRATION_SQL = `
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  workflow TEXT NOT NULL,
  source_file_path TEXT,
  source_file_name TEXT,
  source_metadata_json TEXT,
  config_json TEXT NOT NULL,
  scenes_json TEXT,
  visual_analysis_json TEXT,
  transcript_json TEXT,
  story_map_json TEXT,
  script_json TEXT,
  timeline_json TEXT,
  output_metadata_json TEXT,
  verification_report_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  workflow TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  progress REAL NOT NULL DEFAULT 0,
  current_stage TEXT NOT NULL DEFAULT 'queued',
  completed_stages_json TEXT NOT NULL DEFAULT '[]',
  config_json TEXT NOT NULL,
  error_message TEXT,
  retry_count INTEGER NOT NULL DEFAULT 0,
  max_retries INTEGER NOT NULL DEFAULT 3,
  worker_id TEXT,
  started_at TEXT,
  completed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_project_id ON jobs(project_id);

CREATE TABLE IF NOT EXISTS job_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  level TEXT NOT NULL DEFAULT 'info',
  stage TEXT NOT NULL,
  message TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_job_logs_job_id ON job_logs(job_id);

CREATE TABLE IF NOT EXISTS cache_entries (
  key TEXT PRIMARY KEY,
  stage TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
`;

function mapProjectRow(r: Record<string, unknown>): ProjectRow {
  return {
    id: String(r.id),
    name: String(r.name),
    workflow: String(r.workflow),
    sourceFilePath: (r.source_file_path as string | null) ?? null,
    sourceFileName: (r.source_file_name as string | null) ?? null,
    sourceMetadataJson: (r.source_metadata_json as string | null) ?? null,
    configJson: String(r.config_json),
    scenesJson: (r.scenes_json as string | null) ?? null,
    visualAnalysisJson: (r.visual_analysis_json as string | null) ?? null,
    transcriptJson: (r.transcript_json as string | null) ?? null,
    storyMapJson: (r.story_map_json as string | null) ?? null,
    scriptJson: (r.script_json as string | null) ?? null,
    timelineJson: (r.timeline_json as string | null) ?? null,
    outputMetadataJson: (r.output_metadata_json as string | null) ?? null,
    verificationReportJson: (r.verification_report_json as string | null) ?? null,
    createdAt: String(r.created_at),
    updatedAt: String(r.updated_at),
  };
}

function mapJobRow(r: Record<string, unknown>): JobRow {
  return {
    id: String(r.id),
    projectId: String(r.project_id),
    workflow: String(r.workflow),
    status: String(r.status),
    progress: Number(r.progress),
    currentStage: String(r.current_stage),
    completedStagesJson: String(r.completed_stages_json),
    configJson: String(r.config_json),
    errorMessage: (r.error_message as string | null) ?? null,
    retryCount: Number(r.retry_count),
    maxRetries: Number(r.max_retries),
    workerId: (r.worker_id as string | null) ?? null,
    startedAt: (r.started_at as string | null) ?? null,
    completedAt: (r.completed_at as string | null) ?? null,
    createdAt: String(r.created_at),
    updatedAt: String(r.updated_at),
  };
}

const PROJECT_COL_MAP: Record<string, string> = {
  name: 'name',
  workflow: 'workflow',
  sourceFilePath: 'source_file_path',
  sourceFileName: 'source_file_name',
  sourceMetadataJson: 'source_metadata_json',
  configJson: 'config_json',
  scenesJson: 'scenes_json',
  visualAnalysisJson: 'visual_analysis_json',
  transcriptJson: 'transcript_json',
  storyMapJson: 'story_map_json',
  scriptJson: 'script_json',
  timelineJson: 'timeline_json',
  outputMetadataJson: 'output_metadata_json',
  verificationReportJson: 'verification_report_json',
  updatedAt: 'updated_at',
};

const JOB_COL_MAP: Record<string, string> = {
  status: 'status',
  progress: 'progress',
  currentStage: 'current_stage',
  completedStagesJson: 'completed_stages_json',
  configJson: 'config_json',
  errorMessage: 'error_message',
  retryCount: 'retry_count',
  maxRetries: 'max_retries',
  workerId: 'worker_id',
  startedAt: 'started_at',
  completedAt: 'completed_at',
  updatedAt: 'updated_at',
};

export function createDatabase(dbPath?: string): DatabaseHandle {
  const resolvedPath =
    dbPath ||
    process.env.DATABASE_URL ||
    path.resolve(process.cwd(), 'storage/movie-recap-studio.db');

  if (resolvedPath !== ':memory:') {
    fs.mkdirSync(path.dirname(resolvedPath), { recursive: true });
  }

  const sqlite = new DatabaseSync(resolvedPath);
  sqlite.exec('PRAGMA journal_mode = WAL;');
  sqlite.exec('PRAGMA foreign_keys = ON;');
  sqlite.exec('PRAGMA busy_timeout = 5000;');
  sqlite.exec(MIGRATION_SQL);

  const db: StudioDb = {
    insertProject(row) {
      sqlite
        .prepare(
          `INSERT INTO projects (
            id, name, workflow, source_file_path, source_file_name, source_metadata_json,
            config_json, scenes_json, visual_analysis_json, transcript_json, story_map_json,
            script_json, timeline_json, output_metadata_json, verification_report_json,
            created_at, updated_at
          ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
        )
        .run(
          row.id,
          row.name,
          row.workflow,
          row.sourceFilePath ?? null,
          row.sourceFileName ?? null,
          row.sourceMetadataJson ?? null,
          row.configJson,
          row.scenesJson ?? null,
          row.visualAnalysisJson ?? null,
          row.transcriptJson ?? null,
          row.storyMapJson ?? null,
          row.scriptJson ?? null,
          row.timelineJson ?? null,
          row.outputMetadataJson ?? null,
          row.verificationReportJson ?? null,
          row.createdAt,
          row.updatedAt
        );
    },

    getProject(id) {
      const row = sqlite.prepare('SELECT * FROM projects WHERE id = ? LIMIT 1').get(id) as
        | Record<string, unknown>
        | undefined;
      return row ? mapProjectRow(row) : null;
    },

    listProjects(limit = 100) {
      const rows = sqlite
        .prepare('SELECT * FROM projects ORDER BY updated_at DESC LIMIT ?')
        .all(limit) as Record<string, unknown>[];
      return rows.map(mapProjectRow);
    },

    updateProject(id, patch) {
      const sets: string[] = [];
      const vals: unknown[] = [];
      for (const [k, v] of Object.entries(patch)) {
        const col = PROJECT_COL_MAP[k];
        if (col && v !== undefined) {
          sets.push(`${col} = ?`);
          vals.push(v);
        }
      }
      if (sets.length === 0) return;
      vals.push(id);
      sqlite.prepare(`UPDATE projects SET ${sets.join(', ')} WHERE id = ?`).run(...(vals as never[]));
    },

    deleteProject(id) {
      sqlite.prepare('DELETE FROM projects WHERE id = ?').run(id);
    },

    insertJob(row) {
      sqlite
        .prepare(
          `INSERT INTO jobs (
            id, project_id, workflow, status, progress, current_stage, completed_stages_json,
            config_json, error_message, retry_count, max_retries, worker_id,
            started_at, completed_at, created_at, updated_at
          ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
        )
        .run(
          row.id,
          row.projectId,
          row.workflow,
          row.status ?? 'queued',
          row.progress ?? 0,
          row.currentStage ?? 'queued',
          row.completedStagesJson ?? '[]',
          row.configJson,
          row.errorMessage ?? null,
          row.retryCount ?? 0,
          row.maxRetries ?? 3,
          row.workerId ?? null,
          row.startedAt ?? null,
          row.completedAt ?? null,
          row.createdAt,
          row.updatedAt
        );
    },

    getJob(id) {
      const row = sqlite.prepare('SELECT * FROM jobs WHERE id = ? LIMIT 1').get(id) as
        | Record<string, unknown>
        | undefined;
      return row ? mapJobRow(row) : null;
    },

    listJobs(limit = 50) {
      const rows = sqlite
        .prepare('SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?')
        .all(limit) as Record<string, unknown>[];
      return rows.map(mapJobRow);
    },

    findNextQueuedJob() {
      const row = sqlite
        .prepare("SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at ASC LIMIT 1")
        .get() as Record<string, unknown> | undefined;
      return row ? mapJobRow(row) : null;
    },

    updateJob(id, patch) {
      const sets: string[] = [];
      const vals: unknown[] = [];
      for (const [k, v] of Object.entries(patch)) {
        const col = JOB_COL_MAP[k];
        if (col && v !== undefined) {
          sets.push(`${col} = ?`);
          vals.push(v);
        }
      }
      if (sets.length === 0) return;
      vals.push(id);
      sqlite.prepare(`UPDATE jobs SET ${sets.join(', ')} WHERE id = ?`).run(...(vals as never[]));
    },

    insertJobLog(entry) {
      sqlite
        .prepare('INSERT INTO job_logs (job_id, level, stage, message, created_at) VALUES (?, ?, ?, ?, ?)')
        .run(entry.jobId, entry.level, entry.stage, entry.message, entry.createdAt);
    },

    listJobLogs(jobId, limit = 200) {
      const rows = sqlite
        .prepare('SELECT * FROM job_logs WHERE job_id = ? ORDER BY id DESC LIMIT ?')
        .all(jobId, limit) as Record<string, unknown>[];
      return rows.map((r) => ({
        id: Number(r.id),
        jobId: String(r.job_id),
        level: String(r.level),
        stage: String(r.stage),
        message: String(r.message),
        createdAt: String(r.created_at),
      }));
    },

    getCache(key) {
      const row = sqlite.prepare('SELECT * FROM cache_entries WHERE key = ? LIMIT 1').get(key) as
        | Record<string, unknown>
        | undefined;
      if (!row) return null;
      return {
        key: String(row.key),
        stage: String(row.stage),
        payloadJson: String(row.payload_json),
        createdAt: String(row.created_at),
      };
    },

    setCache(key, stage, payloadJson, createdAt) {
      sqlite
        .prepare(
          `INSERT INTO cache_entries (key, stage, payload_json, created_at)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET payload_json = excluded.payload_json, created_at = excluded.created_at`
        )
        .run(key, stage, payloadJson, createdAt);
    },

    getSetting(key) {
      const row = sqlite.prepare('SELECT value_json FROM app_settings WHERE key = ? LIMIT 1').get(key) as
        | { value_json: string }
        | undefined;
      return row ? row.value_json : null;
    },

    setSetting(key, valueJson, updatedAt) {
      sqlite
        .prepare(
          `INSERT INTO app_settings (key, value_json, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at`
        )
        .run(key, valueJson, updatedAt);
    },

    listSettings() {
      const rows = sqlite.prepare('SELECT * FROM app_settings ORDER BY key ASC').all() as Array<{
        key: string;
        value_json: string;
        updated_at: string;
      }>;
      return rows.map((r) => ({ key: r.key, valueJson: r.value_json, updatedAt: r.updated_at }));
    },
  };

  return {
    db,
    sqlite,
    dbPath: resolvedPath,
    close: () => sqlite.close(),
  };
}
