import path from 'node:path';
import fs from 'node:fs';

export const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');
export const DATA_DIR = path.resolve(process.env.STUDIO_DATA_DIR || path.join(REPO_ROOT, 'backend', 'data'));
export const PROJECTS_DIR = path.resolve(process.env.STUDIO_PROJECTS_DIR || path.join(REPO_ROOT, 'projects'));
export const OUTPUT_DIR = path.resolve(process.env.STUDIO_OUTPUT_DIR || path.join(REPO_ROOT, 'output'));
export const ASSETS_DIR = path.resolve(process.env.STUDIO_ASSETS_DIR || path.join(REPO_ROOT, 'assets'));
export const MODELS_DIR = path.resolve(process.env.STUDIO_MODELS_DIR || path.join(REPO_ROOT, 'models'));

export const BACKEND_PORT = Number(process.env.PORT || 3000);
export const WORKER_PORT = Number(process.env.WORKER_PORT || 8765);
export const WORKER_BASE_URL = process.env.WORKER_BASE_URL || `http://127.0.0.1:${WORKER_PORT}`;

for (const dir of [DATA_DIR, PROJECTS_DIR, OUTPUT_DIR, ASSETS_DIR, MODELS_DIR, path.join(ASSETS_DIR, 'uploads')]) {
  fs.mkdirSync(dir, { recursive: true });
}

export function toMediaUrl(absFilePath?: string | null): string | undefined {
  if (!absFilePath) return undefined;
  const normalized = path.resolve(absFilePath);
  if (normalized.startsWith(OUTPUT_DIR)) {
    const rel = path.relative(OUTPUT_DIR, normalized).split(path.sep).join('/');
    return `/media/output/${rel}`;
  }
  if (normalized.startsWith(ASSETS_DIR)) {
    const rel = path.relative(ASSETS_DIR, normalized).split(path.sep).join('/');
    return `/media/assets/${rel}`;
  }
  if (normalized.startsWith(PROJECTS_DIR)) {
    const rel = path.relative(PROJECTS_DIR, normalized).split(path.sep).join('/');
    return `/media/projects/${rel}`;
  }
  return undefined;
}
