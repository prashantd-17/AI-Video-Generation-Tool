import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router, RouterLink } from '@angular/router';
import { StudioApiService } from '../../core/studio-api.service';
import { ProjectRecord } from '../../core/models';

@Component({
  selector: 'app-projects',
  standalone: true,
  imports: [CommonModule, RouterLink],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Studio Projects Library</h1>
          <p class="subtitle">Manage saved storyboards, preview rendered MP4 videos, and download clean exports</p>
        </div>
        <a class="btn btn-primary" routerLink="/create">✦ New Video Project</a>
      </div>

      @if (projects().length === 0) {
        <div class="card">No projects created yet. Start from <strong>Create Video</strong>.</div>
      } @else {
        <div class="grid-2">
          @for (p of projects(); track p.id) {
            <div class="card" style="display:flex; flex-direction:column; gap:12px;">
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <span class="badge" [ngClass]="'badge-' + (p.status === 'completed' ? 'completed' : 'running')">{{ p.status }}</span>
                <small style="color:var(--text-muted);">{{ p.duration }}s • {{ p.resolution }} • {{ p.engineId }}</small>
              </div>
              <h3>{{ p.title }}</h3>
              <p style="font-size:13px; color:var(--text-secondary);">{{ p.prompt }}</p>

              @if (p.outputVideoUrl) {
                <video
                  [src]="p.outputVideoUrl"
                  controls
                  preload="metadata"
                  style="width:100%; border-radius:10px; background:#000; max-height:240px;"
                ></video>
              }

              <div style="display:flex; flex-wrap:wrap; gap:8px; margin-top:auto;">
                <button class="btn btn-sm" (click)="openStoryboard(p)">▤ Storyboard</button>
                <button class="btn btn-sm" (click)="openTimeline(p)">☰ Timeline & Preview</button>
                @if (p.outputVideoUrl) {
                  <a class="btn btn-sm btn-emerald" [href]="p.outputVideoUrl" [download]="p.id + '.mp4'">⬇ Export MP4</a>
                }
                <button class="btn btn-sm btn-danger" (click)="remove(p.id)">✕ Delete</button>
              </div>
            </div>
          }
        </div>
      }
    </div>
  `,
})
export class ProjectsComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  private readonly router = inject(Router);
  readonly projects = signal<ProjectRecord[]>([]);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.api.getProjects().subscribe({
      next: (res) => this.projects.set(res.projects || []),
    });
  }

  openStoryboard(p: ProjectRecord): void {
    this.api.activeProject.set(p);
    this.router.navigate(['/storyboard', p.id]);
  }

  openTimeline(p: ProjectRecord): void {
    this.api.activeProject.set(p);
    this.router.navigate(['/timeline', p.id]);
  }

  remove(id: string): void {
    this.api.deleteProject(id).subscribe(() => this.load());
  }
}
