import type { AIProviderAdapter, ProviderCapability, ProviderStatus } from './types.js';
import {
  EdgeTtsProvider,
  FishAudioProvider,
  GeminiProvider,
  GroqProvider,
  LocalWhisperProvider,
  PiperTtsProvider,
  VoiceStudioProvider,
  VoxCpm2Provider,
} from './adapters.js';

export class ProviderRegistry {
  private providers = new Map<string, AIProviderAdapter>();

  constructor() {
    this.register(new LocalWhisperProvider());
    this.register(new GroqProvider());
    this.register(new GeminiProvider());
    this.register(new EdgeTtsProvider());
    this.register(new PiperTtsProvider());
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

  /** Preferred provider first, followed by other configured providers implementing the capability. */
  getAvailableProviders(capability: ProviderCapability, preferredId?: string): AIProviderAdapter[] {
    const candidates = Array.from(this.providers.values()).filter(
      (provider) => provider.capabilities.includes(capability) &&
        typeof (capability === 'text' ? provider.generateText
          : capability === 'vision' ? (provider.analyzeImage || provider.analyzeImages)
          : capability === 'transcription' ? provider.transcribe
          : provider.generateSpeech) === 'function' &&
        provider.getStatus().available
    );
    return candidates.sort((a, b) => {
      if (a.id === preferredId) return -1;
      if (b.id === preferredId) return 1;
      return 0;
    });
  }

  /**
   * Strict provider resolution: if a specific providerId is requested, it MUST exist,
   * support the requested capability, and be available. Never silently substitutes another provider.
   */
  requireProvider(capability: ProviderCapability, providerId: string): AIProviderAdapter {
    if (providerId === 'auto') {
      for (const adapter of this.providers.values()) {
        if (adapter.capabilities.includes(capability) && adapter.getStatus().available) {
          return adapter;
        }
      }
      throw new Error(
        `No available AI provider supports "${capability}". Configure a real provider in .env.`
      );
    }

    const adapter = this.providers.get(providerId);
    if (!adapter) {
      throw new Error(`Unknown provider "${providerId}".`);
    }
    if (!adapter.capabilities.includes(capability)) {
      throw new Error(`Provider "${providerId}" does not support capability "${capability}".`);
    }
    if (!adapter.getStatus().available) {
      throw new Error(
        `Provider "${providerId}" is not available: ${adapter.getStatus().reason || 'Not configured'}`
      );
    }
    return adapter;
  }
}

export const defaultProviderRegistry = new ProviderRegistry();
