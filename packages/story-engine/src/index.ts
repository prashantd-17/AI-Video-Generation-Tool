import type {
  MediaMetadata,
  NarrationBlock,
  RecapScript,
  SceneSegment,
  StoryMap,
  TranscriptSegment,
  VisualFrameAnalysis,
} from '@mrs/shared';
import { ProviderRegistry } from '@mrs/ai-providers';

async function withProviderFallback<T>(
  registry: ProviderRegistry,
  capability: 'text' | 'vision',
  preferredId: string,
  operation: (provider: NonNullable<ReturnType<ProviderRegistry['get']>>) => Promise<T>
): Promise<T> {
  const candidates = registry.getAvailableProviders(capability, preferredId);
  if (candidates.length === 0) {
    throw new Error(`No configured provider implements the "${capability}" capability.`);
  }
  const failures: string[] = [];
  for (const provider of candidates) {
    try {
      return await operation(provider);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      failures.push(`${provider.id}: ${message}`);
    }
  }
  throw new Error(`All ${capability} providers failed: ${failures.join(' | ')}`);
}

export async function analyzeSceneFrames(
  scenes: SceneSegment[],
  registry: ProviderRegistry,
  visionProviderId = 'gemini'
): Promise<VisualFrameAnalysis[]> {
  const visionProviders = registry.getAvailableProviders('vision', visionProviderId);
  if (visionProviders.length === 0) throw new Error('No configured vision provider is available.');

  const candidates = scenes.filter((s) => !s.isBlackFrame && !s.isDuplicate && s.keyframePath);
  if (candidates.length === 0) {
    throw new Error('No usable keyframes were extracted for visual analysis.');
  }

  const sample = candidates; // Keyframes are sampled across the full source duration by scene detection.
  const analyses: VisualFrameAnalysis[] = [];
  const batchSize = 3;

  for (let offset = 0; offset < sample.length; offset += batchSize) {
    const batch = sample.slice(offset, offset + batchSize);
    const imageMetadata = batch.map((scene) => ({
      imagePath: scene.keyframePath!,
      sceneId: scene.id,
      timestampSec: Number((scene.startSec + scene.durationSec / 2).toFixed(2)),
    }));
    const batchPrompt = [
      'Analyze every supplied movie frame independently. The images are provided in this exact order:',
      ...imageMetadata.map((item, index) => `${index + 1}. sceneId=${item.sceneId}, timestampSec=${item.timestampSec}`),
      'Return strict JSON with an "analyses" array containing exactly one object per image in the same order.',
      'Each object must contain sceneId, characters (string[]), actions (string[]), location (string), objects (string[]), events (string[]), context (string), mood (string), visualQualityScore (0-1), confidence (0-1).',
      'Report only what is visibly supported. Do not merge details across different images.',
    ].join('\n');

    const raw = await withProviderFallback(registry, 'vision', visionProviderId, async (provider) => {
      if (provider.analyzeImages) {
        const response = await provider.analyzeImages({ images: imageMetadata, prompt: batchPrompt });
        const validation = JSON.parse(response) as { analyses?: Array<{ sceneId?: string }> };
        if (!Array.isArray(validation.analyses) || imageMetadata.some((item) => !validation.analyses!.some((entry) => entry.sceneId === item.sceneId))) {
          throw new Error('Provider returned invalid or incomplete batched vision JSON.');
        }
        return response;
      }
      if (!provider.analyzeImage) throw new Error(`Provider "${provider.id}" has no vision method.`);
      const items = [];
      for (const item of imageMetadata) {
        const result = await provider.analyzeImage({
          imagePath: item.imagePath,
          prompt: `Analyze movie frame ${item.sceneId} at ${item.timestampSec}s. Return strict JSON with keys: characters (string[]), actions (string[]), location (string), objects (string[]), events (string[]), context (string), mood (string), visualQualityScore (0-1), confidence (0-1). Report only what is visibly supported.`,
        });
        items.push({ sceneId: item.sceneId, ...JSON.parse(result) });
      }
      return JSON.stringify({ analyses: items });
    });

    const parsedBatch = JSON.parse(raw) as { analyses?: Array<Partial<VisualFrameAnalysis> & { sceneId?: string }> };
    const bySceneId = new Map((parsedBatch.analyses ?? []).map((item) => [item.sceneId, item]));
    for (const item of imageMetadata) {
      const parsed = bySceneId.get(item.sceneId);
      if (!parsed) throw new Error(`Vision provider omitted scene ${item.sceneId} from its batch response.`);
      analyses.push({
        sceneId: item.sceneId,
        timestampSec: item.timestampSec,
        characters: Array.isArray(parsed.characters) ? parsed.characters : [],
        actions: Array.isArray(parsed.actions) ? parsed.actions : [],
        location: parsed.location || 'unknown',
        objects: Array.isArray(parsed.objects) ? parsed.objects : [],
        events: Array.isArray(parsed.events) ? parsed.events : [],
        context: parsed.context || '',
        mood: parsed.mood || 'neutral',
        visualQualityScore: Number(parsed.visualQualityScore ?? 0.5),
        confidence: Number(parsed.confidence ?? 0.5),
      });
    }
  }

  return analyses;
}

