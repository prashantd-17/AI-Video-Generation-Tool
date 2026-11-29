import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { StudioApiService } from '../../core/studio-api.service';
import { EngineInfo } from '../../core/models';

@Component({
  selector: 'app-engines',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Multi-Engine Registry & Hardware Telemetry</h1>
          <p class="subtitle">Every engine reports real installation status, VRAM/RAM requirements, supported resolutions, and honest limitations</p>
        </div>
        <button class="btn" (click)="load()">↻ Re-Probe Engines</button>
      </div>

      <div class="grid-2">
        @for (eng of engines(); track eng.id) {
          <div class="card" style="display:flex; flex-direction:column; gap:10px;">
            <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:10px;">
              <div>
                <h3>{{ eng.name }}</h3>
                <small style="color:var(--accent-primary);">ID: {{ eng.id }} • Primary Category: {{ eng.category }}</small>
              </div>
              <span class="badge" [ngClass]="'badge-' + eng.status">{{ eng.status }}</span>
            </div>

            <p style="font-size:13px; color:var(--text-secondary);">{{ eng.reason }}</p>

            <div style="display:flex; flex-wrap:wrap; gap:14px; font-size:12px; color:var(--text-secondary);">
              <span>Min VRAM: <strong>{{ eng.requiredVramMb }} MB</strong></span>
              <span>Min RAM: <strong>{{ eng.requiredRamMb }} MB</strong></span>
              <span>HW Compatible: <strong>{{ eng.hardwareCompatible ? 'Yes' : 'No' }}</strong></span>
            </div>

            <div style="font-size:12px;">
              <span style="color:var(--text-muted);">Resolutions: </span>
              {{ eng.supportedResolutions.join(', ') }}
            </div>

            <div style="font-size:12px; color:var(--text-muted);">
              @for (lim of eng.limitations; track lim) {
                <div>• {{ lim }}</div>
              }
            </div>

            <div style="margin-top:auto; padding-top:8px; display:flex; justify-content:flex-end;">
              @if (eng.reason.includes('Disabled in Studio Settings')) {
                <button class="btn btn-sm btn-emerald" (click)="toggle(eng.id, true)">Enable Engine</button>
              } @else {
                <button class="btn btn-sm" (click)="toggle(eng.id, false)">Disable Engine (Test Fallback)</button>
              }
            </div>
          </div>
        }
      </div>
    </div>
  `,
})
export class EnginesComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  readonly engines = signal<EngineInfo[]>([]);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.api.getEngines().subscribe((r) => this.engines.set(r.engines || []));
  }

  toggle(id: string, enabled: boolean): void {
    this.api.toggleEngine(id, enabled).subscribe((r) => this.engines.set(r.engines || []));
  }
}
