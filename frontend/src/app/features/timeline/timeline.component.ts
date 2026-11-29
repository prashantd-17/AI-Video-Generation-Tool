import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { StudioApiService } from '../../core/studio-api.service';
import { ProjectRecord, SceneItem } from '../../core/models';

@Component({
  selector: 'app-timeline',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Multi-Track Timeline Editor & Preview</h1>
          <p class="subtitle">Preview master or per-scene clips, trim durations, adjust music & subtitle tracks, and re-compose clean MP4</p>
        </div>
        @if (project(); as p) {
          <div style="display:flex; gap:8px;">
            <button class="btn btn-emerald" (click)="saveAndRecompose(false)">💾 Save Timeline</button>
            <button class="btn btn-primary" (click)="saveAndRecompose(true)">⚡ Re-Render & Export MP4</button>
            @if (p.outputVideoUrl) {
              <a class="btn" [href]="p.outputVideoUrl" [download]="p.id + '.mp4'">⬇ Download MP4</a>
            }
          </div>
        }
      </div>

      @if (!project()) {
        <div class="card">
          No active project selected. <a routerLink="/projects" style="color:var(--accent-primary);">Choose a project</a> or <a routerLink="/create" style="color:var(--accent-primary);">create one</a>.
        </div>
      } @else if (project(); as proj) {
        <div class="grid-2">
          <div class="card" style="display:flex; flex-direction:column; gap:10px;">
            <h3>Program Monitor</h3>
            @if (previewUrl()) {
              <video [src]="previewUrl()" controls preload="metadata" style="width:100%; border-radius:10px; background:#000; max-height:320px;"></video>
            } @else {
              <div style="height:240px; border-radius:10px; background:#050811; display:flex; align-items:center; justify-content:center; color:var(--text-secondary);">
                Not rendered yet — click "Re-Render & Export MP4" to generate preview
              </div>
            }
            <div style="display:flex; justify-content:space-between; font-size:12px; color:var(--text-secondary);">
              <span>Resolution: {{ proj.resolution }} ({{ proj.aspectRatio }})</span>
              <span>Total Timeline: {{ totalSeconds() }}s</span>
            </div>
          </div>

          <div class="card" style="display:flex; flex-direction:column; gap:12px;">
            <h3>Selected Clip Inspector — {{ selectedScene()?.title }}</h3>
            @if (selectedScene(); as sel) {
              <div class="grid-2">
                <div class="field">
                  <label>Clip Duration / Trim (Seconds)</label>
                  <input type="number" min="2" max="180" [(ngModel)]="sel.duration" />
                </div>
                <div class="field">
                  <label>Transition Into Next Clip</label>
                  <select [(ngModel)]="sel.transition">
                    <option value="fade">Cross Fade</option>
                    <option value="dissolve">Dissolve</option>
                    <option value="wipeleft">Wipe Left</option>
                    <option value="slideleft">Slide Left</option>
                    <option value="cut">Hard Cut</option>
                  </select>
                </div>
              </div>
              <div class="grid-2">
                <div class="field">
                  <label>Background Music Mood</label>
                  <select [(ngModel)]="sel.audio.musicMood">
                    <option value="cheerful">Cheerful Studio</option>
                    <option value="magical">Magical Adventure</option>
                    <option value="educational">Educational Pulse</option>
                    <option value="cinematic">Cinematic Pad</option>
                    <option value="calm">Calm Ambient</option>
                    <option value="none">Muted</option>
                  </select>
                </div>
                <div class="field">
                  <label>Music Track Volume ({{ (sel.audio.musicVolume * 100) | number:'1.0-0' }}%)</label>
                  <input type="range" min="0" max="0.5" step="0.02" [(ngModel)]="sel.audio.musicVolume" />
                </div>
              </div>
              <label style="display:flex; align-items:center; gap:8px; font-size:13px;">
                <input type="checkbox" [(ngModel)]="proj.plan.project['subtitlesEnabled']" />
                Enable Subtitle Track Burn-in & Sidecar .SRT Export
              </label>
            }
          </div>
        </div>

        <div class="card timeline-panel">
          <h3 style="margin-bottom:12px;">Multi-Track Sequence</h3>

          <div class="track-row">
            <div class="track-label">V1 • Video Scenes</div>
            <div class="track-clips">
              @for (sc of proj.plan.scenes; track sc.sceneId) {
                <div
                  class="clip-block video-clip"
                  [class.selected]="selectedScene()?.sceneId === sc.sceneId"
                  [style.flex]="sc.duration"
                  (click)="selectScene(sc)"
                >
                  <strong>{{ sc.index + 1 }}. {{ sc.title }}</strong>
                  <small>{{ sc.duration }}s • {{ sc.transition }}</small>
                </div>
              }
            </div>
          </div>

          <div class="track-row">
            <div class="track-label">A1 • Voices & Lip-Sync</div>
            <div class="track-clips">
              @for (sc of proj.plan.scenes; track sc.sceneId) {
                <div class="clip-block voice-clip" [style.flex]="sc.duration" (click)="selectScene(sc)">
                  <small>{{ sc.dialogue.length }} dialogue + narration</small>
                </div>
              }
            </div>
          </div>

          <div class="track-row">
            <div class="track-label">A2 • Music & SFX</div>
            <div class="track-clips">
              @for (sc of proj.plan.scenes; track sc.sceneId) {
                <div class="clip-block bgm-clip" [style.flex]="sc.duration" (click)="selectScene(sc)">
                  <small>♫ {{ sc.audio.musicMood }}</small>
                </div>
              }
            </div>
          </div>

          <div class="track-row">
            <div class="track-label">S1 • Subtitles (.SRT)</div>
            <div class="track-clips">
              <div class="clip-block sub-clip" style="flex:1;">
                <small>{{ proj.plan.project['subtitlesEnabled'] ? 'Active Timed Captions Across All Scenes' : 'Subtitles Muted' }}</small>
              </div>
            </div>
          </div>
        </div>
      }
    </div>
  `,
  styles: [`
    .timeline-panel { display: flex; flex-direction: column; gap: 10px; }
    .track-row { display: grid; grid-template-columns: 165px 1fr; gap: 12px; align-items: stretch; }
    .track-label {
      background: var(--bg-input); border: 1px solid var(--border-subtle); border-radius: 8px;
      padding: 10px 12px; font-size: 12px; font-weight: 600; color: var(--text-secondary);
      display: flex; align-items: center;
    }
    .track-clips { display: flex; gap: 6px; overflow-x: auto; }
    .clip-block {
      min-width: 95px; padding: 8px 10px; border-radius: 8px; cursor: pointer;
      display: flex; flex-direction: column; gap: 2px; overflow: hidden;
      border: 1px solid rgba(255,255,255,0.12);
      strong { font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      small { font-size: 11px; opacity: 0.85; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      &.selected { outline: 2px solid var(--accent-primary); }
    }
    .video-clip { background: rgba(59, 130, 246, 0.24); }
    .voice-clip { background: rgba(16, 185, 129, 0.20); }
    .bgm-clip { background: rgba(168, 85, 247, 0.20); }
    .sub-clip { background: rgba(245, 158, 11, 0.18); }
  `],
})
export class TimelineComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  readonly project = signal<ProjectRecord | null>(null);
  readonly selectedScene = signal<SceneItem | null>(null);
  readonly previewUrl = signal<string>('');

  ngOnInit(): void {
    const id = this.route.snapshot.paramMap.get('id');
    if (id) {
      this.api.getProject(id).subscribe((p) => this.hydrate(p));
    } else if (this.api.activeProject()) {
      this.hydrate(this.api.activeProject()!);
    } else {
      this.api.getProjects().subscribe((r) => {
        if (r.projects?.length) this.hydrate(r.projects[0]);
      });
    }
  }

  private hydrate(p: ProjectRecord): void {
    this.project.set(p);
    this.api.activeProject.set(p);
    this.selectedScene.set(p.plan.scenes[0] || null);
    this.previewUrl.set(p.outputVideoUrl || p.plan.scenes[0]?.renderedClipUrl || '');
  }

  selectScene(sc: SceneItem): void {
    this.selectedScene.set(sc);
    if (sc.renderedClipUrl) {
      this.previewUrl.set(sc.renderedClipUrl);
    } else if (this.project()?.outputVideoUrl) {
      this.previewUrl.set(this.project()!.outputVideoUrl!);
    }
  }

  totalSeconds(): number {
    const p = this.project();
    if (!p) return 0;
    return Math.round(p.plan.scenes.reduce((a, s) => a + Number(s.duration || 0), 0) * 10) / 10;
  }

  saveAndRecompose(renderNow: boolean): void {
    const p = this.project();
    if (!p) return;
    this.api.updateProjectPlan(p.id, p.plan).subscribe((updated) => {
      this.hydrate(updated);
      if (renderNow) {
        this.api.enqueueRenderJob({ projectId: updated.id, engineId: updated.engineId }).subscribe(() => {
          this.api.refreshJobs();
          this.router.navigate(['/queue']);
        });
      }
    });
  }
}
