import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { probeAudioDuration } from '@mrs/media-engine';
import type { TranscriptSegment } from '@mrs/shared';
import type {
  AIProviderAdapter,
  ProviderStatus,
  SpeechGenerationRequest,
  SpeechGenerationResult,
  TextGenerationRequest,
  TranscriptionRequest,
  VisionAnalysisRequest,
  VisionBatchAnalysisRequest,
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
  capabilities: AIProviderAdapter['capabilities'] = ['text', 'vision'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.GEMINI_API_KEY?.trim());
    return {
      id: this.id,
      name: this.name,
      configured,
      available: configured,
      connectionState: configured ? 'configured_unverified' : 'unconfigured',
      capabilities: [...this.capabilities],
      models: {
        text: process.env.GEMINI_TEXT_MODEL || 'gemini-2.5-flash',
        vision: process.env.GEMINI_VISION_MODEL || process.env.GEMINI_TEXT_MODEL || 'gemini-2.5-flash',
        stt: process.env.GEMINI_STT_MODEL || 'gemini-2.5-flash',
      },
      reason: configured ? 'API key configured (run connection test to verify)' : 'Set GEMINI_API_KEY in .env',
      freeTier: true,
    };
  }

  async testConnection(): Promise<{ ok: boolean; details: string }> {
    const apiKey = process.env.GEMINI_API_KEY?.trim();
    if (!apiKey) return { ok: false, details: 'GEMINI_API_KEY is not set' };
    try {
      const res = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models?key=${encodeURIComponent(apiKey)}`
      );
      if (!res.ok) return { ok: false, details: `Gemini HTTP ${res.status}` };
      return { ok: true, details: 'Connected to Google Gemini API' };
    } catch (err) {
      return { ok: false, details: err instanceof Error ? err.message : 'Connection failed' };
    }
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
      throw new Error(`Gemini text generation failed (HTTP ${res.status})`);
    }
    const data = (await res.json()) as {
      candidates?: Array<{ content?: { parts?: Array<{ text?: string }> } }>;
    };
    const text = data.candidates?.[0]?.content?.parts?.[0]?.text ?? '';
    if (!text.trim()) throw new Error('Gemini returned an empty response');
    return text;
  }

  async analyzeImage(req: VisionAnalysisRequest): Promise<string> {
    const apiKey = process.env.GEMINI_API_KEY?.trim();
    if (!apiKey) throw new Error('GEMINI_API_KEY is not configured');

    const model = process.env.GEMINI_VISION_MODEL || process.env.GEMINI_TEXT_MODEL || 'gemini-2.5-flash';
    const imageBase64 = fs.readFileSync(req.imagePath).toString('base64');
    const mimeType = /\.png$/i.test(req.imagePath) ? 'image/png' : 'image/jpeg';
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
              { inlineData: { mimeType, data: imageBase64 } },
            ],
          },
        ],
        generationConfig: { responseMimeType: 'application/json', temperature: 0.2 },
      }),
    });

    if (!res.ok) throw new Error(`Gemini vision analysis failed (HTTP ${res.status})`);
    const data = (await res.json()) as {
      candidates?: Array<{ content?: { parts?: Array<{ text?: string }> } }>;
    };
    const text = data.candidates?.[0]?.content?.parts?.[0]?.text ?? '';
    if (!text.trim()) throw new Error('Gemini vision returned empty JSON');
    return text;
  }
}

export class GroqProvider implements AIProviderAdapter {
  id = 'groq';
  name = 'Groq';
  capabilities: AIProviderAdapter['capabilities'] = ['text', 'vision', 'transcription'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.GROQ_API_KEY?.trim());
    return {
      id: this.id,
      name: this.name,
      configured,
      available: configured,
      connectionState: configured ? 'configured_unverified' : 'unconfigured',
      capabilities: [...this.capabilities],
      models: {
        text: process.env.GROQ_TEXT_MODEL || 'llama-3.3-70b-versatile',
        vision: process.env.GROQ_VISION_MODEL || 'qwen/qwen3.8-27b',
        stt: process.env.GROQ_STT_MODEL || 'whisper-large-v3-turbo',
      },
      reason: configured ? 'API key configured (run connection test to verify)' : 'Set GROQ_API_KEY in .env',
      freeTier: true,
    };
  }

  async testConnection(): Promise<{ ok: boolean; details: string }> {
    const apiKey = process.env.GROQ_API_KEY?.trim();
    if (!apiKey) return { ok: false, details: 'GROQ_API_KEY is not set' };
    try {
      const res = await fetch('https://api.groq.com/openai/v1/models', {
        headers: { Authorization: `Bearer ${apiKey}` },
      });
      if (!res.ok) return { ok: false, details: `Groq HTTP ${res.status}` };
      return { ok: true, details: 'Connected to Groq API' };
    } catch (err) {
      return { ok: false, details: err instanceof Error ? err.message : 'Connection failed' };
    }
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

    if (!res.ok) throw new Error(`Groq text generation failed (HTTP ${res.status})`);
    const data = (await res.json()) as {
      choices?: Array<{ message?: { content?: string } }>;
    };
    const text = data.choices?.[0]?.message?.content ?? '';
    if (!text.trim()) throw new Error('Groq returned an empty response');
    return text;
  }

  async analyzeImages(req: VisionBatchAnalysisRequest): Promise<string> {
    const apiKey = process.env.GROQ_API_KEY?.trim();
    if (!apiKey) throw new Error('GROQ_API_KEY is not configured');
    if (req.images.length === 0 || req.images.length > 3) {
      throw new Error('Groq vision batch must contain between 1 and 3 images.');
    }
    const model = process.env.GROQ_VISION_MODEL || 'qwen/qwen3.8-27b';
    const content: Array<Record<string, unknown>> = [{ type: 'text', text: req.prompt }];
    for (const item of req.images) {
      if (!fs.existsSync(item.imagePath)) throw new Error(`Vision image not found: ${item.imagePath}`);
      const imageBase64 = fs.readFileSync(item.imagePath).toString('base64');
      const mimeType = /\.png$/i.test(item.imagePath) ? 'image/png' : 'image/jpeg';
      content.push({
        type: 'image_url',
        image_url: { url: `data:${mimeType};base64,${imageBase64}` },
      });
    }
    const res = await fetch('https://api.groq.com/openai/v1/chat/completions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${apiKey}` },
      body: JSON.stringify({
        model,
        messages: [{ role: 'user', content }],
        temperature: 0.2,
        max_tokens: 2500,
        response_format: { type: 'json_object' },
      }),
    });
    if (!res.ok) {
      const detail = (await res.text()).slice(0, 500);
      throw new Error(`Groq batched vision failed (HTTP ${res.status}): ${detail}`);
    }
    const data = (await res.json()) as { choices?: Array<{ message?: { content?: string } }> };
    const text = data.choices?.[0]?.message?.content ?? '';
    if (!text.trim()) throw new Error('Groq batched vision returned an empty response');
    return text;
  }

  async analyzeImage(req: VisionAnalysisRequest): Promise<string> {
    const apiKey = process.env.GROQ_API_KEY?.trim();
    if (!apiKey) throw new Error('GROQ_API_KEY is not configured');
    if (!fs.existsSync(req.imagePath)) throw new Error(`Vision image not found: ${req.imagePath}`);

    const model = process.env.GROQ_VISION_MODEL || 'qwen/qwen3.8-27b';
    const imageBase64 = fs.readFileSync(req.imagePath).toString('base64');
    const mimeType = /\.png$/i.test(req.imagePath) ? 'image/png' : 'image/jpeg';
    const res = await fetch('https://api.groq.com/openai/v1/chat/completions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${apiKey}` },
      body: JSON.stringify({
        model,
        messages: [{
          role: 'user',
          content: [
            { type: 'text', text: req.prompt },
            { type: 'image_url', image_url: { url: `data:${mimeType};base64,${imageBase64}` } },
          ],
        }],
        temperature: 0.2,
        max_tokens: 1200,
        response_format: { type: 'json_object' },
      }),
    });
    if (!res.ok) {
      const detail = (await res.text()).slice(0, 500);
      throw new Error(`Groq vision failed (HTTP ${res.status}): ${detail}`);
    }
    const data = (await res.json()) as { choices?: Array<{ message?: { content?: string } }> };
    const text = data.choices?.[0]?.message?.content ?? '';
    if (!text.trim()) throw new Error('Groq vision returned an empty response');
    return text;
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

    if (!res.ok) throw new Error(`Groq transcription failed (HTTP ${res.status})`);
    const data = (await res.json()) as {
      segments?: Array<{ start: number; end: number; text: string }>;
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
    throw new Error('Groq transcription returned no timestamped segments');
  }
}

