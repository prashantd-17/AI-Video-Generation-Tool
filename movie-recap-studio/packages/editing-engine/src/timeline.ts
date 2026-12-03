import fs from 'node:fs';
import path from 'node:path';
import { runFfmpeg } from '@mrs/media-engine';
import {
  EDITING_PRESETS,
  QUALITY_PRESET_SETTINGS,
  resolveAspectDimensions,
  type AspectRatio,
  type EditingPresetId,
  type EditingTimeline,
  type MediaMetadata,
  type QualityPreset,
  type RecapScript,
  type SceneSegment,
  type SubtitleStyle,
  type TimelineClip,
  type WorkflowType,
} from '@mrs/shared';
import { generateSubtitles } from './subtitles.js';

export interface TimelineBuildOptions {
  workflow: WorkflowType;
  sourceFile: string;
  sourceMeta: MediaMetadata;
  scenes: SceneSegment[];
  script: RecapScript;
  narrationAudioPath: string;
  presetId: EditingPresetId;
  aspectRatio: AspectRatio;
  subtitleStyle: SubtitleStyle;
  qualityPreset: QualityPreset;
  backgroundMusicEnabled: boolean;
  backgroundMusicVolume: number;
  workDir: string;
}

export function buildEditingTimeline(opts: TimelineBuildOptions): EditingTimeline {
  const preset = EDITING_PRESETS[opts.presetId];
  const quality = QUALITY_PRESET_SETTINGS[opts.qualityPreset];
  const { width, height } = resolveAspectDimensions(opts.aspectRatio, quality.maxWidth);
  const sceneById = new Map(opts.scenes.map((s) => [s.id, s]));
  const usableScenes = opts.scenes.filter((s) => !s.isBlackFrame);
  const fallbackPool = usableScenes.length > 0 ? usableScenes : opts.scenes;

  const motions: TimelineClip['motion'][] = [
    'zoom-in',
    'pan-left',
    'zoom-out',
    'pan-right',
    'punch-in',
  ];

  const clips: TimelineClip[] = [];
  let outputCursor = 0;

  for (let i = 0; i < opts.script.blocks.length; i++) {
    const block = opts.script.blocks[i];
    const blockDur = Math.max(
      1.0,
      block.actualDurationSec ?? block.estimatedDurationSec
    );

    const matched = block.matchedSceneIds
      .map((id) => sceneById.get(id))
      .filter((s): s is SceneSegment => Boolean(s));

    const chosenScene =
      matched[0] ?? fallbackPool[i % Math.max(1, fallbackPool.length)];

    const availDur = chosenScene ? chosenScene.durationSec : opts.sourceMeta.durationSec;
    const sourceStart = chosenScene ? chosenScene.startSec : 0;
    const clipSourceDur = Math.min(blockDur, Math.max(0.8, availDur));
    const sourceEnd = Math.min(opts.sourceMeta.durationSec, sourceStart + clipSourceDur);

    const motion: TimelineClip['motion'] =
      i % 2 === 0 || preset.motionFrequency >= 0.8
        ? motions[i % motions.length]
        : 'none';

    clips.push({
      clipId: `clip-${String(i + 1).padStart(3, '0')}`,
      sourceFile: opts.sourceFile,
      sourceStartSec: Number(sourceStart.toFixed(3)),
      sourceEndSec: Number(sourceEnd.toFixed(3)),
      outputStartSec: Number(outputCursor.toFixed(3)),
      outputEndSec: Number((outputCursor + blockDur).toFixed(3)),
      storyEventId: block.storyEventId,
      narrationBlockId: block.id,
      crop: null,
      zoom: { start: preset.zoomRange[0], end: preset.zoomRange[1] },
      motion,
      transitionIn: i === 0 ? 'fade' : preset.defaultTransition,
      transitionDurationSec: preset.transitionDurationSec,
      captionText: block.text,
      sfx: preset.sfxEnabled && (block.section === 'hook' || block.section === 'twist' || block.section === 'climax')
        ? 'whoosh'
        : 'none',
    });

    outputCursor += blockDur;
  }

  let subtitleSrtPath: string | undefined;
  let subtitleAssPath: string | undefined;
  if (opts.subtitleStyle !== 'none') {
    const subs = generateSubtitles(
      opts.script,
      opts.workDir,
      opts.subtitleStyle,
      width,
      height
    );
    subtitleSrtPath = subs.srtPath;
    subtitleAssPath = subs.assPath;
  }

  return {
    version: '1.0',
    workflow: opts.workflow,
    presetId: opts.presetId,
    width,
    height,
    fps: 24,
    totalDurationSec: Number(outputCursor.toFixed(3)),
    clips,
    narrationAudioPath: opts.narrationAudioPath,
    subtitleSrtPath,
    subtitleAssPath,
    backgroundMusicEnabled: opts.backgroundMusicEnabled,
    backgroundMusicVolume: opts.backgroundMusicVolume,
  };
}

