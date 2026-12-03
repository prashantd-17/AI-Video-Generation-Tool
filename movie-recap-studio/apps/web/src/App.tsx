import React, { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Clapperboard,
  Film,
  FolderKanban,
  LayoutDashboard,
  Mic,
  Settings,
  Sparkles,
  Upload,
  Play,
  Download,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Clock,
  Scissors,
  Trash2,
} from 'lucide-react';
import { api, type ProjectItem } from './lib/api';

type NavTab = 'dashboard' | 'recap' | 'shorts' | 'voice' | 'projects' | 'settings';

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>('dashboard');
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);

  const healthQuery = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 15000 });
  const providersQuery = useQuery({ queryKey: ['providers'], queryFn: api.providers });
  const projectsQuery = useQuery({
    queryKey: ['projects'],
    queryFn: api.listProjects,
    refetchInterval: 4000,
  });
  const jobsQuery = useQuery({
    queryKey: ['jobs'],
    queryFn: api.listJobs,
    refetchInterval: 2500,
  });

  const navItems: Array<{ id: NavTab; label: string; icon: React.ReactNode }> = [
    { id: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'recap', label: 'Movie Recap Studio', icon: <Film className="w-4 h-4" /> },
    { id: 'shorts', label: 'Shorts Studio', icon: <Scissors className="w-4 h-4" /> },
    { id: 'voice', label: 'Change Short Voice', icon: <Mic className="w-4 h-4" /> },
    { id: 'projects', label: 'Saved Projects', icon: <FolderKanban className="w-4 h-4" /> },
    { id: 'settings', label: 'Providers & Settings', icon: <Settings className="w-4 h-4" /> },
  ];

  const openProject = (proj: ProjectItem) => {
    setSelectedProjectId(proj.id);
    if (proj.workflow === 'movie-recap') setActiveTab('recap');
    else if (proj.workflow === 'shorts-studio') setActiveTab('shorts');
    else setActiveTab('voice');
  };

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 flex">
      {/* Sidebar */}
      <aside className="w-64 border-r border-zinc-800/80 bg-zinc-950/90 flex flex-col justify-between p-4 shrink-0">
        <div>
          <div className="flex items-center gap-2.5 px-2 py-3 mb-6">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-amber-500 to-rose-600 flex items-center justify-center shadow-lg shadow-amber-500/20">
              <Clapperboard className="w-5 h-5 text-zinc-950" />
            </div>
            <div>
              <h1 className="font-bold text-sm tracking-wide text-zinc-100">MOVIE RECAP</h1>
              <p className="text-[11px] text-amber-400 font-medium tracking-widest uppercase">Studio Pro</p>
            </div>
          </div>

          <nav className="space-y-1">
            {navItems.map((item) => (
              <button
                key={item.id}
                onClick={() => setActiveTab(item.id)}
                className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                  activeTab === item.id
                    ? 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
                    : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900'
                }`}
              >
                {item.icon}
                {item.label}
              </button>
            ))}
          </nav>
        </div>

        <div className="p-3 rounded-xl bg-zinc-900/70 border border-zinc-800 text-xs space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-zinc-400">FFmpeg Engine</span>
            <span
              className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                healthQuery.data?.media.available
                  ? 'bg-emerald-500/15 text-emerald-400'
                  : 'bg-rose-500/15 text-rose-400'
              }`}
            >
              {healthQuery.data?.media.available ? 'READY' : 'MISSING'}
            </span>
          </div>
          <div className="flex items-center justify-between text-zinc-500">
            <span>Active Jobs</span>
            <span className="text-zinc-200 font-medium">
              {jobsQuery.data?.jobs.filter((j) => !['completed', 'failed', 'cancelled'].includes(j.status)).length ?? 0}
            </span>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-y-auto p-6 lg:p-8">
        {activeTab === 'dashboard' && (
          <DashboardView
            projects={projectsQuery.data?.projects ?? []}
            jobs={jobsQuery.data?.jobs ?? []}
            providers={providersQuery.data?.providers ?? []}
            onNavigate={setActiveTab}
            onOpenProject={openProject}
          />
        )}

        {activeTab === 'recap' && (
          <WorkflowWorkspace
            workflow="movie-recap"
            title="Movie Recap Studio"
            subtitle="Understand full movies, build chronological story maps, generate original narration, match scenes, and render cinematic recaps."
            selectedProjectId={selectedProjectId}
            onSelectProject={setSelectedProjectId}
          />
        )}

        {activeTab === 'shorts' && (
          <WorkflowWorkspace
            workflow="shorts-studio"
            title="Shorts Studio"
            subtitle="Create viral vertical recaps with strict 60s / 70s / 100s or automatic ceiling enforcement, hooks, and animated captions."
            selectedProjectId={selectedProjectId}
            onSelectProject={setSelectedProjectId}
          />
        )}

        {activeTab === 'voice' && (
          <WorkflowWorkspace
            workflow="change-short-voice"
            title="Change Short Voice"
            subtitle="Preserve original footage and timing while replacing narration in Clean, Mild Desi, or Masaledar Desi Hindi."
            selectedProjectId={selectedProjectId}
            onSelectProject={setSelectedProjectId}
          />
        )}

        {activeTab === 'projects' && (
          <SavedProjectsView
            projects={projectsQuery.data?.projects ?? []}
            onOpenProject={openProject}
          />
        )}

        {activeTab === 'settings' && (
          <ProvidersSettingsView providers={providersQuery.data?.providers ?? []} />
        )}
      </main>
    </div>
  );
}

