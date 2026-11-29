import http from 'node:http';
import path from 'node:path';
import fs from 'node:fs';
import express from 'express';
import cors from 'cors';
import { StudioDatabase } from './database/sqlite';
import { PythonWorkerClient } from './services/worker-client';
import { EngineRegistry } from './engine-registry/registry';
import { StudioWsHub } from './websocket/hub';
import { JobQueueOrchestrator } from './jobs/queue';
import { createApiRouter } from './controllers/api';
import { ASSETS_DIR, BACKEND_PORT, OUTPUT_DIR, PROJECTS_DIR, REPO_ROOT } from './services/paths';

export async function createStudioServer() {
  const app = express();
  app.use(cors());
  app.use(express.json({ limit: '25mb' }));

  const db = new StudioDatabase();
  const worker = new PythonWorkerClient();
  const registry = new EngineRegistry(worker, db);

  const server = http.createServer(app);
  const ws = new StudioWsHub(server);
  const queue = new JobQueueOrchestrator(db, registry, ws);

  // Media static streaming (supports HTTP Byte-Range requests automatically for <video> seeking!)
  app.use('/media/output', express.static(OUTPUT_DIR));
  app.use('/media/assets', express.static(ASSETS_DIR));
  app.use('/media/projects', express.static(PROJECTS_DIR));

  app.use('/api', createApiRouter({ db, worker, registry, queue }));

  // Serve built Angular frontend bundle if present (for single-port launcher / production mode)
  const distBrowser = path.join(REPO_ROOT, 'frontend', 'dist', 'frontend', 'browser');
  if (fs.existsSync(distBrowser)) {
    app.use(express.static(distBrowser));
    app.get(/^\/(?!api|media|ws).*/, (_req, res) => {
      res.sendFile(path.join(distBrowser, 'index.html'));
    });
  }

  return { app, server, db, worker, registry, queue, ws };
}

if (require.main === module) {
  createStudioServer()
    .then(async ({ server, worker }) => {
      try {
        await worker.ensureStarted();
      } catch (err) {
        console.warn('[backend] Worker deferred startup warning:', err);
      }
      server.listen(BACKEND_PORT, '0.0.0.0', () => {
        console.log(`[Local AI Video Studio] Backend & WebSocket listening on http://0.0.0.0:${BACKEND_PORT}`);
      });

      const shutdown = () => {
        worker.shutdown();
        server.close(() => process.exit(0));
      };
      process.on('SIGINT', shutdown);
      process.on('SIGTERM', shutdown);
    })
    .catch((err) => {
      console.error('Fatal startup error:', err);
      process.exit(1);
    });
}
