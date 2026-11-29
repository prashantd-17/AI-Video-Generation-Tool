import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { StudioApiService } from '../../core/studio-api.service';
import { EngineInfo, ProjectRecord, SceneItem } from '../../core/models';

@Component({
  selector: 'app-storyboard',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Storyboard & Script Editor</h1>
          <p class="subtitle">Edit scene descriptions, durations, narration, dialogue, reorder scenes, or regenerate individual clips</p>
        </div>
        @if (project(); as proj) {
          <div style="display:flex; flex-wrap:wrap; gap:8px;">
            <select class="engine-select" [(ngModel)]="selectedEngineId">
              @for (e of engines(); track e.id) {
                <option [value]="e.id">{{ e.name }} ({{ e.available ? 'READY' : e.status }})</option>
              }
            </select>
            <button class="btn" (click)="addScene()">+ Add Scene</button>
            <button class="btn btn-emerald" (click)="savePlan()">💾 Save Changes</button>
            <button class="btn btn-primary" [disabled]="rendering()" (click)="renderFullProject()">
              {{ rendering() ? 'Submitting...' : '▶ Render Full Video MP4' }}
            </button>
          </div>
        }
      </div>

      @if (feedback()) {
        <div class="alert-banner" [class.alert-error]="isError()">{{ feedback() }}</div>
      }

      @if (!project()) {
        <div class="card">
          <p style="margin-bottom:12px;">Select a project to edit its storyboard, or create a new story:</p>
          <div style="display:flex; gap:10px;">
            <a class="btn btn-primary" routerLink="/create">✦ Create New Storyboard</a>
            <a class="btn" routerLink="/projects">Browse Projects</a>
          </div>
        </div>
      } @else if (project(); as proj) {
        <div class="card" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">
          <div>
            <h2>{{ proj.plan.project['title'] }}</h2>
            <small style="color:var(--text-secondary);">
              Total Duration: <strong>{{ totalDuration() }}s</strong> across <strong>{{ proj.plan.scenes.length }} scenes</strong> •
              Planner: {{ proj.plan.generatorUsed || 'local' }}
            </small>
          </div>
          <a class="btn btn-sm" [routerLink]="['/timeline', proj.id]">Open in Timeline Editor →</a>
        </div>

        <div style="display:flex; flex-direction:column; gap:14px;">
          @for (sc of proj.plan.scenes; track sc.sceneId; let idx = $index) {
            <div class="card scene-card">
              <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; flex-wrap:wrap; gap:8px;">
                <div style="display:flex; align-items:center; gap:10px;">
                  <span class="badge badge-running">Scene {{ idx + 1 }}</span>
                  <input class="inline-title" [(ngModel)]="sc.title" />
                </div>
                <div style="display:flex; gap:6px;">
                  <button class="btn btn-sm" [disabled]="idx === 0" (click)="moveScene(idx, -1)">↑ Up</button>
                  <button class="btn btn-sm" [disabled]="idx === proj.plan.scenes.length - 1" (click)="moveScene(idx, 1)">↓ Down</button>
                  <button class="btn btn-sm" (click)="renderSingleScene(sc)">↻ Render Scene</button>
                  <button class="btn btn-sm btn-danger" [disabled]="proj.plan.scenes.length <= 1" (click)="deleteScene(idx)">✕</button>
                </div>
              </div>

              <div class="grid-3">
                <div class="field">
                  <label>Duration (s)</label>
                  <input type="number" min="2" max="180" [(ngModel)]="sc.duration" />
                </div>
                <div class="field">
                  <label>Environment / Location</label>
                  <select [(ngModel)]="sc.location" (ngModelChange)="sc.background.theme = $event">
                    <option value="forest">Magical Forest</option>
                    <option value="garden">Sunny Garden</option>
                    <option value="meadow">Green Meadow</option>
                    <option value="classroom">Studio Classroom</option>
                    <option value="laboratory">Science Lab</option>
                    <option value="city">Modern City</option>
                    <option value="space">Outer Space</option>
                    <option value="ocean">Ocean Coast</option>
                  </select>
                </div>
                <div class="field">
                  <label>Transition</label>
                  <select [(ngModel)]="sc.transition">
                    <option value="fade">Fade</option>
                    <option value="dissolve">Dissolve</option>
                    <option value="wipeleft">Wipe Left</option>
                    <option value="slideleft">Slide Left</option>
                    <option value="circleopen">Circle Open</option>
                  </select>
                </div>
              </div>

              <div class="field" style="margin-top:10px;">
                <label>Voiceover Narration</label>
                <textarea rows="2" [(ngModel)]="sc.narration"></textarea>
              </div>

              <div style="margin-top:10px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
                  <label style="font-size:12px; font-weight:600; color:var(--text-secondary);">Character Dialogue Lines (Lip-Synced)</label>
                  <button class="btn btn-sm" (click)="addDialogue(sc)">+ Add Line</button>
                </div>
                @for (dl of sc.dialogue; track $index; let di = $index) {
                  <div style="display:grid; grid-template-columns: 160px 130px 1fr auto; gap:8px; margin-bottom:6px;">
                    <input [(ngModel)]="dl.speakerName" placeholder="Speaker" style="background:var(--bg-input); color:#fff; border:1px solid var(--border-strong); border-radius:6px; padding:6px 9px;" />
                    <select [(ngModel)]="dl.emotion" style="background:var(--bg-input); color:#fff; border:1px solid var(--border-strong); border-radius:6px; padding:6px;">
                      <option value="happy">Happy</option>
                      <option value="excited">Excited</option>
                      <option value="curious">Curious</option>
                      <option value="surprised">Surprised</option>
                      <option value="determined">Determined</option>
                      <option value="sad">Sad</option>
                    </select>
                    <input [(ngModel)]="dl.text" placeholder="Spoken dialogue..." style="background:var(--bg-input); color:#fff; border:1px solid var(--border-strong); border-radius:6px; padding:6px 9px;" />
                    <button class="btn btn-sm btn-danger" (click)="sc.dialogue.splice(di, 1)">✕</button>
                  </div>
                }
              </div>

              @if (sc.renderedClipUrl) {
                <div style="margin-top:10px;">
                  <video [src]="sc.renderedClipUrl" controls preload="metadata" style="max-height:170px; border-radius:8px; background:#000;"></video>
                </div>
              }
            </div>
          }
        </div>
      }
    </div>
  `,
  styles: [`
    .inline-title {
      background: var(--bg-input); border: 1px solid var(--border-strong); color: var(--text-primary);
      border-radius: 6px; padding: 5px 10px; font-weight: 600; min-width: 260px;
    }
    .engine-select {
      background: var(--bg-input); border: 1px solid var(--border-strong); color: var(--text-primary);
      border-radius: 8px; padding: 8px 12px;
    }
  `],
})
export class StoryboardComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  readonly project = signal<ProjectRecord | null>(null);
  readonly engines = signal<EngineInfo[]>([]);
  readonly rendering = signal(false);
  readonly feedback = signal('');
  readonly isError = signal(false);
  selectedEngineId = 'cartoon-2d';

  ngOnInit(): void {
    this.api.getEngines().subscribe((r) => this.engines.set(r.engines || []));
    const id = this.route.snapshot.paramMap.get('id');
    if (id) {
      this.api.getProject(id).subscribe((p) => {
        this.project.set(p);
        this.api.activeProject.set(p);
        this.selectedEngineId = p.engineId;
      });
    } else if (this.api.activeProject()) {
      const p = this.api.activeProject()!;
      this.project.set(p);
      this.selectedEngineId = p.engineId;
    } else {
      this.api.getProjects().subscribe((res) => {
        if (res.projects?.length) {
          this.project.set(res.projects[0]);
          this.api.activeProject.set(res.projects[0]);
          this.selectedEngineId = res.projects[0].engineId;
        }
      });
    }
  }

  totalDuration(): number {
    const p = this.project();
    if (!p) return 0;
    return Math.round(p.plan.scenes.reduce((acc, s) => acc + Number(s.duration || 0), 0) * 10) / 10;
  }

  moveScene(idx: number, dir: -1 | 1): void {
    const p = this.project();
    if (!p) return;
    const arr = p.plan.scenes;
    const target = idx + dir;
    if (target < 0 || target >= arr.length) return;
    [arr[idx], arr[target]] = [arr[target], arr[idx]];
    arr.forEach((s, i) => (s.index = i));
  }

  deleteScene(idx: number): void {
    const p = this.project();
    if (!p || p.plan.scenes.length <= 1) return;
    p.plan.scenes.splice(idx, 1);
    p.plan.scenes.forEach((s, i) => (s.index = i));
  }

  addScene(): void {
    const p = this.project();
    if (!p) return;
    const idx = p.plan.scenes.length;
    const template = JSON.parse(JSON.stringify(p.plan.scenes[idx - 1]));
    template.sceneId = `scene-${String(idx + 1).padStart(3, '0')}-${Date.now().toString().slice(-3)}`;
    template.index = idx;
    template.title = `New Scene ${idx + 1}`;
    template.renderedClipPath = undefined;
    template.renderedClipUrl = undefined;
    p.plan.scenes.push(template);
  }

  addDialogue(sc: SceneItem): void {
    const p = this.project();
    const firstChar = p?.plan.characters?.[0];
    sc.dialogue.push({
      speakerId: firstChar?.characterId || 'narrator',
      speakerName: firstChar?.name || 'Character',
      text: 'New spoken line with automatic lip-sync!',
      emotion: 'happy',
    });
  }

  savePlan(afterSave?: () => void): void {
    const p = this.project();
    if (!p) return;
    p.plan.project['engineId'] = this.selectedEngineId;
    this.api.updateProjectPlan(p.id, p.plan).subscribe({
      next: (updated) => {
        this.project.set(updated);
        this.api.activeProject.set(updated);
        this.isError.set(false);
        this.feedback.set('Storyboard saved locally to SQLite.');
        if (afterSave) afterSave();
      },
      error: (err) => {
        this.isError.set(true);
        this.feedback.set(err?.error?.error || err.message);
      },
    });
  }

  renderSingleScene(sc: SceneItem): void {
    const p = this.project();
    if (!p) return;
    this.savePlan(() => {
      this.api.enqueueRenderJob({ projectId: p.id, engineId: this.selectedEngineId, onlySceneId: sc.sceneId }).subscribe({
        next: () => {
          this.api.refreshJobs();
          this.router.navigate(['/queue']);
        },
        error: (err) => {
          this.isError.set(true);
          this.feedback.set(err?.error?.error || err.message);
        },
      });
    });
  }

  renderFullProject(): void {
    const p = this.project();
    if (!p) return;
    this.rendering.set(true);
    this.savePlan(() => {
      this.api.enqueueRenderJob({ projectId: p.id, engineId: this.selectedEngineId }).subscribe({
        next: () => {
          this.rendering.set(false);
          this.api.refreshJobs();
          this.router.navigate(['/queue']);
        },
        error: (err) => {
          this.rendering.set(false);
          this.isError.set(true);
          const fallback = err?.error?.recommendedFallbackEngineId;
          const hint = fallback ? ` Recommended compatible local alternative: '${fallback}'.` : '';
          this.feedback.set((err?.error?.error || err.message) + hint);
        },
      });
    });
  }
}
