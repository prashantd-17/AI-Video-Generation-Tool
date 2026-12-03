import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  applyCharacterNameMapping,
  computeCacheSignature,
  validateHindiGaalis,
  sanitizeHindiGaalis,
  resolveAspectDimensions,
} from '../packages/shared/src/index.js';
import { computeBoundedTempo } from '../packages/narration-engine/src/index.js';
import { validateRecapScript } from '../packages/story-engine/src/index.js';
import { generateSubtitles } from '../packages/editing-engine/src/index.js';

describe('Hindi word-boundary gaali validation', () => {
  it('does NOT reject मसाला because साला appears inside it', () => {
    const res = validateHindiGaalis('इस कहानी में पूरा मसाला है और ट्विस्ट कमाल का है।', false);
    expect(res.valid).toBe(true);
    expect(res.foundTerms).toEqual([]);
  });

  it('rejects standalone gaalis when allowGaalis is OFF and sanitizes them', () => {
    const res = validateHindiGaalis('अरे साला यह क्या हो गया!', false);
    expect(res.valid).toBe(false);
    expect(res.foundTerms).toContain('साला');
    const clean = sanitizeHindiGaalis('अरे साला यह क्या हो गया!');
    expect(validateHindiGaalis(clean, false).valid).toBe(true);
  });

  it('permits gaalis when allowGaalis is ON', () => {
    const res = validateHindiGaalis('अरे साला यह क्या हो गया!', true);
    expect(res.valid).toBe(true);
  });
});

describe('Character name mapping & timing', () => {
  it('replaces character names consistently at word boundaries', () => {
    const out = applyCharacterNameMapping('John met Johnny and John ran away.', {
      John: 'रवि',
    });
    expect(out).toBe('रवि met Johnny and रवि ran away.');
  });

  it('enforces VoxCPM2 minimum tempo floor of 0.90x', () => {
    expect(computeBoundedTempo(5, 10, 0.9)).toBe(0.9);
    expect(computeBoundedTempo(10, 5, 0.9)).toBe(1.35);
    expect(computeBoundedTempo(6, 5, 0.9)).toBe(1.2);
  });

  it('produces deterministic cache signatures', () => {
    const a = computeCacheSignature({ z: 1, a: 'hello' });
    const b = computeCacheSignature({ a: 'hello', z: 1 });
    expect(a).toBe(b);
  });

  it('resolves even video dimensions for all aspect ratios', () => {
    for (const ratio of ['16:9', '9:16', '1:1', '4:5'] as const) {
      const dims = resolveAspectDimensions(ratio, 1280);
      expect(dims.width % 2).toBe(0);
      expect(dims.height % 2).toBe(0);
    }
  });
});

describe('Script validation & subtitle generation', () => {
  it('detects duplicate sentences and duration ceiling violations', () => {
    const res = validateRecapScript(
      {
        title: 'Test',
        hook: 'Same line.',
        language: 'en',
        targetDurationSec: 60,
        estimatedTotalDurationSec: 197,
        approved: false,
        editedByUser: false,
        blocks: [
          {
            id: 'blk-1',
            index: 0,
            section: 'hook',
            storyEventId: null,
            text: 'Same line.',
            estimatedDurationSec: 100,
            matchedSceneIds: [],
          },
          {
            id: 'blk-2',
            index: 1,
            section: 'ending',
            storyEventId: null,
            text: 'Same line.',
            estimatedDurationSec: 97,
            matchedSceneIds: [],
          },
        ],
      },
      90
    );
    expect(res.valid).toBe(false);
    expect(res.issues.length).toBeGreaterThanOrEqual(2);
  });

  it('generates valid SRT and karaoke ASS subtitle files', () => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'mrs-subs-'));
    const subs = generateSubtitles(
      {
        title: 'Demo',
        hook: 'Watch this.',
        language: 'en',
        targetDurationSec: 10,
        estimatedTotalDurationSec: 4,
        approved: true,
        editedByUser: false,
        blocks: [
          {
            id: 'blk-1',
            index: 0,
            section: 'hook',
            storyEventId: null,
            text: 'Watch what happens next in this story.',
            estimatedDurationSec: 4,
            startSec: 0,
            endSec: 4,
            matchedSceneIds: [],
          },
        ],
      },
      tmp,
      'karaoke-highlight',
      1080,
      1920
    );
    expect(subs.cueCount).toBe(1);
    expect(fs.readFileSync(subs.srtPath, 'utf8')).toContain('00:00:00,000 --> 00:00:04,000');
    expect(fs.readFileSync(subs.assPath, 'utf8')).toContain('{\\k');
    fs.rmSync(tmp, { recursive: true, force: true });
  });
});