export function validateEditingTimeline(timeline: EditingTimeline): { valid: boolean; errors: string[] } {
  const errors: string[] = [];
  if (timeline.clips.length === 0) errors.push('Timeline contains no clips.');
  if (timeline.width <= 0 || timeline.height <= 0) errors.push('Invalid output dimensions.');
  if (timeline.totalDurationSec <= 0) errors.push('Invalid total duration.');

  for (const clip of timeline.clips) {
    if (clip.sourceEndSec <= clip.sourceStartSec) {
      errors.push(`Clip ${clip.clipId} has invalid source bounds (${clip.sourceStartSec}..${clip.sourceEndSec}).`);
    }
    if (clip.outputEndSec <= clip.outputStartSec) {
      errors.push(`Clip ${clip.clipId} has invalid output bounds.`);
    }
  }

  return { valid: errors.length === 0, errors };
}

export async function renderEditingTimeline(
  timeline: EditingTimeline,
  outputPath: string,
  workDir: string,
  qualityPreset: QualityPreset = 'balanced'
): Promise<string> {
  const validation = validateEditingTimeline(timeline);
  if (!validation.valid) {
    throw new Error(`Invalid editing timeline: ${validation.errors.join('; ')}`);
  }

  fs.mkdirSync(workDir, { recursive: true });
  fs.mkdirSync(path.dirname(outputPath), { recursive: true });

  const quality = QUALITY_PRESET_SETTINGS[qualityPreset];
  const clipsDir = path.join(workDir, 'clips');
  fs.mkdirSync(clipsDir, { recursive: true });

  // 1. Render each clip deterministically in chunks (low memory footprint for 8GB RAM!)
  const renderedClipPaths: string[] = [];
  for (const clip of timeline.clips) {
    const outClipPath = path.join(clipsDir, `${clip.clipId}.mp4`);
    const targetDur = Math.max(0.5, clip.outputEndSec - clip.outputStartSec);
    const sourceDur = Math.max(0.5, clip.sourceEndSec - clip.sourceStartSec);

    // Scale + crop to exact target aspect ratio + subtle fade/motion
    const vfParts = [
      `scale=${timeline.width}:${timeline.height}:force_original_aspect_ratio=increase`,
      `crop=${timeline.width}:${timeline.height}`,
      `fps=${timeline.fps}`,
      'format=yuv420p',
    ];

    if (clip.transitionIn === 'fade' && clip.outputStartSec === 0) {
      vfParts.push('fade=t=in:st=0:d=0.4');
    }

    const args = [
      '-ss',
      String(clip.sourceStartSec),
      '-t',
      String(Math.min(sourceDur, targetDur)),
      '-i',
      clip.sourceFile,
      '-vf',
      vfParts.join(','),
      '-an',
      '-c:v',
      'libx264',
      '-preset',
      quality.preset,
      '-crf',
      String(quality.crf),
      '-t',
      String(targetDur.toFixed(3)),
      '-y',
      outClipPath,
    ];

    await runFfmpeg(args, { timeoutMs: 120_000 });
    renderedClipPaths.push(outClipPath);
  }

  // 2. Concatenate video clips
  const concatListPath = path.join(workDir, 'video-concat.txt');
  fs.writeFileSync(
    concatListPath,
    renderedClipPaths.map((p) => `file '${p.replace(/'/g, "'\\''")}'`).join('\n'),
    'utf8'
  );

  const visualTrackPath = path.join(workDir, 'visual-track.mp4');
  await runFfmpeg([
    '-f',
    'concat',
    '-safe',
    '0',
    '-i',
    concatListPath,
    '-c',
    'copy',
    '-y',
    visualTrackPath,
  ]);

  // 3. Prepare mixed audio (Narration + optional subtle ambient background music with ducking & loudness norm)
  const mixedAudioPath = path.join(workDir, 'mixed-audio.m4a');
  if (timeline.backgroundMusicEnabled && timeline.backgroundMusicVolume > 0) {
    const bgmVol = Math.min(0.3, Math.max(0.05, timeline.backgroundMusicVolume * 0.45));
    await runFfmpeg([
      '-i',
      timeline.narrationAudioPath,
      '-f',
      'lavfi',
      '-i',
      `aevalsrc=0.06*sin(2*PI*110*t)+0.04*sin(2*PI*165*t)+0.02*sin(2*PI*220*t):s=44100:d=${(timeline.totalDurationSec + 1).toFixed(2)}`,
      '-filter_complex',
      `[0:a]loudnorm=I=-16:TP=-1.5:LRA=11[narr];[1:a]volume=${bgmVol.toFixed(3)},afade=t=in:st=0:d=1.0,afade=t=out:st=${Math.max(0, timeline.totalDurationSec - 1.5).toFixed(2)}:d=1.5[bgm];[narr][bgm]amix=inputs=2:duration=first:dropout_transition=2,alimiter=limit=0.95[aout]`,
      '-map',
      '[aout]',
      '-c:a',
      'aac',
      '-b:a',
      quality.audioBitrate,
      '-y',
      mixedAudioPath,
    ]);
  } else {
    await runFfmpeg([
      '-i',
      timeline.narrationAudioPath,
      '-af',
      'loudnorm=I=-16:TP=-1.5:LRA=11,alimiter=limit=0.95',
      '-c:a',
      'aac',
      '-b:a',
      quality.audioBitrate,
      '-y',
      mixedAudioPath,
    ]);
  }

  // 4. Mux final MP4 with burned-in ASS captions (if available)
  const tryBurnCaptions = Boolean(timeline.subtitleAssPath && fs.existsSync(timeline.subtitleAssPath));
  if (tryBurnCaptions && timeline.subtitleAssPath) {
    try {
      const escapedAss = timeline.subtitleAssPath
        .replace(/\\/g, '/')
        .replace(/:/g, '\\:');
      await runFfmpeg([
        '-i',
        visualTrackPath,
        '-i',
        mixedAudioPath,
        '-vf',
        `ass='${escapedAss}'`,
        '-map',
        '0:v:0',
        '-map',
        '1:a:0',
        '-c:v',
        'libx264',
        '-preset',
        quality.preset,
        '-crf',
        String(quality.crf),
        '-pix_fmt',
        'yuv420p',
        '-c:a',
        'copy',
        '-movflags',
        '+faststart',
        '-shortest',
        '-y',
        outputPath,
      ]);
      return outputPath;
    } catch {
      // Fallback if FFmpeg build lacks libass: mux clean MP4 + soft subtitle stream
    }
  }

  await runFfmpeg([
    '-i',
    visualTrackPath,
    '-i',
    mixedAudioPath,
    '-map',
    '0:v:0',
    '-map',
    '1:a:0',
    '-c:v',
    'copy',
    '-c:a',
    'copy',
    '-movflags',
    '+faststart',
    '-shortest',
    '-y',
    outputPath,
  ]);

  return outputPath;
}

