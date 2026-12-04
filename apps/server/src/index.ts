import 'dotenv/config';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { pipeline } from 'node:stream/promises';
import cors from '@fastify/cors';
import helmet from '@fastify/helmet';
import multipart from '@fastify/multipart';
import rateLimit from '@fastify/rate-limit';
import fastifyStatic from '@fastify/static';
import websocket from '@fastify/websocket';
import { defaultProviderRegistry } from '@mrs/ai-providers';
import { createDatabase, type ProjectRow } from '@mrs/database';
import { JobQueue } from '@mrs/job-engine';
import { inspectMedia, resolveMediaBinaries } from '@mrs/media-engine';
import {
  EDITING_PRESETS,
  QUALITY_PRESET_SETTINGS,
  WorkflowTypeSchema,
  type RecapScript,
} from '@mrs/shared';
import Fastify from 'fastify';
import { z } from 'zod';

const PORT = Number(process.env.PORT || 4100);
const HOST = process.env.HOST || '0.0.0.0';
const MAX_UPLOAD_MB = Number(process.env.MAX_UPLOAD_MB || 4096);
const STORAGE_DIR = path.resolve(process.cwd(), process.env.STORAGE_DIR || '../../storage');
const DB_PATH = process.env.DATABASE_URL
  ? path.resolve(process.cwd(), process.env.DATABASE_URL)
  : path.join(STORAGE_DIR, 'movie-recap-studio.db');

const ALLOWED_VIDEO_EXTS = new Set(['.mp4', '.mkv', '.mov', '.webm', '.avi', '.m4v', '.ts']);

for (const sub of ['uploads', 'jobs', 'exports', 'assets/music', 'assets/sfx']) {
  fs.mkdirSync(path.join(STORAGE_DIR, sub), { recursive: true });
}

