import { Injectable, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { CharacterModel, EngineInfo, JobRecord, ProjectRecord } from './models';

@Injectable({ providedIn: 'root' })
export class StudioApiService {
  readonly activeProject = signal<ProjectRecord | null>(null);
  readonly liveJobs = signal<JobRecord[]>([]);
  readonly wsConnected = signal<boolean>(false);

  private ws: WebSocket | null = null;

  constructor(private readonly http: HttpClient) {
    this.connectWebSocket();
  }

  private connectWebSocket(): void {
    if (typeof window === 'undefined') return;
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${proto}//${window.location.host}/ws`;
    try {
      this.ws = new WebSocket(wsUrl);
      this.ws.onopen = () => this.wsConnected.set(true);
      this.ws.onclose = () => {
        this.wsConnected.set(false);
        setTimeout(() => this.connectWebSocket(), 3500);
      };
      this.ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type?.startsWith('job:')) {
            this.refreshJobs();
            if (msg.type === 'job:completed' && msg.data?.project) {
              const cur = this.activeProject();
              if (cur && cur.id === msg.data.project.id) {
                this.activeProject.set(msg.data.project);
              }
            }
          }
        } catch {
          // ignore malformed frame
        }
      };
    } catch {
      this.wsConnected.set(false);
    }
  }

  refreshJobs(): void {
    this.getJobs().subscribe({
      next: (res) => this.liveJobs.set(res.jobs || []),
    });
  }

  getDashboardSummary(): Observable<any> {
    return this.http.get('/api/dashboard/summary');
  }

  getHardware(): Observable<any> {
    return this.http.get('/api/hardware');
  }

  getEngines(): Observable<{ engines: EngineInfo[] }> {
    return this.http.get<{ engines: EngineInfo[] }>('/api/engines');
  }

  toggleEngine(id: string, enabled: boolean): Observable<{ engines: EngineInfo[] }> {
    return this.http.post<{ engines: EngineInfo[] }>(`/api/engines/${id}/toggle`, { enabled });
  }

  getVoices(): Observable<{ voices: any[] }> {
    return this.http.get<{ voices: any[] }>('/api/voices');
  }

  previewVoice(payload: { text: string; voiceId: string; pitch?: number; rate?: number }): Observable<any> {
    return this.http.post('/api/audio/preview', payload);
  }

  getCharacters(): Observable<{ characters: CharacterModel[] }> {
    return this.http.get<{ characters: CharacterModel[] }>('/api/characters');
  }

  saveCharacter(char: CharacterModel): Observable<{ characters: CharacterModel[] }> {
    return this.http.post<{ characters: CharacterModel[] }>('/api/characters', char);
  }

  deleteCharacter(id: string): Observable<{ characters: CharacterModel[] }> {
    return this.http.delete<{ characters: CharacterModel[] }>(`/api/characters/${encodeURIComponent(id)}`);
  }

  getProjects(): Observable<{ projects: ProjectRecord[] }> {
    return this.http.get<{ projects: ProjectRecord[] }>('/api/projects');
  }

  getProject(id: string): Observable<ProjectRecord> {
    return this.http.get<ProjectRecord>(`/api/projects/${encodeURIComponent(id)}`);
  }

  generateStory(payload: Record<string, any>): Observable<ProjectRecord> {
    return this.http.post<ProjectRecord>('/api/projects/generate-story', payload);
  }

  updateProjectPlan(id: string, plan: Record<string, any>): Observable<ProjectRecord> {
    return this.http.put<ProjectRecord>(`/api/projects/${encodeURIComponent(id)}/plan`, { plan });
  }

  deleteProject(id: string): Observable<{ deleted: boolean }> {
    return this.http.delete<{ deleted: boolean }>(`/api/projects/${encodeURIComponent(id)}`);
  }

  getJobs(): Observable<{ jobs: JobRecord[] }> {
    return this.http.get<{ jobs: JobRecord[] }>('/api/jobs');
  }

  enqueueRenderJob(payload: {
    projectId: string;
    engineId?: string;
    onlySceneId?: string;
    sourceImagePath?: string;
    customAudioPath?: string;
    codec?: 'libx264' | 'libx265';
  }): Observable<JobRecord> {
    return this.http.post<JobRecord>('/api/jobs', payload);
  }

  cancelJob(id: string): Observable<any> {
    return this.http.post(`/api/jobs/${encodeURIComponent(id)}/cancel`, {});
  }

  retryJob(id: string): Observable<JobRecord> {
    return this.http.post<JobRecord>(`/api/jobs/${encodeURIComponent(id)}/retry`, {});
  }

  getAssets(): Observable<{ assets: any[] }> {
    return this.http.get<{ assets: any[] }>('/api/assets');
  }

  uploadAsset(file: File, type = 'file'): Observable<any> {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('type', type);
    return this.http.post('/api/assets/upload', fd);
  }

  deleteAsset(id: string): Observable<any> {
    return this.http.delete(`/api/assets/${encodeURIComponent(id)}`);
  }

  getModels(): Observable<any> {
    return this.http.get('/api/models');
  }

  getSettings(): Observable<any> {
    return this.http.get('/api/settings');
  }

  saveSettings(settings: Record<string, any>): Observable<any> {
    return this.http.put('/api/settings', settings);
  }
}
