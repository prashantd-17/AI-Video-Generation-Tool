import fs from 'node:fs';
import path from 'node:path';
import { ProviderRegistry } from '@mrs/ai-providers';
import { runFfmpeg } from '@mrs/media-engine';
import {
  applyCharacterNameMapping,
  sanitizeHindiGaalis,
  validateHindiGaalis,
  type ChangeShortVoiceConfig,
  type NarrationBlock,
  type RecapScript,
  type TranscriptSegment,
} from '@mrs/shared';

export interface NarrationBuildResult {
  script: RecapScript;
  masterAudioPath: string;
  totalDurationSec: number;
  timingReport: Array<{
    blockId: string;
    startSec: number;
    endSec: number;
    durationSec: number;
    tempoApplied: number;
    text: string;
  }>;
}

/**
 * Bounded pitch-preserving tempo calculation.
 * Enforces VoxCPM2 minimum tempo floor of 0.90x and caps upper tempo at 1.35x.
 */
export function computeBoundedTempo(
  generatedDurationSec: number,
  targetWindowSec: number,
  minTempo = 0.9,
  maxTempo = 1.35
): number {
  if (generatedDurationSec <= 0 || targetWindowSec <= 0) return 1.0;
  const rawTempo = generatedDurationSec / targetWindowSec;
  const effectiveMin = Math.max(0.9, minTempo);
  return Number(Math.min(maxTempo, Math.max(effectiveMin, rawTempo)).toFixed(3));
}

export async function generateNarrationForScript(
  script: RecapScript,
  outputDir: string,
  options: {
    voiceProvider: string;
    voicePreset: string;
    language: string;
    minTempo?: number;
    preserveSourceTimestamps?: boolean;
    timelineOffsetSec?: number;
  },
  registry: ProviderRegistry
): Promise<NarrationBuildResult> {
  const speechProvider = registry.requireProvider('speech', options.voiceProvider);
  if (!speechProvider.generateSpeech) {
    throw new Error(`Provider "${speechProvider.id}" does not implement generateSpeech.`);
  }

  fs.mkdirSync(outputDir, { recursive: true });

  const blockFiles: string[] = [];
  const updatedBlocks: NarrationBlock[] = [];
  const timingReport: NarrationBuildResult['timingReport'] = [];
  let cursorSec = 0;

  for (const block of script.blocks) {
    const rawPath = path.join(outputDir, `${block.id}.mp3`);
    const result = await speechProvider.generateSpeech({
      text: block.text,
      language: options.language,
      voicePreset: options.voicePreset,
      outputPath: rawPath,
    });

    let finalBlockPath = result.outputPath;
    let finalDuration = result.durationSec;
    let tempoApplied = 1.0;

    if (
      typeof block.sourceStartSec === 'number' &&
      typeof block.sourceEndSec === 'number' &&
      block.sourceEndSec > block.sourceStartSec
    ) {
      const targetWindow = block.sourceEndSec - block.sourceStartSec;
      tempoApplied = computeBoundedTempo(result.durationSec, targetWindow, options.minTempo ?? 0.9);
      if (Math.abs(tempoApplied - 1.0) > 0.03) {
        const fittedPath = path.join(outputDir, `${block.id}-fitted.m4a`);
        await runFfmpeg([
          '-i',
          rawPath,
          '-af',
          `atempo=${tempoApplied}`,
          '-c:a',
          'aac',
          '-b:a',
          '160k',
          '-y',
          fittedPath,
        ]);
        finalBlockPath = fittedPath;
        finalDuration = Number((result.durationSec / tempoApplied).toFixed(3));
      }
    }

    const startSec = Number(cursorSec.toFixed(3));
    const endSec = Number((cursorSec + finalDuration).toFixed(3));
    cursorSec = endSec;

    blockFiles.push(finalBlockPath);
    updatedBlocks.push({
      ...block,
      audioPath: finalBlockPath,
      actualDurationSec: finalDuration,
      startSec,
      endSec,
      tempoApplied,
    });

    timingReport.push({
      blockId: block.id,
      startSec,
      endSec,
      durationSec: finalDuration,
      tempoApplied,
      text: block.text,
    });
  }

  const masterAudioPath = path.join(outputDir, 'narration-master.m4a');
  if (options.preserveSourceTimestamps && script.blocks.every((block) => typeof block.sourceStartSec === 'number')) {
    const offset = Math.max(0, options.timelineOffsetSec ?? 0);
    const inputs = blockFiles.flatMap((file) => ['-i', file]);
    const filters: string[] = [];
    const labels: string[] = [];
    for (let i = 0; i < blockFiles.length; i++) {
      const sourceStart = Math.max(0, (script.blocks[i].sourceStartSec ?? 0) - offset);
      const delayMs = Math.round(sourceStart * 1000);
      const label = `voice${i}`;
      filters.push(`[${i}:a]adelay=${delayMs}|${delayMs}[${label}]`);
      labels.push(`[${label}]`);
    }
    filters.push(`${labels.join('')}amix=inputs=${labels.length}:duration=longest:normalize=0,alimiter=limit=0.95[aout]`);
    await runFfmpeg([
      ...inputs,
      '-filter_complex',
      filters.join(';'),
      '-map',
      '[aout]',
      '-c:a',
      'aac',
      '-b:a',
      '160k',
      '-y',
      masterAudioPath,
    ]);
    const finalEnd = Math.max(0, ...updatedBlocks.map((block) => (block.sourceEndSec ?? 0) - offset));
    cursorSec = finalEnd;
    for (let i = 0; i < updatedBlocks.length; i++) {
      const block = updatedBlocks[i];
      const startSec = Math.max(0, (block.sourceStartSec ?? 0) - offset);
      const endSec = startSec + (block.actualDurationSec ?? 0);
      updatedBlocks[i] = { ...block, startSec: Number(startSec.toFixed(3)), endSec: Number(endSec.toFixed(3)) };
      timingReport[i] = { ...timingReport[i], startSec: Number(startSec.toFixed(3)), endSec: Number(endSec.toFixed(3)) };
    }
  } else if (blockFiles.length === 1) {
    await runFfmpeg(['-i', blockFiles[0], '-c:a', 'aac', '-b:a', '160k', '-y', masterAudioPath]);
  } else {
    const listPath = path.join(outputDir, 'concat-list.txt');
    fs.writeFileSync(
      listPath,
      blockFiles.map((f) => `file '${f.replace(/'/g, "'\\''")}'`).join('\n'),
      'utf8'
    );
    await runFfmpeg([
      '-f',
      'concat',
      '-safe',
      '0',
      '-i',
      listPath,
      '-c:a',
      'aac',
      '-b:a',
      '160k',
      '-y',
      masterAudioPath,
    ]);
  }

  return {
    script: {
      ...script,
      blocks: updatedBlocks,
      estimatedTotalDurationSec: Number(cursorSec.toFixed(2)),
    },
    masterAudioPath,
    totalDurationSec: Number(cursorSec.toFixed(2)),
    timingReport,
  };
}

