import { z } from 'zod';

export const WorkflowTypeSchema = z.enum([
  'movie-recap',
  'shorts-studio',
  'change-short-voice',
]);
export type WorkflowType = z.infer<typeof WorkflowTypeSchema>;

export const JobStatusSchema = z.enum([
  'queued',
  'analyzing',
  'transcribing',
  'story_generation',
  'script_review',
  'voice_generation',
  'editing',
  'rendering',
  'verification',
  'completed',
  'failed',
  'cancelled',
]);
export type JobStatus = z.infer<typeof JobStatusSchema>;

export const QualityPresetSchema = z.enum(['fast', 'balanced', 'high']);
export type QualityPreset = z.infer<typeof QualityPresetSchema>;

export const AspectRatioSchema = z.enum(['16:9', '9:16', '1:1', '4:5']);
export type AspectRatio = z.infer<typeof AspectRatioSchema>;

export const EditingPresetIdSchema = z.enum([
  'cinematic-recap',
  'fast-paced-shorts',
  'dramatic-storytelling',
  'clean-minimal',
  'dynamic-social-media',
]);
export type EditingPresetId = z.infer<typeof EditingPresetIdSchema>;

export const SubtitleStyleSchema = z.enum([
  'cinematic',
  'bold-shorts',
  'minimal',
  'karaoke-highlight',
  'none',
]);
export type SubtitleStyle = z.infer<typeof SubtitleStyleSchema>;

export const HindiStyleSchema = z.enum([
  'clean-hindi',
  'mild-desi-hindi',
  'masaledar-desi-hindi',
]);
export type HindiStyle = z.infer<typeof HindiStyleSchema>;

export const MovieRecapConfigSchema = z.object({
  outputLanguage: z.string().default('en'),
  narrationStyle: z.string().default('cinematic-storyteller'),
  textProvider: z.string().default('gemini'),
  visionProvider: z.string().default('gemini'),
  voiceProvider: z.string().default('edge-tts'),
  voicePreset: z.string().default('en-US-AndrewNeural'),
  targetDurationSec: z.number().min(30).max(3600).nullable().default(null),
  autoDuration: z.boolean().default(true),
  aspectRatio: AspectRatioSchema.default('16:9'),
  subtitleStyle: SubtitleStyleSchema.default('cinematic'),
  editingPreset: EditingPresetIdSchema.default('cinematic-recap'),
  editingIntensity: z.enum(['subtle', 'moderate', 'intense']).default('moderate'),
  backgroundMusic: z.boolean().default(true),
  backgroundMusicTrack: z.string().nullable().default(null),
  backgroundMusicVolume: z.number().min(0).max(1).default(0.16),
  soundEffects: z.boolean().default(true),
  qualityPreset: QualityPresetSchema.default('balanced'),
  pauseForScriptReview: z.boolean().default(true),
});
export type MovieRecapConfig = z.infer<typeof MovieRecapConfigSchema>;

export const ShortsConfigSchema = z.object({
  outputLanguage: z.string().default('en'),
  narrationStyle: z.string().default('fast-hook-storyteller'),
  textProvider: z.string().default('gemini'),
  visionProvider: z.string().default('gemini'),
  voiceProvider: z.string().default('edge-tts'),
  voicePreset: z.string().default('en-US-AndrewNeural'),
  durationMode: z.enum(['60', '70', '100', 'auto']).default('60'),
  autoMaxDurationSec: z.number().min(30).max(120).default(90),
  aspectRatio: AspectRatioSchema.default('9:16'),
  subtitleStyle: SubtitleStyleSchema.default('karaoke-highlight'),
  editingPreset: EditingPresetIdSchema.default('fast-paced-shorts'),
  backgroundMusic: z.boolean().default(true),
  backgroundMusicTrack: z.string().nullable().default(null),
  backgroundMusicVolume: z.number().min(0).max(1).default(0.18),
  soundEffects: z.boolean().default(true),
  qualityPreset: QualityPresetSchema.default('balanced'),
  pauseForScriptReview: z.boolean().default(false),
});
export type ShortsConfig = z.infer<typeof ShortsConfigSchema>;

