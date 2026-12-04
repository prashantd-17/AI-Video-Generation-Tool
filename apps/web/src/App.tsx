import React, { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Clapperboard,
  Film,
  FolderKanban,
  History,
  LayoutDashboard,
  Mic,
  Settings,
  Sliders,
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
  XCircle,
} from 'lucide-react';
import { api, type JobItem, type ProjectItem, type ProviderStatus } from './lib/api';

type NavTab =
  | 'dashboard'
  | 'recap'
  | 'shorts'
  | 'voice'
  | 'projects'
  | 'history'
  | 'providers'
  | 'settings';

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>('dashboard');
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);

  const healthQuery = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 15000 });
  const providersQuery = useQuery({ queryKey: ['providers'], queryFn: api.providers });
  const projectsQuery = useQuery({ queryKey: ['projects'], queryFn: api.listProjects, refetchInterval: 4000 });
  const jobsQuery = useQuery({ queryKey: ['jobs'], queryFn: api.listJobs, refetchInterval: 2500 });

  const navItems: Array<{ id: NavTab; label: string; icon: React.ReactNode }> = [
    { id: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'recap', label: 'Movie Recap Studio', icon: <Film className="w-4 h-4" /> },
    { id: 'shorts', label: 'Shorts Studio', icon: <Scissors className="w-4 h-4" /> },
    { id: 'voice', label: 'Change Short Voice', icon: <Mic className="w-4 h-4" /> },
    { id: 'projects', label: 'Saved Projects', icon: <FolderKanban className="w-4 h-4" /> },
    { id: 'history', label: 'Processing History', icon: <History className="w-4 h-4" /> },
    { id: 'providers', label: 'Provider Settings', icon: <Sparkles className="w-4 h-4" /> },
    { id: 'settings', label: 'Application Settings', icon: <Sliders className="w-4 h-4" /> },
  ];

  const openProject = (proj: ProjectItem) => {
    setSelectedProjectId(proj.id);
    if (proj.workflow === 'movie-recap') setActiveTab('recap');
    else if (proj.workflow === 'shorts-studio') setActiveTab('shorts');
    else setActiveTab('voice');
  };

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 flex">
      <aside className="w-64 border-r border-zinc-800/80 bg-zinc-950/90 flex flex-col justify-between p-4 shrink-0">
        <div>
          <div className="flex items-center gap-2.5 px-2 py-3 mb-6">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-amber-500 to-rose-600 flex items-center justify-center shadow-lg shadow-amber-500/20">
              <Clapperboard className="w-5 h-5 text-zinc-950" />
            </div>
            <div>
              <h1 className="font-bold text-sm tracking-wide text-zinc-100">MOVIE RECAP</h1>
              <p className="text-[11px] text-amber-400 font-medium tracking-widest uppercase">Studio v2</p>
            </div>
          </div>

          <nav className="space-y-1">
            {navItems.map((item) => (
              <button
                key={item.id}
                onClick={() => setActiveTab(item.id)}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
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
              {healthQuery.data?.media.available ? 'READY' : 'NOT FOUND'}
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
            subtitle="Full 10-stage pipeline: scene detection, vision AI movie understanding, chronological story map, original script review, footage matching & FFmpeg rendering."
            selectedProjectId={selectedProjectId}
            onSelectProject={setSelectedProjectId}
          />
        )}
        {activeTab === 'shorts' && (
          <WorkflowWorkspace
            workflow="shorts-studio"
            title="Shorts Studio"
            subtitle="Independent vertical short-form workflow with strict 60s / 70s / 100s or automatic ceiling, hooks, and karaoke captions."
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
          <SavedProjectsView projects={projectsQuery.data?.projects ?? []} onOpenProject={openProject} />
        )}
        {activeTab === 'history' && <ProcessingHistoryView jobs={jobsQuery.data?.jobs ?? []} />}
        {activeTab === 'providers' && (
          <ProviderSettingsView providers={providersQuery.data?.providers ?? []} />
        )}
        {activeTab === 'settings' && <ApplicationSettingsView />}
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
  jobs: JobItem[];
  providers: ProviderStatus[];
  onNavigate: (tab: NavTab) => void;
  onOpenProject: (p: ProjectItem) => void;
}) {
  return (
    <div className="max-w-6xl mx-auto space-y-8">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">Production Control Center</h2>
        <p className="text-zinc-400 text-sm mt-1">
          Launch an independent AI video workflow or monitor active renders.
        </p>
      </div>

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
            10-stage pipeline: FFprobe, scene detection, vision analysis, story map, original script & cinematic render.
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

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5">
          <h3 className="font-semibold text-sm mb-4 flex items-center gap-2">
            <Clock className="w-4 h-4 text-amber-400" /> Recent Jobs
          </h3>
          {jobs.length === 0 ? (
            <p className="text-xs text-zinc-500 py-6 text-center">No jobs yet.</p>
          ) : (
            <div className="space-y-2.5">
              {jobs.slice(0, 5).map((j) => (
                <div
                  key={j.id}
                  className="p-3 rounded-xl bg-zinc-950/80 border border-zinc-800/80 flex items-center justify-between text-xs"
                >
                  <div>
                    <span className="font-mono text-zinc-400 mr-2">{j.id}</span>
                    <span className="uppercase px-2 py-0.5 rounded bg-zinc-800 text-zinc-300 mr-2">
                      {j.workflow}
                    </span>
                    <span className="text-amber-300 font-medium">{j.status} ({j.progress}%)</span>
                  </div>
                  <span className="text-zinc-500">{j.currentStage}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5">
          <h3 className="font-semibold text-sm mb-4 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-amber-400" /> Provider Readiness
          </h3>
          <div className="space-y-2">
            {providers.map((p) => (
              <div
                key={p.id}
                className="flex items-center justify-between text-xs p-2.5 rounded-lg bg-zinc-950/70 border border-zinc-800/70"
              >
                <span className="font-medium text-zinc-200">{p.name}</span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                    p.available ? 'bg-emerald-500/15 text-emerald-400' : 'bg-zinc-800 text-zinc-500'
                  }`}
                >
                  {p.available ? 'Configured' : 'Unconfigured'}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5">
        <h3 className="font-semibold text-sm mb-4">Recent Projects</h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {projects.slice(0, 6).map((p) => (
            <button
              key={p.id}
              onClick={() => onOpenProject(p)}
              className="text-left p-3.5 rounded-xl bg-zinc-950/80 border border-zinc-800 hover:border-amber-500/40"
            >
              <div className="font-medium text-sm truncate">{p.name}</div>
              <div className="text-[11px] text-zinc-500 mt-1">{p.workflow} · {p.sourceFileName || 'No video'}</div>
            </button>
          ))}
        </div>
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
  const [pauseForScriptReview, setPauseForScriptReview] = useState(workflow === 'movie-recap');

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
      setStatusMsg(`Created project "${res.project.name}". Upload a source video to continue.`);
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
      setStatusMsg(`Job ${res.job.id} queued.`);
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
            className="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-zinc-950 font-semibold text-sm"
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
              <input type="file" accept="video/*,.mkv,.mov,.mp4" onChange={handleFileUpload} className="hidden" />
            </label>
          </div>
        )}
      </div>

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
            <>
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
                  <option value="clean-minimal">Clean Minimal</option>
                  <option value="dynamic-social-media">Dynamic Social Media</option>
                </select>
              </div>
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
            </>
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
                  <label className="block text-zinc-400 mb-1.5">Auto Ceiling (sec)</label>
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
                    className="w-1/2 px-2.5 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
                  />
                  <input
                    type="number"
                    min={0}
                    max={30}
                    value={removeOutroFramesSec}
                    onChange={(e) => setRemoveOutroFramesSec(Number(e.target.value))}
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
                />
                <label htmlFor="allow-gaalis" className="text-zinc-300">
                  Allow gaalis (default OFF)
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
              Background Music (from storage/assets/music with sidechain ducking)
            </label>
            {workflow === 'movie-recap' && (
              <label className="flex items-center gap-2 text-zinc-300">
                <input
                  type="checkbox"
                  checked={pauseForScriptReview}
                  onChange={(e) => setPauseForScriptReview(e.target.checked)}
                />
                Pause for Script Review & Manual Editing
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

      {project?.outputMetadata?.videoPath && (
        <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5 space-y-4">
          <h3 className="text-sm font-semibold">3. Final Export Preview & Download Center</h3>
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
      <h2 className="text-2xl font-bold tracking-tight">Saved Projects</h2>
      <div className="space-y-3">
        {projects.map((p) => (
          <div
            key={p.id}
            className="p-4 rounded-2xl bg-zinc-900/60 border border-zinc-800 flex items-center justify-between gap-4"
          >
            <div>
              <h3 className="font-semibold text-sm">{p.name}</h3>
              <p className="text-xs text-zinc-500 mt-1">
                {p.workflow} · {p.sourceFileName || 'No media'} · Updated {new Date(p.updatedAt).toLocaleString()}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => onOpenProject(p)}
                className="px-3 py-1.5 rounded-lg bg-amber-500/20 text-amber-300 text-xs font-medium"
              >
                Open
              </button>
              <button
                onClick={async () => {
                  await api.deleteProject(p.id);
                  qc.invalidateQueries({ queryKey: ['projects'] });
                }}
                className="p-1.5 rounded-lg bg-zinc-800 text-zinc-400 hover:text-rose-400"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          </div>
        ))}
        {projects.length === 0 && <p className="text-sm text-zinc-500 py-8">No saved projects yet.</p>}
      </div>
    </div>
  );
}

function ProcessingHistoryView({ jobs }: { jobs: JobItem[] }) {
  const qc = useQueryClient();
  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">Processing History</h2>
        <p className="text-zinc-400 text-sm mt-1">Inspect all jobs, resume failed pipelines, or cancel queued work.</p>
      </div>
      <div className="space-y-2.5">
        {jobs.map((j) => (
          <div
            key={j.id}
            className="p-4 rounded-2xl bg-zinc-900/60 border border-zinc-800 flex items-center justify-between gap-4 text-xs"
          >
            <div className="space-y-1 flex-1 min-w-0">
              <div className="flex items-center gap-2">
                <span className="font-mono text-zinc-400">{j.id}</span>
                <span className="uppercase px-2 py-0.5 rounded bg-zinc-800">{j.workflow}</span>
                <span className="font-semibold text-amber-300">{j.status}</span>
                <span className="text-zinc-500">({j.progress}% · {j.currentStage})</span>
              </div>
              {j.errorMessage && <p className="text-rose-400 truncate">{j.errorMessage}</p>}
            </div>
            <div className="flex items-center gap-2">
              {j.status === 'failed' && (
                <button
                  onClick={async () => {
                    await api.retryJob(j.id);
                    qc.invalidateQueries({ queryKey: ['jobs'] });
                  }}
                  className="px-3 py-1.5 rounded-lg bg-amber-500/20 text-amber-300 inline-flex items-center gap-1"
                >
                  <RefreshCw className="w-3.5 h-3.5" /> Retry
                </button>
              )}
              {['queued', 'analyzing'].includes(j.status) && (
                <button
                  onClick={async () => {
                    await api.cancelJob(j.id);
                    qc.invalidateQueries({ queryKey: ['jobs'] });
                  }}
                  className="px-3 py-1.5 rounded-lg bg-rose-500/20 text-rose-300 inline-flex items-center gap-1"
                >
                  <XCircle className="w-3.5 h-3.5" /> Cancel
                </button>
              )}
            </div>
          </div>
        ))}
        {jobs.length === 0 && <p className="text-sm text-zinc-500 py-8">No processing history yet.</p>}
      </div>
    </div>
  );
}

function ProviderSettingsView({ providers }: { providers: ProviderStatus[] }) {
  const [testResults, setTestResults] = useState<Record<string, { ok: boolean; details: string }>>({});

  const runTest = async (id: string) => {
    const res = await api.testProvider(id);
    setTestResults((prev) => ({ ...prev, [id]: { ok: res.ok, details: res.details } }));
  };

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight">Provider Settings</h2>
        <p className="text-zinc-400 text-sm mt-1">
          API keys are read strictly server-side from <code>.env</code>. Test each provider to verify live connectivity.
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {providers.map((p) => {
          const res = testResults[p.id];
          return (
            <div key={p.id} className="p-4 rounded-2xl bg-zinc-900/60 border border-zinc-800 space-y-2.5">
              <div className="flex items-center justify-between">
                <h3 className="font-semibold text-sm">{p.name}</h3>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                    p.available ? 'bg-emerald-500/15 text-emerald-400' : 'bg-zinc-800 text-zinc-500'
                  }`}
                >
                  {p.connectionState}
                </span>
              </div>
              <p className="text-xs text-zinc-400">Capabilities: {p.capabilities.join(', ')}</p>
              {p.reason && <p className="text-[11px] text-amber-400/80">{p.reason}</p>}
              <div className="flex items-center justify-between pt-1">
                <button
                  onClick={() => runTest(p.id)}
                  className="px-3 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-xs font-medium"
                >
                  Test Connection
                </button>
                {res && (
                  <span className={`text-[11px] ${res.ok ? 'text-emerald-400' : 'text-rose-400'}`}>
                    {res.details}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ApplicationSettingsView() {
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: api.getSettings });
  const [saved, setSaved] = useState(false);
  const [quality, setQuality] = useState('balanced');
  const [concurrency, setConcurrency] = useState(1);
  const [shortsCeiling, setShortsCeiling] = useState(90);

  const handleSave = async () => {
    await api.saveSettings({
      defaultQualityPreset: quality,
      workerConcurrency: concurrency,
      shortsAutoMaxDurationSec: shortsCeiling,
    });
    setSaved(true);
    setTimeout(() => setSaved(false), 3000);
  };

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <h2 className="text-2xl font-bold tracking-tight flex items-center gap-2">
          <Settings className="w-5 h-5 text-amber-400" /> Application Settings
        </h2>
        <p className="text-zinc-400 text-sm mt-1">Hardware optimization & default studio preferences.</p>
      </div>

      <div className="rounded-2xl bg-zinc-900/60 border border-zinc-800 p-5 space-y-4 text-xs">
        <div>
          <label className="block text-zinc-400 mb-1.5">Default Quality Preset</label>
          <select
            value={quality}
            onChange={(e) => setQuality(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
          >
            <option value="fast">Fast (CPU / 8GB RAM)</option>
            <option value="balanced">Balanced</option>
            <option value="high">High Quality</option>
          </select>
        </div>
        <div>
          <label className="block text-zinc-400 mb-1.5">Worker Concurrency</label>
          <input
            type="number"
            min={1}
            max={4}
            value={concurrency}
            onChange={(e) => setConcurrency(Number(e.target.value))}
            className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
          />
        </div>
        <div>
          <label className="block text-zinc-400 mb-1.5">Shorts Auto Duration Ceiling (seconds)</label>
          <input
            type="number"
            min={30}
            max={120}
            value={shortsCeiling}
            onChange={(e) => setShortsCeiling(Number(e.target.value))}
            className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800"
          />
        </div>
        <div className="flex items-center gap-3 pt-2">
          <button
            onClick={handleSave}
            className="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-zinc-950 font-semibold"
          >
            Save Settings
          </button>
          {saved && <span className="text-emerald-400">Saved!</span>}
          {settingsQuery.data && (
            <span className="text-zinc-500">
              Current ceiling: {String(settingsQuery.data.settings.shortsAutoMaxDurationSec ?? 90)}s
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
