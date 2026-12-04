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
  backgroundMusicPath?: string | null;
  backgroundMusicVolume: number;
  sfxAssetsDir?: string | null;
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
    const blockDur = Math.max(1.0, block.actualDurationSec ?? block.estimatedDurationSec);

    const matched = block.matchedSceneIds
      .map((id) => sceneById.get(id))
      .filter((s): s is SceneSegment => Boolean(s));

    const chosenScene = matched[0] ?? fallbackPool[i % Math.max(1, fallbackPool.length)];
    const availDur = chosenScene ? chosenScene.durationSec : opts.sourceMeta.durationSec;
    const sourceStart = chosenScene ? chosenScene.startSec : 0;
    const clipSourceDur = Math.min(blockDur, Math.max(0.8, availDur));
    const sourceEnd = Math.min(opts.sourceMeta.durationSec, sourceStart + clipSourceDur);

    const motion: TimelineClip['motion'] =
      preset.motionFrequency >= 0.8 || i % 2 === 0 ? motions[i % motions.length] : 'none';

    clips.push({
      clipId: `clip-${String(i + 1).padStart(3, '0')}`,
      sourceFile: opts.sourceFile,
      sourceStartSec: Number(sourceStart.toFixed(3)),
      sourceEndSec: Number(sourceEnd.toFixed(3)),
      outputStartSec: Number(outputCursor.toFixed(3)),
      outputEndSec: Number((outputCursor + blockDur).toFixed(3)),
      storyEventId: block.storyEventId,
      narrationBlockId: block.id,
      sceneRelevanceScore: matched.length > 0 ? 0.9 : 0.6,
      crop: null,
      zoom: { start: preset.zoomRange[0], end: preset.zoomRange[1] },
      motion,
      transitionIn: i === 0 ? 'fade' : preset.defaultTransition,
      transitionDurationSec: preset.transitionDurationSec,
      captionText: block.text,
      sfx:
        preset.sfxEnabled && (block.section === 'hook' || block.section === 'twist' || block.section === 'climax')
          ? 'whoosh'
          : 'none',
    });

    outputCursor += blockDur;
  }

  let subtitleSrtPath: string | undefined;
  let subtitleAssPath: string | undefined;
  if (opts.subtitleStyle !== 'none') {
    const subs = generateSubtitles(opts.script, opts.workDir, opts.subtitleStyle, width, height);
    subtitleSrtPath = subs.srtPath;
    subtitleAssPath = subs.assPath;
  }

  return {
    version: '2.0',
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
    backgroundMusicPath: opts.backgroundMusicPath ?? null,
    backgroundMusicVolume: opts.backgroundMusicVolume,
    sfxAssetsDir: opts.sfxAssetsDir ?? null,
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

/**
 * Builds the actual FFmpeg video filter chain implementing real motion effects
 * (zoom-in, zoom-out, pan-left, pan-right, punch-in), vertical/aspect reframing, and fades.
 */
export function buildClipVideoFilter(
  clip: TimelineClip,
  width: number,
  height: number,
  fps: number,
  isFirst: boolean,
  isLast: boolean
): string {
  const dur = Math.max(0.5, clip.outputEndSec - clip.outputStartSec);
  const overscanW = Math.round((width * 1.12) / 2) * 2;
  const overscanH = Math.round((height * 1.12) / 2) * 2;

  const filters: string[] = [];

  if (clip.motion === 'pan-left') {
    filters.push(`scale=${overscanW}:${overscanH}:force_original_aspect_ratio=increase`);
    filters.push(`crop=${width}:${height}:x='(in_w-out_w)*(1-min(t/${dur.toFixed(2)},1))':y='(in_h-out_h)/2'`);
  } else if (clip.motion === 'pan-right') {
    filters.push(`scale=${overscanW}:${overscanH}:force_original_aspect_ratio=increase`);
    filters.push(`crop=${width}:${height}:x='(in_w-out_w)*min(t/${dur.toFixed(2)},1)':y='(in_h-out_h)/2'`);
  } else if (clip.motion === 'punch-in') {
    const punchW = Math.round((width * 1.15) / 2) * 2;
    const punchH = Math.round((height * 1.15) / 2) * 2;
    filters.push(`scale=${punchW}:${punchH}:force_original_aspect_ratio=increase`);
    filters.push(`crop=${width}:${height}:x='(in_w-out_w)/2':y='(in_h-out_h)/2'`);
  } else if (clip.motion === 'zoom-in' || clip.motion === 'zoom-out') {
    const zStart = clip.motion === 'zoom-in' ? clip.zoom.start : clip.zoom.end;
    const zEnd = clip.motion === 'zoom-in' ? clip.zoom.end : clip.zoom.start;
    const totalFrames = Math.max(12, Math.round(dur * fps));
    const step = ((zEnd - zStart) / totalFrames).toFixed(5);
    filters.push(`scale=${overscanW}:${overscanH}:force_original_aspect_ratio=increase`);
    filters.push(`crop=${overscanW}:${overscanH}`);
    filters.push(
      `zoompan=z='${zStart.toFixed(3)}+(${step})*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=${width}x${height}:fps=${fps}`
    );
  } else {
    filters.push(`scale=${width}:${height}:force_original_aspect_ratio=increase`);
    filters.push(`crop=${width}:${height}`);
  }

  filters.push(`fps=${fps}`);
  const sourceDuration = Math.max(0, clip.sourceEndSec - clip.sourceStartSec);
  const missingDuration = Math.max(0, dur - sourceDuration);
  if (missingDuration > 0.05) {
    // Preserve narration timing when a selected source scene is shorter than its narration block.
    // Freeze the final decoded frame rather than allowing FFmpeg to silently shorten the clip.
    filters.push(`tpad=stop_mode=clone:stop_duration=${missingDuration.toFixed(3)}`);
  }
  if (isFirst) filters.push('fade=t=in:st=0:d=0.4');
  if (isLast) filters.push(`fade=t=out:st=${Math.max(0, dur - 0.5).toFixed(2)}:d=0.5`);
  filters.push('format=yuv420p');

  return filters.join(',');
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

  // 1. Render each clip in chunks with real motion, framing, and fades
  const renderedClipPaths: string[] = [];
  for (let i = 0; i < timeline.clips.length; i++) {
    const clip = timeline.clips[i];
    const outClipPath = path.join(clipsDir, `${clip.clipId}.mp4`);
    const targetDur = Math.max(0.5, clip.outputEndSec - clip.outputStartSec);
    const sourceDur = Math.max(0.5, clip.sourceEndSec - clip.sourceStartSec);

    const vf = buildClipVideoFilter(
      clip,
      timeline.width,
      timeline.height,
      timeline.fps,
      i === 0,
      i === timeline.clips.length - 1
    );

    await runFfmpeg(
      [
        '-ss',
        String(clip.sourceStartSec),
        '-t',
        String(Math.min(sourceDur, targetDur)),
        '-i',
        clip.sourceFile,
        '-vf',
        vf,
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
      ],
      { timeoutMs: 120_000 }
    );
    renderedClipPaths.push(outClipPath);
  }

  // 2. Concatenate rendered clips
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

  // 3. Master audio: real narration + optional real local BGM file with sidechain ducking (NEVER sine waves!)
  const mixedAudioPath = path.join(workDir, 'mixed-audio.m4a');
  const hasRealBgm = Boolean(
    timeline.backgroundMusicPath && fs.existsSync(timeline.backgroundMusicPath)
  );

  if (hasRealBgm && timeline.backgroundMusicPath) {
    const bgmVol = Math.min(0.4, Math.max(0.05, timeline.backgroundMusicVolume));
    await runFfmpeg([
      '-i',
      timeline.narrationAudioPath,
      '-stream_loop',
      '-1',
      '-i',
      timeline.backgroundMusicPath,
      '-filter_complex',
      `[0:a]loudnorm=I=-16:TP=-1.5:LRA=11,asplit=2[narr][sc];[1:a]atrim=duration=${timeline.totalDurationSec.toFixed(2)},volume=${bgmVol.toFixed(3)},afade=t=in:st=0:d=1.0,afade=t=out:st=${Math.max(0, timeline.totalDurationSec - 1.5).toFixed(2)}:d=1.5[bgm];[bgm][sc]sidechaincompress=threshold=0.04:ratio=6:attack=20:release=250[ducked];[narr][ducked]amix=inputs=2:duration=first:dropout_transition=2,alimiter=limit=0.95[aout]`,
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
      `loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.05,afade=t=out:st=${Math.max(0, timeline.totalDurationSec - 0.25).toFixed(2)}:d=0.25,alimiter=limit=0.95`,
      '-c:a',
      'aac',
      '-b:a',
      quality.audioBitrate,
      '-y',
      mixedAudioPath,
    ]);
  }

  // 4. Mux final MP4 with burned-in ASS captions when enabled
  if (timeline.subtitleAssPath && fs.existsSync(timeline.subtitleAssPath)) {
    const escapedAss = timeline.subtitleAssPath.replace(/\\/g, '/').replace(/:/g, '\\:');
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
    '-c:a',
    'aac',
    '-b:a',
    quality.audioBitrate,
    '-movflags',
    '+faststart',
    '-af',
    'loudnorm=I=-16:TP=-1.5:LRA=11,alimiter=limit=0.95,apad',
    '-t',
    String(trimmedDur.toFixed(3)),
    '-y',
    opts.outputPath,
  ]);

  return opts.outputPath;
}
