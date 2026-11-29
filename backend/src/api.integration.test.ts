import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import { createStudioServer } from './index';

test('Full-stack API integration: hardware, engines, story generation, disabling engine & MP4 job render', async () => {
  const { server, worker, db } = await createStudioServer();
  await worker.ensureStarted();

  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', () => resolve()));
  const addr = server.address() as { port: number };
  const baseUrl = `http://127.0.0.1:${addr.port}`;

  try {
    // 1. Health & Dashboard Summary
    const sumRes = await fetch(`${baseUrl}/api/dashboard/summary`);
    assert.equal(sumRes.status, 200);
    const sum = await sumRes.json();
    assert.ok(sum.hardware.cpu.model);
    assert.ok(Array.isArray(sum.engines));
    assert.ok(sum.engines.some((e: any) => e.id === 'cartoon-2d' && e.available === true));

    // 2. Generate Storyboard
    const storyRes = await fetch(`${baseUrl}/api/projects/generate-story`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        prompt: 'Create an 8-second cartoon about a little boy in a magical forest.',
        duration: 8,
        category: '2d-cartoon',
        resolution: '640x360',
        fps: 15,
        qualityProfile: 'low-resource',
      }),
    });
    assert.equal(storyRes.status, 201);
    const project = await storyRes.json();
    assert.ok(project.id);
    assert.ok(project.plan.scenes.length >= 1);

    // 3. Test 6 (Engine disable/unavailability): Disable talking-avatar and verify honest 422 rejection
    await fetch(`${baseUrl}/api/engines/talking-avatar/toggle`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: false }),
    });
    const badJobRes = await fetch(`${baseUrl}/api/jobs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: project.id, engineId: 'talking-avatar' }),
    });
    assert.equal(badJobRes.status, 422);
    const badBody = await badJobRes.json();
    assert.equal(badBody.recommendedFallbackEngineId, 'cartoon-2d');

    // Re-enable talking-avatar
    await fetch(`${baseUrl}/api/engines/talking-avatar/toggle`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: true }),
    });

    // 4. Render real MP4 through Queue & poll to completion
    const jobRes = await fetch(`${baseUrl}/api/jobs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: project.id, engineId: 'cartoon-2d' }),
    });
    assert.equal(jobRes.status, 202);
    const queuedJob = await jobRes.json();

    let finalJob: any = null;
    for (let i = 0; i < 60; i++) {
      await new Promise((r) => setTimeout(r, 500));
      const jr = await fetch(`${baseUrl}/api/jobs/${queuedJob.id}`);
      const j = await jr.json();
      if (j.status === 'completed') {
        finalJob = j;
        break;
      }
      if (j.status === 'failed') {
        assert.fail(`Render job failed unexpectedly: ${j.error}`);
      }
    }
    assert.ok(finalJob, 'Expected job to reach completed status');
    assert.ok(finalJob.result.outputVideoUrl.startsWith('/media/output/'));

    // 5. Verify exported MP4 streams over HTTP with valid bytes
    const mediaRes = await fetch(`${baseUrl}${finalJob.result.outputVideoUrl}`);
    assert.equal(mediaRes.status, 200);
    const mp4Buf = await mediaRes.arrayBuffer();
    assert.ok(mp4Buf.byteLength > 25000);

    // Cleanup test artifacts
    db.deleteProject(project.id);
    if (finalJob.result.outputVideoPath) {
      fs.rmSync(fs.realpathSync(finalJob.result.outputVideoPath).replace(/\/[^/]+$/, ''), { recursive: true, force: true });
    }
  } finally {
    worker.shutdown();
    await new Promise<void>((resolve) => (server as http.Server).close(() => resolve()));
  }
});
