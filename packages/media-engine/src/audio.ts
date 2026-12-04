import fs from 'node:fs';
import path from 'node:path';
import { runFfmpeg } from './binaries.js';

/** Extracts a compact, transcription-friendly 16 kHz mono WAV from any FFmpeg-readable media. */
export async function extractTranscriptionAudio(
  sourcePath: string,
  outputPath: string,
  options: { startSec?: number; durationSec?: number } = {}
): Promise<string> {
  if (!fs.existsSync(sourcePath)) throw new Error(`Source media not found: ${sourcePath}`);
  fs.mkdirSync(path.dirname(outputPath), { recursive: true });
  const args = ['-i', sourcePath];
  if (options.startSec && options.startSec > 0) args.unshift('-ss', String(options.startSec));
  if (options.durationSec && options.durationSec > 0) args.push('-t', String(options.durationSec));
  args.push('-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', '-y', outputPath);
  await runFfmpeg(args, { timeoutMs: 30 * 60 * 1000 });
  if (!fs.existsSync(outputPath) || fs.statSync(outputPath).size === 0) {
    throw new Error('FFmpeg did not produce transcription audio.');
  }
  return outputPath;
}
