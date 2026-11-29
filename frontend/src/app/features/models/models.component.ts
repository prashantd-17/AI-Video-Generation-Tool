import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { StudioApiService } from '../../core/studio-api.service';

@Component({
  selector: 'app-models',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Local Open-Source Model Manager</h1>
          <p class="subtitle">Audited permissive/open-source local models evaluated for AMD 4 GB VRAM & CPU execution — zero paid cloud dependencies</p>
        </div>
        <button class="btn" (click)="load()">↻ Refresh Models</button>
      </div>

      @if (data(); as d) {
        <div class="card">
          <strong>Local Models Directory:</strong> <code style="color:var(--accent-primary); margin-left:8px;">{{ d.modelsDir }}</code>
        </div>

        <div class="grid-2">
          @for (m of d.catalog; track m.id) {
            <div class="card" style="display:flex; flex-direction:column; gap:10px;">
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <strong>{{ m.name }}</strong>
                <span class="badge" [ngClass]="m.installed ? 'badge-ready' : (m.compatibleWithCurrentHardware ? 'badge-warn' : 'badge-incompatible')">
                  {{ m.installed ? 'Installed' : (m.compatibleWithCurrentHardware ? 'Optional Local Install' : 'Exceeds Current HW') }}
                </span>
              </div>
              <div style="font-size:12px; color:var(--text-secondary);">
                Category: <strong>{{ m.category }}</strong> • License: <strong>{{ m.license }}</strong> • Size: <strong>{{ m.sizeMb }} MB</strong> • Min VRAM: <strong>{{ m.vramRequiredMb }} MB</strong>
              </div>
              <div style="background:var(--bg-input); padding:8px 10px; border-radius:6px; font-family:monospace; font-size:12px; color:#93c5fd;">
                {{ m.setupCommand }}
              </div>
            </div>
          }
        </div>
      }
    </div>
  `,
})
export class ModelsComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  readonly data = signal<any>(null);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.api.getModels().subscribe((r) => this.data.set(r));
  }
}
