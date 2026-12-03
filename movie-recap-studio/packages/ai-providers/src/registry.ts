import type { AIProviderAdapter, ProviderCapability, ProviderStatus } from './types.js';
import {
  EdgeTtsProvider,
  FishAudioProvider,
  GeminiProvider,
  GroqProvider,
  LocalWhisperProvider,
  VoiceStudioProvider,
  VoxCpm2Provider,
} from './adapters.js';

export class ProviderRegistry {
  private providers = new Map<string, AIProviderAdapter>();

  constructor() {
    this.register(new GeminiProvider());
    this.register(new GroqProvider());
    this.register(new LocalWhisperProvider());
    this.register(new EdgeTtsProvider());
    this.register(new VoiceStudioProvider());
    this.register(new FishAudioProvider());
    this.register(new VoxCpm2Provider());
  }

  register(adapter: AIProviderAdapter): void {
    this.providers.set(adapter.id, adapter);
  }

  get(id: string): AIProviderAdapter | undefined {
    return this.providers.get(id);
  }

  listStatuses(): ProviderStatus[] {
    return Array.from(this.providers.values()).map((p) => p.getStatus());
  }

  findAvailable(capability: ProviderCapability, preferredId?: string): AIProviderAdapter | null {
    if (preferredId) {
      const preferred = this.providers.get(preferredId);
      if (preferred && preferred.capabilities.includes(capability) && preferred.getStatus().available) {
        return preferred;
      }
    }
    for (const adapter of this.providers.values()) {
      if (adapter.capabilities.includes(capability) && adapter.getStatus().available) {
        return adapter;
      }
    }
    return null;
  }
}

export const defaultProviderRegistry = new ProviderRegistry();
