import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { StudioApiService } from '../../core/studio-api.service';

@Component({
  selector: 'app-settings',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Studio Settings & Runtime Paths</h1>
          <p class="subtitle">Configure GPU/CPU execution mode, performance profile, default output formats, and optional local ComfyUI/Ollama/Blender endpoints</p>
        </div>
        <button class="btn btn-primary" (click)="save()">💾 Save Settings</button>
      </div>

      @if (savedNotice()) {
        <div class="alert-banner" style="border-color:rgba(16,185,129,0.45); background:rgba(16,185,129,0.12); color:#6ee7b7;">
          {{ savedNotice() }}
        </div>
      }

      <div class="grid-2">
        <div class="card" style="display:flex; flex-direction:column; gap:14px;">
          <h3>Compute & Performance Governance</h3>
          <div class="field">
            <label>Performance Profile</label>
            <select [(ngModel)]="settings.performanceMode">
              <option value="low-resource">Low Resource Mode (Sequential Scenes, Minimal RAM/VRAM)</option>
              <option value="balanced">Balanced Mode (720p @ 24fps)</option>
              <option value="quality">Quality Mode (1080p @ 30fps)</option>
            </select>
          </div>
          <div class="field">
            <label>Compute Device Preference</label>
            <select [(ngModel)]="settings.computeDevice">
              <option value="auto">Auto-Detect (DirectML / ROCm / CPU Fallback)</option>
              <option value="cpu">Force Pure CPU Mode</option>
              <option value="gpu">Prefer Local GPU When Compatible</option>
            </select>
          </div>
          <div class="grid-2">
            <div class="field">
              <label>Default Resolution</label>
              <select [(ngModel)]="settings.defaultResolution">
                <option value="854x480">854x480 (480p)</option>
                <option value="1280x720">1280x720 (720p HD)</option>
                <option value="1920x1080">1920x1080 (1080p FHD)</option>
              </select>
            </div>
            <div class="field">
              <label>Default Aspect Ratio</label>
              <select [(ngModel)]="settings.defaultAspectRatio">
                <option value="16:9">16:9</option>
                <option value="9:16">9:16</option>
                <option value="1:1">1:1</option>
              </select>
            </div>
          </div>
        </div>

        <div class="card" style="display:flex; flex-direction:column; gap:14px;">
          <h3>Optional Local AI Runtime Endpoints</h3>
          <div class="field">
            <label>Ollama Local LLM Endpoint</label>
            <input [(ngModel)]="settings.ollamaEndpoint" placeholder="http://127.0.0.1:11434" />
          </div>
          <div class="field">
            <label>ComfyUI Local API Endpoint (For Anime / Diffusion Workflows)</label>
            <input [(ngModel)]="settings.comfyUiEndpoint" placeholder="http://127.0.0.1:8188" />
          </div>
          <div class="field">
            <label>Blender Executable Path (Optional — Leave blank to auto-detect on PATH)</label>
            <input [(ngModel)]="settings.blenderPath" placeholder="C:\\Program Files\\Blender Foundation\\Blender 4.2\\blender.exe" />
          </div>
        </div>
      </div>
    </div>
  `,
})
export class SettingsComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  readonly savedNotice = signal('');

  settings = {
    performanceMode: 'balanced',
    computeDevice: 'auto',
    defaultResolution: '1280x720',
    defaultAspectRatio: '16:9',
    ollamaEndpoint: 'http://127.0.0.1:11434',
    comfyUiEndpoint: 'http://127.0.0.1:8188',
    blenderPath: '',
  };

  ngOnInit(): void {
    this.api.getSettings().subscribe((s) => {
      if (s && Object.keys(s).length) this.settings = { ...this.settings, ...s };
    });
  }

  save(): void {
    this.api.saveSettings(this.settings).subscribe((s) => {
      this.settings = s;
      this.savedNotice.set('Studio settings saved and applied to local worker.');
    });
  }
}
