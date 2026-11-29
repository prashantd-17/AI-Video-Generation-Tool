/**
 * Core Multi-Engine Contract & Domain Types for Local AI Video Studio.
 * Every generation engine registered in the studio implements `VideoGenerationEngine`.
 */

export interface ValidationResult {
  valid: boolean;
  warnings: string[];
  errors: string[];
  recommendedFallbackEngineId?: string;
}

export interface GenerationConfig {
  jobId: string;
  projectId: string;
  plan: Record<string, any>;
  onlySceneId?: string;
  sourceImagePath?: string;
  customAudioPath?: string;
  codec?: 'libx264' | 'libx265';
}

export interface GenerationStatus {
  jobId: string;
  projectId: string;
  engineId: string;
  stage: 'queued' | 'initializing' | 'rendering-scene' | 'compositing' | 'completed' | 'failed' | 'cancelled';
  progress: number;
  message: string;
  currentSceneIndex?: number;
  totalScenes?: number;
  error?: string;
  updatedAt: number;
}

export interface GenerationResult {
  jobId: string;
  projectId: string;
  engineId: string;
  status: 'completed';
  outputVideoPath: string;
  outputVideoUrl: string;
  subtitlePath?: string;
  subtitleUrl?: string;
  thumbnailPath?: string;
  thumbnailUrl?: string;
  durationSeconds: number;
  width: number;
  height: number;
  hasAudio: boolean;
  fileSizeBytes: number;
  sceneClips: string[];
  elapsedSeconds: number;
  updatedPlan: Record<string, any>;
}

export interface GenerationCallbacks {
  onProgress: (status: GenerationStatus) => void;
  onLog: (level: 'info' | 'warn' | 'error', line: string) => void;
}

export interface EngineTelemetry {
  id: string;
  name: string;
  category: string;
  installed: boolean;
  available: boolean;
  hardwareCompatible: boolean;
  requiredVramMb: number;
  requiredRamMb: number;
  supportedResolutions: string[];
  supportedMethods: string[];
  limitations: string[];
  status: 'ready' | 'unavailable' | 'incompatible' | 'missing-ffmpeg' | 'busy';
  reason: string;
}

export interface VideoGenerationEngine {
  id: string;
  name: string;
  category: string;

  getTelemetry(): Promise<EngineTelemetry>;

  detectAvailability(): Promise<boolean>;

  validateRequirements(config: GenerationConfig): Promise<ValidationResult>;

  generate(config: GenerationConfig, callbacks: GenerationCallbacks): Promise<GenerationResult>;

  cancel(jobId: string): Promise<void>;

  getStatus(jobId: string): Promise<GenerationStatus>;
}
