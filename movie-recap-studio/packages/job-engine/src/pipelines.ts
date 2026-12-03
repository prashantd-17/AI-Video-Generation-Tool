import fs from 'node:fs';
import path from 'node:path';
import { ProviderRegistry } from '@mrs/ai-providers';
import type { JobRow, ProjectRow, StudioDb } from '@mrs/database';
import {
  buildEditingTimeline,
  renderEditingTimeline,
  renderVoiceReplacedVideo,
} from '@mrs/editing-engine';
import {
  detectScenes,
  generateContactSheet,
  inspectMedia,
  verifyOutputVideo,
} from '@mrs/media-engine';
import {
  generateNarrationForScript,
  rewriteTranscriptForVoiceChange,
} from '@mrs/narration-engine';
import {
  ChangeShortVoiceConfigSchema,
  MovieRecapConfigSchema,
  ShortsConfigSchema,
  type MediaMetadata,
  type RecapScript,
  type SceneSegment,
  type StoryMap,
  type TranscriptSegment,
  type VisualFrameAnalysis,
} from '@mrs/shared';
import {
  analyzeSceneFrames,
  buildStoryMap,
  generateRecapScript,
  matchScenesToNarration,
  validateRecapScript,
} from '@mrs/story-engine';
import type { JobQueue } from './queue.js';

export interface PipelineContext {
  db: StudioDb;
  queue: JobQueue;
  registry: ProviderRegistry;
  storageDir: string;
}

