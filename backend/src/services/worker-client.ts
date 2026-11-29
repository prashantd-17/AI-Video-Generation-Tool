import { spawn, ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { REPO_ROOT, WORKER_BASE_URL, WORKER_PORT } from './paths';

export class PythonWorkerClient {
  private proc: ChildProcess | null = null;
  private startingPromise: Promise<void> | null = null;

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

  async isHealthy(): Promise<boolean> {
    try {
      const res = await fetch(`${WORKER_BASE_URL}/health`, { signal: AbortSignal.timeout(1500) });
      return res.ok;
    } catch {
      return false;
    }
  }

  async ensureStarted(envOverrides?: Record<string, string>): Promise<void> {
    if (await this.isHealthy()) return;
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
      });

      for (let i = 0; i < 40; i++) {
        if (await this.isHealthy()) {
          this.startingPromise = null;
          return;
        }
        await new Promise((r) => setTimeout(r, 350));
      }
      this.startingPromise = null;
      throw new Error(`Python AI worker failed to become ready on ${WORKER_BASE_URL}`);
    })();

    return this.startingPromise;
  }

  async getJson<T = any>(endpoint: string): Promise<T> {
    await this.ensureStarted();
    const res = await fetch(`${WORKER_BASE_URL}${endpoint}`, { signal: AbortSignal.timeout(15000) });
    if (!res.ok) {
      const txt = await res.text();
      throw new Error(`Worker GET ${endpoint} failed (${res.status}): ${txt}`);
    }
    return (await res.json()) as T;
  }

  async postJson<T = any>(endpoint: string, body: unknown, timeoutMs = 60000): Promise<T> {
    await this.ensureStarted();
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
    return (await res.json()) as T;
  }

  async deleteJson<T = any>(endpoint: string): Promise<T> {
    await this.ensureStarted();
    const res = await fetch(`${WORKER_BASE_URL}${endpoint}`, {
      method: 'DELETE',
      signal: AbortSignal.timeout(10000),
    });
    if (!res.ok) {
      const txt = await res.text();
      throw new Error(`Worker DELETE ${endpoint} failed (${res.status}): ${txt}`);
    }
    return (await res.json()) as T;
  }

  shutdown(): void {
    if (this.proc && !this.proc.killed) {
      this.proc.kill('SIGTERM');
      this.proc = null;
    }
  }
}
