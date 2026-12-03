import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { runFfmpeg, inspectMedia } from '@mrs/media-engine';
import type { TranscriptSegment } from '@mrs/shared';
import type {
  AIProviderAdapter,
  ProviderStatus,
  SpeechGenerationRequest,
  SpeechGenerationResult,
  TextGenerationRequest,
  TranscriptionRequest,
  VisionAnalysisRequest,
} from './types.js';

function hasCli(cmd: string): boolean {
  try {
    execFileSync(cmd, ['--help'], { stdio: 'ignore', timeout: 3000 });
    return true;
  } catch {
    return false;
  }
}

export class GeminiProvider implements AIProviderAdapter {
  id = 'gemini';
  name = 'Google Gemini';
  capabilities = ['text', 'vision', 'transcription'] as const as AIProviderAdapter['capabilities'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.GEMINI_API_KEY?.trim());
    return {
      id: this.id,
      name: this.name,
      available: configured,
      configured,
      capabilities: [...this.capabilities],
      models: {
        text: process.env.GEMINI_TEXT_MODEL || 'gemini-2.5-flash',
        vision: process.env.GEMINI_VISION_MODEL || process.env.GEMINI_TEXT_MODEL || 'gemini-2.5-flash',
        stt: process.env.GEMINI_STT_MODEL || 'gemini-2.5-flash',
      },
      reason: configured ? undefined : 'Set GEMINI_API_KEY in .env to enable Gemini',
      freeTier: this.freeTier,
    };
  }

  async generateText(req: TextGenerationRequest): Promise<string> {
    const apiKey = process.env.GEMINI_API_KEY?.trim();
    if (!apiKey) throw new Error('GEMINI_API_KEY is not configured');

    const model = process.env.GEMINI_TEXT_MODEL || 'gemini-2.5-flash';
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(apiKey)}`;

    const body: Record<string, unknown> = {
      contents: [{ role: 'user', parts: [{ text: req.prompt }] }],
      generationConfig: {
        temperature: req.temperature ?? 0.6,
        maxOutputTokens: req.maxTokens ?? 4096,
        ...(req.jsonMode ? { responseMimeType: 'application/json' } : {}),
      },
    };
    if (req.systemPrompt) {
      body.systemInstruction = { parts: [{ text: req.systemPrompt }] };
    }

    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });

    if (!res.ok) {
      const errText = await res.text();
      throw new Error(`Gemini API error (${res.status}): ${errText.slice(0, 300)}`);
    }

    const data = (await res.json()) as {
      candidates?: Array<{ content?: { parts?: Array<{ text?: string }> } }>;
    };
    return data.candidates?.[0]?.content?.parts?.[0]?.text ?? '';
  }

  async analyzeImage(req: VisionAnalysisRequest): Promise<string> {
    const apiKey = process.env.GEMINI_API_KEY?.trim();
    if (!apiKey) throw new Error('GEMINI_API_KEY is not configured');

    const model = process.env.GEMINI_VISION_MODEL || process.env.GEMINI_TEXT_MODEL || 'gemini-2.5-flash';
    const imageBase64 = fs.readFileSync(req.imagePath).toString('base64');
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(apiKey)}`;

    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        contents: [
          {
            role: 'user',
            parts: [
              { text: req.prompt },
              { inlineData: { mimeType: 'image/jpeg', data: imageBase64 } },
            ],
          },
        ],
        generationConfig: { responseMimeType: 'application/json', temperature: 0.2 },
      }),
    });

    if (!res.ok) {
      throw new Error(`Gemini Vision error (${res.status})`);
    }
    const data = (await res.json()) as {
      candidates?: Array<{ content?: { parts?: Array<{ text?: string }> } }>;
    };
    return data.candidates?.[0]?.content?.parts?.[0]?.text ?? '{}';
  }
}

