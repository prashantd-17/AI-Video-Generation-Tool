import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  applyCharacterNameMapping,
  computeCacheSignature,
  resolveAspectDimensions,
  sanitizeHindiGaalis,
  validateHindiGaalis,
} from '../../packages/shared/src/index.js';
import { createDatabase } from '../../packages/database/src/index.js';
import { JobQueue } from '../../packages/job-engine/src/index.js';
import { ProviderRegistry } from '../../packages/ai-providers/src/index.js';
import { computeBoundedTempo } from '../../packages/narration-engine/src/index.js';
import { validateRecapScript, matchScenesToNarration } from '../../packages/story-engine/src/index.js';
import { buildClipVideoFilter, generateSubtitles, validateEditingTimeline } from '../../packages/editing-engine/src/index.js';

describe('Hindi gaali validation & character mapping', () => {
  it('accepts मसाला and rejects standalone साला when allowGaalis is OFF', () => {
    expect(validateHindiGaalis('इस कहानी में पूरा मसाला है।', false).valid).toBe(true);
    const bad = validateHindiGaalis('अरे साला क्या हुआ!', false);
    expect(bad.valid).toBe(false);
    expect(validateHindiGaalis(sanitizeHindiGaalis('अरे साला क्या हुआ!'), false).valid).toBe(true);
    expect(validateHindiGaalis('अरे साला क्या हुआ!', true).valid).toBe(true);
  });

  it('maps character names consistently at word boundaries', () => {
    expect(applyCharacterNameMapping('John met Johnny and John smiled.', { John: 'रवि' })).toBe(
      'रवि met Johnny and रवि smiled.'
    );
  });
});

describe('Strict provider enforcement (no silent substitution)', () => {
  it('throws when requesting an unconfigured provider instead of silently substituting', () => {
    const registry = new ProviderRegistry();
    delete process.env.GEMINI_API_KEY;
    expect(() => registry.requireProvider('vision', 'gemini')).toThrow(/not available/i);
  });
});