export async function buildServer() {
  const dbHandle = createDatabase(DB_PATH);
  const queue = new JobQueue(dbHandle.db);

  const app = Fastify({
    logger: {
      level: process.env.NODE_ENV === 'production' ? 'info' : 'warn',
      redact: ['req.headers.authorization', 'req.headers.cookie'],
    },
  });

  await app.register(cors, { origin: true });
  await app.register(helmet, {
    contentSecurityPolicy: false,
    crossOriginResourcePolicy: { policy: 'cross-origin' },
    frameguard: false,
  });
  await app.register(rateLimit, {
    max: Number(process.env.RATE_LIMIT_MAX || 200),
    timeWindow: '1 minute',
  });
  await app.register(multipart, {
    limits: { fileSize: MAX_UPLOAD_MB * 1024 * 1024, files: 1 },
  });
  await app.register(websocket);

  if (process.env.AUTH_ENABLED === 'true' && process.env.API_ACCESS_TOKEN) {
    app.addHook('onRequest', async (req, reply) => {
      if (req.url === '/api/health' || !req.url.startsWith('/api/')) return;
      if (req.headers.authorization !== `Bearer ${process.env.API_ACCESS_TOKEN}`) {
        return reply.code(401).send({ error: 'Unauthorized' });
      }
    });
  }

  app.get('/api/health', async () => {
    let mediaStatus: { available: boolean; source?: string; error?: string } = { available: false };
    try {
      const bins = resolveMediaBinaries();
      mediaStatus = { available: true, source: bins.source };
    } catch (err) {
      mediaStatus = { available: false, error: err instanceof Error ? err.message : 'Missing FFmpeg' };
    }
    return {
      status: 'ok',
      service: 'movie-recap-studio',
      version: '2.0.0',
      timestamp: new Date().toISOString(),
      media: mediaStatus,
      storageDir: STORAGE_DIR,
    };
  });

  app.get('/api/providers', async () => ({
    providers: defaultProviderRegistry.listStatuses(),
  }));

  app.post<{ Params: { id: string } }>('/api/providers/:id/test', async (req, reply) => {
    const adapter = defaultProviderRegistry.get(req.params.id);
    if (!adapter) return reply.code(404).send({ error: `Unknown provider "${req.params.id}"` });
    const result = await adapter.testConnection();
    return { providerId: adapter.id, ...result };
  });

  app.get('/api/presets', async () => ({
    editingPresets: Object.values(EDITING_PRESETS),
    qualityPresets: QUALITY_PRESET_SETTINGS,
  }));

  app.get('/api/settings', async () => {
    const rows = dbHandle.db.listSettings();
    const map: Record<string, unknown> = {};
    for (const r of rows) {
      try {
        map[r.key] = JSON.parse(r.valueJson);
      } catch {
        map[r.key] = r.valueJson;
      }
    }
    return {
      settings: {
        defaultQualityPreset: process.env.DEFAULT_QUALITY_PRESET || 'balanced',
        workerConcurrency: Number(process.env.WORKER_CONCURRENCY || 1),
        ffmpegThreads: Number(process.env.FFMPEG_THREADS || 4),
        shortsAutoMaxDurationSec: Number(process.env.SHORTS_AUTO_MAX_DURATION_SEC || 90),
        ...map,
      },
    };
  });

  app.put('/api/settings', async (req) => {
    const body = (req.body && typeof req.body === 'object' ? req.body : {}) as Record<string, unknown>;
    const now = new Date().toISOString();
    const allowedKeys = new Set([
      'defaultQualityPreset',
      'workerConcurrency',
      'ffmpegThreads',
      'shortsAutoMaxDurationSec',
      'defaultLanguage',
      'defaultEditingPreset',
    ]);
    for (const [k, v] of Object.entries(body)) {
      if (allowedKeys.has(k)) {
        dbHandle.db.setSetting(k, JSON.stringify(v), now);
      }
    }
    return { saved: true };
  });

  // Projects CRUD
  app.get('/api/projects', async () => ({
    projects: dbHandle.db.listProjects(100).map(serializeProject),
  }));

  app.get<{ Params: { id: string } }>('/api/projects/:id', async (req, reply) => {
    const row = dbHandle.db.getProject(req.params.id);
    if (!row) return reply.code(404).send({ error: 'Project not found' });
    return { project: serializeProject(row) };
  });

  const CreateProjectSchema = z.object({
    name: z.string().min(1).max(160),
    workflow: WorkflowTypeSchema,
    config: z.record(z.string(), z.unknown()).default({}),
  });

  app.post('/api/projects', async (req, reply) => {
    const parsed = CreateProjectSchema.safeParse(req.body);
    if (!parsed.success) {
      return reply.code(400).send({ error: 'Invalid project payload', details: parsed.error.flatten() });
    }
    const now = new Date().toISOString();
    const id = `proj_${crypto.randomBytes(6).toString('hex')}`;
    const row: ProjectRow = {
      id,
      name: parsed.data.name.trim(),
      workflow: parsed.data.workflow,
      sourceFilePath: null,
      sourceFileName: null,
      sourceMetadataJson: null,
      configJson: JSON.stringify(parsed.data.config),
      scenesJson: null,
      visualAnalysisJson: null,
      transcriptJson: null,
      storyMapJson: null,
      scriptJson: null,
      timelineJson: null,
      outputMetadataJson: null,
      verificationReportJson: null,
      createdAt: now,
      updatedAt: now,
    };
    dbHandle.db.insertProject(row);
    return reply.code(201).send({ project: serializeProject(row) });
  });

  app.delete<{ Params: { id: string } }>('/api/projects/:id', async (req) => {
    dbHandle.db.deleteProject(req.params.id);
    return { deleted: true };
  });

  app.post<{ Params: { id: string } }>('/api/projects/:id/upload', async (req, reply) => {
    const project = dbHandle.db.getProject(req.params.id);
    if (!project) return reply.code(404).send({ error: 'Project not found' });

    const data = await req.file();
    if (!data) return reply.code(400).send({ error: 'No video file uploaded' });

    const ext = path.extname(data.filename || '').toLowerCase();
    if (!ALLOWED_VIDEO_EXTS.has(ext)) {
      return reply.code(400).send({
        error: `Unsupported extension "${ext}". Allowed: ${Array.from(ALLOWED_VIDEO_EXTS).join(', ')}`,
      });
    }

    const safeName = `${req.params.id}-${Date.now()}${ext}`;
    const destPath = path.join(STORAGE_DIR, 'uploads', safeName);
    await pipeline(data.file, fs.createWriteStream(destPath));

    try {
      const metadata = await inspectMedia(destPath);
      queue.updateProject(req.params.id, {
        sourceFilePath: destPath,
        sourceFileName: data.filename,
        sourceMetadataJson: JSON.stringify(metadata),
      });
      return { uploaded: true, metadata };
    } catch (err) {
      fs.rmSync(destPath, { force: true });
      return reply.code(400).send({
        error: `Invalid media file: ${err instanceof Error ? err.message : 'FFprobe failed'}`,
      });
    }
  });

  app.post<{ Params: { id: string } }>('/api/projects/:id/start', async (req, reply) => {
    const project = dbHandle.db.getProject(req.params.id);
    if (!project) return reply.code(404).send({ error: 'Project not found' });
    if (!project.sourceFilePath || !fs.existsSync(project.sourceFilePath)) {
      return reply.code(400).send({ error: 'Upload a source video before starting processing' });
    }
    const bodyConfig = (req.body && typeof req.body === 'object' ? req.body : {}) as Record<string, unknown>;
    const mergedConfig = {
      ...(JSON.parse(project.configJson || '{}') as Record<string, unknown>),
      ...bodyConfig,
    };
    queue.updateProject(project.id, { configJson: JSON.stringify(mergedConfig) });
    const job = queue.enqueue(
      project.id,
      project.workflow as 'movie-recap' | 'shorts-studio' | 'change-short-voice',
      mergedConfig
    );
    return reply.code(201).send({ job });
  });

  app.put<{ Params: { id: string } }>('/api/projects/:id/script', async (req, reply) => {
    const project = dbHandle.db.getProject(req.params.id);
    if (!project) return reply.code(404).send({ error: 'Project not found' });

    const body = req.body as { script?: RecapScript; approve?: boolean; resumeJobId?: string };
    if (!body?.script) return reply.code(400).send({ error: 'Missing script payload' });

    const updatedScript: RecapScript = {
      ...body.script,
      editedByUser: true,
      approved: body.approve ?? true,
      approvedAt: new Date().toISOString(),
    };
    queue.updateProject(project.id, { scriptJson: JSON.stringify(updatedScript) });
    if (body.resumeJobId) queue.retry(body.resumeJobId);
    return { script: updatedScript };
  });

  app.get<{ Params: { id: string } }>('/api/projects/:id/stream', async (req, reply) => {
    const project = dbHandle.db.getProject(req.params.id);
    if (!project?.outputMetadataJson) return reply.code(404).send({ error: 'No rendered video available' });

    const outMeta = JSON.parse(project.outputMetadataJson) as { videoPath?: string };
    if (!outMeta.videoPath || !fs.existsSync(outMeta.videoPath)) {
      return reply.code(404).send({ error: 'Rendered video file not found' });
    }

    const stat = fs.statSync(outMeta.videoPath);
    const range = req.headers.range;
    if (range) {
      const parts = range.replace(/bytes=/, '').split('-');
      const start = parseInt(parts[0], 10);
      const end = parts[1] ? parseInt(parts[1], 10) : stat.size - 1;
      reply
        .code(206)
        .header('Content-Range', `bytes ${start}-${end}/${stat.size}`)
        .header('Accept-Ranges', 'bytes')
        .header('Content-Length', end - start + 1)
        .header('Content-Type', 'video/mp4');
      return reply.send(fs.createReadStream(outMeta.videoPath, { start, end }));
    }

    reply
      .header('Content-Length', stat.size)
      .header('Accept-Ranges', 'bytes')
      .header('Content-Type', 'video/mp4');
    return reply.send(fs.createReadStream(outMeta.videoPath));
  });

  app.get<{ Params: { id: string; artifact: string } }>(
    '/api/projects/:id/download/:artifact',
    async (req, reply) => {
      const project = dbHandle.db.getProject(req.params.id);
      if (!project?.outputMetadataJson) return reply.code(404).send({ error: 'No outputs available' });

      const outMeta = JSON.parse(project.outputMetadataJson) as Record<string, string | null>;
      const map: Record<string, { key: string; mime: string; filename: string }> = {
        video: { key: 'videoPath', mime: 'video/mp4', filename: `${project.id}.mp4` },
        narration: { key: 'narrationPath', mime: 'audio/mp4', filename: `${project.id}-narration.m4a` },
        subtitles: { key: 'subtitlePath', mime: 'text/plain; charset=utf-8', filename: `${project.id}.srt` },
        script: { key: 'scriptPath', mime: 'text/plain; charset=utf-8', filename: `${project.id}-script.txt` },
        'timing-report': { key: 'timingReportPath', mime: 'application/json', filename: `${project.id}-timing-report.json` },
        'quality-report': { key: 'qualityReportPath', mime: 'application/json', filename: `${project.id}-quality-report.json` },
        'contact-sheet': { key: 'contactSheetPath', mime: 'image/jpeg', filename: `${project.id}-contact-sheet.jpg` },
      };

      const spec = map[req.params.artifact];
      if (!spec) return reply.code(400).send({ error: 'Unknown artifact type' });

      const filePath = outMeta[spec.key];
      if (!filePath || !fs.existsSync(filePath)) {
        return reply.code(404).send({ error: `Artifact "${req.params.artifact}" not available` });
      }

      const resolved = path.resolve(filePath);
      if (!resolved.startsWith(path.resolve(STORAGE_DIR))) {
        return reply.code(403).send({ error: 'Forbidden path' });
      }

      reply
        .header('Content-Type', spec.mime)
        .header('Content-Disposition', `attachment; filename="${spec.filename}"`);
      return reply.send(fs.createReadStream(resolved));
    }
  );

  // Jobs API
  app.get('/api/jobs', async () => ({ jobs: queue.list(100) }));

  app.get<{ Params: { id: string } }>('/api/jobs/:id', async (req, reply) => {
    const job = queue.get(req.params.id);
    if (!job) return reply.code(404).send({ error: 'Job not found' });
    return { job };
  });

  app.get<{ Params: { id: string } }>('/api/jobs/:id/logs', async (req) => ({
    logs: queue.getLogs(req.params.id),
  }));

  app.post<{ Params: { id: string } }>('/api/jobs/:id/retry', async (req, reply) => {
    const job = queue.retry(req.params.id);
    if (!job) return reply.code(404).send({ error: 'Job not found' });
    return { job };
  });

  app.post<{ Params: { id: string } }>('/api/jobs/:id/cancel', async (req, reply) => {
    const job = queue.cancel(req.params.id);
    if (!job) return reply.code(404).send({ error: 'Job not found' });
    return { job };
  });

  app.get('/ws/jobs', { websocket: true }, (socket) => {
    const timer = setInterval(() => {
      if (socket.readyState === 1) {
        socket.send(JSON.stringify({ type: 'jobs_snapshot', jobs: queue.list(25) }));
      }
    }, 1500);
    socket.on('close', () => clearInterval(timer));
  });

  const webDist = path.resolve(process.cwd(), '../web/dist');
  if (fs.existsSync(webDist)) {
    await app.register(fastifyStatic, { root: webDist, prefix: '/' });
    app.setNotFoundHandler((req, reply) => {
      if (req.url.startsWith('/api/')) return reply.code(404).send({ error: 'Not found' });
      return reply.sendFile('index.html');
    });
  }

  return { app, dbHandle, queue };
}

