import fs from 'node:fs';
import path from 'node:path';
import type { MediaMetadata } from '@mrs/shared';
import { runFfprobe } from './binaries.js';

interface FfprobeStream {
  codec_type?: string;
  codec_name?: string;
  width?: number;
  height?: number;
  r_frame_rate?: string;
  avg_frame_rate?: string;
  nb_frames?: string;
  sample_rate?: string;
  channels?: number;
  display_aspect_ratio?: string;
  tags?: Record<string, string>;
  side_data_list?: Array<{ rotation?: number }>;
}

interface FfprobeOutput {
  streams?: FfprobeStream[];
  format?: {
    duration?: string;
    size?: string;
    format_name?: string;
  };
}

function parseFraction(rate?: string): number {
  if (!rate) return 24;
  const parts = rate.split('/');
  if (parts.length === 2) {
    const num = Number(parts[0]);
    const den = Number(parts[1]);
    if (den > 0 && Number.isFinite(num / den)) return Number((num / den).toFixed(3));
  }
  const parsed = Number(rate);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 24;
}

export async function inspectMedia(filePath: string): Promise<MediaMetadata> {
  if (!fs.existsSync(filePath)) {
    throw new Error(`Media file does not exist: ${filePath}`);
  }
  const stat = fs.statSync(filePath);
  if (stat.size === 0) {
    throw new Error(`Media file is empty: ${filePath}`);
  }

  const { stdout } = await runFfprobe([
    '-v',
    'error',
    '-print_format',
    'json',
    '-show_format',
    '-show_streams',
    filePath,
  ]);

  const parsed = JSON.parse(stdout) as FfprobeOutput;
  const streams = parsed.streams ?? [];
  const videoStream = streams.find((s) => s.codec_type === 'video');
  const audioStream = streams.find((s) => s.codec_type === 'audio');

  if (!videoStream) {
    throw new Error(`No video stream found in media file: ${filePath}`);
  }

  const durationSec = Number(parsed.format?.duration ?? 0);
  if (!Number.isFinite(durationSec) || durationSec <= 0) {
    throw new Error(`Invalid media duration (${durationSec}) in file: ${filePath}`);
  }

  const width = videoStream.width ?? 0;
  const height = videoStream.height ?? 0;
  if (width <= 0 || height <= 0) {
    throw new Error(`Invalid video dimensions (${width}x${height}) in file: ${filePath}`);
  }

  const fps = parseFraction(videoStream.avg_frame_rate || videoStream.r_frame_rate);
  const frameCount = videoStream.nb_frames
    ? Number(videoStream.nb_frames)
    : Math.max(1, Math.round(durationSec * fps));

  const rotationTag = Number(videoStream.tags?.rotate ?? 0);
  const sideRotation =
    videoStream.side_data_list?.find((d) => typeof d.rotation === 'number')?.rotation ?? 0;

  return {
    filePath,
    fileName: path.basename(filePath),
    fileSizeBytes: stat.size,
    durationSec: Number(durationSec.toFixed(3)),
    width,
    height,
    fps,
    frameCount,
    videoCodec: videoStream.codec_name ?? 'unknown',
    audioCodec: audioStream?.codec_name ?? null,
    audioSampleRate: audioStream?.sample_rate ? Number(audioStream.sample_rate) : null,
    audioChannels: audioStream?.channels ?? null,
    hasAudio: Boolean(audioStream),
    aspectRatio: videoStream.display_aspect_ratio || `${width}:${height}`,
    rotation: rotationTag || sideRotation || 0,
    formatName: parsed.format?.format_name ?? 'unknown',
  };
}

export async function probeAudioDuration(audioPath: string): Promise<number> {
  const { stdout } = await runFfprobe([
    '-v',
    'error',
    '-print_format',
    'json',
    '-show_format',
    audioPath,
  ]);
  const parsed = JSON.parse(stdout) as FfprobeOutput;
  const dur = Number(parsed.format?.duration ?? 0);
  if (!Number.isFinite(dur) || dur <= 0) {
    throw new Error(`Invalid audio duration probed from ${audioPath}`);
  }
  return Number(dur.toFixed(3));
}
