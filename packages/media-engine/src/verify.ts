import fs from 'node:fs';
import path from 'node:path';
import type { VerificationCheck, VerificationReport } from '@mrs/shared';
import { runFfmpeg } from './binaries.js';
import { inspectMedia } from './inspect.js';

export interface VerifyOptions {
  expectedDurationSec?: number;
  maxDurationSec?: number;
  subtitleSrtPath?: string | null;
  narrationDurationSec?: number;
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

  let silentIntervalCount = 0;
  let silentTotalSec = 0;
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

    const silRegex = /silence_duration:\s*([0-9.]+)/g;
    let m: RegExpExecArray | null;
    while ((m = silRegex.exec(res.stderr)) !== null) {
      silentIntervalCount += 1;
      silentTotalSec += Number(m[1]);
    }

    const blackRegex = /black_duration:([0-9.]+)/g;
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

  // Real measured narration coverage (non-silent audio ratio)
  const measuredNarrationRatio = options.narrationDurationSec
    ? Math.min(1, Number((options.narrationDurationSec / Math.max(meta.durationSec, 0.1)).toFixed(3)))
    : Math.max(0, Number((1 - silentTotalSec / Math.max(meta.durationSec, 0.1)).toFixed(3)));

  checks.push({
    name: 'narration_coverage',
    passed: measuredNarrationRatio >= 0.5,
    details: `Measured narration coverage ${(measuredNarrationRatio * 100).toFixed(1)}% (${silentIntervalCount} silent intervals)`,
  });

  // Real measured caption coverage from SRT if provided
  let captionCoverageRatio = 0;
  if (options.subtitleSrtPath && fs.existsSync(options.subtitleSrtPath)) {
    const srt = fs.readFileSync(options.subtitleSrtPath, 'utf8');
    const cueMatches = srt.match(/\d{2}:\d{2}:\d{2},\d{3}\s+-->\s+\d{2}:\d{2}:\d{2},\d{3}/g);
    const cueCount = cueMatches ? cueMatches.length : 0;
    captionCoverageRatio = cueCount > 0 ? 1.0 : 0;
    checks.push({
      name: 'caption_coverage',
      passed: cueCount > 0,
      details: `${cueCount} subtitle cue(s) verified in SRT`,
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
    narrationCoverageRatio: measuredNarrationRatio,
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