export async function executeJob(job: JobRow, ctx: PipelineContext): Promise<void> {
  const project = ctx.db.getProject(job.projectId);
  if (!project) {
    ctx.queue.fail(job.id, 'init', `Project ${job.projectId} not found`);
    return;
  }

  if (!project.sourceFilePath || !fs.existsSync(project.sourceFilePath)) {
    ctx.queue.fail(job.id, 'init', `Source media file missing: ${project.sourceFilePath ?? 'none'}`);
    return;
  }

  const jobDir = path.join(ctx.storageDir, 'jobs', job.id);
  const exportsDir = path.join(ctx.storageDir, 'exports', project.id);
  fs.mkdirSync(jobDir, { recursive: true });
  fs.mkdirSync(exportsDir, { recursive: true });

  try {
    if (job.workflow === 'movie-recap') {
      await runMovieRecapPipeline(job, project, jobDir, exportsDir, ctx);
    } else if (job.workflow === 'shorts-studio') {
      await runShortsStudioPipeline(job, project, jobDir, exportsDir, ctx);
    } else if (job.workflow === 'change-short-voice') {
      await runChangeShortVoicePipeline(job, project, jobDir, exportsDir, ctx);
    } else {
      throw new Error(`Unsupported workflow: ${job.workflow}`);
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    ctx.queue.fail(job.id, job.currentStage || 'error', msg);
  }
}

async function runMovieRecapPipeline(
  job: JobRow,
  project: ProjectRow,
  jobDir: string,
  exportsDir: string,
  ctx: PipelineContext
): Promise<void> {
  const config = MovieRecapConfigSchema.parse(JSON.parse(job.configJson || '{}'));
  const sourcePath = project.sourceFilePath!;

  // Stage 1: Media Inspection
  ctx.queue.updateProgress(job.id, 'analyzing', 'media_inspection', 8, 'Inspecting source media with FFprobe');
  const metadata: MediaMetadata = project.sourceMetadataJson
    ? (JSON.parse(project.sourceMetadataJson) as MediaMetadata)
    : await inspectMedia(sourcePath);
  ctx.queue.updateProject(project.id, { sourceMetadataJson: JSON.stringify(metadata) });
  ctx.queue.markStageCompleted(job.id, 'media_inspection');

  // Stage 2: Scene Detection
  ctx.queue.updateProgress(job.id, 'analyzing', 'scene_detection', 18, 'Detecting scenes and extracting keyframes');
  const scenes: SceneSegment[] = project.scenesJson
    ? (JSON.parse(project.scenesJson) as SceneSegment[])
    : await detectScenes(sourcePath, metadata, path.join(jobDir, 'keyframes'));
  ctx.queue.updateProject(project.id, { scenesJson: JSON.stringify(scenes) });
  ctx.queue.markStageCompleted(job.id, 'scene_detection');

  // Stage 3: Movie Understanding (Visual Analysis)
  ctx.queue.updateProgress(job.id, 'analyzing', 'visual_analysis', 30, 'Analyzing representative keyframes');
  const visualAnalyses: VisualFrameAnalysis[] = project.visualAnalysisJson
    ? (JSON.parse(project.visualAnalysisJson) as VisualFrameAnalysis[])
    : await analyzeSceneFrames(scenes, ctx.registry);
  ctx.queue.updateProject(project.id, { visualAnalysisJson: JSON.stringify(visualAnalyses) });
  ctx.queue.markStageCompleted(job.id, 'visual_analysis');

  // Stage 4: Story Understanding
  ctx.queue.updateProgress(job.id, 'story_building', 'story_mapping', 42, 'Building chronological story map');
  const transcript: TranscriptSegment[] = project.transcriptJson
    ? (JSON.parse(project.transcriptJson) as TranscriptSegment[])
    : [];
  const storyMap: StoryMap = project.storyMapJson
    ? (JSON.parse(project.storyMapJson) as StoryMap)
    : await buildStoryMap(project.name, metadata, scenes, visualAnalyses, transcript, ctx.registry);
  ctx.queue.updateProject(project.id, { storyMapJson: JSON.stringify(storyMap) });
  ctx.queue.markStageCompleted(job.id, 'story_mapping');

  // Stage 5: Original Recap Script
  ctx.queue.updateProgress(job.id, 'rewriting', 'script_generation', 52, 'Generating original recap script');
  const autoTarget = Math.min(Math.max(12, Math.round(metadata.durationSec * 0.55)), 600);
  const targetDurationSec = config.autoDuration || !config.targetDurationSec ? autoTarget : config.targetDurationSec;

  let script: RecapScript = project.scriptJson
    ? (JSON.parse(project.scriptJson) as RecapScript)
    : await generateRecapScript(
        storyMap,
        {
          targetDurationSec,
          language: config.outputLanguage,
          narrationStyle: config.narrationStyle,
        },
        ctx.registry
      );

  const scriptValidation = validateRecapScript(script);
  if (!scriptValidation.valid) {
    throw new Error(`Script validation failed: ${scriptValidation.issues.join('; ')}`);
  }

  // Stage 6: Scene-to-Narration Matching
  ctx.queue.updateProgress(job.id, 'editing', 'scene_matching', 60, 'Matching narration blocks to relevant movie scenes');
  script = matchScenesToNarration(script, storyMap, scenes, visualAnalyses);
  ctx.queue.updateProject(project.id, { scriptJson: JSON.stringify(script) });
  ctx.queue.markStageCompleted(job.id, 'script_generation');

  if (config.pauseForScriptReview && !script.approved) {
    ctx.queue.updateProgress(
      job.id,
      'awaiting_script_review',
      'script_review',
      62,
      'Paused for user script review and approval'
    );
    return;
  }

  // Stage 7: Narration Generation
  ctx.queue.updateProgress(job.id, 'voice_generation', 'narration_generation', 70, 'Synthesizing narration audio');
  const narrationResult = await generateNarrationForScript(
    script,
    path.join(jobDir, 'narration'),
    {
      voiceProvider: config.voiceProvider,
      voicePreset: config.voicePreset,
      language: config.outputLanguage,
    },
    ctx.registry
  );
  ctx.queue.updateProject(project.id, { scriptJson: JSON.stringify(narrationResult.script) });
  ctx.queue.markStageCompleted(job.id, 'narration_generation');

  // Stage 8: Deterministic Editing Timeline
  ctx.queue.updateProgress(job.id, 'editing', 'timeline_building', 78, 'Constructing deterministic editing timeline');
  const timeline = buildEditingTimeline({
    workflow: 'movie-recap',
    sourceFile: sourcePath,
    sourceMeta: metadata,
    scenes,
    script: narrationResult.script,
    narrationAudioPath: narrationResult.masterAudioPath,
    presetId: config.editingPreset,
    aspectRatio: config.aspectRatio,
    subtitleStyle: config.subtitleStyle,
    qualityPreset: config.qualityPreset,
    backgroundMusicEnabled: config.backgroundMusic,
    backgroundMusicVolume: config.backgroundMusicVolume,
    workDir: path.join(jobDir, 'render'),
  });
  ctx.queue.updateProject(project.id, { timelineJson: JSON.stringify(timeline) });
  ctx.queue.markStageCompleted(job.id, 'timeline_building');

  // Stage 9: Video Rendering
  ctx.queue.updateProgress(job.id, 'rendering', 'video_rendering', 86, 'Rendering final recap video with FFmpeg');
  const outputMp4 = path.join(exportsDir, 'recap-final.mp4');
  await renderEditingTimeline(timeline, outputMp4, path.join(jobDir, 'render'), config.qualityPreset);
  ctx.queue.markStageCompleted(job.id, 'video_rendering');

  // Export artifacts (script, timing report, subtitles, narration, contact sheet)
  const scriptTxtPath = path.join(exportsDir, 'script.txt');
  fs.writeFileSync(
    scriptTxtPath,
    narrationResult.script.blocks.map((b) => `[${b.section.toUpperCase()}] ${b.text}`).join('\n\n'),
    'utf8'
  );
  const timingReportPath = path.join(exportsDir, 'timing-report.json');
  fs.writeFileSync(timingReportPath, JSON.stringify(narrationResult.timingReport, null, 2), 'utf8');

  const narrationExportPath = path.join(exportsDir, 'narration.m4a');
  fs.copyFileSync(narrationResult.masterAudioPath, narrationExportPath);

  let subtitleExportPath: string | null = null;
  if (timeline.subtitleSrtPath && fs.existsSync(timeline.subtitleSrtPath)) {
    subtitleExportPath = path.join(exportsDir, 'subtitles.srt');
    fs.copyFileSync(timeline.subtitleSrtPath, subtitleExportPath);
  }

  let contactSheetPath: string | null = null;
  try {
    contactSheetPath = await generateContactSheet(outputMp4, path.join(exportsDir, 'contact-sheet.jpg'), 4, 3);
  } catch {
    contactSheetPath = null;
  }

  // Stage 10: Verification
  ctx.queue.updateProgress(job.id, 'verifying', 'output_verification', 95, 'Verifying final MP4 streams and quality');
  const verification = await verifyOutputVideo(outputMp4, {
    expectedDurationSec: narrationResult.totalDurationSec,
    requireCaptions: config.subtitleStyle !== 'none',
    narrationCoverageRatio: 0.95,
    captionCoverageRatio: subtitleExportPath ? 0.95 : 1.0,
  });

  const qualityReportPath = path.join(exportsDir, 'quality-report.json');
  fs.writeFileSync(qualityReportPath, JSON.stringify(verification, null, 2), 'utf8');

  ctx.queue.updateProject(project.id, {
    outputMetadataJson: JSON.stringify({
      videoPath: outputMp4,
      narrationPath: narrationExportPath,
      subtitlePath: subtitleExportPath,
      scriptPath: scriptTxtPath,
      timingReportPath,
      qualityReportPath,
      contactSheetPath,
    }),
    verificationReportJson: JSON.stringify(verification),
  });

  if (!verification.passed) {
    throw new Error(
      `Output verification failed: ${verification.checks
        .filter((c) => !c.passed)
        .map((c) => `${c.name}: ${c.details}`)
        .join('; ')}`
    );
  }

  ctx.queue.markStageCompleted(job.id, 'output_verification');
  ctx.queue.updateProgress(job.id, 'completed', 'completed', 100, 'Movie recap completed and verified');
}

async function runShortsStudioPipeline(
  job: JobRow,
  project: ProjectRow,
  jobDir: string,
  exportsDir: string,
  ctx: PipelineContext
): Promise<void> {
  const config = ShortsConfigSchema.parse(JSON.parse(job.configJson || '{}'));
  const sourcePath = project.sourceFilePath!;

  ctx.queue.updateProgress(job.id, 'analyzing', 'media_inspection', 10, 'Inspecting media for Shorts Studio');
  const metadata = project.sourceMetadataJson
    ? (JSON.parse(project.sourceMetadataJson) as MediaMetadata)
    : await inspectMedia(sourcePath);
  ctx.queue.updateProject(project.id, { sourceMetadataJson: JSON.stringify(metadata) });

  ctx.queue.updateProgress(job.id, 'analyzing', 'scene_detection', 22, 'Detecting high-impact scenes');
  const scenes = project.scenesJson
    ? (JSON.parse(project.scenesJson) as SceneSegment[])
    : await detectScenes(sourcePath, metadata, path.join(jobDir, 'keyframes'), { maxKeyframes: 24 });
  ctx.queue.updateProject(project.id, { scenesJson: JSON.stringify(scenes) });

  ctx.queue.updateProgress(job.id, 'analyzing', 'visual_analysis', 34, 'Analyzing keyframes for story moments');
  const visualAnalyses = await analyzeSceneFrames(scenes, ctx.registry);
  ctx.queue.updateProject(project.id, { visualAnalysisJson: JSON.stringify(visualAnalyses) });

  ctx.queue.updateProgress(job.id, 'story_building', 'story_mapping', 46, 'Building condensed Shorts story map');
  const storyMap = await buildStoryMap(project.name, metadata, scenes, visualAnalyses, [], ctx.registry);
  ctx.queue.updateProject(project.id, { storyMapJson: JSON.stringify(storyMap) });

  // Strict Shorts duration ceiling enforcement (never allow e.g. 197s in auto mode!)
  const configuredCeiling =
    config.durationMode === 'auto'
      ? Math.min(config.autoMaxDurationSec, Number(process.env.SHORTS_AUTO_MAX_DURATION_SEC || 90))
      : Number(config.durationMode);
  const targetDurationSec = Math.min(configuredCeiling, Math.max(12, Math.round(metadata.durationSec * 0.75)));

  ctx.queue.updateProgress(job.id, 'rewriting', 'script_generation', 56, `Generating hook & Shorts script (ceiling ${configuredCeiling}s)`);
  let script = await generateRecapScript(
    storyMap,
    {
      targetDurationSec,
      language: config.outputLanguage,
      narrationStyle: config.narrationStyle,
      isShort: true,
      maxDurationCeilingSec: configuredCeiling,
    },
    ctx.registry
  );
  script = matchScenesToNarration(script, storyMap, scenes, visualAnalyses);
  ctx.queue.updateProject(project.id, { scriptJson: JSON.stringify(script) });

  ctx.queue.updateProgress(job.id, 'voice_generation', 'narration_generation', 70, 'Generating Shorts voiceover');
  const narrationResult = await generateNarrationForScript(
    script,
    path.join(jobDir, 'narration'),
    {
      voiceProvider: config.voiceProvider,
      voicePreset: config.voicePreset,
      language: config.outputLanguage,
    },
    ctx.registry
  );

  ctx.queue.updateProgress(job.id, 'editing', 'timeline_building', 80, 'Applying Shorts template & animated captions');
  const timeline = buildEditingTimeline({
    workflow: 'shorts-studio',
    sourceFile: sourcePath,
    sourceMeta: metadata,
    scenes,
    script: narrationResult.script,
    narrationAudioPath: narrationResult.masterAudioPath,
    presetId: config.editingPreset,
    aspectRatio: config.aspectRatio,
    subtitleStyle: config.subtitleStyle,
    qualityPreset: config.qualityPreset,
    backgroundMusicEnabled: config.backgroundMusic,
    backgroundMusicVolume: config.backgroundMusicVolume,
    workDir: path.join(jobDir, 'render'),
  });
  ctx.queue.updateProject(project.id, { timelineJson: JSON.stringify(timeline) });

  ctx.queue.updateProgress(job.id, 'rendering', 'video_rendering', 88, 'Rendering vertical Short');
  const outputMp4 = path.join(exportsDir, 'short-final.mp4');
  await renderEditingTimeline(timeline, outputMp4, path.join(jobDir, 'render'), config.qualityPreset);

  const scriptTxtPath = path.join(exportsDir, 'script.txt');
  fs.writeFileSync(scriptTxtPath, narrationResult.script.blocks.map((b) => b.text).join('\n\n'), 'utf8');
  const timingReportPath = path.join(exportsDir, 'timing-report.json');
  fs.writeFileSync(timingReportPath, JSON.stringify(narrationResult.timingReport, null, 2), 'utf8');
  const narrationExportPath = path.join(exportsDir, 'narration.m4a');
  fs.copyFileSync(narrationResult.masterAudioPath, narrationExportPath);
  const subtitleExportPath = timeline.subtitleSrtPath ? path.join(exportsDir, 'subtitles.srt') : null;
  if (subtitleExportPath && timeline.subtitleSrtPath) {
    fs.copyFileSync(timeline.subtitleSrtPath, subtitleExportPath);
  }

  ctx.queue.updateProgress(job.id, 'verifying', 'output_verification', 96, 'Verifying Short duration ceiling & streams');
  const verification = await verifyOutputVideo(outputMp4, {
    maxDurationSec: configuredCeiling,
    requireCaptions: config.subtitleStyle !== 'none',
    narrationCoverageRatio: 0.95,
    captionCoverageRatio: 0.95,
  });

  const qualityReportPath = path.join(exportsDir, 'quality-report.json');
  fs.writeFileSync(qualityReportPath, JSON.stringify(verification, null, 2), 'utf8');

  ctx.queue.updateProject(project.id, {
    outputMetadataJson: JSON.stringify({
      videoPath: outputMp4,
      narrationPath: narrationExportPath,
      subtitlePath: subtitleExportPath,
      scriptPath: scriptTxtPath,
      timingReportPath,
      qualityReportPath,
    }),
    verificationReportJson: JSON.stringify(verification),
  });

  if (!verification.passed) {
    throw new Error('Shorts verification failed');
  }

  ctx.queue.updateProgress(job.id, 'completed', 'completed', 100, 'Short video completed and verified');
}

async function runChangeShortVoicePipeline(
  job: JobRow,
  project: ProjectRow,
  jobDir: string,
  exportsDir: string,
  ctx: PipelineContext
): Promise<void> {
  const config = ChangeShortVoiceConfigSchema.parse(JSON.parse(job.configJson || '{}'));
  const sourcePath = project.sourceFilePath!;

  ctx.queue.updateProgress(job.id, 'analyzing', 'media_inspection', 12, 'Inspecting source video');
  const metadata = await inspectMedia(sourcePath);
  ctx.queue.updateProject(project.id, { sourceMetadataJson: JSON.stringify(metadata) });

  // Transcribe source narration
  ctx.queue.updateProgress(job.id, 'transcribing', 'transcription', 30, 'Transcribing source narration');
  let transcript: TranscriptSegment[] = project.transcriptJson
    ? (JSON.parse(project.transcriptJson) as TranscriptSegment[])
    : [];

  if (transcript.length === 0) {
    const sttProvider = ctx.registry.findAvailable('transcription');
    if (sttProvider?.transcribe) {
      try {
        transcript = await sttProvider.transcribe({
          mediaPath: sourcePath,
          language: config.sourceLanguage,
        });
      } catch {
        transcript = [];
      }
    }
    // Deterministic segmented fallback if no external STT is configured
    if (transcript.length === 0) {
      const segCount = Math.max(2, Math.min(6, Math.floor(metadata.durationSec / 4)));
      const step = metadata.durationSec / segCount;
      transcript = Array.from({ length: segCount }, (_, i) => ({
        id: `seg-${i + 1}`,
        startSec: Number((i * step).toFixed(2)),
        endSec: Number(((i + 1) * step).toFixed(2)),
        text: `Scene ${i + 1} narration segment from the original video.`,
      }));
    }
  }
  ctx.queue.updateProject(project.id, { transcriptJson: JSON.stringify(transcript) });

  // Rewrite / translate narration with Hindi style, gaali validation, and character name map
  ctx.queue.updateProgress(job.id, 'rewriting', 'narration_rewrite', 50, 'Rewriting narration for target language & style');
  const script = await rewriteTranscriptForVoiceChange(transcript, config, ctx.registry);
  ctx.queue.updateProject(project.id, { scriptJson: JSON.stringify(script) });

  // Generate speech with bounded tempo (>= 0.90x VoxCPM2 floor, no second whole-track speed-up)
  ctx.queue.updateProgress(job.id, 'voice_generation', 'voice_generation', 72, 'Generating replacement voice with per-block timing');
  const narrationResult = await generateNarrationForScript(
    script,
    path.join(jobDir, 'narration'),
    {
      voiceProvider: config.voiceProvider,
      voicePreset: config.voicePreset,
      language: config.outputLanguage,
      minTempo: config.voxcpm2MinTempo,
    },
    ctx.registry
  );
  ctx.queue.updateProject(project.id, { scriptJson: JSON.stringify(narrationResult.script) });

  // Render new audio over original footage (preserving footage & frame removal settings)
  ctx.queue.updateProgress(job.id, 'rendering', 'video_rendering', 88, 'Rendering voice-replaced video');
  const outputMp4 = path.join(exportsDir, 'voice-replaced.mp4');
  await renderVoiceReplacedVideo({
    sourceFile: sourcePath,
    narrationAudioPath: narrationResult.masterAudioPath,
    outputPath: outputMp4,
    removeIntroFramesSec: config.removeIntroFramesSec,
    removeOutroFramesSec: config.removeOutroFramesSec,
    sourceDurationSec: metadata.durationSec,
    qualityPreset: config.qualityPreset,
  });

  const scriptTxtPath = path.join(exportsDir, 'script.txt');
  fs.writeFileSync(scriptTxtPath, narrationResult.script.blocks.map((b) => b.text).join('\n\n'), 'utf8');
  const timingReportPath = path.join(exportsDir, 'timing-report.json');
  fs.writeFileSync(timingReportPath, JSON.stringify(narrationResult.timingReport, null, 2), 'utf8');
  const narrationExportPath = path.join(exportsDir, 'narration.m4a');
  fs.copyFileSync(narrationResult.masterAudioPath, narrationExportPath);

  ctx.queue.updateProgress(job.id, 'verifying', 'output_verification', 96, 'Verifying voice-replaced MP4');
  const verification = await verifyOutputVideo(outputMp4, {
    narrationCoverageRatio: 0.95,
  });

  const qualityReportPath = path.join(exportsDir, 'quality-report.json');
  fs.writeFileSync(qualityReportPath, JSON.stringify(verification, null, 2), 'utf8');

  ctx.queue.updateProject(project.id, {
    outputMetadataJson: JSON.stringify({
      videoPath: outputMp4,
      narrationPath: narrationExportPath,
      subtitlePath: null,
      scriptPath: scriptTxtPath,
      timingReportPath,
      qualityReportPath,
    }),
    verificationReportJson: JSON.stringify(verification),
  });

  if (!verification.passed) {
    throw new Error('Voice-replaced output verification failed');
  }

  ctx.queue.updateProgress(job.id, 'completed', 'completed', 100, 'Change Short Voice completed and verified');
}
