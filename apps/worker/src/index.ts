import 'dotenv/config';
import os from 'node:os';
import path from 'node:path';
import { defaultProviderRegistry } from '@mrs/ai-providers';
import { createDatabase } from '@mrs/database';
import { executeJob, JobQueue } from '@mrs/job-engine';

const workerId = `worker-${os.hostname()}-${process.pid}`;
const storageDir = path.resolve(process.cwd(), process.env.STORAGE_DIR || '../../storage');
const dbPath = process.env.DATABASE_URL
  ? path.resolve(process.cwd(), process.env.DATABASE_URL)
  : path.join(storageDir, 'movie-recap-studio.db');
const concurrency = Math.max(1, Number(process.env.WORKER_CONCURRENCY || 1));
const pollIntervalMs = Math.max(500, Number(process.env.WORKER_POLL_INTERVAL_MS || 1500));

const dbHandle = createDatabase(dbPath);
const queue = new JobQueue(dbHandle.db);

let activeCount = 0;
let shuttingDown = false;

async function poll() {
  if (shuttingDown) return;
  while (activeCount < concurrency && !shuttingDown) {
    const job = queue.claimNext(workerId);
    if (!job) break;

    activeCount += 1;
    console.log(`[${workerId}] Claimed job ${job.id} (${job.workflow})`);
    executeJob(job, {
      db: dbHandle.db,
      queue,
      registry: defaultProviderRegistry,
      storageDir,
    })
      .catch((err) => {
        console.error(`[${workerId}] Unhandled error in job ${job.id}:`, err);
      })
      .finally(() => {
        activeCount -= 1;
      });
  }
}

console.log(`[${workerId}] Started (concurrency=${concurrency}, storage=${storageDir})`);
const timer = setInterval(() => {
  void poll();
}, pollIntervalMs);

function shutdown(signal: string) {
  if (shuttingDown) return;
  shuttingDown = true;
  clearInterval(timer);
  console.log(`[${workerId}] Received ${signal}, shutting down gracefully...`);
  const wait = setInterval(() => {
    if (activeCount === 0) {
      clearInterval(wait);
      dbHandle.close();
      process.exit(0);
    }
  }, 250);
}

process.on('SIGINT', () => shutdown('SIGINT'));
process.on('SIGTERM', () => shutdown('SIGTERM'));
