import { spawn, ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { REPO_ROOT, WORKER_BASE_URL, WORKER_PORT } from './paths';

export class PythonWorkerClient {
  private proc: ChildProcess | null = null;
  private startingPromise: Promise<void> | null = null;
  private lastHealthyAt = 0;

  private resolvePythonExecutable(): string {
    if (process.env.PYTHON_EXECUTABLE && fs.existsSync(process.env.PYTHON_EXECUTABLE)) {
      return process.env.PYTHON_EXECUTABLE;
    }
    const candidates = [
      path.join(REPO_ROOT, '.venv', 'Scripts', 'python.exe'),
      path.join(REPO_ROOT, '.venv', 'bin', 'python'),
      path.join(REPO_ROOT, 'venv', 'Scripts', 'python.exe'),
      path.join(REPO_ROOT, 'venv', 'bin', 'python'),
    ];
    for (const c of candidates) {
      if (fs.existsSync(c)) return c;
    }
    return process.platform === 'win32' ? 'python' : 'python3';
  }

  async isHealthy(timeoutMs = 4000): Promise<boolean> {
    try {
      const res = await fetch(`${WORKER_BASE_URL}/health`, { signal: AbortSignal.timeout(timeoutMs) });
      if (res.ok) {
        this.lastHealthyAt = Date.now();
        return true;
      }
      return false;
    } catch {
      return false;
    }
  }

  async ensureStarted(envOverrides?: Record<string, string>): Promise<void> {
    // Fast-path: if our managed subprocess is alive or we verified health recently, skip extra HTTP round-trip
    if (this.proc && this.proc.exitCode === null && Date.now() - this.lastHealthyAt < 15000) {
      return;
    }
    if (!this.proc && Date.now() - this.lastHealthyAt < 8000) {
      return;
    }
    if (await this.isHealthy(3000)) return;
    if (this.startingPromise) return this.startingPromise;

    this.startingPromise = (async () => {
      const pyBin = this.resolvePythonExecutable();
      const childEnv: NodeJS.ProcessEnv = {
        ...process.env,
        PYTHONPATH: REPO_ROOT,
        WORKER_PORT: String(WORKER_PORT),
        ...(envOverrides || {}),
      };

      this.proc = spawn(pyBin, ['-m', 'workers.server'], {
        cwd: REPO_ROOT,
        env: childEnv,
        stdio: ['ignore', 'pipe', 'pipe'],
      });

      this.proc.stdout?.on('data', (chunk) => {
        process.stdout.write(`[py-worker] ${chunk}`);
      });
      this.proc.stderr?.on('data', (chunk) => {
        process.stderr.write(`[py-worker] ${chunk}`);
      });
      this.proc.on('exit', () => {
        this.proc = null;
        this.lastHealthyAt = 0;
      });

      for (let i = 0; i < 50; i++) {
        if (await this.isHealthy(3000)) {
          this.startingPromise = null;
          return;
        }
        await new Promise((r) => setTimeout(r, 400));
      }
      this.startingPromise = null;
      throw new Error(`Python AI worker failed to become ready on ${WORKER_BASE_URL}`);
    })();

    return this.startingPromise;
  }

  async getJson<T = any>(endpoint: string, timeoutMs = 45000): Promise<T> {
    await this.ensureStarted();
    try {
      const res = await fetch(`${WORKER_BASE_URL}${endpoint}`, { signal: AbortSignal.timeout(timeoutMs) });
      if (!res.ok) {
        const txt = await res.text();
        throw new Error(`Worker GET ${endpoint} failed (${res.status}): ${txt}`);
      }
      this.lastHealthyAt = Date.now();
      return (await res.json()) as T;
    } catch (err) {
      // If connection dropped because worker exited, clear health cache so next call restarts cleanly
      this.lastHealthyAt = 0;
      throw err;
    }
  }

  async postJson<T = any>(endpoint: string, body: unknown, timeoutMs = 90000): Promise<T> {
    await this.ensureStarted();
    try {
      const res = await fetch(`${WORKER_BASE_URL}${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (!res.ok) {
        const txt = await res.text();
        throw new Error(`Worker POST ${endpoint} failed (${res.status}): ${txt}`);
      }
      this.lastHealthyAt = Date.now();
      return (await res.json()) as T;
    } catch (err) {
      this.lastHealthyAt = 0;
      throw err;
    }
  }

  async deleteJson<T = any>(endpoint: string, timeoutMs = 30000): Promise<T> {
    await this.ensureStarted();
    const res = await fetch(`${WORKER_BASE_URL}${endpoint}`, {
      method: 'DELETE',
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!res.ok) {
      const txt = await res.text();
      throw new Error(`Worker DELETE ${endpoint} failed (${res.status}): ${txt}`);
    }
    this.lastHealthyAt = Date.now();
    return (await res.json()) as T;
  }

  shutdown(): void {
    if (this.proc && !this.proc.killed) {
      this.proc.kill('SIGTERM');
      this.proc = null;
      this.lastHealthyAt = 0;
    }
  }
}