export async function buildStoryMap(
  projectTitle: string,
  metadata: MediaMetadata,
  visualAnalyses: VisualFrameAnalysis[],
  transcript: TranscriptSegment[],
  registry: ProviderRegistry,
  textProviderId = 'gemini'
): Promise<StoryMap> {
  const textProviders = registry.getAvailableProviders('text', textProviderId);
  if (textProviders.length === 0) throw new Error('No configured text-generation provider is available.');

  if (visualAnalyses.length === 0 && transcript.length === 0) {
    throw new Error('Cannot construct a story map without visual analysis or transcript evidence.');
  }

  const visualSummary = visualAnalyses
    .map(
      (v) =>
        `[${v.timestampSec}s | ${v.sceneId}] loc=${v.location}; chars=${v.characters.join(', ')}; actions=${v.actions.join(', ')}; context=${v.context}`
    )
    .join('\n');

  const transcriptSummary = transcript
    .map((t) => `[${t.startSec.toFixed(1)}s-${t.endSec.toFixed(1)}s] ${t.text}`)
    .join('\n');

  const raw = await withProviderFallback(registry, 'text', textProviderId, async (provider) => {
    if (!provider.generateText) throw new Error(`Provider "${provider.id}" has no text generation method.`);
    const response = await provider.generateText({
      systemPrompt:
        'You are an expert film story analyst. Construct a chronological StoryMap JSON grounded strictly in the provided visual analysis and transcript evidence. Never invent events or characters not supported by the evidence.',
      prompt: `Project: ${projectTitle} (Duration: ${metadata.durationSec}s)\n\nVisual Analysis:\n${visualSummary}\n\nTranscript:\n${transcriptSummary || '(No dialogue transcript)'}\n\nReturn strict JSON: { "title": string, "genre": string, "logline": string, "centralConflict": string, "characters": [{ "name": string, "role": "protagonist"|"antagonist"|"supporting"|"unknown", "description": string, "relationships": string[] }], "events": [{ "id": string, "order": number, "beat": "setup"|"inciting_incident"|"rising_action"|"obstacle"|"discovery"|"twist"|"climax"|"resolution", "title": string, "summary": string, "startSec": number, "endSec": number, "sceneIds": string[], "characters": string[], "evidence": string, "confidence": number, "importanceScore": number }] }`,
      jsonMode: true,
      temperature: 0.25,
    });
    JSON.parse(response);
    return response;
  });

  const parsed = JSON.parse(raw) as Partial<StoryMap>;
  if (!Array.isArray(parsed.events) || parsed.events.length === 0) {
    throw new Error('AI provider failed to construct chronological story events from the movie evidence.');
  }

  const sortedEvents = [...parsed.events].sort((a, b) => a.startSec - b.startSec);
  return {
    title: parsed.title || projectTitle,
    genre: parsed.genre || 'Drama',
    logline: parsed.logline || '',
    centralConflict: parsed.centralConflict || '',
    characters: Array.isArray(parsed.characters) ? parsed.characters : [],
    events: sortedEvents.map((e, idx) => ({
      ...e,
      id: e.id || `evt-${idx + 1}`,
      order: idx + 1,
      sceneIds: Array.isArray(e.sceneIds) ? e.sceneIds : [],
      characters: Array.isArray(e.characters) ? e.characters : [],
      evidence: e.evidence || 'Visual/transcript evidence',
      confidence: Number(e.confidence ?? 0.8),
      importanceScore: Number(e.importanceScore ?? 0.8),
    })),
    sourceDurationSec: metadata.durationSec,
    generatedAt: new Date().toISOString(),
  };
}

