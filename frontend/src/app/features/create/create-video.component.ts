import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { StudioApiService } from '../../core/studio-api.service';
import { EngineInfo, VIDEO_CATEGORIES } from '../../core/models';

@Component({
  selector: 'app-create-video',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Create New Video Wizard</h1>
          <p class="subtitle">Enter a prompt, choose style & duration (no artificial limits), and generate a full editable storyboard or immediate MP4</p>
        </div>
      </div>

      @if (errorMsg()) {
        <div class="alert-banner alert-error">{{ errorMsg() }}</div>
      }

      <div class="card">
        <h3 style="margin-bottom:10px;">Quick Example Prompts</h3>
        <div style="display:flex; flex-wrap:wrap; gap:8px;">
          @for (ex of examplePrompts; track ex.label) {
            <button class="btn btn-sm" (click)="applyExample(ex)">{{ ex.label }}</button>
          }
        </div>
      </div>

      <div class="grid-2">
        <div class="card" style="display:flex; flex-direction:column; gap:14px;">
          <h3>1. Story & Creative Prompt</h3>

          <div class="field">
            <label>Video Category (17 Supported Categories)</label>
            <select [(ngModel)]="form.category" (ngModelChange)="onCategoryChange($event)">
              @for (c of categories; track c.id) {
                <option [value]="c.id">{{ c.label }}</option>
              }
            </select>
          </div>

          <div class="field">
            <label>Video Prompt</label>
            <textarea
              rows="5"
              [(ngModel)]="form.prompt"
              placeholder="Describe the story, topic, characters, mood, and setting..."
            ></textarea>
          </div>

          <div class="grid-2">
            <div class="field">
              <label>Target Duration (Seconds — No Artificial Cap)</label>
              <input type="number" min="5" max="3600" [(ngModel)]="form.duration" />
            </div>
            <div class="field">
              <label>Visual Style</label>
              <select [(ngModel)]="form.style">
                <option value="2d-cartoon">2D Cartoon Skeletal Rig</option>
                <option value="anime">Anime Cel-Shaded</option>
                <option value="explainer">Clean Motion Infographic</option>
                <option value="cinematic">Cinematic 2.5D Parallax</option>
                <option value="3d-stylized">3D Stylized</option>
              </select>
            </div>
          </div>
        </div>

        <div class="card" style="display:flex; flex-direction:column; gap:14px;">
          <h3>2. Engine, Resolution & Performance Profile</h3>

          <div class="field">
            <label>Generation Engine (Auto-selected or Manual Override)</label>
            <select [(ngModel)]="form.engineId">
              <option value="">Auto-Select Best Available Local Engine</option>
              @for (e of engines(); track e.id) {
                <option [value]="e.id">
                  {{ e.name }} — [{{ e.available ? 'READY' : e.status.toUpperCase() }}]
                </option>
              }
            </select>
          </div>

          <div class="grid-2">
            <div class="field">
              <label>Resolution</label>
              <select [(ngModel)]="form.resolution">
                <option value="854x480">480p SD (854x480 — Fastest)</option>
                <option value="1280x720">720p HD (1280x720 — Recommended)</option>
                <option value="1920x1080">1080p Full HD (1920x1080)</option>
              </select>
            </div>
            <div class="field">
              <label>Aspect Ratio</label>
              <select [(ngModel)]="form.aspectRatio">
                <option value="16:9">16:9 Landscape (YouTube / Desktop)</option>
                <option value="9:16">9:16 Vertical (Shorts / Reels)</option>
                <option value="1:1">1:1 Square</option>
              </select>
            </div>
          </div>

          <div class="grid-2">
            <div class="field">
              <label>Frame Rate (FPS)</label>
              <select [(ngModel)]="form.fps">
                <option [ngValue]="20">20 FPS (Low Resource)</option>
                <option [ngValue]="24">24 FPS (Cinema Standard)</option>
                <option [ngValue]="30">30 FPS (Smooth Broadcast)</option>
              </select>
            </div>
            <div class="field">
              <label>Hardware Quality Profile</label>
              <select [(ngModel)]="form.qualityProfile">
                <option value="low-resource">Low Resource Mode (CPU / 4GB VRAM)</option>
                <option value="balanced">Balanced Mode</option>
                <option value="quality">Quality Mode</option>
              </select>
            </div>
          </div>

          <div style="display:flex; gap:12px; margin-top:auto; padding-top:8px;">
            <button class="btn" [disabled]="busy()" (click)="createStoryboard(false)">
              {{ busy() ? 'Planning Storyboard...' : '1. Generate & Edit Storyboard' }}
            </button>
            <button class="btn btn-primary" [disabled]="busy()" (click)="createStoryboard(true)">
              {{ busy() ? 'Working...' : '⚡ Generate Story & Render MP4 Now' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  `,
})
export class CreateVideoComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  private readonly router = inject(Router);

  readonly categories = VIDEO_CATEGORIES;
  readonly engines = signal<EngineInfo[]>([]);
  readonly busy = signal(false);
  readonly errorMsg = signal('');

  form = {
    category: '2d-cartoon',
    prompt: 'Create a 60-second educational cartoon explaining how plants grow.',
    duration: 60,
    style: '2d-cartoon',
    engineId: '',
    resolution: '1280x720',
    aspectRatio: '16:9',
    fps: 24,
    qualityProfile: 'balanced',
  };

  readonly examplePrompts = [
    {
      label: '🌱 60s Plant Growth Cartoon',
      category: '2d-cartoon',
      style: '2d-cartoon',
      duration: 60,
      prompt: 'Create a 60-second educational cartoon explaining how plants grow.',
    },
    {
      label: '🐱🐦 60s Cat & Little Bird Story',
      category: '2d-cartoon',
      style: '2d-cartoon',
      duration: 60,
      prompt: 'Create a 1-minute cartoon about a cat who becomes friends with a little bird.',
    },
    {
      label: '🌲 120s Magical Forest Adventure',
      category: 'kids-stories',
      style: '2d-cartoon',
      duration: 120,
      prompt: 'Create a 2-minute cartoon about a little boy who enters a magical forest and meets talking animals.',
    },
    {
      label: '🧬 180s Digestive System Explainer',
      category: 'educational',
      style: 'explainer',
      duration: 180,
      prompt: 'Explain how the human digestive system works in a 3-minute educational video.',
    },
    {
      label: '🎙 45s Talking Avatar Podcast',
      category: 'talking-avatar',
      style: '2d-cartoon',
      duration: 45,
      prompt: 'Create a 45-second two-host talking character dialogue about renewable solar energy.',
    },
  ];

  ngOnInit(): void {
    this.api.getEngines().subscribe({
      next: (res) => this.engines.set(res.engines || []),
    });
  }

  onCategoryChange(catId: string): void {
    if (catId === 'educational' || catId === 'explainer' || catId === 'presentation') {
      this.form.style = 'explainer';
    } else if (catId === 'cinematic' || catId === 'image-to-video') {
      this.form.style = 'cinematic';
    } else {
      this.form.style = '2d-cartoon';
    }
  }

  applyExample(ex: any): void {
    this.form.category = ex.category;
    this.form.style = ex.style;
    this.form.duration = ex.duration;
    this.form.prompt = ex.prompt;
  }

  createStoryboard(renderImmediately: boolean): void {
    if (!this.form.prompt.trim()) {
      this.errorMsg.set('Please enter a video prompt.');
      return;
    }
    this.errorMsg.set('');
    this.busy.set(true);
    const payload: Record<string, any> = { ...this.form };
    if (!payload['engineId']) delete payload['engineId'];

    this.api.generateStory(payload).subscribe({
      next: (project) => {
        this.api.activeProject.set(project);
        if (!renderImmediately) {
          this.busy.set(false);
          this.router.navigate(['/storyboard', project.id]);
          return;
        }
        this.api.enqueueRenderJob({ projectId: project.id, engineId: project.engineId }).subscribe({
          next: () => {
            this.busy.set(false);
            this.api.refreshJobs();
            this.router.navigate(['/queue']);
          },
          error: (err) => {
            this.busy.set(false);
            this.errorMsg.set(err?.error?.error || err.message || 'Failed to enqueue render job');
          },
        });
      },
      error: (err) => {
        this.busy.set(false);
        this.errorMsg.set(err?.error?.error || err.message || 'Story generation failed');
      },
    });
  }
}