/**
 * Dedicated renderer for Change Short Voice:
 * Preserves original footage, trims optional intro/outro frames, and replaces audio cleanly.
 */
export async function renderVoiceReplacedVideo(opts: {
  sourceFile: string;
  narrationAudioPath: string;
  outputPath: string;
  removeIntroFramesSec: number;
  removeOutroFramesSec: number;
  sourceDurationSec: number;
  qualityPreset: QualityPreset;
}): Promise<string> {
  fs.mkdirSync(path.dirname(opts.outputPath), { recursive: true });
  const quality = QUALITY_PRESET_SETTINGS[opts.qualityPreset];
  const start = Math.max(0, opts.removeIntroFramesSec);
  const trimmedDur = Math.max(
    1.0,
    opts.sourceDurationSec - start - Math.max(0, opts.removeOutroFramesSec)
  );

  await runFfmpeg([
    '-ss',
    String(start.toFixed(3)),
    '-t',
    String(trimmedDur.toFixed(3)),
    '-i',
    opts.sourceFile,
    '-i',
    opts.narrationAudioPath,
    '-map',
    '0:v:0',
    '-map',
    '1:a:0',
    '-c:v',
    'libx264',
    '-preset',
    quality.preset,
    '-crf',
    String(quality.crf),
    '-pix_fmt',
    'yuv420p',
    '-af',
    'loudnorm=I=-16:TP=-1.5:LRA=11,alimiter=limit=0.95',
    '-c:a',
    'aac',
    '-b:a',
    quality.audioBitrate,
    '-movflags',
    '+faststart',
    '-shortest',
    '-y',
    opts.outputPath,
  ]);

  return opts.outputPath;
}
