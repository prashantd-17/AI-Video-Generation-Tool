import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { StudioApiService } from '../../core/studio-api.service';
import { CharacterModel } from '../../core/models';

@Component({
  selector: 'app-characters',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="studio-page">
      <div class="page-header">
        <div>
          <h1>Character Studio & Reusable Rig Library</h1>
          <p class="subtitle">Create consistent multi-scene characters with persistent color palettes, species rigs, accessories, and offline voice profiles</p>
        </div>
        <button class="btn btn-primary" (click)="startNew()">+ Create New Character</button>
      </div>

      <div class="grid-2">
        <div style="display:flex; flex-direction:column; gap:12px;">
          @for (c of characters(); track c.characterId) {
            <div class="card" style="display:flex; justify-content:space-between; align-items:center; gap:12px;">
              <div style="display:flex; align-items:center; gap:14px;">
                <div class="swatch" [style.background]="c.appearance.primaryColor" [style.border-color]="c.appearance.accentColor">
                  {{ c.appearance.species === 'cat' ? '🐱' : c.appearance.species === 'bird' ? '🐦' : c.appearance.species === 'owl' ? '🦉' : '☺' }}
                </div>
                <div>
                  <strong>{{ c.name }}</strong>
                  <div style="font-size:12px; color:var(--text-secondary);">
                    {{ c.appearance.species }} • Voice: {{ c.voice.voiceId }} • Accessory: {{ c.appearance.accessory }}
                  </div>
                  <div style="font-size:12px; color:var(--text-muted);">{{ c.description }}</div>
                </div>
              </div>
              <div style="display:flex; gap:6px;">
                <button class="btn btn-sm" (click)="edit(c)">Edit</button>
                <button class="btn btn-sm" (click)="testVoice(c)">🔊 Voice</button>
                <button class="btn btn-sm btn-danger" (click)="remove(c.characterId)">✕</button>
              </div>
            </div>
          }
        </div>

        <div class="card" style="display:flex; flex-direction:column; gap:12px;">
          <h3>{{ editing.characterId ? 'Edit Character Rig' : 'New Reusable Character' }}</h3>
          <div class="grid-2">
            <div class="field">
              <label>Character Name</label>
              <input [(ngModel)]="editing.name" />
            </div>
            <div class="field">
              <label>Species Rig</label>
              <select [(ngModel)]="editing.appearance.species">
                <option value="human">Human (Articulated Biped)</option>
                <option value="cat">Cat (Ears, Whiskers & Tail)</option>
                <option value="bird">Songbird (Flapping Wings & Beak)</option>
                <option value="owl">Owl (Spectacles & Feathers)</option>
                <option value="rabbit">Rabbit (Expressive Long Ears)</option>
                <option value="dog">Dog (Friendly Companion)</option>
              </select>
            </div>
          </div>

          <div class="field">
            <label>Description</label>
            <input [(ngModel)]="editing.description" />
          </div>

          <div class="grid-3">
            <div class="field">
              <label>Primary Outfit/Coat Color</label>
              <input type="color" [(ngModel)]="editing.appearance.primaryColor" style="height:40px; padding:4px;" />
            </div>
            <div class="field">
              <label>Secondary Color</label>
              <input type="color" [(ngModel)]="editing.appearance.secondaryColor" style="height:40px; padding:4px;" />
            </div>
            <div class="field">
              <label>Accent Color</label>
              <input type="color" [(ngModel)]="editing.appearance.accentColor" style="height:40px; padding:4px;" />
            </div>
          </div>

          <div class="grid-2">
            <div class="field">
              <label>Accessory</label>
              <select [(ngModel)]="editing.appearance.accessory">
                <option value="none">None</option>
                <option value="glasses">Glasses</option>
                <option value="backpack">Adventure Backpack</option>
                <option value="bowtie">Bowtie</option>
                <option value="scarf">Cozy Scarf</option>
                <option value="hat">Cap / Hat</option>
              </select>
            </div>
            <div class="field">
              <label>Offline Voice Profile</label>
              <select [(ngModel)]="editing.voice.voiceId">
                @for (v of voices(); track v.voiceId) {
                  <option [value]="v.voiceId">{{ v.label }}</option>
                }
              </select>
            </div>
          </div>

          @if (previewAudioUrl()) {
            <audio [src]="previewAudioUrl()" controls autoplay style="width:100%; height:36px;"></audio>
          }

          <button class="btn btn-primary" (click)="save()">💾 Save to Character Library</button>
        </div>
      </div>
    </div>
  `,
  styles: [`
    .swatch {
      width: 46px; height: 46px; border-radius: 12px; border: 3px solid;
      display: flex; align-items: center; justify-content: center; font-size: 20px; flex-shrink: 0;
    }
  `],
})
export class CharactersComponent implements OnInit {
  private readonly api = inject(StudioApiService);

  readonly characters = signal<CharacterModel[]>([]);
  readonly voices = signal<any[]>([]);
  readonly previewAudioUrl = signal<string>('');

  editing: CharacterModel = this.blankCharacter();

  ngOnInit(): void {
    this.api.getCharacters().subscribe((r) => this.characters.set(r.characters || []));
    this.api.getVoices().subscribe((r) => this.voices.set(r.voices || []));
  }

  blankCharacter(): CharacterModel {
    return {
      characterId: `char-custom-${Date.now().toString().slice(-5)}`,
      name: 'Nova Explorer',
      role: 'protagonist',
      description: 'Custom reusable studio character with full viseme lip-sync.',
      appearance: {
        species: 'human',
        skinColor: '#F3C6A5',
        hairColor: '#3B2820',
        hairStyle: 'short',
        primaryColor: '#6366F1',
        secondaryColor: '#312E81',
        accentColor: '#F59E0B',
        eyeColor: '#1E293B',
        accessory: 'scarf',
        scale: 1.0,
      },
      expressions: ['neutral', 'happy', 'excited', 'curious', 'surprised'],
      capabilities: ['idle', 'walk', 'run', 'talk', 'wave', 'jump', 'point'],
      voice: {
        voiceId: 'en-us-storyteller',
        gender: 'feminine',
        pitch: 58,
        rate: 164,
        timbre: 'warm',
      },
    };
  }

  startNew(): void {
    this.editing = this.blankCharacter();
  }

  edit(c: CharacterModel): void {
    this.editing = JSON.parse(JSON.stringify(c));
  }

  save(): void {
    this.api.saveCharacter(this.editing).subscribe((res) => {
      this.characters.set(res.characters || []);
    });
  }

  remove(id: string): void {
    this.api.deleteCharacter(id).subscribe((res) => {
      this.characters.set(res.characters || []);
    });
  }

  testVoice(c: CharacterModel): void {
    this.api
      .previewVoice({
        text: `Hi! My name is ${c.name}, and I am ready for your next animated story!`,
        voiceId: c.voice.voiceId,
        pitch: c.voice.pitch,
        rate: c.voice.rate,
      })
      .subscribe((res) => {
        if (res.audioUrl) this.previewAudioUrl.set(res.audioUrl);
      });
  }
}