let fasterWhisperAvailable: boolean | null = null;

function hasFasterWhisper(): boolean {
  if (fasterWhisperAvailable !== null) return fasterWhisperAvailable;
  try {
    execFileSync(process.env.PYTHON_PATH || 'python', ['-c', 'import faster_whisper'], {
      stdio: 'ignore',
      timeout: 8000,
    });
    fasterWhisperAvailable = true;
  } catch {
    fasterWhisperAvailable = false;
  }
  return fasterWhisperAvailable;
}

export class LocalWhisperProvider implements AIProviderAdapter {
  id = 'whisper';
  name = 'Local Whisper CLI';
  capabilities: AIProviderAdapter['capabilities'] = ['transcription'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const installed = hasFasterWhisper() || hasCli('whisper');
    return {
      id: this.id,
      name: this.name,
      configured: installed,
      available: installed,
      connectionState: installed ? 'connected' : 'unconfigured',
      capabilities: [...this.capabilities],
      models: {
        model: process.env.WHISPER_MODEL || 'base',
        compute: process.env.WHISPER_COMPUTE || 'int8',
      },
      reason: installed ? 'Local transcription engine detected' : 'Install faster-whisper (recommended) or openai-whisper CLI',
      freeTier: true,
    };
  }

  async testConnection(): Promise<{ ok: boolean; details: string }> {
    const fast = hasFasterWhisper();
    const cli = hasCli('whisper');
    return { ok: fast || cli, details: fast ? 'faster-whisper Python package is available' : cli ? 'OpenAI Whisper CLI is available (slower fallback)' : 'Install faster-whisper or openai-whisper to enable local transcription' };
  }

