import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { StudioApiService } from '../../core/studio-api.service';

@Component({
  selector: 'app-assets',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Local Asset Manager</h1>
          <p class="subtitle">Import local reference images (for Image-to-Video animation), custom background music, sound effects, or artwork</p>
        </div>
        <label class="btn btn-primary" style="cursor:pointer;">
          ⬆ Upload Local File
          <input type="file" hidden (change)="onFileSelected($event)" accept="image/*,audio/*,video/*" />
        </label>
      </div>

      @if (assets().length === 0) {
        <div class="card">
          No imported custom assets yet. Upload any PNG/JPG image to animate it in the <strong>Image-to-Video</strong> engine, or upload custom WAV/MP3 music!
        </div>
      } @else {
        <div class="grid-3">
          @for (a of assets(); track a.id) {
            <div class="card" style="display:flex; flex-direction:column; gap:10px;">
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <span class="badge badge-running">{{ a.type }}</span>
                <small style="color:var(--text-muted);">{{ (a.sizeBytes / 1024) | number:'1.0-0' }} KB</small>
              </div>
              <strong>{{ a.name }}</strong>
              @if (a.type === 'image' && a.url) {
                <img [src]="a.url" [alt]="a.name" style="width:100%; height:150px; object-fit:cover; border-radius:8px;" />
              }
              @if (a.type === 'audio' && a.url) {
                <audio [src]="a.url" controls style="width:100%;"></audio>
              }
              <div style="font-size:11px; color:var(--text-muted); word-break:break-all;">{{ a.filePath }}</div>
              <button class="btn btn-sm btn-danger" style="align-self:flex-end;" (click)="remove(a.id)">✕ Remove</button>
            </div>
          }
        </div>
      }
    </div>
  `,
})
export class AssetsComponent implements OnInit {
  private readonly api = inject(StudioApiService);
  readonly assets = signal<any[]>([]);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.api.getAssets().subscribe((r) => this.assets.set(r.assets || []));
  }

  onFileSelected(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    this.api.uploadAsset(file).subscribe(() => this.load());
  }

  remove(id: string): void {
    this.api.deleteAsset(id).subscribe(() => this.load());
  }
}