export interface ScriptGenerationOptions {
  targetDurationSec: number;
  language: string;
  narrationStyle: string;
  isShort?: boolean;
  maxDurationCeilingSec?: number;
}

export async function generateRecapScript(
  storyMap: StoryMap,
  options: ScriptGenerationOptions,
  registry: ProviderRegistry,
  textProviderId = 'gemini'
): Promise<RecapScript> {
  const textProvider = registry.requireProvider('text', textProviderId);
  if (!textProvider.generateText) {
    throw new Error(`Provider "${textProvider.id}" does not implement generateText.`);
  }

  const effectiveTarget = options.maxDurationCeilingSec
    ? Math.min(options.targetDurationSec, options.maxDurationCeilingSec)
    : options.targetDurationSec;
  const targetWordCount = Math.max(25, Math.round(effectiveTarget * 2.5));

  const eventsText = storyMap.events
    .map((e) => `${e.id} (${e.beat}, ${e.startSec.toFixed(1)}s-${e.endSec.toFixed(1)}s): ${e.summary}`)
    .join('\n');

  const raw = await withProviderFallback(registry, 'text', textProviderId, async (provider) => {
    if (!provider.generateText) throw new Error(`Provider "${provider.id}" has no text generation method.`);
    const response = await provider.generateText({
      systemPrompt:
        'You are a professional YouTube movie recap scriptwriter. Write an original, compelling narration script with a strong opening hook, clear chronological progression, character explanations, suspense, twists, climax, and satisfying conclusion. Never repeat sentences or fabricate plot points.',
      prompt: `Title: ${storyMap.title}\nLanguage: ${options.language}\nStyle: ${options.narrationStyle}\nTarget Duration: ${effectiveTarget}s (~${targetWordCount} words total)\nShort-form: ${Boolean(options.isShort)}\n\nChronological Story Events:\n${eventsText}\n\nReturn strict JSON: { "title": string, "hook": string, "blocks": [{ "section": "hook"|"intro"|"body"|"twist"|"climax"|"ending", "storyEventId": string|null, "text": string }] }`,
      jsonMode: true,
      temperature: 0.65,
    });
    JSON.parse(response);
    return response;
  });

  const parsed = JSON.parse(raw) as {
    title?: string;
    hook?: string;
    blocks?: Array<{ section: NarrationBlock['section']; storyEventId: string | null; text: string }>;
  };

  if (!Array.isArray(parsed.blocks) || parsed.blocks.length === 0) {
    throw new Error('AI provider returned no narration blocks for the recap script.');
  }

  const blocks: NarrationBlock[] = parsed.blocks
    .filter((b) => b.text && b.text.trim().length > 0)
    .map((b, idx) => {
      const words = b.text.trim().split(/\s+/).length;
      return {
        id: `blk-${idx + 1}`,
        index: idx,
        section: b.section || 'body',
        storyEventId: b.storyEventId ?? storyMap.events[Math.min(idx, storyMap.events.length - 1)]?.id ?? null,
        text: b.text.trim(),
        estimatedDurationSec: Number(Math.max(1.5, words / 2.5).toFixed(2)),
        matchedSceneIds: [],
      };
    });

  const totalEst = blocks.reduce((acc, b) => acc + b.estimatedDurationSec, 0);
  return {
    title: parsed.title || storyMap.title,
    hook: parsed.hook || blocks[0].text,
    language: options.language,
    targetDurationSec: effectiveTarget,
    estimatedTotalDurationSec: Number(totalEst.toFixed(2)),
    blocks,
    approved: false,
    editedByUser: false,
  };
}

