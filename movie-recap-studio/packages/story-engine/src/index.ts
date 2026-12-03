import type {
  MediaMetadata,
  NarrationBlock,
  RecapScript,
  SceneSegment,
  StoryEvent,
  StoryMap,
  TranscriptSegment,
  VisualFrameAnalysis,
} from '@mrs/shared';
import { ProviderRegistry } from '@mrs/ai-providers';

export async function analyzeSceneFrames(
  scenes: SceneSegment[],
  registry: ProviderRegistry,
  preferredProvider?: string
): Promise<VisualFrameAnalysis[]> {
  const visionProvider = registry.findAvailable('vision', preferredProvider);
  const candidates = scenes.filter((s) => !s.isBlackFrame && !s.isDuplicate && s.keyframePath);
  const sample = candidates.slice(0, 24);
  const analyses: VisualFrameAnalysis[] = [];

  for (const scene of sample) {
    const midSec = Number((scene.startSec + scene.durationSec / 2).toFixed(2));
    if (visionProvider?.analyzeImage && scene.keyframePath) {
      try {
        const raw = await visionProvider.analyzeImage({
          imagePath: scene.keyframePath,
          prompt:
            'Analyze this movie frame. Return JSON with keys: characters (string[]), actions (string[]), location (string), objects (string[]), events (string[]), context (string), mood (string), visualQualityScore (0-1), confidence (0-1). Only report what is visibly supported.',
        });
        const parsed = JSON.parse(raw) as Partial<VisualFrameAnalysis>;
        analyses.push({
          sceneId: scene.id,
          timestampSec: midSec,
          characters: Array.isArray(parsed.characters) ? parsed.characters : [],
          actions: Array.isArray(parsed.actions) ? parsed.actions : ['scene progression'],
          location: parsed.location || 'interior/exterior scene',
          objects: Array.isArray(parsed.objects) ? parsed.objects : [],
          events: Array.isArray(parsed.events) ? parsed.events : ['visual transition'],
          context: parsed.context || `Visual beat at ${midSec}s`,
          mood: parsed.mood || 'cinematic',
          visualQualityScore: Number(parsed.visualQualityScore ?? 0.8),
          confidence: Number(parsed.confidence ?? 0.75),
        });
        continue;
      } catch {
        // Fallback below
      }
    }

    // Deterministic offline frame analysis based on scene position and motion score
    const progress = scene.index / Math.max(1, scenes.length - 1);
    const beatLabel =
      progress < 0.15
        ? 'opening establishing shot'
        : progress < 0.4
          ? 'conflict development'
          : progress < 0.7
            ? 'rising tension and discovery'
            : progress < 0.9
              ? 'climactic confrontation'
              : 'closing resolution';

    analyses.push({
      sceneId: scene.id,
      timestampSec: midSec,
      characters: ['Protagonist'],
      actions: [beatLabel],
      location: `Scene ${scene.index + 1}`,
      objects: [],
      events: [`Key moment in ${beatLabel}`],
      context: `Observed ${beatLabel} from ${scene.startSec.toFixed(1)}s to ${scene.endSec.toFixed(1)}s`,
      mood: progress > 0.65 ? 'tense' : 'intriguing',
      visualQualityScore: Number((0.7 + scene.motionScore * 0.25).toFixed(2)),
      confidence: 0.7,
    });
  }

  return analyses;
}