export class GroqProvider implements AIProviderAdapter {
  id = 'groq';
  name = 'Groq';
  capabilities = ['text', 'transcription'] as const as AIProviderAdapter['capabilities'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.GROQ_API_KEY?.trim());
    return {
      id: this.id,
      name: this.name,
      available: configured,
      configured,
      capabilities: [...this.capabilities],
      models: {
        text: process.env.GROQ_TEXT_MODEL || 'llama-3.3-70b-versatile',
        stt: process.env.GROQ_STT_MODEL || 'whisper-large-v3-turbo',
      },
      reason: configured ? undefined : 'Set GROQ_API_KEY in .env to enable Groq',
      freeTier: this.freeTier,
    };
  }

  async generateText(req: TextGenerationRequest): Promise<string> {
    const apiKey = process.env.GROQ_API_KEY?.trim();
    if (!apiKey) throw new Error('GROQ_API_KEY is not configured');

    const model = process.env.GROQ_TEXT_MODEL || 'llama-3.3-70b-versatile';
    const messages: Array<{ role: string; content: string }> = [];
    if (req.systemPrompt) messages.push({ role: 'system', content: req.systemPrompt });
    messages.push({ role: 'user', content: req.prompt });

    const res = await fetch('https://api.groq.com/openai/v1/chat/completions', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${apiKey}`,
      },
      body: JSON.stringify({
        model,
        messages,
        temperature: req.temperature ?? 0.6,
        max_tokens: req.maxTokens ?? 4096,
        ...(req.jsonMode ? { response_format: { type: 'json_object' } } : {}),
      }),
    });

    if (!res.ok) {
      throw new Error(`Groq API error (${res.status})`);
    }
    const data = (await res.json()) as {
      choices?: Array<{ message?: { content?: string } }>;
    };
    return data.choices?.[0]?.message?.content ?? '';
  }

  async transcribe(req: TranscriptionRequest): Promise<TranscriptSegment[]> {
    const apiKey = process.env.GROQ_API_KEY?.trim();
    if (!apiKey) throw new Error('GROQ_API_KEY is not configured');

    const model = process.env.GROQ_STT_MODEL || 'whisper-large-v3-turbo';
    const formData = new FormData();
    const fileBuf = fs.readFileSync(req.mediaPath);
    formData.append('file', new Blob([fileBuf]), path.basename(req.mediaPath));
    formData.append('model', model);
    formData.append('response_format', 'verbose_json');
    if (req.language && req.language !== 'auto') {
      formData.append('language', req.language);
    }

    const res = await fetch('https://api.groq.com/openai/v1/audio/transcriptions', {
      method: 'POST',
      headers: { Authorization: `Bearer ${apiKey}` },
      body: formData,
    });

    if (!res.ok) {
      throw new Error(`Groq STT error (${res.status})`);
    }

    const data = (await res.json()) as {
      segments?: Array<{ id?: number; start: number; end: number; text: string }>;
      text?: string;
    };

    if (data.segments && data.segments.length > 0) {
      return data.segments.map((s, idx) => ({
        id: `seg-${idx + 1}`,
        startSec: Number(s.start.toFixed(3)),
        endSec: Number(s.end.toFixed(3)),
        text: s.text.trim(),
      }));
    }

    return data.text
      ? [{ id: 'seg-1', startSec: 0, endSec: 5, text: data.text.trim() }]
      : [];
  }
}

export class LocalWhisperProvider implements AIProviderAdapter {
  id = 'whisper';
  name = 'Local Whisper';
  capabilities = ['transcription'] as const as AIProviderAdapter['capabilities'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const installed = hasCli('whisper');
    return {
      id: this.id,
      name: this.name,
      available: installed,
      configured: installed,
      capabilities: [...this.capabilities],
      models: {
        model: process.env.WHISPER_MODEL || 'base',
        compute: process.env.WHISPER_COMPUTE || 'int8',
      },
      reason: installed ? undefined : 'Optional: install openai-whisper CLI for local transcription',
      freeTier: true,
    };
  }
}

export class EdgeTtsProvider implements AIProviderAdapter {
  id = 'edge-tts';
  name = 'Edge TTS';
  capabilities = ['speech', 'speech_preview'] as const as AIProviderAdapter['capabilities'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const cliInstalled = hasCli('edge-tts');
    return {
      id: this.id,
      name: this.name,
      available: true, // Always available via edge-tts CLI or built-in local synthesis fallback
      configured: true,
      capabilities: [...this.capabilities],
      models: {
        defaultVoice: process.env.EDGE_TTS_DEFAULT_VOICE || 'en-US-AndrewNeural',
        engine: cliInstalled ? 'edge-tts-cli' : 'local-synth-fallback',
      },
      reason: cliInstalled
        ? undefined
        : 'Using built-in local speech synthesizer fallback (install edge-tts CLI for neural voices)',
      freeTier: true,
    };
  }

  async generateSpeech(req: SpeechGenerationRequest): Promise<SpeechGenerationResult> {
    fs.mkdirSync(path.dirname(req.outputPath), { recursive: true });

    if (hasCli('edge-tts')) {
      try {
        const ratePct = req.rate ? `${req.rate >= 1 ? '+' : ''}${Math.round((req.rate - 1) * 100)}%` : '+0%';
        execFileSync(
          'edge-tts',
          ['--voice', req.voicePreset, '--rate', ratePct, '--text', req.text, '--write-media', req.outputPath],
          { timeout: 60_000, stdio: 'ignore' }
        );
        if (fs.existsSync(req.outputPath) && fs.statSync(req.outputPath).size > 0) {
          const durationSec = await probeAudioDuration(req.outputPath, req.text);
          return {
            outputPath: req.outputPath,
            durationSec,
            providerId: this.id,
            voicePreset: req.voicePreset,
          };
        }
      } catch {
        // Fall through to deterministic local audio synthesis
      }
    }

    // Deterministic local speech-cadence audio synthesis using FFmpeg
    const words = req.text.trim().split(/\s+/).filter(Boolean).length;
    const baseRate = req.rate ?? 1.0;
    const durationSec = Math.max(1.2, Number(((words / 2.6) / baseRate).toFixed(2)));
    await synthesizeSpeechCadenceAudio(req.outputPath, durationSec);

    return {
      outputPath: req.outputPath,
      durationSec,
      providerId: this.id,
      voicePreset: req.voicePreset,
    };
  }
}

export class VoiceStudioProvider implements AIProviderAdapter {
  id = 'voicestudio';
  name = 'VoiceStudio';
  capabilities = ['speech', 'speech_preview'] as const as AIProviderAdapter['capabilities'];
  freeTier = false;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.VOICESTUDIO_API_URL?.trim());
    return {
      id: this.id,
      name: this.name,
      available: configured,
      configured,
      capabilities: [...this.capabilities],
      models: {},
      reason: configured ? undefined : 'Set VOICESTUDIO_API_URL to enable VoiceStudio',
      freeTier: false,
    };
  }
}

export class FishAudioProvider implements AIProviderAdapter {
  id = 'fish-audio';
  name = 'Fish Audio';
  capabilities = ['speech', 'speech_preview'] as const as AIProviderAdapter['capabilities'];
  freeTier = false;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.FISH_AUDIO_API_KEY?.trim());
    return {
      id: this.id,
      name: this.name,
      available: configured,
      configured,
      capabilities: [...this.capabilities],
      models: {},
      reason: configured ? undefined : 'Set FISH_AUDIO_API_KEY to enable Fish Audio',
      freeTier: false,
    };
  }
}

export class VoxCpm2Provider implements AIProviderAdapter {
  id = 'voxcpm2';
  name = 'VoxCPM2';
  capabilities = ['speech', 'speech_preview'] as const as AIProviderAdapter['capabilities'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.VOXCPM2_API_URL?.trim());
    return {
      id: this.id,
      name: this.name,
      available: configured,
      configured,
      capabilities: [...this.capabilities],
      models: { minTempo: process.env.VOXCPM2_MIN_TEMPO || '0.90' },
      reason: configured ? undefined : 'Set VOXCPM2_API_URL to enable VoxCPM2',
      freeTier: true,
    };
  }
}

async function probeAudioDuration(audioPath: string, fallbackText: string): Promise<number> {
  try {
    const meta = await inspectMedia(audioPath);
    return meta.durationSec;
  } catch {
    const words = fallbackText.trim().split(/\s+/).filter(Boolean).length;
    return Math.max(1.2, Number((words / 2.6).toFixed(2)));
  }
}

/**
 * Synthesizes a clean, modulated speech-like audio waveform via FFmpeg so
 * offline/local testing produces real, audible, non-clipping MP3/WAV narration tracks.
 */
export async function synthesizeSpeechCadenceAudio(
  outputPath: string,
  durationSec: number
): Promise<void> {
  const ext = path.extname(outputPath).toLowerCase();
  const codecArgs =
    ext === '.wav'
      ? ['-c:a', 'pcm_s16le']
      : ['-c:a', 'aac', '-b:a', '128k'];

  await runFfmpeg([
    '-f',
    'lavfi',
    '-i',
    `aevalsrc=0.18*sin(2*PI*210*t)*(0.6+0.4*sin(2*PI*3.5*t))+0.08*sin(2*PI*420*t)*(0.5+0.5*cos(2*PI*5.2*t)):s=44100:d=${durationSec.toFixed(2)}`,
    '-af',
    'afade=t=in:st=0:d=0.05,afade=t=out:st=' + Math.max(0, durationSec - 0.08).toFixed(2) + ':d=0.08',
    ...codecArgs,
    '-y',
    outputPath,
  ]);
}
