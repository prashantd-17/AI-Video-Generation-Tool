import { Component, computed, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { StudioApiService } from './core/studio-api.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  readonly api = inject(StudioApiService);

  readonly runningCount = computed(
    () => this.api.liveJobs().filter((j) => j.status === 'running' || j.status === 'queued').length
  );

  readonly navItems = [
    { path: '/dashboard', label: 'Dashboard', icon: '◈' },
    { path: '/create', label: 'Create Video', icon: '✦' },
    { path: '/projects', label: 'Projects', icon: '▣' },
    { path: '/storyboard', label: 'Storyboard', icon: '▤' },
    { path: '/characters', label: 'Characters', icon: '☺' },
    { path: '/assets', label: 'Assets', icon: '❖' },
    { path: '/timeline', label: 'Timeline Editor', icon: '☰' },
    { path: '/queue', label: 'Generation Queue', icon: '⚡' },
    { path: '/engines', label: 'AI Engines', icon: '⚙' },
    { path: '/models', label: 'Model Manager', icon: '⬡' },
    { path: '/settings', label: 'Settings', icon: '☰' },
  ];
}
