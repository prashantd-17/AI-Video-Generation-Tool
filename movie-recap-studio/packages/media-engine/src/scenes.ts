import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import type { MediaMetadata, SceneSegment } from '@mrs/shared';
import { runFfmpeg } from './binaries.js';

export interface SceneDetectionOptions {
  threshold?: number;
  minSceneDurationSec?: number;
  maxSceneDurationSec?: number;
  maxKeyframes?: number;
}

export async function detectScenes(
  filePath: string,
  metadata: MediaMetadata,
  outputDir: string,
  options: SceneDetectionOptions = {}
): Promise<SceneSegment[]> {
  const threshold = options.threshold ?? 0.3;
  const minSceneDurationSec = options.minSceneDurationSec ?? 1.5;
  const maxSceneDurationSec = options.maxSceneDurationSec ?? 15;
  const maxKeyframes = options.maxKeyframes ?? 40;

  fs.mkdirSync(outputDir, { recursive: true });

  // Run FFmpeg scene change detection + black frame detection in a single pass
  const cutTimestamps: number[] = [0];
  const blackIntervals: Array<{ start: number; end: number }> = [];

  try {
    const res = await runFfmpeg(
      [
        '-i',
        filePath,
        '-vf',
        `select='gt(scene,${threshold})',showinfo,blackdetect=d=0.4:pix_th=0.10`,
        '-f',
        'null',
        '-',
      ],
      { timeoutMs: 300_000 }
    );

    const ptsRegex = /pts_time:([0-9]+(?:\.[0-9]+)?)/g;
    let match: RegExpExecArray | null;
    while ((match = ptsRegex.exec(res.stderr)) !== null) {
      const t = Number(match[1]);
      if (Number.isFinite(t) && t > minSceneDurationSec && t < metadata.durationSec - 0.5) {
        const last = cutTimestamps[cutTimestamps.length - 1];
        if (t - last >= minSceneDurationSec) {
          cutTimestamps.push(Number(t.toFixed(3)));
        }
      }
    }

    const blackRegex = /black_start:([0-9.]+)\s+black_end:([0-9.]+)/g;
    while ((match = blackRegex.exec(res.stderr)) !== null) {
      blackIntervals.push({ start: Number(match[1]), end: Number(match[2]) });
    }
  } catch {
    // Fallback to uniform sampling if scene filter fails on unusual codecs
  }

  // Subdivide overly long continuous shots so story/editing always has rich candidates
  const refinedCuts: number[] = [0];
  const allBounds = [...cutTimestamps.slice(1), metadata.durationSec];
  for (const bound of allBounds) {
    let cursor = refinedCuts[refinedCuts.length - 1];
    while (bound - cursor > maxSceneDurationSec) {
      cursor = Number((cursor + maxSceneDurationSec).toFixed(3));
      refinedCuts.push(cursor);
    }
    if (bound - refinedCuts[refinedCuts.length - 1] >= 0.5) {
      refinedCuts.push(Number(bound.toFixed(3)));
    }
  }

  if (refinedCuts[refinedCuts.length - 1] < metadata.durationSec) {
    refinedCuts[refinedCuts.length - 1] = metadata.durationSec;
  }

  const rawSegments: SceneSegment[] = [];
  for (let i = 0; i < refinedCuts.length - 1; i++) {
    const startSec = refinedCuts[i];
    const endSec = refinedCuts[i + 1];
    const durationSec = Number((endSec - startSec).toFixed(3));
    if (durationSec < 0.4) continue;

    const midSec = startSec + durationSec / 2;
    const isBlackFrame = blackIntervals.some((b) => midSec >= b.start && midSec <= b.end);

    rawSegments.push({
      id: `scene-${String(i + 1).padStart(4, '0')}`,
      index: i,
      startSec,
      endSec,
      durationSec,
      keyframePath: null,
      isBlackFrame,
      isDuplicate: false,
      motionScore: Number(Math.min(1, 0.35 + (1 / Math.max(durationSec, 1)) * 0.65).toFixed(2)),
    });
  }

  // Extract representative keyframes (bounded by maxKeyframes for 8GB RAM optimization)
  const step = Math.max(1, Math.ceil(rawSegments.length / maxKeyframes));
  const seenHashes = new Set<string>();

  for (let i = 0; i < rawSegments.length; i += step) {
    const seg = rawSegments[i];
    const midSec = Number((seg.startSec + seg.durationSec / 2).toFixed(3));
    const framePath = path.join(outputDir, `${seg.id}.jpg`);

    try {
      await runFfmpeg([
        '-ss',
        String(midSec),
        '-i',
        filePath,
        '-frames:v',
        '1',
        '-vf',
        'scale=480:-2',
        '-q:v',
        '5',
        '-y',
        framePath,
      ]);

      if (fs.existsSync(framePath)) {
        seg.keyframePath = framePath;
        const buf = fs.readFileSync(framePath);
        const hash = crypto.createHash('md5').update(buf).digest('hex');
        seg.visualHash = hash;
        if (seenHashes.has(hash)) {
          seg.isDuplicate = true;
        } else {
          seenHashes.add(hash);
        }
      }
    } catch {
      seg.keyframePath = null;
    }
  }

  return rawSegments;
}