function DashboardView({
  projects,
  jobs,
  providers,
  onNavigate,
  onOpenProject,
}: {
  projects: ProjectItem[];
  jobs: Array<{ id: string; projectId: string; workflow: string; status: string; progress: number; currentStage: string; errorMessage: string | null }>;
  providers: Array<{ id: string; name: string; available: boolean; capabilities: string[] }>;
  onNavigate: (tab: NavTab) => void;
  onOpenProject: (p: ProjectItem) => void;
}) {
  const qc = useQueryClient();

  return (
    <div className="max-w-6xl mx-auto space-y-8">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">Production Control Center</h2>
        <p className="text-zinc-400 text-sm mt-1">
          Launch an independent AI video workflow or monitor active renders.
        </p>
      </div>

      {/* 3 Independent Workflow Launch Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <button
          onClick={() => onNavigate('recap')}
          className="text-left p-5 rounded-2xl bg-gradient-to-br from-zinc-900 to-zinc-950 border border-zinc-800 hover:border-amber-500/50 transition-all group"
        >
          <div className="w-10 h-10 rounded-xl bg-amber-500/15 text-amber-400 flex items-center justify-center mb-4">
            <Film className="w-5 h-5" />
          </div>
          <h3 className="font-semibold text-base group-hover:text-amber-300">Movie Recap Studio</h3>
          <p className="text-xs text-zinc-400 mt-1.5 leading-relaxed">
            Full 10-stage pipeline: scene detection, story mapping, original script, scene matching & cinematic render.
          </p>
        </button>

        <button
          onClick={() => onNavigate('shorts')}
          className="text-left p-5 rounded-2xl bg-gradient-to-br from-zinc-900 to-zinc-950 border border-zinc-800 hover:border-rose-500/50 transition-all group"
        >
          <div className="w-10 h-10 rounded-xl bg-rose-500/15 text-rose-400 flex items-center justify-center mb-4">
            <Scissors className="w-5 h-5" />
          </div>
          <h3 className="font-semibold text-base group-hover:text-rose-300">Shorts Studio</h3>
          <p className="text-xs text-zinc-400 mt-1.5 leading-relaxed">
            High-retention 9:16 Shorts with 60s/70s/100s/Auto ceiling, hooks, karaoke captions & music ducking.
          </p>
        </button>

        <button
          onClick={() => onNavigate('voice')}
          className="text-left p-5 rounded-2xl bg-gradient-to-br from-zinc-900 to-zinc-950 border border-zinc-800 hover:border-sky-500/50 transition-all group"
        >
          <div className="w-10 h-10 rounded-xl bg-sky-500/15 text-sky-400 flex items-center justify-center mb-4">
            <Mic className="w-5 h-5" />
          </div>
          <h3 className="font-semibold text-base group-hover:text-sky-300">Change Short Voice</h3>
          <p className="text-xs text-zinc-400 mt-1.5 leading-relaxed">
            Replace narration over original footage with Devanagari Hindi styles, name mapping & VoxCPM2 timing.
          </p>
        </button>
      </div>

      {/* Active Jobs & Provider Status */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5">
          <div className="flex items-center justify-between mb-4">
            <h3 className="font-semibold text-sm flex items-center gap-2">
              <Clock className="w-4 h-4 text-amber-400" /> Processing Queue
            </h3>
            <span className="text-xs text-zinc-500">{jobs.length} total</span>
          </div>
          {jobs.length === 0 ? (
            <p className="text-xs text-zinc-500 py-6 text-center">No jobs yet. Start a workflow above.</p>
          ) : (
            <div className="space-y-3">
              {jobs.slice(0, 6).map((job) => (
                <div
                  key={job.id}
                  className="p-3 rounded-xl bg-zinc-950/80 border border-zinc-800/80 flex items-center justify-between gap-4"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-mono text-zinc-400">{job.id}</span>
                      <span className="text-[10px] uppercase px-2 py-0.5 rounded bg-zinc-800 text-zinc-300">
                        {job.workflow}
                      </span>
                      <span
                        className={`text-[10px] uppercase px-2 py-0.5 rounded font-semibold ${
                          job.status === 'completed'
                            ? 'bg-emerald-500/15 text-emerald-400'
                            : job.status === 'failed'
                              ? 'bg-rose-500/15 text-rose-400'
                              : 'bg-amber-500/15 text-amber-300'
                        }`}
                      >
                        {job.status}
                      </span>
                    </div>
                    <div className="mt-2 h-1.5 bg-zinc-800 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-amber-500 transition-all"
                        style={{ width: `${job.progress}%` }}
                      />
                    </div>
                    {job.errorMessage && (
                      <p className="text-[11px] text-rose-400 mt-1 truncate">{job.errorMessage}</p>
                    )}
                  </div>
                  {job.status === 'failed' && (
                    <button
                      onClick={async () => {
                        await api.retryJob(job.id);
                        qc.invalidateQueries({ queryKey: ['jobs'] });
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-amber-500/20 text-amber-300 text-xs hover:bg-amber-500/30 flex items-center gap-1"
                    >
                      <RefreshCw className="w-3 h-3" /> Resume
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5">
          <h3 className="font-semibold text-sm mb-4 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-amber-400" /> AI Providers
          </h3>
          <div className="space-y-2.5">
            {providers.map((p) => (
              <div
                key={p.id}
                className="flex items-center justify-between text-xs p-2.5 rounded-lg bg-zinc-950/70 border border-zinc-800/70"
              >
                <div>
                  <p className="font-medium text-zinc-200">{p.name}</p>
                  <p className="text-[10px] text-zinc-500">{p.capabilities.join(' · ')}</p>
                </div>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                    p.available
                      ? 'bg-emerald-500/15 text-emerald-400'
                      : 'bg-zinc-800 text-zinc-500'
                  }`}
                >
                  {p.available ? 'Online' : 'Unconfigured'}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Recent Projects */}
      <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5">
        <h3 className="font-semibold text-sm mb-4">Recent Projects</h3>
        {projects.length === 0 ? (
          <p className="text-xs text-zinc-500">No saved projects yet.</p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {projects.slice(0, 6).map((p) => (
              <button
                key={p.id}
                onClick={() => onOpenProject(p)}
                className="text-left p-3.5 rounded-xl bg-zinc-950/80 border border-zinc-800 hover:border-amber-500/40 transition-colors"
              >
                <div className="flex items-center justify-between">
                  <span className="font-medium text-sm truncate">{p.name}</span>
                  <span className="text-[10px] uppercase px-2 py-0.5 rounded bg-zinc-800 text-zinc-400">
                    {p.workflow}
                  </span>
                </div>
                <p className="text-[11px] text-zinc-500 mt-1 truncate">
                  {p.sourceFileName || 'No video uploaded yet'}
                </p>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function WorkflowWorkspace({
  workflow,
  title,
  subtitle,
  selectedProjectId,
  onSelectProject,
}: {
  workflow: 'movie-recap' | 'shorts-studio' | 'change-short-voice';
  title: string;
  subtitle: string;
  selectedProjectId: string | null;
  onSelectProject: (id: string | null) => void;
}) {
  const qc = useQueryClient();
  const [projectName, setProjectName] = useState('');
  const [uploading, setUploading] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Workflow-specific configuration state
  const [outputLanguage, setOutputLanguage] = useState(workflow === 'change-short-voice' ? 'hi' : 'en');
  const [editingPreset, setEditingPreset] = useState(
    workflow === 'shorts-studio' ? 'fast-paced-shorts' : 'cinematic-recap'
  );
  const [aspectRatio, setAspectRatio] = useState(workflow === 'shorts-studio' ? '9:16' : '16:9');
  const [subtitleStyle, setSubtitleStyle] = useState(
    workflow === 'shorts-studio' ? 'karaoke-highlight' : 'cinematic'
  );
  const [qualityPreset, setQualityPreset] = useState('balanced');
  const [durationMode, setDurationMode] = useState<'60' | '70' | '100' | 'auto'>('60');
  const [autoMaxDurationSec, setAutoMaxDurationSec] = useState(90);
  const [backgroundMusic, setBackgroundMusic] = useState(true);
  const [pauseForScriptReview, setPauseForScriptReview] = useState(false);

  // Change Short Voice specific state
  const [csvTab, setCsvTab] = useState<'shorts' | 'movie-explanation'>('shorts');
  const [hindiStyle, setHindiStyle] = useState<'clean-hindi' | 'mild-desi-hindi' | 'masaledar-desi-hindi'>(
    'masaledar-desi-hindi'
  );
  const [allowGaalis, setAllowGaalis] = useState(false);
  const [charFrom, setCharFrom] = useState('');
  const [charTo, setCharTo] = useState('');
  const [characterNameMap, setCharacterNameMap] = useState<Record<string, string>>({});
  const [removeIntroFramesSec, setRemoveIntroFramesSec] = useState(0);
  const [removeOutroFramesSec, setRemoveOutroFramesSec] = useState(0);

  const projectQuery = useQuery({
    queryKey: ['project', selectedProjectId],
    queryFn: () => (selectedProjectId ? api.getProject(selectedProjectId) : Promise.resolve(null)),
    enabled: Boolean(selectedProjectId),
    refetchInterval: 3000,
  });

  const project = projectQuery.data?.project ?? null;

  const buildConfig = () => {
    if (workflow === 'movie-recap') {
      return {
        outputLanguage,
        editingPreset,
        aspectRatio,
        subtitleStyle,
        qualityPreset,
        backgroundMusic,
        pauseForScriptReview,
      };
    }
    if (workflow === 'shorts-studio') {
      return {
        outputLanguage,
        editingPreset,
        aspectRatio,
        subtitleStyle,
        qualityPreset,
        durationMode,
        autoMaxDurationSec,
        backgroundMusic,
      };
    }
    return {
      tab: csvTab,
      outputLanguage,
      hindiStyle,
      allowGaalis,
      characterNameMap,
      removeIntroFramesSec,
      removeOutroFramesSec,
      voxcpm2MinTempo: 0.9,
      qualityPreset,
    };
  };

  const handleCreateProject = async () => {
    setErrorMsg(null);
    try {
      const name = projectName.trim() || `${title} ${new Date().toLocaleTimeString()}`;
      const res = await api.createProject({ name, workflow, config: buildConfig() });
      onSelectProject(res.project.id);
      setStatusMsg(`Created project "${res.project.name}". Now upload a source video.`);
      qc.invalidateQueries({ queryKey: ['projects'] });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to create project');
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !selectedProjectId) return;
    setUploading(true);
    setErrorMsg(null);
    try {
      await api.uploadVideo(selectedProjectId, file);
      setStatusMsg(`Uploaded "${file.name}" and inspected media streams.`);
      qc.invalidateQueries({ queryKey: ['project', selectedProjectId] });
      qc.invalidateQueries({ queryKey: ['projects'] });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  const handleStartProcessing = async () => {
    if (!selectedProjectId) return;
    setErrorMsg(null);
    try {
      const res = await api.startProject(selectedProjectId, buildConfig());
      setStatusMsg(`Job ${res.job.id} queued! Worker will process all stages automatically.`);
      qc.invalidateQueries({ queryKey: ['jobs'] });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to start job');
    }
  };

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">{title}</h2>
        <p className="text-zinc-400 text-sm mt-1">{subtitle}</p>
      </div>

      {workflow === 'change-short-voice' && (
        <div className="inline-flex p-1 rounded-xl bg-zinc-900 border border-zinc-800">
          <button
            onClick={() => setCsvTab('shorts')}
            className={`px-4 py-1.5 rounded-lg text-xs font-medium ${
              csvTab === 'shorts' ? 'bg-amber-500 text-zinc-950' : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            Shorts
          </button>
          <button
            onClick={() => setCsvTab('movie-explanation')}
            className={`px-4 py-1.5 rounded-lg text-xs font-medium ${
              csvTab === 'movie-explanation'
                ? 'bg-amber-500 text-zinc-950'
                : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            Movie Explanation
          </button>
        </div>
      )}

      {statusMsg && (
        <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" /> {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" /> {errorMsg}
        </div>
      )}

      {/* Step 1: Project Creation & Upload */}
      <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5 space-y-4">
        <h3 className="text-sm font-semibold">1. Project & Source Media</h3>
        <div className="flex flex-wrap gap-3">
          <input
            type="text"
            value={projectName}
            onChange={(e) => setProjectName(e.target.value)}
            placeholder="Enter project title..."
            className="flex-1 min-w-[220px] px-3.5 py-2 rounded-xl bg-zinc-950 border border-zinc-800 text-sm focus:outline-none focus:border-amber-500"
          />
          <button
            onClick={handleCreateProject}
            className="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-zinc-950 font-semibold text-sm transition-colors"
          >
            New Project
          </button>
        </div>

        {project && (
          <div className="pt-3 border-t border-zinc-800/80 flex flex-wrap items-center justify-between gap-4">
            <div className="text-xs space-y-1">
              <p className="text-zinc-200 font-medium">Active: {project.name}</p>
              <p className="text-zinc-500">
                {project.sourceMetadata
                  ? `${project.sourceFileName} · ${project.sourceMetadata.width}x${project.sourceMetadata.height} · ${project.sourceMetadata.durationSec}s`
                  : 'Upload an MP4, MKV, or MOV file'}
              </p>
            </div>
            <label className="cursor-pointer px-4 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-xs font-medium inline-flex items-center gap-2">
              <Upload className="w-4 h-4 text-amber-400" />
              {uploading ? 'Uploading...' : 'Upload Video'}
              <input
                type="file"
                accept="video/*,.mkv,.mov,.mp4"
                onChange={handleFileUpload}
                className="hidden"
              />
            </label>
          </div>
        )}
      </div>

      {/* Step 2: Workflow Configuration */}
      <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5 space-y-4">
        <h3 className="text-sm font-semibold">2. Production Settings</h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          <div>
            <label className="block text-zinc-400 mb-1.5">Output Language</label>
            <select
              value={outputLanguage}
              onChange={(e) => setOutputLanguage(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
            >
              <option value="en">English</option>
              <option value="hi">Hindi (Devanagari)</option>
              <option value="es">Spanish</option>
              <option value="fr">French</option>
            </select>
          </div>

          <div>
            <label className="block text-zinc-400 mb-1.5">Quality Preset</label>
            <select
              value={qualityPreset}
              onChange={(e) => setQualityPreset(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
            >
              <option value="fast">Fast (8GB RAM / CPU)</option>
              <option value="balanced">Balanced</option>
              <option value="high">High Quality</option>
            </select>
          </div>

          {workflow !== 'change-short-voice' && (
            <div>
              <label className="block text-zinc-400 mb-1.5">Editing Preset</label>
              <select
                value={editingPreset}
                onChange={(e) => setEditingPreset(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
              >
                <option value="cinematic-recap">Cinematic Recap</option>
                <option value="fast-paced-shorts">Fast-Paced Shorts</option>
                <option value="dramatic-storytelling">Dramatic Storytelling</option>
                <option value="minimal-clean-recap">Minimal Clean Recap</option>
                <option value="dynamic-social-media">Dynamic Social Media</option>
              </select>
            </div>
          )}

          {workflow !== 'change-short-voice' && (
            <div>
              <label className="block text-zinc-400 mb-1.5">Aspect Ratio</label>
              <select
                value={aspectRatio}
                onChange={(e) => setAspectRatio(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
              >
                <option value="16:9">16:9 Landscape</option>
                <option value="9:16">9:16 Vertical Shorts</option>
                <option value="1:1">1:1 Square</option>
                <option value="4:5">4:5 Social</option>
              </select>
            </div>
          )}

          {workflow !== 'change-short-voice' && (
            <div>
              <label className="block text-zinc-400 mb-1.5">Subtitle Style</label>
              <select
                value={subtitleStyle}
                onChange={(e) => setSubtitleStyle(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
              >
                <option value="cinematic">Cinematic</option>
                <option value="karaoke-highlight">Karaoke Word Highlight</option>
                <option value="bold-shorts">Bold Shorts</option>
                <option value="minimal">Minimal</option>
                <option value="none">None</option>
              </select>
            </div>
          )}

          {workflow === 'shorts-studio' && (
            <>
              <div>
                <label className="block text-zinc-400 mb-1.5">Target Duration</label>
                <select
                  value={durationMode}
                  onChange={(e) => setDurationMode(e.target.value as '60' | '70' | '100' | 'auto')}
                  className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
                >
                  <option value="60">60 Seconds</option>
                  <option value="70">70 Seconds</option>
                  <option value="100">100 Seconds</option>
                  <option value="auto">Automatic (with ceiling)</option>
                </select>
              </div>
              {durationMode === 'auto' && (
                <div>
                  <label className="block text-zinc-400 mb-1.5">Auto Duration Ceiling (sec)</label>
                  <input
                    type="number"
                    min={30}
                    max={120}
                    value={autoMaxDurationSec}
                    onChange={(e) => setAutoMaxDurationSec(Number(e.target.value))}
                    className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
                  />
                </div>
              )}
            </>
          )}

          {workflow === 'change-short-voice' && (
            <>
              <div>
                <label className="block text-zinc-400 mb-1.5">Hindi Style (Devanagari)</label>
                <select
                  value={hindiStyle}
                  onChange={(e) =>
                    setHindiStyle(
                      e.target.value as 'clean-hindi' | 'mild-desi-hindi' | 'masaledar-desi-hindi'
                    )
                  }
                  className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
                >
                  <option value="clean-hindi">Clean Hindi</option>
                  <option value="mild-desi-hindi">Mild Desi Hindi</option>
                  <option value="masaledar-desi-hindi">Masaledar Desi Hindi</option>
                </select>
              </div>
              <div>
                <label className="block text-zinc-400 mb-1.5">Trim Intro / Outro (sec)</label>
                <div className="flex gap-2">
                  <input
                    type="number"
                    min={0}
                    max={30}
                    value={removeIntroFramesSec}
                    onChange={(e) => setRemoveIntroFramesSec(Number(e.target.value))}
                    placeholder="Intro"
                    className="w-1/2 px-2.5 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
                  />
                  <input
                    type="number"
                    min={0}
                    max={30}
                    value={removeOutroFramesSec}
                    onChange={(e) => setRemoveOutroFramesSec(Number(e.target.value))}
                    placeholder="Outro"
                    className="w-1/2 px-2.5 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
                  />
                </div>
              </div>
              <div className="flex items-center gap-2 pt-5">
                <input
                  id="allow-gaalis"
                  type="checkbox"
                  checked={allowGaalis}
                  onChange={(e) => setAllowGaalis(e.target.checked)}
                  className="rounded border-zinc-700"
                />
                <label htmlFor="allow-gaalis" className="text-zinc-300">
                  Allow gaalis (default OFF, word-boundary validated)
                </label>
              </div>
            </>
          )}
        </div>

        {workflow === 'change-short-voice' && (
          <div className="pt-3 border-t border-zinc-800/80 space-y-2 text-xs">
            <label className="block text-zinc-400">Character Name Replacement Map</label>
            <div className="flex gap-2">
              <input
                value={charFrom}
                onChange={(e) => setCharFrom(e.target.value)}
                placeholder="Original name"
                className="px-3 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800"
              />
              <input
                value={charTo}
                onChange={(e) => setCharTo(e.target.value)}
                placeholder="Replacement name"
                className="px-3 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800"
              />
              <button
                onClick={() => {
                  if (charFrom.trim() && charTo.trim()) {
                    setCharacterNameMap((m) => ({ ...m, [charFrom.trim()]: charTo.trim() }));
                    setCharFrom('');
                    setCharTo('');
                  }
                }}
                className="px-3 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700"
              >
                Add
              </button>
            </div>
            {Object.keys(characterNameMap).length > 0 && (
              <div className="flex flex-wrap gap-2 pt-1">
                {Object.entries(characterNameMap).map(([k, v]) => (
                  <span key={k} className="px-2 py-1 rounded bg-zinc-800 text-zinc-300">
                    {k} → {v}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {workflow !== 'change-short-voice' && (
          <div className="flex flex-wrap gap-6 text-xs pt-2">
            <label className="flex items-center gap-2 text-zinc-300">
              <input
                type="checkbox"
                checked={backgroundMusic}
                onChange={(e) => setBackgroundMusic(e.target.checked)}
              />
              Background Music with Auto-Ducking
            </label>
            {workflow === 'movie-recap' && (
              <label className="flex items-center gap-2 text-zinc-300">
                <input
                  type="checkbox"
                  checked={pauseForScriptReview}
                  onChange={(e) => setPauseForScriptReview(e.target.checked)}
                />
                Pause for Manual Script Review before Voice Generation
              </label>
            )}
          </div>
        )}

        <div className="pt-2">
          <button
            disabled={!project?.hasSourceFile}
            onClick={handleStartProcessing}
            className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-amber-500 to-rose-500 disabled:opacity-40 text-zinc-950 font-semibold text-sm inline-flex items-center gap-2"
          >
            <Play className="w-4 h-4" /> Start Production Pipeline
          </button>
        </div>
      </div>

      {/* Step 3: Video Preview & Artifact Downloads */}
      {project?.outputMetadata?.videoPath && (
        <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">3. Final Export Preview & Downloads</h3>
            {project.verificationReport && (
              <span
                className={`px-2.5 py-1 rounded-full text-xs font-semibold ${
                  project.verificationReport.passed
                    ? 'bg-emerald-500/15 text-emerald-400'
                    : 'bg-rose-500/15 text-rose-400'
                }`}
              >
                {project.verificationReport.passed ? 'VERIFIED MP4' : 'VERIFICATION FAILED'}
              </span>
            )}
          </div>

          <video
            controls
            src={`/api/projects/${project.id}/stream`}
            className="w-full max-h-[420px] rounded-xl bg-black border border-zinc-800"
          />

          <div className="flex flex-wrap gap-2 text-xs">
            {[
              { key: 'video', label: 'Download MP4' },
              { key: 'narration', label: 'Narration Audio' },
              { key: 'subtitles', label: 'Subtitles (SRT)' },
              { key: 'script', label: 'Script (TXT)' },
              { key: 'timing-report', label: 'Timing Report' },
              { key: 'quality-report', label: 'Quality Report' },
            ].map((item) => (
              <a
                key={item.key}
                href={`/api/projects/${project.id}/download/${item.key}`}
                className="px-3 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-200 inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5 text-amber-400" /> {item.label}
              </a>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function SavedProjectsView({
  projects,
  onOpenProject,
}: {
  projects: ProjectItem[];
  onOpenProject: (p: ProjectItem) => void;
}) {
  const qc = useQueryClient();

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">Saved Projects</h2>
        <p className="text-zinc-400 text-sm mt-1">Reopen projects, inspect reports, or download completed exports.</p>
      </div>

      <div className="space-y-3">
        {projects.map((p) => (
          <div
            key={p.id}
            className="p-4 rounded-2xl bg-zinc-900/60 border border-zinc-800 flex items-center justify-between gap-4"
          >
            <div>
              <div className="flex items-center gap-2">
                <h3 className="font-semibold text-sm">{p.name}</h3>
                <span className="text-[10px] uppercase px-2 py-0.5 rounded bg-zinc-800 text-zinc-400">
                  {p.workflow}
                </span>
              </div>
              <p className="text-xs text-zinc-500 mt-1">
                {p.sourceFileName || 'No media'} · Updated {new Date(p.updatedAt).toLocaleString()}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => onOpenProject(p)}
                className="px-3 py-1.5 rounded-lg bg-amber-500/20 text-amber-300 hover:bg-amber-500/30 text-xs font-medium"
              >
                Open Studio
              </button>
              <button
                onClick={async () => {
                  await api.deleteProject(p.id);
                  qc.invalidateQueries({ queryKey: ['projects'] });
                }}
                className="p-1.5 rounded-lg bg-zinc-800 hover:bg-rose-500/20 text-zinc-400 hover:text-rose-400"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          </div>
        ))}
        {projects.length === 0 && (
          <p className="text-sm text-zinc-500 text-center py-12">No saved projects yet.</p>
        )}
      </div>
    </div>
  );
}

function ProvidersSettingsView({
  providers,
}: {
  providers: Array<{
    id: string;
    name: string;
    available: boolean;
    configured: boolean;
    capabilities: string[];
    models: Record<string, string>;
    reason?: string;
    freeTier: boolean;
  }>;
}) {
  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">AI Providers & Configuration</h2>
        <p className="text-zinc-400 text-sm mt-1">
          Secrets are managed strictly server-side via <code>.env</code> and are never exposed to the browser.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {providers.map((p) => (
          <div key={p.id} className="p-4 rounded-2xl bg-zinc-900/60 border border-zinc-800 space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-sm">{p.name}</h3>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                  p.available ? 'bg-emerald-500/15 text-emerald-400' : 'bg-zinc-800 text-zinc-500'
                }`}
              >
                {p.available ? 'AVAILABLE' : 'NOT CONFIGURED'}
              </span>
            </div>
            <p className="text-xs text-zinc-400">Capabilities: {p.capabilities.join(', ')}</p>
            {Object.keys(p.models).length > 0 && (
              <div className="text-[11px] text-zinc-500 font-mono">
                {Object.entries(p.models).map(([k, v]) => (
                  <div key={k}>
                    {k}: {v}
                  </div>
                ))}
              </div>
            )}
            {p.reason && <p className="text-[11px] text-amber-400/80">{p.reason}</p>}
          </div>
        ))}
      </div>
    </div>
  );
}
