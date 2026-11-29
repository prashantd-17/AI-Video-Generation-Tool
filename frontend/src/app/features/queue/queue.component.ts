import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink } from '@angular/router';
import { StudioApiService } from '../../core/studio-api.service';
import { JobRecord } from '../../core/models';

@Component({
  selector: 'app-queue',
  standalone: true,
  imports: [CommonModule, RouterLink],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Generation Queue & Live Telemetry</h1>
          <p class="subtitle">Sequential memory-safe job orchestration with real-time WebSocket progress, logs, cancel, retry, and MP4 preview</p>
        </div>
        <button class="btn" (click)="refresh()">↻ Refresh</button>
      </div>

      @if (jobs().length === 0) {
        <div class="card">No generation jobs submitted yet. <a routerLink="/create" style="color:var(--accent-primary);">Create a video</a> to start rendering.</div>
      } @else {
        <div style="display:flex; flex-direction:column; gap:14px;">
          @for (j of jobs(); track j.id) {
            <div class="card" style="display:flex; flex-direction:column; gap:12px;">
              <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                <div style="display:flex; align-items:center; gap:10px;">
                  <span class="badge" [ngClass]="'badge-' + j.status">{{ j.status }}</span>
                  <strong>{{ j.id }}</strong>
                  <span style="color:var(--text-secondary); font-size:13px;">Engine: {{ j.engineId }} • Stage: {{ j.stage }}</span>
                </div>
                <div style="display:flex; gap:8px;">
                  @if (j.status === 'running' || j.status === 'queued') {
                    <button class="btn btn-sm btn-danger" (click)="cancel(j.id)">✕ Cancel</button>
                  }
                  @if (j.status === 'failed' || j.status === 'cancelled') {
                    <button class="btn btn-sm" (click)="retry(j.id)">↻ Retry</button>
                  }
                  <a class="btn btn-sm" [routerLink]="['/timeline', j.projectId]">Open Timeline</a>
                  @if (j.result?.outputVideoUrl) {
                    <a class="btn btn-sm btn-emerald" [href]="j.result.outputVideoUrl" [download]="j.projectId + '.mp4'">⬇ Download MP4</a>
                  }
                </div>
              </div>

              <div class="progress-track">
                <div class="progress-fill" [style.width.%]="j.progress"></div>
              </div>
              <div style="display:flex; justify-content:space-between; font-size:12px; color:var(--text-secondary);">
                <span>{{ j.message }}</span>
                <strong>{{ j.progress }}%</strong>
              </div>

              @if (j.error) {
                <div class="alert-banner alert-error">{{ j.error }}</div>
              }

              @if (j.result?.outputVideoUrl) {
                <video [src]="j.result.outputVideoUrl" controls preload="metadata" style="max-height:280px; border-radius:10px; background:#000;"></video>
              }

              @if (j.logs?.length) {
                <details>
                  <summary style="cursor:pointer; font-size:12px; color:var(--text-secondary);">Worker Logs ({{ j.logs.length }} entries)</summary>
                  <pre class="log-box">{{ j.logs.join('\n') }}</pre>
                </details>
              }
            </div>
          }
        </div>
      }
    </div>
  `,
  styles: [`
    .log-box {
      margin-top: 8px; padding: 10px 12px; border-radius: 8px;
      background: #060911; color: #94a3b8; font-size: 11px; max-height: 160px; overflow-y: auto;
    }
  `],
})
export class QueueComponent implements OnInit, OnDestroy {
  private readonly api = inject(StudioApiService);
  readonly jobs = signal<JobRecord[]>([]);
  private timer: any = null;

  ngOnInit(): void {
    this.refresh();
    this.timer = setInterval(() => this.refresh(), 1800);
  }

  ngOnDestroy(): void {
    if (this.timer) clearInterval(this.timer);
  }

  refresh(): void {
    this.api.getJobs().subscribe((r) => {
      this.jobs.set(r.jobs || []);
      this.api.liveJobs.set(r.jobs || []);
    });
  }

  cancel(id: string): void {
    this.api.cancelJob(id).subscribe(() => this.refresh());
  }

  retry(id: string): void {
    this.api.retryJob(id).subscribe(() => this.refresh());
  }
}