export const ChangeShortVoiceConfigSchema = z.object({
  tab: z.enum(['shorts', 'movie-explanation']).default('shorts'),
  sourceLanguage: z.string().default('auto'),
  outputLanguage: z.string().default('hi'),
  transcriptionProvider: z.string().default('auto'),
  textProvider: z.string().default('gemini'),
  hindiStyle: HindiStyleSchema.default('masaledar-desi-hindi'),
  allowGaalis: z.boolean().default(false),
  characterNameMap: z.record(z.string(), z.string()).default({}),
  voiceProvider: z.string().default('edge-tts'),
  voicePreset: z.string().default('hi-IN-MadhurNeural'),
  removeIntroFramesSec: z.number().min(0).max(60).default(0),
  removeOutroFramesSec: z.number().min(0).max(60).default(0),
  voxcpm2MinTempo: z.number().min(0.9).max(1.25).default(0.9),
  subtitleStyle: SubtitleStyleSchema.default('bold-shorts'),
  qualityPreset: QualityPresetSchema.default('balanced'),
});
export type ChangeShortVoiceConfig = z.infer<typeof ChangeShortVoiceConfigSchema>;

export interface MediaMetadata {
  filePath: string;
  fileName: string;
  fileSizeBytes: number;
  durationSec: number;
  width: number;
  height: number;
  fps: number;
  frameCount: number;
  videoCodec: string;
  audioCodec: string | null;
  audioSampleRate: number | null;
  audioChannels: number | null;
  hasAudio: boolean;
  aspectRatio: string;
  rotation: number;
  formatName: string;
}

export interface SceneSegment {
  id: string;
  index: number;
  startSec: number;
  endSec: number;
  durationSec: number;
  keyframePath: string | null;
  isBlackFrame: boolean;
  isDuplicate: boolean;
  visualHash?: string;
  motionScore: number;
}

export interface VisualFrameAnalysis {
  sceneId: string;
  timestampSec: number;
  characters: string[];
  actions: string[];
  location: string;
  objects: string[];
  events: string[];
  context: string;
  mood: string;
  visualQualityScore: number;
  confidence: number;
}

export interface TranscriptSegment {
  id: string;
  startSec: number;
  endSec: number;
  text: string;
  speaker?: string;
  confidence?: number;
}

export interface StoryCharacter {
  name: string;
  role: 'protagonist' | 'antagonist' | 'supporting' | 'unknown';
  description: string;
  relationships: string[];
}

export interface StoryEvent {
  id: string;
  order: number;
  beat:
    | 'setup'
    | 'inciting_incident'
    | 'rising_action'
    | 'obstacle'
    | 'discovery'
    | 'twist'
    | 'climax'
    | 'resolution';
  title: string;
  summary: string;
  startSec: number;
  endSec: number;
  sceneIds: string[];
  characters: string[];
  evidence: string;
  confidence: number;
  importanceScore: number;
}

export interface StoryMap {
  title: string;
  genre: string;
  logline: string;
  characters: StoryCharacter[];
  centralConflict: string;
  events: StoryEvent[];
  sourceDurationSec: number;
  generatedAt: string;
}

export interface NarrationBlock {
  id: string;
  index: number;
  section: 'hook' | 'intro' | 'body' | 'twist' | 'climax' | 'ending';
  storyEventId: string | null;
  text: string;
  estimatedDurationSec: number;
  actualDurationSec?: number;
  audioPath?: string;
  startSec?: number;
  endSec?: number;
  sourceStartSec?: number;
  sourceEndSec?: number;
  tempoApplied?: number;
  matchedSceneIds: string[];
}

export interface RecapScript {
  title: string;
  hook: string;
  language: string;
  targetDurationSec: number;
  estimatedTotalDurationSec: number;
  blocks: NarrationBlock[];
  approved: boolean;
  approvedAt?: string;
  editedByUser: boolean;
}

export interface TimelineClip {
  clipId: string;
  sourceFile: string;
  sourceStartSec: number;
  sourceEndSec: number;
  outputStartSec: number;
  outputEndSec: number;
  storyEventId: string | null;
  narrationBlockId: string;
  sceneRelevanceScore: number;
  crop: { x: number; y: number; width: number; height: number } | null;
  zoom: { start: number; end: number };
  motion: 'none' | 'pan-left' | 'pan-right' | 'zoom-in' | 'zoom-out' | 'punch-in';
  transitionIn: 'cut' | 'fade' | 'dissolve' | 'wipeleft';
  transitionDurationSec: number;
  captionText: string;
  sfx?: 'whoosh' | 'riser' | 'hit' | 'none';
}

export interface EditingTimeline {
  version: '2.0';
  workflow: WorkflowType;
  presetId: EditingPresetId;
  width: number;
  height: number;
  fps: number;
  totalDurationSec: number;
  clips: TimelineClip[];
  narrationAudioPath: string;
  subtitleAssPath?: string;
  subtitleSrtPath?: string;
  backgroundMusicPath?: string | null;
  backgroundMusicVolume: number;
  sfxAssetsDir?: string | null;
}

