#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

const root = process.cwd();
const nodeMajor = Number(process.versions.node.split('.')[0]);

console.log('=== Movie Recap Studio Setup ===');
console.log(`Node.js version: ${process.versions.node}`);
if (nodeMajor < 22) {
  console.error('ERROR: Node.js 22+ is required.');
  process.exit(1);
}

for (const dir of ['storage/uploads', 'storage/jobs', 'storage/cache', 'storage/exports']) {
  fs.mkdirSync(path.join(root, dir), { recursive: true });
}
console.log('Storage directories initialized.');

const envPath = path.join(root, '.env');
const envExamplePath = path.join(root, '.env.example');
if (!fs.existsSync(envPath) && fs.existsSync(envExamplePath)) {
  fs.copyFileSync(envExamplePath, envPath);
  console.log('Created .env from .env.example (configure your API keys in .env).');
}

let hasSystemFfmpeg = false;
try {
  execFileSync('ffmpeg', ['-version'], { stdio: 'ignore' });
  execFileSync('ffprobe', ['-version'], { stdio: 'ignore' });
  hasSystemFfmpeg = true;
} catch {
  hasSystemFfmpeg = false;
}

if (hasSystemFfmpeg) {
  console.log('FFmpeg & FFprobe: Detected on system PATH.');
} else {
  console.log('FFmpeg & FFprobe: Not on system PATH — bundled ffmpeg-static/ffprobe-static will be used automatically.');
}

console.log('Setup complete! Run `pnpm dev` for development or `pnpm build && pnpm start` for production.');