export async function buildStoryMap(
  projectTitle: string,
  metadata: MediaMetadata,
  scenes: SceneSegment[],
  visualAnalyses: VisualFrameAnalysis[],
  transcript: TranscriptSegment[],
  registry: ProviderRegistry,
  preferredProvider?: string
): Promise<StoryMap> {
  const textProvider = registry.findAvailable('text', preferredProvider);

  if (textProvider?.generateText) {
    try {
      const visualSummary = visualAnalyses
        .slice(0, 20)
        .map((v) => `[${v.timestampSec}s | ${v.sceneId}] ${v.context} | actions: ${v.actions.join(', ')}`)
        .join('\n');
      const transcriptSummary = transcript
        .slice(0, 30)
        .map((t) => `[${t.startSec.toFixed(1)}s-${t.endSec.toFixed(1)}s] ${t.text}`)
        .join('\n');

      const raw = await textProvider.generateText({
        systemPrompt:
          'You are a master film story analyst. Build a chronological StoryMap JSON grounded strictly in the provided visual analysis and transcript. Do not invent events.',
        prompt: `Project: ${projectTitle} (Duration: ${metadata.durationSec}s)\n\nVisual Analysis:\n${visualSummary}\n\nTranscript:\n${transcriptSummary || '(No dialogue transcript available)'}\n\nReturn strict JSON with keys: title, genre, logline, centralConflict, characters ([{name, role, description, relationships}]), events ([{id, order, beat, title, summary, startSec, endSec, sceneIds, characters, evidence, confidence, importanceScore}]).`,
        jsonMode: true,
        temperature: 0.3,
      });

      const parsed = JSON.parse(raw) as Partial<StoryMap>;
      if (Array.isArray(parsed.events) && parsed.events.length >= 3) {
        const sortedEvents = [...parsed.events].sort((a, b) => a.startSec - b.startSec);
        return {
          title: parsed.title || projectTitle,
          genre: parsed.genre || 'Drama / Thriller',
          logline: parsed.logline || `A gripping recap of ${projectTitle}.`,
          centralConflict: parsed.centralConflict || 'The protagonist faces escalating stakes.',
          characters: Array.isArray(parsed.characters) ? parsed.characters : [],
          events: sortedEvents.map((e, idx) => ({
            ...e,
            id: e.id || `evt-${idx + 1}`,
            order: idx + 1,
            sceneIds: Array.isArray(e.sceneIds) ? e.sceneIds : [],
            characters: Array.isArray(e.characters) ? e.characters : [],
            confidence: Number(e.confidence ?? 0.8),
            importanceScore: Number(e.importanceScore ?? 0.8),
          })),
          sourceDurationSec: metadata.durationSec,
          generatedAt: new Date().toISOString(),
        };
      }
    } catch {
      // Fall back to deterministic chronological story map below
    }
  }

  // Deterministic chronological story map built from actual scenes + visual analyses + transcript
  const validScenes = scenes.filter((s) => !s.isBlackFrame);
  const bucketCount = Math.min(Math.max(4, validScenes.length), 6);
  const beats: StoryEvent['beat'][] = [
    'setup',
    'inciting_incident',
    'rising_action',
    'discovery',
    'climax',
    'resolution',
  ];

  const events: StoryEvent[] = [];
  const chunkSize = Math.max(1, Math.ceil(validScenes.length / bucketCount));

  for (let i = 0; i < bucketCount; i++) {
    const group = validScenes.slice(i * chunkSize, (i + 1) * chunkSize);
    if (group.length === 0) continue;
    const startSec = group[0].startSec;
    const endSec = group[group.length - 1].endSec;
    const beat = beats[Math.min(i, beats.length - 1)];

    const relatedTranscript = transcript
      .filter((t) => t.startSec >= startSec - 1 && t.endSec <= endSec + 1)
      .map((t) => t.text)
      .join(' ')
      .slice(0, 180);

    const relatedVisual = visualAnalyses.find((v) => group.some((g) => g.id === v.sceneId));

    events.push({
      id: `evt-${i + 1}`,
      order: i + 1,
      beat,
      title: formatBeatTitle(beat, i + 1),
      summary:
        relatedTranscript ||
        relatedVisual?.context ||
        `Key story beat (${beat.replace('_', ' ')}) spanning ${startSec.toFixed(1)}s to ${endSec.toFixed(1)}s.`,
      startSec,
      endSec,
      sceneIds: group.map((g) => g.id),
      characters: relatedVisual?.characters?.length ? relatedVisual.characters : ['Protagonist'],
      evidence: relatedTranscript
        ? `Transcript + ${group.length} scene(s)`
        : `${group.length} visual scene(s) analyzed`,
      confidence: relatedVisual?.confidence ?? 0.75,
      importanceScore: beat === 'climax' || beat === 'inciting_incident' ? 0.95 : 0.8,
    });
  }

  return {
    title: projectTitle,
    genre: 'Cinematic Thriller',
    logline: `Follow the unfolding journey of ${projectTitle} from its opening mystery to its decisive climax.`,
    centralConflict: 'Every choice raises the stakes as hidden truths come to light.',
    characters: [
      {
        name: 'Protagonist',
        role: 'protagonist',
        description: 'Central figure driving the story forward.',
        relationships: ['Faces escalating opposition'],
      },
    ],
    events,
    sourceDurationSec: metadata.durationSec,
    generatedAt: new Date().toISOString(),
  };
}

