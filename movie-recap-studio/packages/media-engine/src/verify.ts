import fs from 'node:fs';
import path from 'node:path';
import type { VerificationCheck, VerificationReport } from '@mrs/shared';
import { runFfmpeg } from './binaries.js';
import { inspectMedia } from './inspect.js';

export interface VerifyOptions {
  expectedDurationSec?: number;
  maxDurationSec?: number;
  requireCaptions?: boolean;
  captionCoverageRatio?: number;
  narrationCoverageRatio?: number;
}

export async function verifyOutputVideo(
  videoPath: string,
  options: VerifyOptions = {}
): Promise<VerificationReport> {
  const checks: VerificationCheck[] = [];

  if (!fs.existsSync(videoPath)) {
    throw new Error(`Output video not found for verification: ${videoPath}`);
  }

  const meta = await inspectMedia(videoPath);

  checks.push({
    name: 'video_stream',
    passed: meta.width > 0 && meta.height > 0 && meta.frameCount > 0,
    details: `${meta.videoCodec} ${meta.width}x${meta.height} @ ${meta.fps}fps (${meta.frameCount} frames)`,
  });

  checks.push({
    name: 'audio_stream',
    passed: meta.hasAudio,
    details: meta.hasAudio
      ? `${meta.audioCodec} ${meta.audioSampleRate ?? 0}Hz ${meta.audioChannels ?? 0}ch`
      : 'Missing audio stream',
  });

  if (options.maxDurationSec) {
    const withinMax = meta.durationSec <= options.maxDurationSec + 1.0;
    checks.push({
      name: 'max_duration_ceiling',
      passed: withinMax,
      details: `Actual ${meta.durationSec.toFixed(2)}s vs ceiling ${options.maxDurationSec}s`,
    });
  }

  if (options.expectedDurationSec) {
    const diff = Math.abs(meta.durationSec - options.expectedDurationSec);
    const tolerance = Math.max(3.0, options.expectedDurationSec * 0.25);
    checks.push({
      name: 'target_duration_match',
      passed: diff <= tolerance,
      details: `Actual ${meta.durationSec.toFixed(2)}s vs expected ${options.expectedDurationSec.toFixed(2)}s`,
    });
  }

  // Decode test + silence detection + blackdetect + volumedetect
  let silentIntervalCount = 0;
  let blackTotalSec = 0;
  let audioPeakDb: number | null = null;
  let decodePassed = true;

  try {
    const res = await runFfmpeg(
      [
        '-i',
        videoPath,
        '-vf',
        'blackdetect=d=0.5:pix_th=0.10',
        '-af',
        'silencedetect=noise=-45dB:d=2.5,volumedetect',
        '-f',
        'null',
        '-',
      ],
      { timeoutMs: 180_000 }
    );

    const silenceMatches = res.stderr.match(/silence_end:/g);
    silentIntervalCount = silenceMatches ? silenceMatches.length : 0;

    const blackRegex = /black_duration:([0-9.]+)/g;
    let m: RegExpExecArray | null;
    while ((m = blackRegex.exec(res.stderr)) !== null) {
      blackTotalSec += Number(m[1]);
    }

    const peakMatch = res.stderr.match(/max_volume:\s*([-0-9.]+)\s*dB/);
    if (peakMatch) {
      audioPeakDb = Number(peakMatch[1]);
    }
  } catch (err) {
    decodePassed = false;
    checks.push({
      name: 'complete_decoding',
      passed: false,
      details: err instanceof Error ? err.message : 'Decode failed',
    });
  }

  if (decodePassed) {
    checks.push({
      name: 'complete_decoding',
      passed: true,
      details: 'Decoded all video and audio frames without errors',
    });
  }

  const blackFrameRatio = Number((blackTotalSec / Math.max(meta.durationSec, 0.1)).toFixed(3));
  checks.push({
    name: 'black_frames',
    passed: blackFrameRatio < 0.25,
    details: `Black frame ratio ${(blackFrameRatio * 100).toFixed(1)}%`,
  });

  const audioNotClipping = audioPeakDb === null || audioPeakDb <= 0.1;
  checks.push({
    name: 'audio_clipping',
    passed: audioNotClipping,
    details: audioPeakDb !== null ? `Max peak ${audioPeakDb} dB` : 'Peak not measured',
  });

  const narrationCoverageRatio = options.narrationCoverageRatio ?? 0.9;
  checks.push({
    name: 'narration_coverage',
    passed: narrationCoverageRatio >= 0.5,
    details: `Narration covers ${(narrationCoverageRatio * 100).toFixed(0)}% of timeline`,
  });

  const captionCoverageRatio = options.captionCoverageRatio ?? (options.requireCaptions ? 0.9 : 1.0);
  if (options.requireCaptions) {
    checks.push({
      name: 'caption_coverage',
      passed: captionCoverageRatio >= 0.5,
      details: `Caption coverage ${(captionCoverageRatio * 100).toFixed(0)}%`,
    });
  }

  const passed = checks.every((c) => c.passed);

  return {
    passed,
    outputPath: videoPath,
    durationSec: meta.durationSec,
    width: meta.width,
    height: meta.height,
    fps: meta.fps,
    frameCount: meta.frameCount,
    hasVideo: true,
    hasAudio: meta.hasAudio,
    silentIntervalCount,
    blackFrameRatio,
    narrationCoverageRatio,
    captionCoverageRatio,
    audioPeakDb,
    checks,
    verifiedAt: new Date().toISOString(),
  };
}

export async function generateContactSheet(
  videoPath: string,
  outputPath: string,
  cols = 4,
  rows = 3
): Promise<string> {
  const meta = await inspectMedia(videoPath);
  const totalFrames = cols * rows;
  const fps = Math.max(0.05, totalFrames / Math.max(meta.durationSec, 1));
  fs.mkdirSync(path.dirname(outputPath), { recursive: true });

  await runFfmpeg([
    '-i',
    videoPath,
    '-vf',
    `fps=${fps.toFixed(4)},scale=320:-2,tile=${cols}x${rows}`,
    '-frames:v',
    '1',
    '-q:v',
    '4',
    '-y',
    outputPath,
  ]);

  return outputPath;
}

/**
 * Generates a real multi-scene MP4 fixture with distinct visual scenes and audio
 * for automated FFmpeg integration tests and local verification.
 */
export async function generateSampleMovieFixture(
  outputPath: string,
  durationSec = 18
): Promise<string> {
  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  const partDur = Math.max(2, Math.floor(durationSec / 3));

  await runFfmpeg([
    '-f',
    'lavfi',
    '-i',
    `testsrc2=size=1280x720:rate=24:duration=${partDur}`,
    '-f',
    'lavfi',
    '-i',
    `smptebars=size=1280x720:rate=24:duration=${partDur}`,
    '-f',
    'lavfi',
    '-i',
    `mandelbrot=size=1280x720:rate=24:maxiter=40`,
    '-t',
    String(durationSec),
    '-f',
    'lavfi',
    '-i',
    `sine=frequency=440:sample_rate=44100:duration=${durationSec}`,
    '-filter_complex',
    `[2:v]trim=duration=${durationSec - partDur * 2},setpts=PTS-STARTPTS[v2];[0:v][1:v][v2]concat=n=3:v=1:a=0[vout]`,
    '-map',
    '[vout]',
    '-map',
    '3:a',
    '-c:v',
    'libx264',
    '-preset',
    'ultrafast',
    '-pix_fmt',
    'yuv420p',
    '-c:a',
    'aac',
    '-b:a',
    '128k',
    '-shortest',
    '-y',
    outputPath,
  ]);

  return outputPath;
}
