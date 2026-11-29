import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import { createStudioServer } from './index';

const CATEGORIES: Array<{ category: string; engineId: string; style?: string; prompt: string }> = [
  { category: '2d-cartoon', engineId: 'cartoon-2d', style: '2d-cartoon', prompt: 'A little boy explores a magical forest.' },
  { category: 'anime', engineId: 'anime-ai', prompt: 'An anime short about a girl with silver hair who meets a fox spirit in a neon city at night.' },
  { category: '3d-cartoon', engineId: 'blender-3d', prompt: 'A 3D cartoon robot and a dragon cross snowy mountains.' },
  { category: 'realistic-ai', engineId: 'realistic-ai', prompt: 'Cinematic storm rolling across the ocean at sunset.' },
  { category: 'educational', engineId: 'explainer-2d', prompt: 'Explain how volcanoes erupt.' },
  { category: 'talking-avatar', engineId: 'talking-avatar', prompt: 'Two hosts discuss renewable solar energy in a studio.' },
  { category: 'image-to-video', engineId: 'image-to-video', prompt: 'Cinematic sunrise over emerald forest hills.' },
];

test('Full-stack API integration: hardware, engines, every category, honest unavailability & MP4 render', async () => {
  const { server, worker, db } = await createStudioServer();
  await worker.ensureStarted();

  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', () => resolve()));
  const addr = server.address() as { port: number };
  const baseUrl = `http://127.0.0.1:${addr.port}`;
  const createdProjects: string[] = [];
  const createdDirs: string[] = [];

  try {
    // 1. Health & Dashboard Summary
    const sumRes = await fetch(`${baseUrl}/api/dashboard/summary`);
    assert.equal(sumRes.status, 200);
    const sum = await sumRes.json();
    assert.ok(sum.hardware.cpu.model);
    assert.ok(Array.isArray(sum.engines));
    assert.equal(sum.engines.length, 7, 'all seven engines must be listed');

    // Every engine must be usable on this machine (CPU-only / low VRAM friendly).
    for (const engine of sum.engines) {
      assert.equal(engine.available, true, `${engine.id} must be available: ${engine.reason}`);
      assert.equal(engine.status, 'ready', `${engine.id} must be ready: ${engine.status}`);
      assert.ok(engine.requiredVramMb <= 4096, `${engine.id} must not require more than 4 GB VRAM`);
    }

    // 2. Every category produces a storyboard routed to its own engine + style.
    const projects: Record<string, any> = {};
    for (const spec of CATEGORIES) {
      const storyRes = await fetch(`${baseUrl}/api/projects/generate-story`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt: spec.prompt,
          duration: 8,
          category: spec.category,
          ...(spec.style ? { style: spec.style } : {}),
          resolution: '640x360',
          fps: 15,
          qualityProfile: 'low-resource',
        }),
      });
      assert.equal(storyRes.status, 201, `${spec.category} story generation failed`);
      const project = await storyRes.json();
      assert.ok(project.id, `${spec.category}: project id missing (${JSON.stringify(project).slice(0, 300)})`);
      createdProjects.push(project.id);
      projects[spec.category] = project;

      assert.ok(project.plan.scenes.length >= 1);
      assert.equal(project.engineId, spec.engineId, `${spec.category} must route to ${spec.engineId}`);
      const narration = project.plan.scenes.map((s: any) => s.narration).join(' ');
      assert.ok(narration.length > 40, `${spec.category} produced empty narration`);
    }

    // Different prompts must not collapse into the same storyboard.
    const titles = Object.values(projects).map((p: any) => p.title);
    assert.equal(new Set(titles).size, titles.length, `prompt-specific titles expected, got ${titles}`);

    // Prompt details survive into the plan (characters / biome / time of day).
    const animeProject = projects['anime'];
    assert.equal(animeProject.plan.brief.biome, 'cyberpunk');
    assert.equal(animeProject.plan.brief.timeOfDay, 'night');
    assert.ok(
      animeProject.plan.characters.some((c: any) => c.appearance?.species === 'fox'),
      `expected a fox spirit in the cast, got ${JSON.stringify(animeProject.plan.characters.map((c: any) => c.appearance?.species))}`,
    );

    // 3. Test engine disable: honest 422 rejection with a recommended fallback.
    await fetch(`${baseUrl}/api/engines/talking-avatar/toggle`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: false }),
    });
    const badJobRes = await fetch(`${baseUrl}/api/jobs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: projects['talking-avatar'].id, engineId: 'talking-avatar' }),
    });
    assert.equal(badJobRes.status, 422);
    const badBody = await badJobRes.json();
    assert.equal(badBody.recommendedFallbackEngineId, 'cartoon-2d');

    await fetch(`${baseUrl}/api/engines/talking-avatar/toggle`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: true }),
    });

    // 4. Render real MP4s through the queue for the visual engines we can afford in CI.
    for (const category of ['2d-cartoon', 'anime', '3d-cartoon']) {
      const project = projects[category];
      assert.ok(project, `missing project for ${category}: ${Object.keys(projects).join(',')}`);
      const jobRes = await fetch(`${baseUrl}/api/jobs`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: project.id, engineId: project.engineId }),
      });
      assert.equal(jobRes.status, 202, `${category} job could not be queued`);
      const queuedJob = await jobRes.json();

      let finalJob: any = null;
      for (let i = 0; i < 240; i++) {
        await new Promise((r) => setTimeout(r, 500));
        const jr = await fetch(`${baseUrl}/api/jobs/${queuedJob.id}`);
        const j = await jr.json();
        if (j.status === 'completed') {
          finalJob = j;
          break;
        }
        if (j.status === 'failed') {
          assert.fail(`${category} render job failed unexpectedly: ${j.error}`);
        }
      }
      assert.ok(finalJob, `${category}: expected job to reach completed status`);
      assert.equal(finalJob.engineId, project.engineId);
      assert.ok(finalJob.result.outputVideoUrl.startsWith('/media/output/'));

      // 5. Verify the exported MP4 streams over HTTP with valid bytes.
      const mediaRes = await fetch(`${baseUrl}${finalJob.result.outputVideoUrl}`);
      assert.equal(mediaRes.status, 200);
      const mp4Buf = await mediaRes.arrayBuffer();
      assert.ok(mp4Buf.byteLength > 25000, `${category} MP4 is suspiciously small`);

      createdDirs.push(fs.realpathSync(finalJob.result.outputVideoPath).replace(/\/[^/]+$/, ''));
    }
  } finally {
    // Cleanup test artifacts
    for (const id of createdProjects) {
      try {
        db.deleteProject(id);
      } catch {
        /* already gone */
      }
    }
    for (const dir of createdDirs) {
      fs.rmSync(dir, { recursive: true, force: true });
    }
    worker.shutdown();
    await new Promise<void>((resolve) => (server as http.Server).close(() => resolve()));
  }
});