export async function rewriteTranscriptForVoiceChange(
  segments: TranscriptSegment[],
  config: ChangeShortVoiceConfig,
  registry: ProviderRegistry
): Promise<RecapScript> {
  if (segments.length === 0) {
    throw new Error('Cannot rewrite narration: transcript has no segments.');
  }

  const textProviders = registry.getAvailableProviders('text', config.textProvider);
  if (textProviders.length === 0) throw new Error('No configured text-generation provider is available for transcript rewriting.');

  const blocks: NarrationBlock[] = [];

  for (let i = 0; i < segments.length; i++) {
    const seg = segments[i];
    const mappedSource = applyCharacterNameMapping(seg.text, config.characterNameMap);

    const styleInstruction =
      config.outputLanguage === 'hi'
        ? config.hindiStyle === 'clean-hindi'
          ? 'Use clean, natural conversational Hindi in Devanagari script. Zero profanity.'
          : config.hindiStyle === 'mild-desi-hindi'
            ? 'Use engaging mild Desi colloquial Hindi in Devanagari script.'
            : 'Use punchy, conversational Masaledar Desi Hindi in Devanagari script.'
        : `Rewrite naturally in ${config.outputLanguage}.`;

    const gaaliInstruction = config.allowGaalis
      ? 'Occasional scene-appropriate colloquial profanity is permitted if natural.'
      : 'Strictly exclude all gaalis/profanity while keeping colloquial energy.';

    let rewritten = '';
    const failures: string[] = [];
    for (const provider of textProviders) {
      try {
        if (!provider.generateText) throw new Error('Provider has no text generation method.');
        rewritten = await provider.generateText({
          systemPrompt: `You are a professional voiceover dubbing writer. ${styleInstruction} ${gaaliInstruction} Match the spoken length of the original segment closely. Return ONLY the rewritten line.`,
          prompt: `Original (${(seg.endSec - seg.startSec).toFixed(1)}s): ${mappedSource}`,
          temperature: 0.5,
          maxTokens: 256,
        });
        break;
      } catch (error) {
        failures.push(`${provider.id}: ${error instanceof Error ? error.message : String(error)}`);
      }
    }
    if (!rewritten.trim()) throw new Error(`All text providers failed while rewriting transcript segment ${i + 1}: ${failures.join(' | ')}`);

    let text = applyCharacterNameMapping(rewritten.trim(), config.characterNameMap);
    const gaaliCheck = validateHindiGaalis(text, config.allowGaalis);
    if (!gaaliCheck.valid) {
      text = sanitizeHindiGaalis(text);
    }

    blocks.push({
      id: `blk-${i + 1}`,
      index: i,
      section: i === 0 ? 'hook' : i === segments.length - 1 ? 'ending' : 'body',
      storyEventId: null,
      text,
      estimatedDurationSec: Number(Math.max(1.0, seg.endSec - seg.startSec).toFixed(2)),
      sourceStartSec: seg.startSec,
      sourceEndSec: seg.endSec,
      matchedSceneIds: [],
    });
  }

  const totalEst = blocks.reduce((sum, b) => sum + b.estimatedDurationSec, 0);

  return {
    title: 'Voice Replaced Video',
    hook: blocks[0]?.text ?? '',
    language: config.outputLanguage,
    targetDurationSec: Number(totalEst.toFixed(2)),
    estimatedTotalDurationSec: Number(totalEst.toFixed(2)),
    blocks,
    approved: true,
    editedByUser: false,
  };
}
