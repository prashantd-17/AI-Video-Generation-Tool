import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { defaultProviderRegistry } from '../../packages/ai-providers/src/index.js';
import { createDatabase, type DatabaseHandle } from '../../packages/database/src/index.js';
import { executeJob, JobQueue } from '../../packages/job-engine/src/index.js';
import { generateSampleMovieFixture, resolveMediaBinaries } from '../../packages/media-engine/src/index.js';

let hasFfmpeg = false;
try {
  resolveMediaBinaries();
  hasFfmpeg = true;
} catch {
  hasFfmpeg = false;
}

describe.skipIf(!hasFfmpeg)('End-to-End Real FFmpeg Workflows', () => {
  let tmpDir: string;
  let fixturePath: string;
  let dbHandle: DatabaseHandle;
  let queue: JobQueue;

  beforeAll(async () => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mrs-e2e-'));
    fixturePath = path.join(tmpDir, 'sample-movie.mp4');
    await generateSampleMovieFixture(fixturePath, 15);
    dbHandle = createDatabase(path.join(tmpDir, 'test.db'));
    queue = new JobQueue(dbHandle.db);
  }, 60_000);

  afterAll(() => {
    dbHandle?.close();
    if (tmpDir && fs.existsSync(tmpDir)) {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  it('executes Workflow 1: Movie Recap Studio end-to-end and verifies MP4', async () => {
    const now = new Date().toISOString();
    const projectId = 'proj_e2e_recap';
    dbHandle.db.insertProject({
      id: projectId,
      name: 'E2E Cinematic Test',
      workflow: 'movie-recap',
      sourceFilePath: fixturePath,
      sourceFileName: 'sample-movie.mp4',
      configJson: JSON.stringify({
        qualityPreset: 'fast',
        aspectRatio: '16:9',
        editingPreset: 'cinematic-recap',
        subtitleStyle: 'cinematic',
        backgroundMusic: true,
      }),
      createdAt: now,
      updatedAt: now,
    });

    const job = queue.enqueue(projectId, 'movie-recap', {
      qualityPreset: 'fast',
      aspectRatio: '16:9',
      editingPreset: 'cinematic-recap',
      subtitleStyle: 'cinematic',
      backgroundMusic: true,
    });

    await executeJob(job, {
      db: dbHandle.db,
      queue,
      registry: defaultProviderRegistry,
      storageDir: tmpDir,
    });

    const finalJob = queue.get(job.id);
    expect(finalJob?.status).toBe('completed');
    expect(finalJob?.progress).toBe(100);

    const proj = dbHandle.db.getProject(projectId)!;
    const outMeta = JSON.parse(proj.outputMetadataJson || '{}') as { videoPath: string; scriptPath: string };
    const report = JSON.parse(proj.verificationReportJson || '{}') as { passed: boolean; hasVideo: boolean; hasAudio: boolean };
    expect(fs.existsSync(outMeta.videoPath)).toBe(true);
    expect(fs.existsSync(outMeta.scriptPath)).toBe(true);
    expect(report.passed).toBe(true);
    expect(report.hasVideo).toBe(true);
    expect(report.hasAudio).toBe(true);
  }, 120_000);

  it('executes Workflow 2: Shorts Studio with strict duration ceiling', async () => {
    const now = new Date().toISOString();
    const projectId = 'proj_e2e_shorts';
    dbHandle.db.insertProject({
      id: projectId,
      name: 'E2E Vertical Short',
      workflow: 'shorts-studio',
      sourceFilePath: fixturePath,
      sourceFileName: 'sample-movie.mp4',
      configJson: JSON.stringify({
        qualityPreset: 'fast',
        durationMode: 'auto',
        autoMaxDurationSec: 45,
        aspectRatio: '9:16',
        subtitleStyle: 'karaoke-highlight',
      }),
      createdAt: now,
      updatedAt: now,
    });

    const job = queue.enqueue(projectId, 'shorts-studio', {
      qualityPreset: 'fast',
      durationMode: 'auto',
      autoMaxDurationSec: 45,
      aspectRatio: '9:16',
      subtitleStyle: 'karaoke-highlight',
    });

    await executeJob(job, {
      db: dbHandle.db,
      queue,
      registry: defaultProviderRegistry,
      storageDir: tmpDir,
    });

    const finalJob = queue.get(job.id);
    expect(finalJob?.status).toBe('completed');

    const proj = dbHandle.db.getProject(projectId)!;
    const report = JSON.parse(proj.verificationReportJson || '{}') as {
      passed: boolean;
      durationSec: number;
      width: number;
      height: number;
    };
    expect(report.passed).toBe(true);
    expect(report.durationSec).toBeLessThanOrEqual(46);
    expect(report.height).toBeGreaterThan(report.width);
  }, 120_000);

  it('executes Workflow 3: Change Short Voice preserving footage & Hindi rules', async () => {
    const now = new Date().toISOString();
    const projectId = 'proj_e2e_voice';
    dbHandle.db.insertProject({
      id: projectId,
      name: 'E2E Voice Replace',
      workflow: 'change-short-voice',
      sourceFilePath: fixturePath,
      sourceFileName: 'sample-movie.mp4',
      configJson: JSON.stringify({
        tab: 'shorts',
        outputLanguage: 'hi',
        hindiStyle: 'masaledar-desi-hindi',
        allowGaalis: false,
        characterNameMap: { Scene: 'सीन' },
        voxcpm2MinTempo: 0.9,
        qualityPreset: 'fast',
      }),
      createdAt: now,
      updatedAt: now,
    });

    const job = queue.enqueue(projectId, 'change-short-voice', {
      tab: 'shorts',
      outputLanguage: 'hi',
      hindiStyle: 'masaledar-desi-hindi',
      allowGaalis: false,
      characterNameMap: { Scene: 'सीन' },
      voxcpm2MinTempo: 0.9,
      qualityPreset: 'fast',
    });

    await executeJob(job, {
      db: dbHandle.db,
      queue,
      registry: defaultProviderRegistry,
      storageDir: tmpDir,
    });

    const finalJob = queue.get(job.id);
    expect(finalJob?.status).toBe('completed');

    const proj = dbHandle.db.getProject(projectId)!;
    const report = JSON.parse(proj.verificationReportJson || '{}') as { passed: boolean };
    expect(report.passed).toBe(true);
  }, 120_000);
});
