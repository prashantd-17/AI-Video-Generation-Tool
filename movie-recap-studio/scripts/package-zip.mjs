#!/usr/bin/env node
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const root = process.cwd();
const outZip = path.resolve(root, '..', 'movie-recap-studio.zip');
if (fs.existsSync(outZip)) fs.rmSync(outZip);

console.log(`Packaging clean ZIP to ${outZip}...`);
execFileSync(
  'zip',
  [
    '-r',
    outZip,
    '.',
    '-x',
    'node_modules/*',
    '*/node_modules/*',
    'apps/*/node_modules/*',
    'packages/*/node_modules/*',
    'apps/*/dist/*',
    'packages/*/dist/*',
    '.env',
    '.env.*',
    'storage/uploads/*',
    'storage/jobs/*',
    'storage/cache/*',
    'storage/exports/*',
    'storage/*.db*',
    '*.log',
    '*.zip',
  ],
  { cwd: root, stdio: 'inherit' }
);
console.log(`Created ${outZip} (${(fs.statSync(outZip).size / 1024).toFixed(1)} KB)`);