  async transcribe(req: TranscriptionRequest): Promise<TranscriptSegment[]> {
    if (!hasFasterWhisper() && !hasCli('whisper')) {
      throw new Error('Local Whisper is unavailable. Install faster-whisper (recommended) or openai-whisper.');
    }
    if (!fs.existsSync(req.mediaPath)) throw new Error(`Media file not found: ${req.mediaPath}`);

    const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mrs-whisper-'));
    try {
      const model = process.env.WHISPER_MODEL || 'base';
      const jsonPath = path.join(outputDir, 'transcript.json');
      if (hasFasterWhisper()) {
        const scriptPath = process.env.FASTER_WHISPER_SCRIPT || path.resolve(process.cwd(), 'scripts', 'faster_whisper_transcribe.py');
        if (!fs.existsSync(scriptPath)) throw new Error(`Faster-Whisper runner not found: ${scriptPath}`);
        const args = [scriptPath, req.mediaPath, jsonPath, model, process.env.WHISPER_COMPUTE || 'int8', req.language || 'auto'];
        execFileSync(process.env.PYTHON_PATH || 'python', args, { timeout: 60 * 60 * 1000, stdio: 'pipe', maxBuffer: 16 * 1024 * 1024 });
      } else {
        const args = [req.mediaPath, '--model', model, '--output_format', 'json', '--output_dir', outputDir, '--task', 'transcribe'];
        if (req.language && req.language !== 'auto') args.push('--language', req.language);
        execFileSync('whisper', args, { timeout: 60 * 60 * 1000, stdio: 'pipe', maxBuffer: 16 * 1024 * 1024 });
        const whisperJson = path.join(outputDir, `${path.parse(req.mediaPath).name}.json`);
        if (fs.existsSync(whisperJson)) fs.copyFileSync(whisperJson, jsonPath);
      }
      if (!fs.existsSync(jsonPath)) throw new Error('Whisper completed but did not produce its JSON transcript.');
      const parsed = JSON.parse(fs.readFileSync(jsonPath, 'utf8')) as {
        segments?: Array<{ start: number; end: number; text: string }>;
      };
      const segments = (parsed.segments ?? [])
        .filter((segment) => Number.isFinite(segment.start) && Number.isFinite(segment.end) && segment.text?.trim())
        .map((segment, index) => ({
          id: `seg-${index + 1}`,
          startSec: Number(segment.start.toFixed(3)),
          endSec: Number(segment.end.toFixed(3)),
          text: segment.text.trim(),
        }));
      if (segments.length === 0) throw new Error('Whisper returned no timestamped transcript segments.');
      return segments;
    } finally {
      fs.rmSync(outputDir, { recursive: true, force: true });
    }
  }
}