export interface ScriptValidationResult {
  valid: boolean;
  issues: string[];
}

export function validateRecapScript(
  script: RecapScript,
  maxDurationCeilingSec?: number
): ScriptValidationResult {
  const issues: string[] = [];

  if (!script.blocks || script.blocks.length === 0) {
    issues.push('Script has no narration blocks.');
  }

  const seenSentences = new Set<string>();
  for (const block of script.blocks) {
    const normalized = block.text.trim().toLowerCase();
    if (!normalized) {
      issues.push(`Block ${block.id} is empty.`);
    } else if (seenSentences.has(normalized)) {
      issues.push(`Duplicate narration text detected in block ${block.id}.`);
    } else {
      seenSentences.add(normalized);
    }
  }

  if (maxDurationCeilingSec && script.estimatedTotalDurationSec > maxDurationCeilingSec + 2) {
    issues.push(
      `Estimated script duration (${script.estimatedTotalDurationSec}s) exceeds ceiling (${maxDurationCeilingSec}s).`
    );
  }

  return { valid: issues.length === 0, issues };
}

export function matchScenesToNarration(
  script: RecapScript,
  storyMap: StoryMap,
  scenes: SceneSegment[],
  visualAnalyses: VisualFrameAnalysis[]
): RecapScript {
  const usableScenes = scenes.filter((s) => !s.isBlackFrame);
  const pool = usableScenes.length > 0 ? usableScenes : scenes;
  const usedSceneCounts = new Map<string, number>();
  const analysisByScene = new Map(visualAnalyses.map((v) => [v.sceneId, v]));
  const eventById = new Map(storyMap.events.map((e) => [e.id, e]));

  let lastChosenTime = 0;

  const updatedBlocks = script.blocks.map((block, idx) => {
    const linkedEvent = block.storyEventId ? eventById.get(block.storyEventId) : undefined;
    const expectedProgress = idx / Math.max(1, script.blocks.length - 1);
    const expectedTime = expectedProgress * storyMap.sourceDurationSec;

    const scored = pool.map((scene) => {
      let score = 0;

      if (linkedEvent && linkedEvent.sceneIds.includes(scene.id)) {
        score += 45;
      } else if (
        linkedEvent &&
        scene.startSec >= linkedEvent.startSec - 2 &&
        scene.endSec <= linkedEvent.endSec + 2
      ) {
        score += 30;
      }

      const va = analysisByScene.get(scene.id);
      if (va && linkedEvent) {
        const sharedChars = va.characters.filter((c) => linkedEvent.characters.includes(c)).length;
        score += Math.min(20, sharedChars * 10);
      }

      if (block.section === 'hook') {
        score += scene.motionScore * 20;
      } else {
        const dist = Math.abs(scene.startSec - expectedTime) / Math.max(storyMap.sourceDurationSec, 1);
        score += Math.max(0, 20 * (1 - dist));
        if (scene.startSec >= lastChosenTime) score += 10;
      }

      score += (va?.visualQualityScore ?? 0.75) * 15;
      if (scene.isDuplicate) score -= 25;
      score -= (usedSceneCounts.get(scene.id) ?? 0) * 30;

      return { scene, score };
    });

    scored.sort((a, b) => b.score - a.score);
    const topScenes = scored.slice(0, Math.min(2, scored.length)).map((s) => s.scene);

    for (const s of topScenes) {
      usedSceneCounts.set(s.id, (usedSceneCounts.get(s.id) ?? 0) + 1);
    }
    if (block.section !== 'hook' && topScenes[0]) {
      lastChosenTime = Math.max(lastChosenTime, topScenes[0].startSec);
    }

    return {
      ...block,
      matchedSceneIds: topScenes.map((s) => s.id),
    };
  });

  return { ...script, blocks: updatedBlocks };
}
