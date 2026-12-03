import { sqliteTable, text, integer, real } from 'drizzle-orm/sqlite-core';

export const projects = sqliteTable('projects', {
  id: text('id').primaryKey(),
  name: text('name').notNull(),
  workflow: text('workflow').notNull(), // 'movie-recap' | 'shorts-studio' | 'change-short-voice'
  sourceFilePath: text('source_file_path'),
  sourceFileName: text('source_file_name'),
  sourceMetadataJson: text('source_metadata_json'),
  configJson: text('config_json').notNull(),
  scenesJson: text('scenes_json'),
  visualAnalysisJson: text('visual_analysis_json'),
  transcriptJson: text('transcript_json'),
  storyMapJson: text('story_map_json'),
  scriptJson: text('script_json'),
  timelineJson: text('timeline_json'),
  outputMetadataJson: text('output_metadata_json'),
  verificationReportJson: text('verification_report_json'),
  createdAt: text('created_at').notNull(),
  updatedAt: text('updated_at').notNull(),
});

export const jobs = sqliteTable('jobs', {
  id: text('id').primaryKey(),
  projectId: text('project_id')
    .notNull()
    .references(() => projects.id, { onDelete: 'cascade' }),
  workflow: text('workflow').notNull(),
  status: text('status').notNull().default('queued'),
  progress: real('progress').notNull().default(0),
  currentStage: text('current_stage').notNull().default('queued'),
  completedStagesJson: text('completed_stages_json').notNull().default('[]'),
  configJson: text('config_json').notNull(),
  errorMessage: text('error_message'),
  retryCount: integer('retry_count').notNull().default(0),
  maxRetries: integer('max_retries').notNull().default(3),
  workerId: text('worker_id'),
  startedAt: text('started_at'),
  completedAt: text('completed_at'),
  createdAt: text('created_at').notNull(),
  updatedAt: text('updated_at').notNull(),
});

export const jobLogs = sqliteTable('job_logs', {
  id: integer('id').primaryKey({ autoIncrement: true }),
  jobId: text('job_id')
    .notNull()
    .references(() => jobs.id, { onDelete: 'cascade' }),
  level: text('level').notNull().default('info'),
  stage: text('stage').notNull(),
  message: text('message').notNull(),
  createdAt: text('created_at').notNull(),
});

export const cacheEntries = sqliteTable('cache_entries', {
  key: text('key').primaryKey(),
  stage: text('stage').notNull(),
  payloadJson: text('payload_json').notNull(),
  createdAt: text('created_at').notNull(),
});

export const appSettings = sqliteTable('app_settings', {
  key: text('key').primaryKey(),
  valueJson: text('value_json').notNull(),
  updatedAt: text('updated_at').notNull(),
});

export type ProjectRow = typeof projects.$inferSelect;
export type NewProjectRow = typeof projects.$inferInsert;
export type JobRow = typeof jobs.$inferSelect;
export type NewJobRow = typeof jobs.$inferInsert;
export type JobLogRow = typeof jobLogs.$inferSelect;
