import type { TranscriptSegment } from '@mrs/shared';

export type ProviderCapability =
  | 'text'
  | 'vision'
  | 'transcription'
  | 'speech'
  | 'speech_preview';

export interface ProviderStatus {
  id: string;
  name: string;
  configured: boolean;
  available: boolean;
  connectionState: 'unconfigured' | 'configured_unverified' | 'connected' | 'unreachable';
  capabilities: ProviderCapability[];
  models: Record<string, string>;
  reason?: string;
  freeTier: boolean;
}

export interface TextGenerationRequest {
  prompt: string;
  systemPrompt?: string;
  temperature?: number;
  maxTokens?: number;
  jsonMode?: boolean;
}

export interface VisionAnalysisRequest {
  imagePath: string;
  prompt: string;
}

export interface VisionBatchAnalysisRequest {
  images: Array<{ imagePath: string; sceneId: string; timestampSec: number }>;
  prompt: string;
}

export interface TranscriptionRequest {
  mediaPath: string;
  language?: string;
}

export interface SpeechGenerationRequest {
  text: string;
  language: string;
  voicePreset: string;
  outputPath: string;
  rate?: number;
}

export interface SpeechGenerationResult {
  outputPath: string;
  durationSec: number;
  providerId: string;
  voicePreset: string;
}

export interface AIProviderAdapter {
  id: string;
  name: string;
  capabilities: ProviderCapability[];
  freeTier: boolean;
  getStatus(): ProviderStatus;
  testConnection(): Promise<{ ok: boolean; details: string }>;
  generateText?(req: TextGenerationRequest): Promise<string>;
  analyzeImage?(req: VisionAnalysisRequest): Promise<string>;
  analyzeImages?(req: VisionBatchAnalysisRequest): Promise<string>;
  transcribe?(req: TranscriptionRequest): Promise<TranscriptSegment[]>;
  generateSpeech?(req: SpeechGenerationRequest): Promise<SpeechGenerationResult>;
}