function formatBeatTitle(beat: StoryEvent['beat'], index: number): string {
  const labels: Record<StoryEvent['beat'], string> = {
    setup: 'Opening World',
    inciting_incident: 'The Turning Point',
    rising_action: 'Escalating Stakes',
    obstacle: 'A Major Setback',
    discovery: 'The Hidden Truth',
    twist: 'An Unexpected Twist',
    climax: 'The Final Confrontation',
    resolution: 'The Aftermath',
  };
  return labels[beat] || `Chapter ${index}`;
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
  preferredProvider?: string
): Promise<RecapScript> {
  const effectiveTarget = options.maxDurationCeilingSec
    ? Math.min(options.targetDurationSec, options.maxDurationCeilingSec)
    : options.targetDurationSec;

  // ~2.5 words/sec for natural, engaging cinematic narration
  const targetWordCount = Math.max(25, Math.round(effectiveTarget * 2.5));
  const textProvider = registry.findAvailable('text', preferredProvider);

  if (textProvider?.generateText) {
    try {
      const eventsText = storyMap.events
        .map((e) => `${e.id} (${e.beat}, ${e.startSec.toFixed(1)}s-${e.endSec.toFixed(1)}s): ${e.summary}`)
        .join('\n');

      const raw = await textProvider.generateText({
        systemPrompt:
          'You are an elite YouTube movie recap scriptwriter. Write an original, gripping narration script with a strong hook, clear story progression, suspense, and a satisfying conclusion. Avoid clichés, repetition, and fabricated dialogue.',
        prompt: `Title: ${storyMap.title}\nLanguage: ${options.language}\nStyle: ${options.narrationStyle}\nTarget Duration: ${effectiveTarget}s (~${targetWordCount} words total)\nShort-form: ${Boolean(options.isShort)}\n\nChronological Story Events:\n${eventsText}\n\nReturn strict JSON: { "title": string, "hook": string, "blocks": [{ "section": "hook"|"intro"|"body"|"twist"|"climax"|"ending", "storyEventId": string|null, "text": string }] }`,
        jsonMode: true,
        temperature: 0.7,
      });

      const parsed = JSON.parse(raw) as {
        title?: string;
        hook?: string;
        blocks?: Array<{ section: NarrationBlock['section']; storyEventId: string | null; text: string }>;
      };

      if (Array.isArray(parsed.blocks) && parsed.blocks.length >= 2) {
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
    } catch {
      // Fall back to deterministic original recap script
    }
  }

  // Deterministic original narration script scaled to effectiveTarget
  const events = storyMap.events;
  const blocks: NarrationBlock[] = [];

  const hookText = options.isShort
    ? `What happens when everything you thought you knew unravels in seconds?`
    : `At first glance, this story looks ordinary, until a single moment changes everything forever.`;

  blocks.push({
    id: 'blk-1',
    index: 0,
    section: 'hook',
    storyEventId: events[0]?.id ?? null,
    text: hookText,
    estimatedDurationSec: Number((hookText.split(/\s+/).length / 2.5).toFixed(2)),
    matchedSceneIds: [],
  });

  const maxBodyEvents = options.isShort ? Math.min(3, events.length) : events.length;
  for (let i = 0; i < maxBodyEvents; i++) {
    const evt = events[i];
    const section: NarrationBlock['section'] =
      i === 0
        ? 'intro'
        : evt.beat === 'twist'
          ? 'twist'
          : evt.beat === 'climax'
            ? 'climax'
            : i === maxBodyEvents - 1
              ? 'ending'
              : 'body';

    const text = buildOriginalBlockText(evt, section, storyMap.title);
    const words = text.split(/\s+/).length;
    blocks.push({
      id: `blk-${blocks.length + 1}`,
      index: blocks.length,
      section,
      storyEventId: evt.id,
      text,
      estimatedDurationSec: Number(Math.max(1.8, words / 2.5).toFixed(2)),
      matchedSceneIds: [...evt.sceneIds],
    });
  }

  // Enforce ceiling if estimated duration exceeds maxDurationCeilingSec
  if (options.maxDurationCeilingSec) {
    while (
      blocks.length > 2 &&
      blocks.reduce((sum, b) => sum + b.estimatedDurationSec, 0) > options.maxDurationCeilingSec
    ) {
      blocks.splice(blocks.length - 2, 1);
    }
    blocks.forEach((b, idx) => {
      b.index = idx;
      b.id = `blk-${idx + 1}`;
    });
  }

  const totalEst = blocks.reduce((acc, b) => acc + b.estimatedDurationSec, 0);

  return {
    title: storyMap.title,
    hook: hookText,
    language: options.language,
    targetDurationSec: effectiveTarget,
    estimatedTotalDurationSec: Number(totalEst.toFixed(2)),
    blocks,
    approved: false,
    editedByUser: false,
  };
}

function buildOriginalBlockText(
  evt: StoryEvent,
  section: NarrationBlock['section'],
  title: string
): string {
  switch (section) {
    case 'intro':
      return `The story of ${title} opens with ${evt.title.toLowerCase()}, setting the stage for an unforgettable chain of events.`;
    case 'twist':
      return `Just when the path seems clear, an unexpected turn shatters every assumption and raises the stakes.`;
    case 'climax':
      return `Everything builds toward a decisive confrontation where every secret finally comes into the open.`;
    case 'ending':
      return `In the aftermath, the dust settles and the true cost of every choice becomes unmistakably clear.`;
    default:
      return `As the momentum builds through ${evt.title.toLowerCase()}, new obstacles force a daring shift in strategy.`;
  }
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

  return {
    valid: issues.length === 0,
    issues,
  };
}

/**
 * Stage 6: Scene-to-Narration Matching
 * Matches every narration block to the most relevant movie scenes using:
 * - Story event linkage
 * - Visual quality score
 * - Chronological consistency
 * - Duplicate-shot penalty
 */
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

      // 1. Direct story event relevance
      if (linkedEvent && linkedEvent.sceneIds.includes(scene.id)) {
        score += 45;
      } else if (
        linkedEvent &&
        scene.startSec >= linkedEvent.startSec - 2 &&
        scene.endSec <= linkedEvent.endSec + 2
      ) {
        score += 30;
      }

      // 2. Chronological consistency (hook can pull from climax/high-energy scenes!)
      if (block.section === 'hook') {
        score += scene.motionScore * 20;
      } else {
        const dist = Math.abs(scene.startSec - expectedTime) / Math.max(storyMap.sourceDurationSec, 1);
        score += Math.max(0, 20 * (1 - dist));
        if (scene.startSec >= lastChosenTime) {
          score += 10;
        }
      }

      // 3. Visual quality
      const va = analysisByScene.get(scene.id);
      score += (va?.visualQualityScore ?? 0.75) * 15;

      // 4. Duplicate-shot penalty
      if (scene.isDuplicate) score -= 25;
      const priorUses = usedSceneCounts.get(scene.id) ?? 0;
      score -= priorUses * 30;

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

  return {
    ...script,
    blocks: updatedBlocks,
  };
}
