#!/usr/bin/env node
import { spawn } from 'node:child_process';
import path from 'node:path';

const root = process.cwd();
const server = spawn(process.execPath, [path.join(root, 'apps/server/dist/index.js')], {
  stdio: 'inherit',
  cwd: path.join(root, 'apps/server'),
});
const worker = spawn(process.execPath, [path.join(root, 'apps/worker/dist/index.js')], {
  stdio: 'inherit',
  cwd: path.join(root, 'apps/worker'),
});

const shutdown = () => {
  server.kill('SIGTERM');
  worker.kill('SIGTERM');
};
process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