describe('Timing, cache, script, scene matching & FFmpeg filter builder', () => {
  it('enforces VoxCPM2 >= 0.90x tempo floor', () => {
    expect(computeBoundedTempo(4, 10, 0.9)).toBe(0.9);
    expect(computeBoundedTempo(10, 4, 0.9)).toBe(1.35);
    expect(computeBoundedTempo(6, 5, 0.9)).toBe(1.2);
  });

  it('computes deterministic cache signatures and even dimensions', () => {
    expect(computeCacheSignature({ b: 2, a: 1 })).toBe(computeCacheSignature({ a: 1, b: 2 }));
    const d = resolveAspectDimensions('9:16', 1080);
    expect(d.width % 2).toBe(0);
    expect(d.height % 2).toBe(0);
  });

  it('validates script duplicates and Shorts duration ceiling', () => {
    const res = validateRecapScript(
      {
        title: 'T',
        hook: 'Line.',
        language: 'en',
        targetDurationSec: 60,
        estimatedTotalDurationSec: 197,
        approved: false,
        editedByUser: false,
        blocks: [
          { id: 'b1', index: 0, section: 'hook', storyEventId: null, text: 'Line.', estimatedDurationSec: 100, matchedSceneIds: [] },
          { id: 'b2', index: 1, section: 'ending', storyEventId: null, text: 'Line.', estimatedDurationSec: 97, matchedSceneIds: [] },
        ],
      },
      90
    );
    expect(res.valid).toBe(false);
    expect(res.issues.length).toBeGreaterThanOrEqual(2);
  });

  it('matches scenes to narration blocks using event relevance and duplicate penalty', () => {
    const matched = matchScenesToNarration(
      {
        title: 'Demo',
        hook: 'Hook',
        language: 'en',
        targetDurationSec: 20,
        estimatedTotalDurationSec: 10,
        approved: true,
        editedByUser: false,
        blocks: [
          { id: 'b1', index: 0, section: 'intro', storyEventId: 'e1', text: 'Opening', estimatedDurationSec: 5, matchedSceneIds: [] },
          { id: 'b2', index: 1, section: 'climax', storyEventId: 'e2', text: 'Climax', estimatedDurationSec: 5, matchedSceneIds: [] },
        ],
      },
      {
        title: 'Demo',
        genre: 'Thriller',
        logline: 'Test',
        centralConflict: 'Conflict',
        characters: [],
        sourceDurationSec: 60,
        generatedAt: new Date().toISOString(),
        events: [
          { id: 'e1', order: 1, beat: 'setup', title: 'Start', summary: 'Start', startSec: 0, endSec: 20, sceneIds: ['s1'], characters: [], evidence: 'v', confidence: 0.9, importanceScore: 0.8 },
          { id: 'e2', order: 2, beat: 'climax', title: 'End', summary: 'End', startSec: 40, endSec: 60, sceneIds: ['s2'], characters: [], evidence: 'v', confidence: 0.9, importanceScore: 0.95 },
        ],
      },
      [
        { id: 's1', index: 0, startSec: 0, endSec: 20, durationSec: 20, keyframePath: null, isBlackFrame: false, isDuplicate: false, motionScore: 0.5 },
        { id: 's2', index: 1, startSec: 40, endSec: 60, durationSec: 20, keyframePath: null, isBlackFrame: false, isDuplicate: false, motionScore: 0.9 },
      ],
      []
    );
    expect(matched.blocks[0].matchedSceneIds[0]).toBe('s1');
    expect(matched.blocks[1].matchedSceneIds[0]).toBe('s2');
  });

  it('builds real FFmpeg motion filters and karaoke ASS subtitles', () => {
    const vf = buildClipVideoFilter(
      {
        clipId: 'c1',
        sourceFile: 'in.mp4',
        sourceStartSec: 0,
        sourceEndSec: 4,
        outputStartSec: 0,
        outputEndSec: 4,
        storyEventId: null,
        narrationBlockId: 'b1',
        sceneRelevanceScore: 0.9,
        crop: null,
        zoom: { start: 1.0, end: 1.1 },
        motion: 'zoom-in',
        transitionIn: 'fade',
        transitionDurationSec: 0.3,
        captionText: 'Hello world',
      },
      1080,
      1920,
      24,
      true,
      true
    );
    expect(vf).toContain('zoompan=');
    expect(vf).toContain('fade=t=in');
    expect(vf).toContain('fade=t=out');

    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'mrs-v2-subs-'));
    const subs = generateSubtitles(
      {
        title: 'D',
        hook: 'Hi',
        language: 'en',
        targetDurationSec: 4,
        estimatedTotalDurationSec: 4,
        approved: true,
        editedByUser: false,
        blocks: [{ id: 'b1', index: 0, section: 'hook', storyEventId: null, text: 'Hello world', estimatedDurationSec: 4, startSec: 0, endSec: 4, matchedSceneIds: [] }],
      },
      tmp,
      'karaoke-highlight',
      1080,
      1920
    );
    expect(fs.readFileSync(subs.assPath, 'utf8')).toContain('{\\k');
    fs.rmSync(tmp, { recursive: true, force: true });

    expect(
      validateEditingTimeline({
        version: '2.0',
        workflow: 'movie-recap',
        presetId: 'cinematic-recap',
        width: 1280,
        height: 720,
        fps: 24,
        totalDurationSec: 4,
        clips: [],
        narrationAudioPath: 'a.m4a',
        backgroundMusicVolume: 0.16,
      }).valid
    ).toBe(false);
  });

  it('persists jobs and retries cleanly in SQLite', () => {
    const handle = createDatabase(':memory:');
    const queue = new JobQueue(handle.db);
    const now = new Date().toISOString();
    handle.db.insertProject({
      id: 'p1',
      name: 'Test Project',
      workflow: 'movie-recap',
      configJson: '{}',
      createdAt: now,
      updatedAt: now,
    });
    const job = queue.enqueue('p1', 'movie-recap', {});
    expect(queue.claimNext('w1')?.status).toBe('analyzing');
    queue.fail(job.id, 'visual_analysis', 'No vision provider configured');
    expect(queue.get(job.id)?.status).toBe('failed');
    const retried = queue.retry(job.id);
    expect(retried?.status).toBe('queued');
    expect(retried?.retryCount).toBe(1);
    handle.close();
  });
});
