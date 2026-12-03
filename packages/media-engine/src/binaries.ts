import { execFileSync, spawn } from 'node:child_process';

export interface BinaryPaths {
  ffmpeg: string;
  ffprobe: string;
  source: 'env' | 'system';
}

let cachedPaths: BinaryPaths | null = null;

function isExecutable(cmd: string): boolean {
  try {
    execFileSync(cmd, ['-version'], { stdio: 'ignore', timeout: 5000 });
    return true;
  } catch {
    return false;
  }
}

export function resolveMediaBinaries(): BinaryPaths {
  if (cachedPaths) return cachedPaths;

  const envFfmpeg = process.env.FFMPEG_PATH?.trim();
  const envFfprobe = process.env.FFPROBE_PATH?.trim();
  if (envFfmpeg && envFfprobe && isExecutable(envFfmpeg) && isExecutable(envFfprobe)) {
    cachedPaths = { ffmpeg: envFfmpeg, ffprobe: envFfprobe, source: 'env' };
    return cachedPaths;
  }

  if (isExecutable('ffmpeg') && isExecutable('ffprobe')) {
    cachedPaths = { ffmpeg: 'ffmpeg', ffprobe: 'ffprobe', source: 'system' };
    return cachedPaths;
  }

  throw new Error(
    'FFmpeg and FFprobe were not found on PATH. Install FFmpeg 6+ or set FFMPEG_PATH and FFPROBE_PATH in .env.'
  );
}

export interface ProcessRunResult {
  exitCode: number;
  stdout: string;
  stderr: string;
}

export function runBinary(
  binary: string,
  args: string[],
  options?: { timeoutMs?: number; onStderr?: (chunk: string) => void }
): Promise<ProcessRunResult> {
  return new Promise((resolve, reject) => {
    const child = spawn(binary, args, {
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    let stdout = '';
    let stderr = '';
    let timedOut = false;

    const timer = options?.timeoutMs
      ? setTimeout(() => {
          timedOut = true;
          child.kill('SIGKILL');
        }, options.timeoutMs)
      : null;

    child.stdout.on('data', (chunk: Buffer) => {
      stdout += chunk.toString('utf8');
    });

    child.stderr.on('data', (chunk: Buffer) => {
      const text = chunk.toString('utf8');
      stderr += text;
      options?.onStderr?.(text);
    });

    child.on('error', (err) => {
      if (timer) clearTimeout(timer);
      reject(err);
    });

    child.on('close', (code) => {
      if (timer) clearTimeout(timer);
      if (timedOut) {
        reject(new Error(`Process timed out after ${options?.timeoutMs}ms: ${binary}`));
        return;
      }
      resolve({ exitCode: code ?? 1, stdout, stderr });
    });
  });
}

export async function runFfmpeg(
  args: string[],
  options?: { timeoutMs?: number; onStderr?: (chunk: string) => void }
): Promise<ProcessRunResult> {
  const { ffmpeg } = resolveMediaBinaries();
  const threads = process.env.FFMPEG_THREADS || '4';
  const finalArgs = ['-hide_banner', '-threads', threads, ...args];
  const res = await runBinary(ffmpeg, finalArgs, options);
  if (res.exitCode !== 0) {
    throw new Error(`FFmpeg failed (code ${res.exitCode}): ${res.stderr.slice(-1200)}`);
  }
  return res;
}

export async function runFfprobe(args: string[], timeoutMs = 60_000): Promise<ProcessRunResult> {
  const { ffprobe } = resolveMediaBinaries();
  const res = await runBinary(ffprobe, ['-hide_banner', ...args], { timeoutMs });
  if (res.exitCode !== 0) {
    throw new Error(`FFprobe failed (code ${res.exitCode}): ${res.stderr.slice(-1000)}`);
  }
  return res;
}
