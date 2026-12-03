export interface ProviderStatus {
  id: string;
  name: string;
  available: boolean;
  configured: boolean;
  capabilities: string[];
  models: Record<string, string>;
  reason?: string;
  freeTier: boolean;
}

export interface ProjectItem {
  id: string;
  name: string;
  workflow: 'movie-recap' | 'shorts-studio' | 'change-short-voice';
  sourceFileName: string | null;
  hasSourceFile: boolean;
  sourceMetadata: {
    durationSec: number;
    width: number;
    height: number;
    fps: number;
    videoCodec: string;
    hasAudio: boolean;
  } | null;
  config: Record<string, unknown>;
  scenesCount: number;
  storyMap: {
    title: string;
    genre: string;
    logline: string;
    centralConflict: string;
    events: Array<{
      id: string;
      beat: string;
      title: string;
      summary: string;
      startSec: number;
      endSec: number;
    }>;
  } | null;
  script: {
    title: string;
    hook: string;
    language: string;
    targetDurationSec: number;
    estimatedTotalDurationSec: number;
    approved: boolean;
    blocks: Array<{
      id: string;
      section: string;
      text: string;
      estimatedDurationSec: number;
      actualDurationSec?: number;
      matchedSceneIds: string[];
    }>;
  } | null;
  outputMetadata: {
    videoPath?: string;
    narrationPath?: string;
    subtitlePath?: string | null;
    scriptPath?: string;
    timingReportPath?: string;
    qualityReportPath?: string;
    contactSheetPath?: string | null;
  } | null;
  verificationReport: {
    passed: boolean;
    durationSec: number;
    width: number;
    height: number;
    fps: number;
    checks: Array<{ name: string; passed: boolean; details: string }>;
  } | null;
  createdAt: string;
  updatedAt: string;
}

export interface JobItem {
  id: string;
  projectId: string;
  workflow: string;
  status: string;
  progress: number;
  currentStage: string;
  errorMessage: string | null;
  retryCount: number;
  createdAt: string;
  updatedAt: string;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const body = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(body.error || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () =>
    request<{
      status: string;
      media: { available: boolean; source?: string; error?: string };
      storageDir: string;
    }>('/api/health'),
  providers: () => request<{ providers: ProviderStatus[] }>('/api/providers'),
  presets: () =>
    request<{
      editingPresets: Array<{ id: string; name: string; description: string }>;
    }>('/api/presets'),
  listProjects: () => request<{ projects: ProjectItem[] }>('/api/projects'),
  getProject: (id: string) => request<{ project: ProjectItem }>(`/api/projects/${id}`),
  createProject: (payload: {
    name: string;
    workflow: 'movie-recap' | 'shorts-studio' | 'change-short-voice';
    config: Record<string, unknown>;
  }) =>
    request<{ project: ProjectItem }>('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  deleteProject: (id: string) =>
    request<{ deleted: boolean }>(`/api/projects/${id}`, { method: 'DELETE' }),
  uploadVideo: async (projectId: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<{ uploaded: boolean; metadata: ProjectItem['sourceMetadata'] }>(
      `/api/projects/${projectId}/upload`,
      { method: 'POST', body: form }
    );
  },
  startProject: (projectId: string, config: Record<string, unknown>) =>
    request<{ job: JobItem }>(`/api/projects/${projectId}/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(config),
    }),
  saveScript: (
    projectId: string,
    script: ProjectItem['script'],
    approve: boolean,
    resumeJobId?: string
  ) =>
    request<{ script: ProjectItem['script'] }>(`/api/projects/${projectId}/script`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ script, approve, resumeJobId }),
    }),
  listJobs: () => request<{ jobs: JobItem[] }>('/api/jobs'),
  retryJob: (jobId: string) =>
    request<{ job: JobItem }>(`/api/jobs/${jobId}/retry`, { method: 'POST' }),
  cancelJob: (jobId: string) =>
    request<{ job: JobItem }>(`/api/jobs/${jobId}/cancel`, { method: 'POST' }),
};
