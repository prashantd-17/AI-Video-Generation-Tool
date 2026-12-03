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
 * Computes bounded pitch-preserving tempo factor.
 * Maintains the VoxCPM2 minimum tempo floor of 0.90x and caps upper speed at 1.35x
 * so spoken words remain complete and natural.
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
  },
  registry: ProviderRegistry
): Promise<NarrationBuildResult> {
  fs.mkdirSync(outputDir, { recursive: true });

  const speechProvider =
    registry.findAvailable('speech', options.voiceProvider) ??
    registry.findAvailable('speech', 'edge-tts');

  if (!speechProvider?.generateSpeech) {
    throw new Error(`No available speech provider found (requested: ${options.voiceProvider})`);
  }

  const blockFiles: string[] = [];
  const updatedBlocks: NarrationBlock[] = [];
  const timingReport: NarrationBuildResult['timingReport'] = [];
  let cursorSec = 0;

  for (const block of script.blocks) {
    const rawPath = path.join(outputDir, `${block.id}.m4a`);
    const result = await speechProvider.generateSpeech({
      text: block.text,
      language: options.language,
      voicePreset: options.voicePreset,
      outputPath: rawPath,
    });

    let finalBlockPath = rawPath;
    let finalDuration = result.durationSec;
    let tempoApplied = 1.0;

    // If Change Short Voice provided explicit source speaking windows, fit speech with bounded tempo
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

  // Concatenate all narration blocks into a single master narration track (no second whole-track speed-up!)
  const masterAudioPath = path.join(outputDir, 'narration-master.m4a');
  if (blockFiles.length === 1) {
    fs.copyFileSync(blockFiles[0], masterAudioPath);
  } else {
    const listPath = path.join(outputDir, 'concat-list.txt');
    const listContent = blockFiles
      .map((f) => `file '${f.replace(/'/g, "'\\''")}'`)
      .join('\n');
    fs.writeFileSync(listPath, listContent, 'utf8');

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

/**
 * Rewrites or translates timestamped transcript segments for Change Short Voice.
 * Preserves character-name mapping, Devanagari Hindi styles, and word-boundary-aware gaali validation.
 */
export async function rewriteTranscriptForVoiceChange(
  segments: TranscriptSegment[],
  config: ChangeShortVoiceConfig,
  registry: ProviderRegistry
): Promise<RecapScript> {
  const textProvider = registry.findAvailable('text');
  const blocks: NarrationBlock[] = [];

  for (let i = 0; i < segments.length; i++) {
    const seg = segments[i];
    let text = applyCharacterNameMapping(seg.text, config.characterNameMap);

    if (textProvider?.generateText) {
      try {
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

        const rewritten = await textProvider.generateText({
          systemPrompt: `You are a voiceover dubbing writer. ${styleInstruction} ${gaaliInstruction} Match the spoken length of the original segment closely. Return ONLY the rewritten line.`,
          prompt: `Original (${(seg.endSec - seg.startSec).toFixed(1)}s): ${text}`,
          temperature: 0.5,
          maxTokens: 256,
        });
        if (rewritten.trim()) {
          text = rewritten.trim();
        }
      } catch {
        // Keep mapped text fallback
      }
    } else if (config.outputLanguage === 'hi' && !/[\u0900-\u097F]/.test(text)) {
      // Deterministic Devanagari fallback when offline
      text = `इस सीन में कहानी एक नया मोड़ लेती है: ${text}`;
    }

    // Apply character name mapping again and enforce word-boundary-aware gaali validation
    text = applyCharacterNameMapping(text, config.characterNameMap);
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