function serializeProject(row: ProjectRow) {
  return {
    id: row.id,
    name: row.name,
    workflow: row.workflow,
    sourceFileName: row.sourceFileName,
    hasSourceFile: Boolean(row.sourceFilePath && fs.existsSync(row.sourceFilePath)),
    sourceMetadata: row.sourceMetadataJson ? JSON.parse(row.sourceMetadataJson) : null,
    config: JSON.parse(row.configJson || '{}'),
    scenesCount: row.scenesJson ? (JSON.parse(row.scenesJson) as unknown[]).length : 0,
    storyMap: row.storyMapJson ? JSON.parse(row.storyMapJson) : null,
    script: row.scriptJson ? JSON.parse(row.scriptJson) : null,
    timeline: row.timelineJson ? JSON.parse(row.timelineJson) : null,
    outputMetadata: row.outputMetadataJson ? JSON.parse(row.outputMetadataJson) : null,
    verificationReport: row.verificationReportJson ? JSON.parse(row.verificationReportJson) : null,
    createdAt: row.createdAt,
    updatedAt: row.updatedAt,
  };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  buildServer()
    .then(async ({ app, dbHandle }) => {
      await app.listen({ port: PORT, host: HOST });
      console.log(`Movie Recap Studio API listening on http://${HOST}:${PORT}`);
      const shutdown = async () => {
        await app.close();
        dbHandle.close();
        process.exit(0);
      };
      process.on('SIGINT', shutdown);
      process.on('SIGTERM', shutdown);
    })
    .catch((err) => {
      console.error('Failed to start server:', err);
      process.exit(1);
    });
}
