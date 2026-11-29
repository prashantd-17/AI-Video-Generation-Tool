export interface EngineInfo {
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
  status: string;
  reason: string;
}

export interface DialogueLine {
  speakerId: string;
  speakerName: string;
  text: string;
  emotion: string;
}

export interface SceneItem {
  sceneId: string;
  index: number;
  title: string;
  duration: number;
  location: string;
  visualSummary: string;
  narration: string;
  characters: string[];
  dialogue: DialogueLine[];
  actions: any[];
  camera: any;
  background: any;
  infographics: {
    heading: string;
    bulletPoints: string[];
    chartType: string;
    chartLabels: string[];
    chartValues: number[];
    highlightStat: string;
  };
  audio: {
    musicMood: string;
    musicVolume: number;
    sfx: string[];
  };
  transition: string;
  renderedClipPath?: string;
  renderedClipUrl?: string;
  thumbnailPath?: string;
  thumbnailUrl?: string;
}

export interface CharacterModel {
  characterId: string;
  name: string;
  role: string;
  description: string;
  appearance: {
    species: string;
    skinColor: string;
    hairColor: string;
    hairStyle: string;
    primaryColor: string;
    secondaryColor: string;
    accentColor: string;
    eyeColor: string;
    accessory: string;
    scale: number;
  };
  expressions: string[];
  capabilities: string[];
  voice: {
    voiceId: string;
    gender: string;
    pitch: number;
    rate: number;
    timbre: string;
  };
}

export interface ProjectRecord {
  id: string;
  title: string;
  prompt: string;
  category: string;
  engineId: string;
  duration: number;
  resolution: string;
  aspectRatio: string;
  qualityProfile: string;
  status: string;
  outputVideoUrl?: string;
  thumbnailUrl?: string;
  subtitleUrl?: string;
  createdAt: string;
  updatedAt: string;
  plan: {
    project: Record<string, any>;
    characters: CharacterModel[];
    scenes: SceneItem[];
    generatorUsed?: string;
    notes?: string[];
  };
}

export interface JobRecord {
  id: string;
  projectId: string;
  engineId: string;
  status: string;
  progress: number;
  stage: string;
  message: string;
  logs: string[];
  result?: any;
  error?: string | null;
  createdAt: string;
  updatedAt: string;
}

export const VIDEO_CATEGORIES = [
  { id: '2d-cartoon', label: '1. 2D Cartoon Animation', defaultEngine: 'cartoon-2d' },
  { id: 'anime', label: '2. Anime Animation', defaultEngine: 'anime-ai' },
  { id: '3d-cartoon', label: '3. 3D Cartoon Animation', defaultEngine: 'blender-3d' },
  { id: '3d-realistic', label: '4. 3D Realistic Animation', defaultEngine: 'blender-3d' },
  { id: 'realistic-ai', label: '5. Realistic AI Video', defaultEngine: 'realistic-ai' },
  { id: 'educational', label: '6. Educational Videos', defaultEngine: 'explainer-2d' },
  { id: 'explainer', label: '7. Explainer Videos', defaultEngine: 'explainer-2d' },
  { id: 'storytelling', label: '8. Storytelling & Short Films', defaultEngine: 'cartoon-2d' },
  { id: 'kids-stories', label: "9. Kids' Stories & Nursery Stories", defaultEngine: 'cartoon-2d' },
  { id: 'talking-avatar', label: '10. Talking Characters & Avatars', defaultEngine: 'talking-avatar' },
  { id: 'promotional', label: '11. Promotional & Advertisement Videos', defaultEngine: 'explainer-2d' },
  { id: 'motion-graphics', label: '12. Motion Graphics', defaultEngine: 'explainer-2d' },
  { id: 'cinematic', label: '13. Cinematic Videos', defaultEngine: 'image-to-video' },
  { id: 'presentation', label: '14. Presentation & Infographic Videos', defaultEngine: 'explainer-2d' },
  { id: 'image-to-video', label: '15. Image-to-Video Animation', defaultEngine: 'image-to-video' },
  { id: 'text-to-video', label: '16. Text-to-Video Generation', defaultEngine: 'cartoon-2d' },
  { id: 'music-visualization', label: '17. Music & Audio Visualizations', defaultEngine: 'explainer-2d' },
];
