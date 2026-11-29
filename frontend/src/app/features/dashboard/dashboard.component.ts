import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router, RouterLink } from '@angular/router';
import { StudioApiService } from '../../core/studio-api.service';

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [CommonModule, RouterLink],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Studio Control Center</h1>
          <p class="subtitle">Local-first multi-engine AI video generation • Zero paid APIs • Zero watermarks</p>
        </div>
        <div style="display:flex; gap:10px;">
          <button class="btn" (click)="reload()">↻ Refresh Status</button>
          <a class="btn btn-primary" routerLink="/create">✦ Create New Video</a>
        </div>
      </div>

      @if (loading()) {
        <div class="card">Scanning local hardware, engines, and project library...</div>
      } @else if (data(); as d) {
        @for (warn of d.hardware?.warnings || []; track warn) {
          <div class="alert-banner">{{ warn }}</div>
        }

        <div class="grid-4">
          <div class="card stat-card">
            <span class="stat-label">Projects</span>
            <strong class="stat-value">{{ d.counts.projects }}</strong>
            <small>{{ d.counts.completedVideos }} exported MP4 videos</small>
          </div>
          <div class="card stat-card">
            <span class="stat-label">Active Engines</span>
            <strong class="stat-value">{{ d.counts.readyEngines }} / {{ d.counts.totalEngines }}</strong>
            <small>Verified on current hardware</small>
          </div>
          <div class="card stat-card">
            <span class="stat-label">Adaptive Profile</span>
            <strong class="stat-value" style="text-transform:capitalize;">{{ d.hardware?.adaptiveProfile?.recommendedProfile }}</strong>
            <small>{{ d.hardware?.adaptiveProfile?.executionMode }}</small>
          </div>
          <div class="card stat-card">
            <span class="stat-label">Local Storage Used</span>
            <strong class="stat-value">{{ d.storageUsage?.totalMb }} MB</strong>
            <small>{{ d.hardware?.storage?.freeGb }} GB free on disk</small>
          </div>
        </div>

        <div class="grid-2">
          <div class="card">
            <h3 style="margin-bottom:12px;">Hardware Compatibility Report</h3>
            <div class="kv-list">
              <div><span>CPU</span><strong>{{ d.hardware?.cpu?.model }} ({{ d.hardware?.cpu?.physicalCores }}C / {{ d.hardware?.cpu?.logicalThreads }}T)</strong></div>
              <div><span>System RAM</span><strong>{{ d.hardware?.memory?.totalMb }} MB ({{ d.hardware?.memory?.availableMb }} MB free)</strong></div>
              <div><span>GPU</span><strong>{{ d.hardware?.gpu?.model }} ({{ d.hardware?.gpu?.vramMb }} MB VRAM)</strong></div>
              <div><span>OS</span><strong>{{ d.hardware?.os?.platform }} {{ d.hardware?.os?.release }} ({{ d.hardware?.os?.arch }})</strong></div>
              <div><span>Backends</span><strong>{{ (d.hardware?.acceleration?.supportedBackends || []).join(', ') }}</strong></div>
              <div><span>FFmpeg Compositor</span><strong style="color:#34d399;">{{ d.hardware?.runtimes?.ffmpeg?.available ? 'Ready' : 'Missing' }}</strong></div>
              <div><span>Offline TTS & Visemes</span><strong style="color:#34d399;">{{ d.hardware?.runtimes?.piperEspeakTts?.available ? 'Ready (Piper/eSpeak-NG)' : 'Fallback' }}</strong></div>
              <div><span>Ollama Local LLM</span><strong>{{ d.hardware?.runtimes?.ollama?.available ? 'Connected' : 'Offline (Built-in Planner Active)' }}</strong></div>
            </div>
          </div>

          <div class="card">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
              <h3>Generation Engines</h3>
              <a class="btn btn-sm" routerLink="/engines">Manage All →</a>
            </div>
            <div style="display:flex; flex-direction:column; gap:9px;">
              @for (eng of d.engines; track eng.id) {
                <div class="engine-row">
                  <div>
                    <strong>{{ eng.name }}</strong>
                    <div style="font-size:12px; color:var(--text-secondary);">{{ eng.reason }}</div>
                  </div>
                  <span class="badge" [ngClass]="'badge-' + eng.status">{{ eng.status }}</span>
                </div>
              }
            </div>
          </div>
        </div>

        <div class="card">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
            <h3>Recent Projects</h3>
            <a class="btn btn-sm" routerLink="/projects">View All Projects →</a>
          </div>
          @if ((d.recentProjects || []).length === 0) {
            <p style="color:var(--text-secondary);">No projects yet. Click <strong>Create New Video</strong> to turn a prompt into an animated MP4!</p>
          } @else {
            <div class="grid-3">
              @for (p of d.recentProjects; track p.id) {
                <div class="proj-card" (click)="openProject(p)">
                  <div style="display:flex; justify-content:space-between; align-items:center;">
                    <span class="badge" [ngClass]="'badge-' + (p.status === 'completed' ? 'completed' : 'running')">{{ p.status }}</span>
                    <small style="color:var(--text-muted);">{{ p.duration }}s • {{ p.resolution }}</small>
                  </div>
                  <h4>{{ p.title }}</h4>
                  <p>{{ p.prompt }}</p>
                  <div style="font-size:12px; color:var(--accent-primary);">Engine: {{ p.engineId }}</div>
                </div>
              }
            </div>
          }
        </div>
      }
    </div>
  `,
  styles: [`
    .stat-card {
      display: flex; flex-direction: column; gap: 4px;
      .stat-label { font-size: 12px; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.04em; }
      .stat-value { font-size: 26px; color: var(--text-primary); }
      small { color: var(--text-muted); font-size: 12px; }
    }
    .kv-list {
      display: flex; flex-direction: column; gap: 8px; font-size: 13px;
      div { display: flex; justify-content: space-between; gap: 12px; padding-bottom: 6px; border-bottom: 1px solid var(--border-subtle); }
      span { color: var(--text-secondary); }
      strong { text-align: right; }
    }
    .engine-row {
      display: flex; justify-content: space-between; align-items: center; gap: 12px;
      padding: 8px 11px; border-radius: 8px; background: var(--bg-panel-elevated);
    }
    .proj-card {
      padding: 14px; border-radius: 10px; background: var(--bg-panel-elevated);
      border: 1px solid var(--border-subtle); cursor: pointer; display: flex; flex-direction: column; gap: 8px;
      &:hover { border-color: var(--accent-primary); }
      h4 { font-size: 15px; }
      p { font-size: 12px; color: var(--text-secondary); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
    }
  `],
})
export class DashboardComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  private readonly router = inject(Router);

  readonly loading = signal(true);
  readonly data = signal<any>(null);

  ngOnInit(): void {
    this.reload();
  }

  reload(): void {
    this.loading.set(true);
    this.api.getDashboardSummary().subscribe({
      next: (res) => {
        this.data.set(res);
        this.loading.set(false);
      },
      error: () => this.loading.set(false),
    });
  }

  openProject(p: any): void {
    this.api.activeProject.set(p);
    this.router.navigate(['/storyboard', p.id]);
  }
}