export class EdgeTtsProvider implements AIProviderAdapter {
  id = 'edge-tts';
  name = 'Edge TTS';
  capabilities: AIProviderAdapter['capabilities'] = ['speech', 'speech_preview'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const installed = hasCli('edge-tts');
    return {
      id: this.id,
      name: this.name,
      configured: installed,
      available: installed,
      connectionState: installed ? 'connected' : 'unconfigured',
      capabilities: [...this.capabilities],
      models: { defaultVoice: process.env.EDGE_TTS_DEFAULT_VOICE || 'en-US-AndrewNeural' },
      reason: installed
        ? 'edge-tts CLI detected'
        : 'Install edge-tts (pip install edge-tts) to enable real neural speech generation',
      freeTier: true,
    };
  }

  async testConnection(): Promise<{ ok: boolean; details: string }> {
    const ok = hasCli('edge-tts');
    return { ok, details: ok ? 'edge-tts CLI is available' : 'edge-tts CLI not found on PATH' };
  }

  async generateSpeech(req: SpeechGenerationRequest): Promise<SpeechGenerationResult> {
    if (!hasCli('edge-tts')) {
      throw new Error(
        'Edge TTS is not installed on this system. Install it with `pip install edge-tts` or configure another real TTS provider.'
      );
    }

    fs.mkdirSync(path.dirname(req.outputPath), { recursive: true });
    const ratePct = req.rate ? `${req.rate >= 1 ? '+' : ''}${Math.round((req.rate - 1) * 100)}%` : '+0%';

    execFileSync(
      'edge-tts',
      ['--voice', req.voicePreset, '--rate', ratePct, '--text', req.text, '--write-media', req.outputPath],
      { timeout: 90_000, stdio: 'pipe' }
    );

    if (!fs.existsSync(req.outputPath) || fs.statSync(req.outputPath).size === 0) {
      throw new Error(`Edge TTS produced no audio output at ${req.outputPath}`);
    }

    const durationSec = await probeAudioDuration(req.outputPath);
    return {
      outputPath: req.outputPath,
      durationSec,
      providerId: this.id,
      voicePreset: req.voicePreset,
    };
  }
}

export class PiperTtsProvider implements AIProviderAdapter {
  id = 'piper';
  name = 'Piper (Local Offline TTS)';
  capabilities: AIProviderAdapter['capabilities'] = ['speech', 'speech_preview'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const installed = hasCli('piper');
    const modelPath = process.env.PIPER_MODEL_PATH?.trim();
    const configured = installed && Boolean(modelPath && fs.existsSync(modelPath));
    return {
      id: this.id,
      name: this.name,
      configured,
      available: configured,
      connectionState: configured ? 'connected' : 'unconfigured',
      capabilities: [...this.capabilities],
      models: { model: modelPath || 'not configured' },
      reason: !installed ? 'Install Piper TTS CLI (pip install piper-tts)' : !configured ? 'Set PIPER_MODEL_PATH to a downloaded Hindi or other Piper ONNX voice model' : 'Local Piper voice model is ready',
      freeTier: true,
    };
  }

