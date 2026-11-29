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

export interface VideoCategory {
  id: string;
  label: string;
  defaultEngine: string;
  /** Visual style applied automatically when this category is chosen. */
  defaultStyle: string;
}

export const VIDEO_CATEGORIES: VideoCategory[] = [
  { id: '2d-cartoon', label: '1. 2D Cartoon Animation', defaultEngine: 'cartoon-2d', defaultStyle: '2d-cartoon' },
  { id: 'anime', label: '2. Anime Animation', defaultEngine: 'anime-ai', defaultStyle: 'anime' },
  { id: '3d-cartoon', label: '3. 3D Cartoon Animation', defaultEngine: 'blender-3d', defaultStyle: '3d-stylized' },
  { id: '3d-realistic', label: '4. 3D Realistic Animation', defaultEngine: 'blender-3d', defaultStyle: '3d-realistic' },
  { id: 'realistic-ai', label: '5. Realistic AI Video', defaultEngine: 'realistic-ai', defaultStyle: 'realistic' },
  { id: 'educational', label: '6. Educational Videos', defaultEngine: 'explainer-2d', defaultStyle: 'explainer' },
  { id: 'explainer', label: '7. Explainer Videos', defaultEngine: 'explainer-2d', defaultStyle: 'explainer' },
  { id: 'storytelling', label: '8. Storytelling & Short Films', defaultEngine: 'cartoon-2d', defaultStyle: '2d-cartoon' },
  { id: 'kids-stories', label: "9. Kids' Stories & Nursery Stories", defaultEngine: 'cartoon-2d', defaultStyle: '2d-cartoon' },
  { id: 'talking-avatar', label: '10. Talking Characters & Avatars', defaultEngine: 'talking-avatar', defaultStyle: 'talking-avatar' },
  { id: 'promotional', label: '11. Promotional & Advertisement Videos', defaultEngine: 'explainer-2d', defaultStyle: 'explainer' },
  { id: 'motion-graphics', label: '12. Motion Graphics', defaultEngine: 'explainer-2d', defaultStyle: 'motion-graphics' },
  { id: 'cinematic', label: '13. Cinematic Videos', defaultEngine: 'realistic-ai', defaultStyle: 'cinematic' },
  { id: 'presentation', label: '14. Presentation & Infographic Videos', defaultEngine: 'explainer-2d', defaultStyle: 'explainer' },
  { id: 'image-to-video', label: '15. Image-to-Video Animation', defaultEngine: 'image-to-video', defaultStyle: 'cinematic' },
  { id: 'text-to-video', label: '16. Text-to-Video Generation', defaultEngine: 'cartoon-2d', defaultStyle: '2d-cartoon' },
  { id: 'music-visualization', label: '17. Music & Audio Visualizations', defaultEngine: 'explainer-2d', defaultStyle: 'motion-graphics' },
];

/** Species rigs the renderers actually implement (mirrors CharacterAppearance.species in the worker). */
export const SPECIES_RIGS = [
  { id: 'human', label: 'Human' },
  { id: 'cat', label: 'Cat' },
  { id: 'dog', label: 'Dog' },
  { id: 'fox', label: 'Fox' },
  { id: 'bird', label: 'Songbird' },
  { id: 'owl', label: 'Owl' },
  { id: 'rabbit', label: 'Rabbit' },
  { id: 'bear', label: 'Bear' },
  { id: 'lion', label: 'Lion' },
  { id: 'monkey', label: 'Monkey' },
  { id: 'elephant', label: 'Elephant' },
  { id: 'penguin', label: 'Penguin' },
  { id: 'frog', label: 'Frog' },
  { id: 'fish', label: 'Fish' },
  { id: 'dragon', label: 'Dragon' },
  { id: 'dinosaur', label: 'Dinosaur' },
  { id: 'unicorn', label: 'Unicorn' },
  { id: 'insect', label: 'Insect' },
  { id: 'robot', label: 'Robot' },
  { id: 'sun', label: 'Sun' },
  { id: 'moon', label: 'Moon' },
  { id: 'star', label: 'Star' },
  { id: 'cloud', label: 'Cloud' },
  { id: 'tree', label: 'Tree' },
  { id: 'vehicle', label: 'Vehicle' },
  { id: 'food', label: 'Food' },
  { id: 'object', label: 'Object' },
];

export const ACCESSORIES = [
  { id: 'none', label: 'None' },
  { id: 'glasses', label: 'Glasses' },
  { id: 'hat', label: 'Cap / Hat' },
  { id: 'scarf', label: 'Cozy Scarf' },
  { id: 'backpack', label: 'Adventure Backpack' },
  { id: 'bowtie', label: 'Bowtie' },
  { id: 'crown', label: 'Crown' },
  { id: 'headphones', label: 'Headphones' },
  { id: 'cape', label: 'Cape' },
  { id: 'helmet', label: 'Helmet' },
  { id: 'badge', label: 'Badge' },
  { id: 'wings', label: 'Wings' },
];

export const VISUAL_STYLES = [
  { id: '2d-cartoon', label: '2D Cartoon Skeletal Rig' },
  { id: 'anime', label: 'Anime Cel-Shaded' },
  { id: '3d-stylized', label: '3D Stylized (Perspective Mesh)' },
  { id: '3d-realistic', label: '3D Realistic (PBR Lighting)' },
  { id: 'realistic', label: 'Photorealistic Cinematic' },
  { id: 'cinematic', label: 'Cinematic 2.5D Parallax' },
  { id: 'explainer', label: 'Clean Motion Infographic' },
  { id: 'motion-graphics', label: 'Motion Graphics' },
  { id: 'talking-avatar', label: 'Talking Avatar / Presenter' },
];