export interface VerificationCheck {
  name: string;
  passed: boolean;
  details: string;
}

export interface VerificationReport {
  passed: boolean;
  outputPath: string;
  durationSec: number;
  width: number;
  height: number;
  fps: number;
  frameCount: number;
  hasVideo: boolean;
  hasAudio: boolean;
  silentIntervalCount: number;
  blackFrameRatio: number;
  narrationCoverageRatio: number;
  captionCoverageRatio: number;
  audioPeakDb: number | null;
  checks: VerificationCheck[];
  verifiedAt: string;
}

export interface EditingPreset {
  id: EditingPresetId;
  name: string;
  description: string;
  avgClipDurationSec: number;
  minClipDurationSec: number;
  maxClipDurationSec: number;
  zoomRange: [number, number];
  defaultTransition: TimelineClip['transitionIn'];
  transitionDurationSec: number;
  motionFrequency: number;
  musicVolume: number;
  sfxEnabled: boolean;
  captionStyle: SubtitleStyle;
}

export const EDITING_PRESETS: Record<EditingPresetId, EditingPreset> = {
  'cinematic-recap': {
    id: 'cinematic-recap',
    name: 'Cinematic Recap',
    description: 'Smooth pacing, subtle Ken Burns zoom/pan, clean dissolves, and balanced cinematic audio.',
    avgClipDurationSec: 4.5,
    minClipDurationSec: 2.0,
    maxClipDurationSec: 7.5,
    zoomRange: [1.0, 1.08],
    defaultTransition: 'dissolve',
    transitionDurationSec: 0.35,
    motionFrequency: 0.65,
    musicVolume: 0.16,
    sfxEnabled: true,
    captionStyle: 'cinematic',
  },
  'fast-paced-shorts': {
    id: 'fast-paced-shorts',
    name: 'Fast-Paced Shorts',
    description: 'High-retention quick cuts, punch-ins, animated karaoke captions, and snappy pacing.',
    avgClipDurationSec: 2.2,
    minClipDurationSec: 1.2,
    maxClipDurationSec: 3.5,
    zoomRange: [1.0, 1.14],
    defaultTransition: 'cut',
    transitionDurationSec: 0.15,
    motionFrequency: 0.9,
    musicVolume: 0.18,
    sfxEnabled: true,
    captionStyle: 'karaoke-highlight',
  },
  'dramatic-storytelling': {
    id: 'dramatic-storytelling',
    name: 'Dramatic Storytelling',
    description: 'Deliberate suspenseful holds, slow push-ins, moody fades, and dramatic hits.',
    avgClipDurationSec: 5.5,
    minClipDurationSec: 2.5,
    maxClipDurationSec: 9.0,
    zoomRange: [1.0, 1.1],
    defaultTransition: 'fade',
    transitionDurationSec: 0.45,
    motionFrequency: 0.75,
    musicVolume: 0.2,
    sfxEnabled: true,
    captionStyle: 'cinematic',
  },
  'clean-minimal': {
    id: 'clean-minimal',
    name: 'Clean Minimal',
    description: 'Crisp straight cuts, minimal camera movement, unobtrusive subtitles, narration-first mix.',
    avgClipDurationSec: 5.0,
    minClipDurationSec: 2.5,
    maxClipDurationSec: 8.5,
    zoomRange: [1.0, 1.03],
    defaultTransition: 'cut',
    transitionDurationSec: 0.0,
    motionFrequency: 0.2,
    musicVolume: 0.1,
    sfxEnabled: false,
    captionStyle: 'minimal',
  },
  'dynamic-social-media': {
    id: 'dynamic-social-media',
    name: 'Dynamic Social Media',
    description: 'Energetic framing, pan-and-zoom variety, bold captions, and upbeat pacing.',
    avgClipDurationSec: 3.0,
    minClipDurationSec: 1.5,
    maxClipDurationSec: 5.0,
    zoomRange: [1.02, 1.12],
    defaultTransition: 'wipeleft',
    transitionDurationSec: 0.25,
    motionFrequency: 0.85,
    musicVolume: 0.18,
    sfxEnabled: true,
    captionStyle: 'bold-shorts',
  },
};

export const QUALITY_PRESET_SETTINGS: Record<
  QualityPreset,
  { crf: number; preset: string; audioBitrate: string; maxWidth: number }
> = {
  fast: { crf: 26, preset: 'veryfast', audioBitrate: '128k', maxWidth: 1280 },
  balanced: { crf: 22, preset: 'medium', audioBitrate: '160k', maxWidth: 1920 },
  high: { crf: 18, preset: 'slow', audioBitrate: '192k', maxWidth: 1920 },
};