  async testConnection(): Promise<{ ok: boolean; details: string }> {
    const status = this.getStatus();
    return { ok: status.available, details: status.reason || 'Piper status unavailable' };
  }

  async generateSpeech(req: SpeechGenerationRequest): Promise<SpeechGenerationResult> {
    const modelPath = req.voicePreset && fs.existsSync(req.voicePreset)
      ? req.voicePreset
      : process.env.PIPER_MODEL_PATH?.trim();
    if (!hasCli('piper')) throw new Error('Piper CLI is not installed. Install it with: python -m pip install piper-tts');
    if (!modelPath || !fs.existsSync(modelPath)) throw new Error('PIPER_MODEL_PATH must point to a downloaded Piper .onnx voice model.');
    fs.mkdirSync(path.dirname(req.outputPath), { recursive: true });
    const outputPath = req.outputPath.replace(/\\.(mp3|m4a)$/i, '.wav');
    execFileSync('piper', ['--model', modelPath, '--output_file', outputPath], {
      input: req.text,
      encoding: 'utf8',
      timeout: 180_000,
      stdio: ['pipe', 'pipe', 'pipe'],
    });
    if (!fs.existsSync(outputPath) || fs.statSync(outputPath).size === 0) {
      throw new Error('Piper did not produce a non-empty WAV file.');
    }
    const durationSec = await probeAudioDuration(outputPath);
    return { outputPath, durationSec, providerId: this.id, voicePreset: modelPath };
  }
}

export class VoiceStudioProvider implements AIProviderAdapter {
  id = 'voicestudio';
  name = 'VoiceStudio';
  capabilities: AIProviderAdapter['capabilities'] = ['speech', 'speech_preview'];
  freeTier = false;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.VOICESTUDIO_API_URL?.trim());
    return {
      id: this.id,
      name: this.name,
      configured,
      available: configured,
      connectionState: configured ? 'configured_unverified' : 'unconfigured',
      capabilities: [...this.capabilities],
      models: {},
      reason: configured ? 'Endpoint configured (run connection test)' : 'Set VOICESTUDIO_API_URL in .env',
      freeTier: false,
    };
  }

  async testConnection(): Promise<{ ok: boolean; details: string }> {
    const url = process.env.VOICESTUDIO_API_URL?.trim();
    if (!url) return { ok: false, details: 'VOICESTUDIO_API_URL is not set' };
    try {
      const res = await fetch(url, { method: 'GET' });
      return { ok: res.ok, details: `VoiceStudio HTTP ${res.status}` };
    } catch (err) {
      return { ok: false, details: err instanceof Error ? err.message : 'Unreachable' };
    }
  }

  async generateSpeech(req: SpeechGenerationRequest): Promise<SpeechGenerationResult> {
    const url = process.env.VOICESTUDIO_API_URL?.trim();
    if (!url) throw new Error('VOICESTUDIO_API_URL is not configured');

    fs.mkdirSync(path.dirname(req.outputPath), { recursive: true });
    const res = await fetch(`${url.replace(/\/$/, '')}/tts`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(process.env.VOICESTUDIO_API_KEY
          ? { Authorization: `Bearer ${process.env.VOICESTUDIO_API_KEY}` }
          : {}),
      },
      body: JSON.stringify({ text: req.text, voice: req.voicePreset, language: req.language }),
    });
    if (!res.ok) throw new Error(`VoiceStudio TTS failed (HTTP ${res.status})`);
    const buf = Buffer.from(await res.arrayBuffer());
    fs.writeFileSync(req.outputPath, buf);
    const durationSec = await probeAudioDuration(req.outputPath);
    return { outputPath: req.outputPath, durationSec, providerId: this.id, voicePreset: req.voicePreset };
  }
}

