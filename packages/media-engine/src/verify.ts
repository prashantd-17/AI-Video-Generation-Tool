import fs from 'node:fs';
import path from 'node:path';
import type { VerificationCheck, VerificationReport } from '@mrs/shared';
import { runFfmpeg } from './binaries.js';
import { inspectMedia, probeAudioDuration } from './inspect.js';

export interface VerifyOptions {
  expectedDurationSec?: number;
  maxDurationSec?: number;
  subtitleSrtPath?: string | null;
  narrationDurationSec?: number;
  narrationAudioPath?: string;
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

  // Measure silence on the narration-only master track, not on the final mix (which may contain music).
  let measuredNarrationRatio = 0;
  const narrationPath = options.narrationAudioPath && fs.existsSync(options.narrationAudioPath)
    ? options.narrationAudioPath
    : videoPath;
  try {
    const audioDuration = options.narrationAudioPath && fs.existsSync(options.narrationAudioPath)
      ? await probeAudioDuration(options.narrationAudioPath)
      : meta.durationSec;
    const audioScan = await runFfmpeg(
      ['-i', narrationPath, '-af', 'silencedetect=noise=-42dB:d=0.5', '-f', 'null', '-'],
      { timeoutMs: 180_000 }
    );
    let silentSec = 0;
    const silenceRegex = /silence_duration:\\s*([0-9.]+)/g;
    let silenceMatch: RegExpExecArray | null;
    while ((silenceMatch = silenceRegex.exec(audioScan.stderr)) !== null) silentSec += Number(silenceMatch[1]);
    measuredNarrationRatio = Math.max(0, Math.min(1, Number((1 - silentSec / Math.max(audioDuration, 0.1)).toFixed(3))));
  } catch {
    measuredNarrationRatio = Math.max(0, Number((1 - silentTotalSec / Math.max(meta.durationSec, 0.1)).toFixed(3)));
  }
  checks.push({
    name: 'narration_coverage',
    passed: measuredNarrationRatio >= 0.35,
    details: `Measured non-silent narration ratio ${(measuredNarrationRatio * 100).toFixed(1)}% (${silentIntervalCount} final-mix silent intervals)`,
  });

  // Calculate the union of subtitle cue intervals, avoiding double-counting overlaps.
  let captionCoverageRatio = 0;
  if (options.subtitleSrtPath && fs.existsSync(options.subtitleSrtPath)) {
    const srt = fs.readFileSync(options.subtitleSrtPath, 'utf8');
    const timestampToSeconds = (value: string) => {
      const match = value.match(/(\\d{2}):(\\d{2}):(\\d{2}),(\\d{3})/);
      return match ? Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3]) + Number(match[4]) / 1000 : null;
    };
    const intervals: Array<[number, number]> = [];
    const cueRegex = /(\\d{2}:\\d{2}:\\d{2},\\d{3})\\s+-->\\s+(\\d{2}:\\d{2}:\\d{2},\\d{3})/g;
    let cue: RegExpExecArray | null;
    while ((cue = cueRegex.exec(srt)) !== null) {
      const start = timestampToSeconds(cue[1]);
      const end = timestampToSeconds(cue[2]);
      if (start !== null && end !== null && end > start) intervals.push([start, end]);
    }
    intervals.sort((a, b) => a[0] - b[0]);
    let covered = 0;
    let current: [number, number] | null = null;
    for (const interval of intervals) {
      if (!current) current = [...interval];
      else if (interval[0] <= current[1]) current[1] = Math.max(current[1], interval[1]);
      else { covered += current[1] - current[0]; current = [...interval]; }
    }
    if (current) covered += current[1] - current[0];
    captionCoverageRatio = Number(Math.min(1, covered / Math.max(meta.durationSec, 0.1)).toFixed(3));
    checks.push({
      name: 'caption_coverage',
      passed: captionCoverageRatio >= 0.2,
      details: `${intervals.length} subtitle cue(s) cover ${(captionCoverageRatio * 100).toFixed(1)}% of the output timeline`,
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