export class FishAudioProvider implements AIProviderAdapter {
  id = 'fish-audio';
  name = 'Fish Audio';
  capabilities: AIProviderAdapter['capabilities'] = ['speech', 'speech_preview'];
  freeTier = false;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.FISH_AUDIO_API_KEY?.trim());
    return {
      id: this.id,
      name: this.name,
      configured,
      available: configured,
      connectionState: configured ? 'configured_unverified' : 'unconfigured',
      capabilities: [...this.capabilities],
      models: {},
      reason: configured ? 'API key configured (run connection test)' : 'Set FISH_AUDIO_API_KEY in .env',
      freeTier: false,
    };
  }

  async testConnection(): Promise<{ ok: boolean; details: string }> {
    const key = process.env.FISH_AUDIO_API_KEY?.trim();
    if (!key) return { ok: false, details: 'FISH_AUDIO_API_KEY is not set' };
    try {
      const res = await fetch('https://api.fish.audio/v1/models', {
        headers: { Authorization: `Bearer ${key}` },
      });
      return { ok: res.ok, details: `Fish Audio HTTP ${res.status}` };
    } catch (err) {
      return { ok: false, details: err instanceof Error ? err.message : 'Unreachable' };
    }
  }

  async generateSpeech(req: SpeechGenerationRequest): Promise<SpeechGenerationResult> {
    const key = process.env.FISH_AUDIO_API_KEY?.trim();
    if (!key) throw new Error('FISH_AUDIO_API_KEY is not configured');

    fs.mkdirSync(path.dirname(req.outputPath), { recursive: true });
    const res = await fetch('https://api.fish.audio/v1/tts', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${key}`,
      },
      body: JSON.stringify({ text: req.text, reference_id: req.voicePreset, format: 'mp3' }),
    });
    if (!res.ok) throw new Error(`Fish Audio TTS failed (HTTP ${res.status})`);
    const buf = Buffer.from(await res.arrayBuffer());
    fs.writeFileSync(req.outputPath, buf);
    const durationSec = await probeAudioDuration(req.outputPath);
    return { outputPath: req.outputPath, durationSec, providerId: this.id, voicePreset: req.voicePreset };
  }
}

export class VoxCpm2Provider implements AIProviderAdapter {
  id = 'voxcpm2';
  name = 'VoxCPM2';
  capabilities: AIProviderAdapter['capabilities'] = ['speech', 'speech_preview'];
  freeTier = true;

  getStatus(): ProviderStatus {
    const configured = Boolean(process.env.VOXCPM2_API_URL?.trim());
    return {
      id: this.id,
      name: this.name,
      configured,
      available: configured,
      connectionState: configured ? 'configured_unverified' : 'unconfigured',
      capabilities: [...this.capabilities],
      models: { minTempo: process.env.VOXCPM2_MIN_TEMPO || '0.90' },
      reason: configured ? 'Endpoint configured (run connection test)' : 'Set VOXCPM2_API_URL in .env',
      freeTier: true,
    };
  }

  async testConnection(): Promise<{ ok: boolean; details: string }> {
    const url = process.env.VOXCPM2_API_URL?.trim();
    if (!url) return { ok: false, details: 'VOXCPM2_API_URL is not set' };
    try {
      const res = await fetch(url, { method: 'GET' });
      return { ok: res.ok, details: `VoxCPM2 HTTP ${res.status}` };
    } catch (err) {
      return { ok: false, details: err instanceof Error ? err.message : 'Unreachable' };
    }
  }

  async generateSpeech(req: SpeechGenerationRequest): Promise<SpeechGenerationResult> {
    const url = process.env.VOXCPM2_API_URL?.trim();
    if (!url) throw new Error('VOXCPM2_API_URL is not configured');

    fs.mkdirSync(path.dirname(req.outputPath), { recursive: true });
    const res = await fetch(`${url.replace(/\/$/, '')}/synthesize`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: req.text, voice: req.voicePreset, language: req.language }),
    });
    if (!res.ok) throw new Error(`VoxCPM2 TTS failed (HTTP ${res.status})`);
    const buf = Buffer.from(await res.arrayBuffer());
    fs.writeFileSync(req.outputPath, buf);
    const durationSec = await probeAudioDuration(req.outputPath);
    return { outputPath: req.outputPath, durationSec, providerId: this.id, voicePreset: req.voicePreset };
  }
}
