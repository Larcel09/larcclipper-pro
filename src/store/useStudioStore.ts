import { create } from 'zustand';
import type {
  AppRoute,
  AppUpdateInfo,
  AppUpdateProgress,
  BrandKit,
  CalendarPost,
  ClipItem,
  ClipStatus,
  ColorMode,
  DurationPreset,
  EncoderId,
  Highlight,
  LangCode,
  ModalConfig,
  OutputLang,
  ProjectItem,
  RangeMode,
  RenderConfig,
  RenderJob,
  RenderMode,
  SettingsSection,
  SourceTab,
  StyleConfig,
  ThemeId,
  TimedWord,
  ToastItem,
  TranscriptLine,
  TranscriptSource,
  YouTubeAccount,
  YouTubeBrowserInfo,
  YouTubeUploadProgress,
  YouTubeUploadResult,
  YouTubeVisibility
} from '@/types/domain';
import {
  AI_PROVIDER_BASE_URLS,
  DEFAULT_BRAND_KIT,
  DEFAULT_STYLE_GLOBAL,
  normalizeCaptionPresetId,
  normalizeHookStyleId
} from '@/lib/defaults';
import { fmtSec, shortWords } from '@/lib/format';
import type {
  BinaryStatusDto,
  DependencyProgressEventDto,
  GpuDetectionReportDto,
  GpuEncoderDto,
  PipelineProgressEventDto,
  RenderJobEventDto,
  VideoMetadataDto
} from '@/services/api';

export interface StudioState {
  theme: ThemeId;
  mode: ColorMode;
  lang: LangCode;
  setupCompleted: boolean;
  gpuAccelerationEnabled: boolean;
  clipPaddingBefore: number;
  clipPaddingAfter: number;
  route: AppRoute;
  settingsSection: SettingsSection;
  queueDrawerOpen: boolean;
  clipDrawerId: string | null;
  modal: ModalConfig | null;
  toasts: ToastItem[];

  onboarding: {
    step: number;
    termsAccepted: boolean;
    provider: string;
    apiKey: string;
    baseUrl: string;
    model: string;
    availableModels: string[];
    connTested: boolean;
    cookiesLoaded: boolean;
  };

  create: {
    sourceTab: SourceTab;
    url: string;
    metadata: VideoMetadataDto | null;
    selectedSubtitleLang: string;
    cookiesValid: boolean;
    clipCountMode: 'auto' | 'custom';
    clipCount: number;
    durationPreset: DurationPreset;
    outputLang: OutputLang;
    transcriptSource: TranscriptSource;
    rangeMode: RangeMode;
    rangeStart: string;
    rangeEnd: string;
    direction: string;
    aiModel: string;
    localFileName: string;
    suppliedSrtName: string;
    suppliedSrtPath: string;
    suppliedSrtContent: string;
  };

  session: {
    id: string;
    dir: string;
    proxyPath: string;
    proxyLoading: boolean;
    proxyProgress: number;
    proxyMessage: string;
    thumbs: string[];
    segments: TranscriptLine[];
    words: TimedWord[];
  };

  analyzing: {
    progress: number;
    elapsed: number;
    activeStep: number;
    showLog: boolean;
    logs: string[];
  };

  highlights: Highlight[];
  activeHighlightId: string;
  hlFilter: {
    query: string;
    score: 'all' | 'high' | 'low' | 'marked';
    sort: 'score' | 'time' | 'dur';
    rightTab: 'detail' | 'transcript';
    playing: boolean;
    trimmerPreset: 'original' | '15s' | '30s' | '60s' | '120s';
  };

  styleScope: 'all' | 'one';
  styleTab: 'reframe' | 'caption' | 'overlay' | 'audio';
  activeBrandKitId: string;
  showFaceBoxes: boolean;
  activeStyleClipId: string;
  styleGlobal: StyleConfig;
  styleOverrides: Record<string, StyleConfig>;

  renderConfig: RenderConfig;
  queue: RenderJob[];
  projects: ProjectItem[];
  projectFilter: { query: string; status: 'all' | 'analyzed' | 'partial' | 'done'; view: 'grid' | 'list' };
  clips: ClipItem[];
  clipFilter: { project: string; status: 'all' | ClipStatus; selectedIds: string[] };
  calendarView: 'month' | 'week';
  calendarPosts: CalendarPost[];
  youtubeAccounts: YouTubeAccount[];
  youtubeBrowser: YouTubeBrowserInfo | null;
  youtubeUploadProgress: YouTubeUploadProgress | null;
  youtubeDefaultPublishTime: string;
  youtubeDefaultVisibility: YouTubeVisibility;
  calendarTargetAccountId: string;
  brandKits: BrandKit[];
  settingsPromptOverride: string;
  settingsUi: {
    fallbackChain: string[];
    tempSizeMb: number;
  };
  runtime: {
    isNative: boolean;
    version: string;
    exeDir: string;
    appDataDir: string;
    sessionsDir: string;
    configPath: string;
    binariesDir: string;
    sidecarMode: string;
    engines: BinaryStatusDto[];
    gpuEncoders: GpuEncoderDto[];
    gpuReport: GpuDetectionReportDto | null;
    depProgress: Record<string, DependencyProgressEventDto>;
    cookiesMessage: string;
    hasAiKey: boolean;
    hasElevenLabsKey: boolean;
  };

  setTheme: (theme: ThemeId) => void;
  setMode: (mode: ColorMode) => void;
  toggleMode: () => void;
  setLang: (lang: LangCode) => void;
  toggleLang: () => void;
  completeSetup: () => void;
  setSetupCompleted: (done: boolean) => void;
  setGpuAccelerationEnabled: (enabled: boolean) => void;
  setClipPadding: (before: number, after: number) => void;
  navigate: (route: AppRoute, settingsSub?: SettingsSection) => void;
  setSettingsSection: (sec: SettingsSection) => void;
  setQueueDrawerOpen: (open: boolean) => void;
  setClipDrawerId: (id: string | null) => void;
  openModal: (cfg: ModalConfig) => void;
  closeModal: () => void;
  pushToast: (message: string, kind?: ToastItem['kind']) => void;
  dismissToast: (id: string) => void;

  patchOnboarding: (patch: Partial<StudioState['onboarding']>) => void;
  patchCreate: (patch: Partial<StudioState['create']>) => void;
  patchSession: (patch: Partial<StudioState['session']>) => void;
  appendAnalyzingLog: (line: string) => void;
  startAnalyzing: () => void;
  setHighlightsResult: (
    highlights: Highlight[],
    metadata?: VideoMetadataDto | null,
    sessionInfo?: {
      id: string;
      dir: string;
      segments?: TranscriptLine[];
      words?: TimedWord[];
      proxyPath?: string;
      thumbs?: string[];
    }
  ) => void;
  toggleAnalyzingLog: () => void;

  patchHlFilter: (patch: Partial<StudioState['hlFilter']>) => void;
  setActiveHighlightId: (id: string) => void;
  toggleHighlightSelected: (id: string) => void;
  setAllHighlightsSelected: (selected: boolean) => void;
  nudgeHighlightTime: (id: string, field: 'startSec' | 'endSec', deltaSec: number) => void;
  setHighlightTime: (id: string, field: 'startSec' | 'endSec', valueSec: number) => void;
  applyTrimmerPreset: (id: string, preset: StudioState['hlFilter']['trimmerPreset']) => void;
  updateHighlightField: (id: string, field: 'title' | 'description' | 'hook_text', val: string) => void;

  setStyleScope: (scope: 'all' | 'one') => void;
  setStyleTab: (tab: StudioState['styleTab']) => void;
  setActiveStyleClipId: (id: string) => void;
  setShowFaceBoxes: (show: boolean) => void;
  patchActiveStyle: (patch: Partial<StyleConfig>) => void;
  applyBrandKit: (kitId: string) => void;

  setRenderMode: (mode: RenderMode) => void;
  setEncoder: (encoder: EncoderId) => void;
  patchRenderConfig: (patch: Partial<RenderConfig>) => void;
  moveSelectedHighlightUp: (id: string) => void;
  launchBatchRender: (clips?: Highlight[]) => void;
  finalizeBatchRender: (
    rendered: ClipItem[],
    failed: { id: string; title: string; error: string }[]
  ) => void;
  retryQueueJob: (id: string) => void;
  cancelQueueJob: (id: string) => void;
  clearCompletedJobs: () => void;

  setProjects: (projects: ProjectItem[]) => void;
  addProject: (project: ProjectItem) => void;
  setClips: (clips: ClipItem[]) => void;
  removeClip: (id: string) => void;
  patchProjectFilter: (patch: Partial<StudioState['projectFilter']>) => void;
  patchClipFilter: (patch: Partial<StudioState['clipFilter']>) => void;
  toggleClipSelected: (id: string) => void;
  updateClip: (id: string, patch: Partial<ClipItem>) => void;
  setCalendarView: (view: 'month' | 'week') => void;
  scheduleClipToDay: (
    clipId: string,
    day: number,
    time?: string,
    platform?: CalendarPost['platform'],
    color?: string
  ) => void;
  setYouTubeAccounts: (accounts: YouTubeAccount[]) => void;
  setYouTubeBrowser: (info: YouTubeBrowserInfo | null) => void;
  setYouTubeUploadProgress: (progress: YouTubeUploadProgress | null) => void;
  setCalendarTargetAccountId: (accountId: string) => void;
  setYouTubePublishDefaults: (time: string, visibility: YouTubeVisibility) => void;
  recordClipYouTubePublish: (clipId: string, result: YouTubeUploadResult) => void;
  setBrandKits: (kits: BrandKit[]) => void;
  createBrandKit: () => BrandKit;
  updateBrandKit: (id: string, patch: Partial<BrandKit>) => void;
  deleteBrandKit: (id: string) => void;
  setDefaultBrandKit: (id: string) => void;
  setSettingsPromptOverride: (val: string) => void;
  clearTempCache: () => void;
  setRuntimeSnapshot: (patch: Partial<StudioState['runtime']>) => void;
  setTempSizeMb: (mb: number) => void;
  applyRenderProgressEvent: (ev: RenderJobEventDto) => void;
  applyPipelineProgressEvent: (ev: PipelineProgressEventDto) => void;
  applyDependencyProgressEvent: (ev: DependencyProgressEventDto) => void;

  updater: {
    checking: boolean;
    info: AppUpdateInfo | null;
    modalOpen: boolean;
    applying: boolean;
    progress: AppUpdateProgress | null;
    lastCheckedAt: string | null;
    lastError: string | null;
    autoCheckUpdates: boolean;
    skippedVersion: string;
    savedDownloadPath: string | null;
  };
  setUpdaterState: (patch: Partial<StudioState['updater']>) => void;
  applyUpdateCheckResult: (info: AppUpdateInfo, opts: { manual: boolean }) => void;
  skipUpdateVersion: (version: string) => void;
  applyUpdateProgressEvent: (ev: AppUpdateProgress) => void;
}

/** Derives current-month CalendarPost entries from persisted scheduled clips. */
export function deriveCalendarPostsFromClips(
  clips: ClipItem[],
  accounts: YouTubeAccount[],
  referenceDate: Date = new Date()
): CalendarPost[] {
  const targetYear = referenceDate.getFullYear();
  const targetMonth = referenceDate.getMonth();
  const posts: CalendarPost[] = [];

  for (const clip of clips) {
    if (clip.status !== 'scheduled' || !clip.scheduledAt) continue;
    const dt = new Date(clip.scheduledAt);
    if (Number.isNaN(dt.getTime())) continue;
    if (dt.getFullYear() !== targetYear || dt.getMonth() !== targetMonth) continue;

    const matchedAcc = accounts.find(
      (a) =>
        (clip.youtubeAccountId && a.id === clip.youtubeAccountId) ||
        (clip.youtubeChannelId && a.channelId === clip.youtubeChannelId)
    );
    const hh = String(dt.getHours()).padStart(2, '0');
    const mm = String(dt.getMinutes()).padStart(2, '0');
    posts.push({
      id: `cp_${clip.id}`,
      clipId: clip.id,
      day: dt.getDate(),
      time: `${hh}:${mm}`,
      title: shortWords(clip.title, 18),
      platform: 'youtube',
      color: '#FF0033',
      channelId: clip.youtubeChannelId || matchedAcc?.channelId,
      channelName: matchedAcc?.channelName,
      youtubeUrl: clip.youtubeUrl,
      scheduledAt: clip.scheduledAt
    });
  }

  return posts;
}

/** Returns true when any queued render job is still active or waiting. */
export function hasActiveRenderJobs(queue: RenderJob[]): boolean {
  return queue.some(
    (j) => j.status === 'rendering' || j.status === 'captions' || j.status === 'waiting'
  );
}

function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v));
}

function finiteNumberOr(val: unknown, fallback: number): number {
  if (val === undefined || val === null || val === '') return fallback;
  const num = Number(val);
  return Number.isFinite(num) ? num : fallback;
}

function readUrlBootParams(): {
  theme?: ThemeId;
  mode?: ColorMode;
  lang?: LangCode;
  route?: AppRoute;
  settingsSection?: SettingsSection;
} {
  if (typeof window === 'undefined') return {};
  const params = new URLSearchParams(window.location.search);
  const hashParts = window.location.hash.replace(/^#\/?/, '').split('?');
  if (hashParts[1]) {
    new URLSearchParams(hashParts[1]).forEach((v, k) => params.set(k, v));
  }
  const validThemes: ThemeId[] = ['graphite', 'crimson', 'neon', 'lightpro'];
  const validModes: ColorMode[] = ['dark', 'light'];
  const validLangs: LangCode[] = ['id', 'en'];
  const validRoutes: AppRoute[] = [
    'onboarding', 'create', 'analyzing', 'highlights', 'style', 'render',
    'projects', 'clips', 'calendar', 'brand', 'settings'
  ];
  const validSettings: SettingsSection[] = [
    'general', 'ai', 'cookies', 'engine', 'youtube', 'storage', 'about'
  ];

  const t = params.get('theme') as ThemeId | null;
  const m = params.get('mode') as ColorMode | null;
  const l = params.get('lang') as LangCode | null;
  const segs = (hashParts[0] || '').split('/').filter(Boolean);
  const r = (segs[0] || '') as AppRoute;
  const rawSub = segs[1] || '';
  const sub = (rawSub === 'repliz' ? 'youtube' : rawSub) as SettingsSection;

  return {
    theme: t && validThemes.includes(t) ? t : undefined,
    mode: m && validModes.includes(m) ? m : undefined,
    lang: l && validLangs.includes(l) ? l : undefined,
    route: validRoutes.includes(r) ? r : undefined,
    settingsSection: validSettings.includes(sub) ? sub : undefined
  };
}

function safeLocalGet(key: string): string | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage.getItem(key) : null;
  } catch {
    return null;
  }
}

function safeLocalSet(key: string, val: string): void {
  try {
    if (typeof localStorage !== 'undefined') localStorage.setItem(key, val);
  } catch {
    // ignore
  }
}

const boot = readUrlBootParams();
const storedTheme = safeLocalGet('lc_theme') as ThemeId | null;
const allowedThemes: ThemeId[] = ['graphite', 'crimson', 'neon', 'lightpro'];
const initialTheme: ThemeId =
  boot.theme ?? (storedTheme && allowedThemes.includes(storedTheme) ? storedTheme : 'graphite');
const initialMode = (boot.mode ?? (safeLocalGet('lc_mode') as ColorMode | null) ?? 'dark') as ColorMode;
const initialLang = (boot.lang ?? (safeLocalGet('lc_lang') as LangCode | null) ?? 'en') as LangCode;
const initialSetupDone = safeLocalGet('lc_setup_done') === 'true';
const initialGpuEnabled = safeLocalGet('lc_gpu_enabled') !== 'false';

const toastTimers = new Map<string, number>();

export const useStudioStore = create<StudioState>((set, get) => ({
  theme: initialTheme,
  mode: initialMode,
  lang: initialLang,
  setupCompleted: initialSetupDone,
  gpuAccelerationEnabled: initialGpuEnabled,
  clipPaddingBefore: 1.5,
  clipPaddingAfter: 2.5,
  route: boot.route ?? (initialSetupDone ? 'create' : 'onboarding'),
  settingsSection: boot.settingsSection ?? 'general',
  queueDrawerOpen: false,
  clipDrawerId: null,
  modal: null,
  toasts: [],

  onboarding: {
    step: 1,
    termsAccepted: false,
    provider: 'gemini',
    apiKey: '',
    baseUrl: AI_PROVIDER_BASE_URLS.gemini.baseUrl,
    model: '',
    availableModels: [],
    connTested: false,
    cookiesLoaded: false
  },

  create: {
    sourceTab: 'youtube',
    url: '',
    metadata: null,
    selectedSubtitleLang: '',
    cookiesValid: false,
    clipCountMode: 'auto',
    clipCount: 6,
    durationPreset: 'standard',
    outputLang: 'auto',
    transcriptSource: 'youtube',
    rangeMode: 'full',
    rangeStart: '00:00',
    rangeEnd: '',
    direction: '',
    aiModel: '',
    localFileName: '',
    suppliedSrtName: '',
    suppliedSrtPath: '',
    suppliedSrtContent: ''
  },

  session: {
    id: '',
    dir: '',
    proxyPath: '',
    proxyLoading: false,
    proxyProgress: 0,
    proxyMessage: '',
    thumbs: [],
    segments: [],
    words: []
  },

  analyzing: {
    progress: 0,
    elapsed: 0,
    activeStep: 0,
    showLog: true,
    logs: []
  },

  highlights: [],
  activeHighlightId: '',
  hlFilter: {
    query: '',
    score: 'all',
    sort: 'score',
    rightTab: 'detail',
    playing: false,
    trimmerPreset: 'original'
  },

  styleScope: 'all',
  styleTab: 'reframe',
  activeBrandKitId: DEFAULT_BRAND_KIT.id,
  showFaceBoxes: true,
  activeStyleClipId: '',
  styleGlobal: clone(DEFAULT_STYLE_GLOBAL),
  styleOverrides: {},

  renderConfig: {
    mode: 'separate',
    filePrefix: '',
    fileSuffix: '',
    quality: '1080p',
    encoder: initialGpuEnabled ? 'auto' : 'cpu',
    outputFolder: '',
    started: false
  },

  queue: [],
  projects: [],
  projectFilter: { query: '', status: 'all', view: 'grid' },
  clips: [],
  clipFilter: { project: 'all', status: 'all', selectedIds: [] },
  calendarView: 'month',
  calendarPosts: [],
  youtubeAccounts: [],
  youtubeBrowser: null,
  youtubeUploadProgress: null,
  youtubeDefaultPublishTime: '19:00',
  youtubeDefaultVisibility: 'public',
  calendarTargetAccountId: '',
  brandKits: [clone(DEFAULT_BRAND_KIT)],
  settingsPromptOverride: '',
  settingsUi: {
    fallbackChain: [],
    tempSizeMb: 0
  },
  runtime: {
    isNative: false,
    version: '0.5.6',
    exeDir: '',
    appDataDir: '',
    sessionsDir: '',
    configPath: '',
    binariesDir: '',
    sidecarMode: '',
    engines: [],
    gpuEncoders: [],
    gpuReport: null,
    depProgress: {},
    cookiesMessage: '',
    hasAiKey: false,
    hasElevenLabsKey: false
  },

  updater: {
    checking: false,
    info: null,
    modalOpen: false,
    applying: false,
    progress: null,
    lastCheckedAt: null,
    lastError: null,
    autoCheckUpdates: true,
    skippedVersion: '',
    savedDownloadPath: null
  },

  setTheme: (theme) => {
    safeLocalSet('lc_theme', theme);
    set({ theme });
  },
  setMode: (mode) => {
    safeLocalSet('lc_mode', mode);
    set({ mode });
  },
  toggleMode: () => {
    const next: ColorMode = get().mode === 'dark' ? 'light' : 'dark';
    safeLocalSet('lc_mode', next);
    set({ mode: next });
  },
  setLang: (lang) => {
    safeLocalSet('lc_lang', lang);
    set({ lang });
  },
  toggleLang: () => {
    const next: LangCode = get().lang === 'id' ? 'en' : 'id';
    safeLocalSet('lc_lang', next);
    set({ lang: next });
  },
  completeSetup: () => {
    safeLocalSet('lc_setup_done', 'true');
    set({ setupCompleted: true });
    get().navigate('create');
  },
  setSetupCompleted: (done) => {
    safeLocalSet('lc_setup_done', done ? 'true' : 'false');
    set({ setupCompleted: done });
  },
  setGpuAccelerationEnabled: (enabled) => {
    safeLocalSet('lc_gpu_enabled', enabled ? 'true' : 'false');
    set((s) => ({
      gpuAccelerationEnabled: enabled,
      renderConfig: {
        ...s.renderConfig,
        encoder: enabled ? (s.renderConfig.encoder === 'cpu' ? 'auto' : s.renderConfig.encoder) : 'cpu'
      }
    }));
  },
  setClipPadding: (before, after) =>
    set({
      clipPaddingBefore: Math.max(0, Math.min(10, Number(before) || 0)),
      clipPaddingAfter: Math.max(0, Math.min(10, Number(after) || 0))
    }),
  navigate: (route, settingsSub) => {
    if (typeof window !== 'undefined') {
      const targetHash = settingsSub ? `#/${route}/${settingsSub}` : `#/${route}`;
      if (window.location.hash !== targetHash) {
        window.history.replaceState(null, '', targetHash);
      }
    }
    set((s) => ({
      route,
      settingsSection: settingsSub ?? s.settingsSection
    }));
  },
  setSettingsSection: (sec) => set({ settingsSection: sec }),
  setQueueDrawerOpen: (open) =>
    set((s) => ({ queueDrawerOpen: open, clipDrawerId: open ? null : s.clipDrawerId })),
  setClipDrawerId: (id) =>
    set((s) => ({ clipDrawerId: id, queueDrawerOpen: id ? false : s.queueDrawerOpen })),
  openModal: (cfg) => set({ modal: cfg }),
  closeModal: () => set({ modal: null }),

  pushToast: (message, kind = 'info') => {
    const id = `t_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    set((s) => ({ toasts: [...s.toasts.slice(-3), { id, message, kind }] }));
    if (typeof window !== 'undefined') {
      const timerId = window.setTimeout(() => {
        toastTimers.delete(id);
        get().dismissToast(id);
      }, 4200);
      toastTimers.set(id, timerId);
    }
  },
  dismissToast: (id) => {
    const timerId = toastTimers.get(id);
    if (timerId !== undefined && typeof window !== 'undefined') {
      window.clearTimeout(timerId);
      toastTimers.delete(id);
    }
    set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
  },

  patchOnboarding: (patch) => set((s) => ({ onboarding: { ...s.onboarding, ...patch } })),
  patchCreate: (patch) => set((s) => ({ create: { ...s.create, ...patch } })),
  patchSession: (patch) => set((s) => ({ session: { ...s.session, ...patch } })),

  appendAnalyzingLog: (line) =>
    set((s) => ({
      analyzing: {
        ...s.analyzing,
        logs: [...s.analyzing.logs.slice(-60), line]
      }
    })),

  startAnalyzing: () => {
    set({
      analyzing: { progress: 5, elapsed: 0, activeStep: 0, showLog: true, logs: [] },
      route: 'analyzing'
    });
    if (typeof window !== 'undefined') {
      window.history.replaceState(null, '', '#/analyzing');
    }
  },

  setHighlightsResult: (highlights, metadata, sessionInfo) =>
    set((s) => ({
      highlights,
      activeHighlightId: highlights[0]?.id ?? '',
      activeStyleClipId: highlights.find((h) => h.selected)?.id ?? highlights[0]?.id ?? '',
      hlFilter: { ...s.hlFilter, playing: false },
      create: metadata ? { ...s.create, metadata } : s.create,
      session: sessionInfo
        ? {
            ...s.session,
            id: sessionInfo.id,
            dir: sessionInfo.dir,
            segments: sessionInfo.segments ?? [],
            words: sessionInfo.words ?? [],
            proxyPath: sessionInfo.proxyPath ?? '',
            proxyLoading: false,
            proxyProgress: 0,
            proxyMessage: '',
            thumbs: sessionInfo.thumbs ?? []
          }
        : {
            ...s.session,
            proxyLoading: false,
            proxyProgress: 0,
            proxyMessage: ''
          }
    })),

  toggleAnalyzingLog: () =>
    set((s) => ({ analyzing: { ...s.analyzing, showLog: !s.analyzing.showLog } })),

  patchHlFilter: (patch) => set((s) => ({ hlFilter: { ...s.hlFilter, ...patch } })),
  setActiveHighlightId: (id) => set({ activeHighlightId: id }),
  toggleHighlightSelected: (id) =>
    set((s) => ({
      highlights: s.highlights.map((h) => (h.id === id ? { ...h, selected: !h.selected } : h))
    })),
  setAllHighlightsSelected: (selected) =>
    set((s) => ({ highlights: s.highlights.map((h) => ({ ...h, selected })) })),

  nudgeHighlightTime: (id, field, deltaSec) =>
    set((s) => {
      const maxDur = s.create.metadata?.durationSec && s.create.metadata.durationSec > 0 ? s.create.metadata.durationSec : Infinity;
      return {
        highlights: s.highlights.map((h) => {
          if (h.id !== id) return h;
          if (field === 'startSec') {
            const nextStart = Math.max(0, Math.min(h.endSec - 10, h.startSec + deltaSec));
            return { ...h, startSec: nextStart, startTime: fmtSec(Math.round(nextStart)) };
          }
          const nextEnd = Math.min(maxDur, Math.max(h.startSec + 10, h.endSec + deltaSec));
          return { ...h, endSec: nextEnd, endTime: fmtSec(Math.round(nextEnd)) };
        })
      };
    }),

  setHighlightTime: (id, field, valueSec) =>
    set((s) => {
      const maxDur = s.create.metadata?.durationSec && s.create.metadata.durationSec > 0 ? s.create.metadata.durationSec : Infinity;
      return {
        highlights: s.highlights.map((h) => {
          if (h.id !== id) return h;
          if (field === 'startSec') {
            const nextStart = Math.max(0, Math.min(h.endSec - 10, valueSec));
            return { ...h, startSec: nextStart, startTime: fmtSec(Math.round(nextStart)) };
          }
          const nextEnd = Math.min(maxDur, Math.max(h.startSec + 10, valueSec));
          return { ...h, endSec: nextEnd, endTime: fmtSec(Math.round(nextEnd)) };
        })
      };
    }),

  applyTrimmerPreset: (id, preset) => {
    const deltaMap: Record<StudioState['hlFilter']['trimmerPreset'], number> = {
      original: 0,
      '15s': 15,
      '30s': 30,
      '60s': 60,
      '120s': 120
    };
    const delta = deltaMap[preset];
    set((s) => {
      const maxDur = s.create.metadata?.durationSec && s.create.metadata.durationSec > 0 ? s.create.metadata.durationSec : Infinity;
      return {
        hlFilter: { ...s.hlFilter, trimmerPreset: preset },
        highlights: s.highlights.map((h) => {
          if (h.id !== id) return h;
          const nextStart = Math.max(0, h.aiStartSec - delta);
          const nextEnd = Math.min(maxDur, Math.max(nextStart + 10, h.aiEndSec + delta));
          return {
            ...h,
            startSec: nextStart,
            endSec: nextEnd,
            startTime: fmtSec(Math.round(nextStart)),
            endTime: fmtSec(Math.round(nextEnd))
          };
        })
      };
    });
  },

  updateHighlightField: (id, field, val) =>
    set((s) => ({
      highlights: s.highlights.map((h) => (h.id === id ? { ...h, [field]: val } : h))
    })),

  setStyleScope: (scope) => set({ styleScope: scope }),
  setStyleTab: (tab) => set({ styleTab: tab }),
  setActiveStyleClipId: (id) => set({ activeStyleClipId: id }),
  setShowFaceBoxes: (show) => set({ showFaceBoxes: show }),

  patchActiveStyle: (patch) =>
    set((s) => {
      if (s.styleScope === 'one' && s.activeStyleClipId) {
        const clipId = s.activeStyleClipId;
        const base = s.styleOverrides[clipId] ?? clone(s.styleGlobal);
        return {
          styleOverrides: {
            ...s.styleOverrides,
            [clipId]: { ...base, ...patch }
          }
        };
      }
      return { styleGlobal: { ...s.styleGlobal, ...patch } };
    }),

  applyBrandKit: (kitId) => {
    const kit = get().brandKits.find((k) => k.id === kitId);
    if (!kit) return;
    set({ activeBrandKitId: kitId });
    const hookTtsProvider =
      kit.hookTtsProvider === 'elevenlabs' ? 'elevenlabs' : DEFAULT_STYLE_GLOBAL.hookTtsProvider;
    const hookTtsVoice =
      typeof kit.hookTtsVoice === 'string' && kit.hookTtsVoice.trim().length > 0
        ? kit.hookTtsVoice
        : hookTtsProvider === 'elevenlabs'
        ? ''
        : DEFAULT_STYLE_GLOBAL.hookTtsVoice;
    get().patchActiveStyle({
      captionPreset: normalizeCaptionPresetId(kit.captionPreset),
      hookStyle: normalizeHookStyleId(kit.hookStyle),
      ...(kit.hookAccentColor ? { hookAccentColor: kit.hookAccentColor } : {}),
      ratio: kit.ratio,
      reframeMode: kit.reframeMode,
      watermarkText: kit.watermark,
      creditText: kit.credit,
      captionFont: kit.font,
      captionSize: finiteNumberOr(kit.captionSize, DEFAULT_STYLE_GLOBAL.captionSize),
      hookScale: finiteNumberOr(kit.hookScale, DEFAULT_STYLE_GLOBAL.hookScale),
      hookPosX: finiteNumberOr(kit.hookPosX, DEFAULT_STYLE_GLOBAL.hookPosX),
      hookPosY: finiteNumberOr(kit.hookPosY, DEFAULT_STYLE_GLOBAL.hookPosY),
      hookSfxPreset: kit.hookSfxPreset ?? (kit.sfx && kit.sfx.trim() ? 'custom' : 'none'),
      sfxName: kit.sfx ?? '',
      bgmName: kit.bgm ?? '',
      hookTtsEnabled:
        typeof kit.hookTtsEnabled === 'boolean'
          ? kit.hookTtsEnabled
          : DEFAULT_STYLE_GLOBAL.hookTtsEnabled,
      hookTtsProvider,
      hookTtsVoice,
      hookTtsRate: finiteNumberOr(kit.hookTtsRate, DEFAULT_STYLE_GLOBAL.hookTtsRate),
      hookTtsVolume: finiteNumberOr(kit.hookTtsVolume, DEFAULT_STYLE_GLOBAL.hookTtsVolume)
    });
  },

  setRenderMode: (mode) => set((s) => ({ renderConfig: { ...s.renderConfig, mode } })),
  setEncoder: (encoder) => {
    const gpuOn = encoder !== 'cpu';
    safeLocalSet('lc_gpu_enabled', gpuOn ? 'true' : 'false');
    set((s) => ({
      gpuAccelerationEnabled: gpuOn,
      renderConfig: { ...s.renderConfig, encoder }
    }));
  },
  patchRenderConfig: (patch) => set((s) => ({ renderConfig: { ...s.renderConfig, ...patch } })),

  moveSelectedHighlightUp: (id) =>
    set((s) => {
      const arr = [...s.highlights];
      const idx = arr.findIndex((x) => x.id === id);
      if (idx <= 0) return s;
      for (let p = idx - 1; p >= 0; p--) {
        if (arr[p].selected) {
          const tmp = arr[p];
          arr[p] = arr[idx];
          arr[idx] = tmp;
          break;
        }
      }
      return { highlights: arr };
    }),

  launchBatchRender: (clips) => {
    const enc = get().renderConfig.encoder;
    const encLabel = enc === 'nvenc' ? 'h264_nvenc' : enc === 'cpu' ? 'libx264' : enc;
    set((s) => {
      const targetClips = clips ?? s.highlights.filter((h) => h.selected);
      const seededJobs: RenderJob[] = targetClips.map((h) => ({
        id: `j_${h.id}`,
        highlightId: h.id,
        title: h.title,
        stage: `Queued (${enc.toUpperCase()})`,
        progress: 2,
        status: 'waiting',
        encoder: encLabel,
        outputPath: null
      }));
      const remaining = s.queue.filter((q) => !seededJobs.some((nj) => nj.id === q.id));
      return {
        renderConfig: { ...s.renderConfig, started: true },
        queue: [...seededJobs, ...remaining]
      };
    });
  },

  finalizeBatchRender: (rendered, failed) =>
    set((s) => {
      const failedById = new Map(failed.map((f) => [f.id.startsWith('j_') ? f.id : `j_${f.id}`, f.error]));
      const renderedByHighlightId = new Map<string, ClipItem>();
      for (const c of rendered) {
        if (c.highlightId) {
          renderedByHighlightId.set(c.highlightId, c);
        }
      }
      const nextQueue = s.queue.map((job) => {
        const failErr = failedById.get(job.id);
        if (failErr) {
          return { ...job, status: 'failed' as const, progress: 100, stage: failErr.slice(0, 140) };
        }
        const hlKey = job.highlightId ?? (job.id.startsWith('j_') ? job.id.slice(2) : job.id);
        const matchedClip =
          renderedByHighlightId.get(hlKey) ?? rendered.find((c) => c.title === job.title);
        if (matchedClip) {
          return {
            ...job,
            status: 'done' as const,
            progress: 100,
            stage: 'Completed · MP4 ready',
            outputPath: matchedClip.outputPath ?? null
          };
        }
        return job;
      });
      const existingIds = new Set(rendered.map((c) => c.id));
      const mergedClips = [...rendered, ...s.clips.filter((c) => !existingIds.has(c.id))];
      const countsByProject = new Map<string, number>();
      for (const c of mergedClips) {
        countsByProject.set(c.projectId, (countsByProject.get(c.projectId) ?? 0) + 1);
      }
      const nextProjects = s.projects.map((p) => {
        const cnt = countsByProject.get(p.id);
        return cnt !== undefined ? { ...p, renderedCount: cnt, stepReached: cnt > 0 ? ('render' as const) : p.stepReached } : p;
      });
      return {
        queue: nextQueue,
        clips: mergedClips,
        projects: nextProjects
      };
    }),

  retryQueueJob: (id) =>
    set((s) => ({
      queue: s.queue.map((j) =>
        j.id === id ? { ...j, status: 'rendering', progress: 0, stage: 'Retrying render...' } : j
      )
    })),

  cancelQueueJob: (id) =>
    set((s) => ({
      queue: s.queue.map((j) =>
        j.id === id ? { ...j, status: 'failed', stage: 'Cancelled by user' } : j
      )
    })),

  clearCompletedJobs: () =>
    set((s) => ({ queue: s.queue.filter((j) => j.status !== 'done') })),

  setProjects: (projects) => set({ projects }),
  addProject: (project) => set((s) => ({ projects: [project, ...s.projects.filter((p) => p.id !== project.id)] })),
  setClips: (clips) =>
    set((s) => ({
      clips,
      calendarPosts: deriveCalendarPostsFromClips(clips, s.youtubeAccounts)
    })),
  removeClip: (id) =>
    set((s) => ({
      clips: s.clips.filter((c) => c.id !== id),
      calendarPosts: s.calendarPosts.filter((p) => p.clipId !== id && p.id !== `cp_${id}`)
    })),
  patchProjectFilter: (patch) => set((s) => ({ projectFilter: { ...s.projectFilter, ...patch } })),
  patchClipFilter: (patch) => set((s) => ({ clipFilter: { ...s.clipFilter, ...patch } })),
  toggleClipSelected: (id) =>
    set((s) => {
      const exists = s.clipFilter.selectedIds.includes(id);
      return {
        clipFilter: {
          ...s.clipFilter,
          selectedIds: exists
            ? s.clipFilter.selectedIds.filter((x) => x !== id)
            : [...s.clipFilter.selectedIds, id]
        }
      };
    }),

  updateClip: (id, patch) =>
    set((s) => ({ clips: s.clips.map((c) => (c.id === id ? { ...c, ...patch } : c)) })),

  setCalendarView: (view) => set({ calendarView: view }),

  scheduleClipToDay: (clipId, day, time = '19:30', platform = 'youtube', color = '#FF0033') =>
    set((s) => {
      const clip = s.clips.find((c) => c.id === clipId);
      if (!clip) return s;
      const post: CalendarPost = {
        id: `cp_${clipId}_${Date.now()}`,
        clipId,
        day,
        time,
        title: shortWords(clip.title, 18),
        platform,
        color
      };
      return {
        clips: s.clips.map((c) => (c.id === clipId ? { ...c, status: 'scheduled' } : c)),
        calendarPosts: [...s.calendarPosts, post]
      };
    }),

  setYouTubeAccounts: (youtubeAccounts) =>
    set((s) => {
      const stillValid = youtubeAccounts.some((a) => a.id === s.calendarTargetAccountId);
      const nextTarget = stillValid
        ? s.calendarTargetAccountId
        : youtubeAccounts.find((a) => a.isDefault)?.id ?? youtubeAccounts[0]?.id ?? '';
      return {
        youtubeAccounts,
        calendarTargetAccountId: nextTarget,
        calendarPosts: deriveCalendarPostsFromClips(s.clips, youtubeAccounts)
      };
    }),

  setYouTubeBrowser: (youtubeBrowser) => set({ youtubeBrowser }),
  setYouTubeUploadProgress: (youtubeUploadProgress) => set({ youtubeUploadProgress }),
  setCalendarTargetAccountId: (calendarTargetAccountId) => set({ calendarTargetAccountId }),
  setYouTubePublishDefaults: (time, visibility) =>
    set({
      youtubeDefaultPublishTime: time || '19:00',
      youtubeDefaultVisibility: visibility || 'public'
    }),

  recordClipYouTubePublish: (clipId, result) =>
    set((s) => {
      const vis: YouTubeVisibility | undefined =
        result.visibility === 'public' ||
        result.visibility === 'unlisted' ||
        result.visibility === 'private'
          ? result.visibility
          : undefined;
      const nextClips = s.clips.map((c) => {
        if (c.id !== clipId) return c;
        return {
          ...c,
          status: result.status,
          youtubeAccountId: result.accountId,
          youtubeChannelId: result.channelId,
          youtubeUrl: result.youtubeUrl || c.youtubeUrl,
          scheduledAt:
            result.status === 'scheduled'
              ? result.scheduledAt ?? c.scheduledAt
              : undefined,
          youtubeVisibility: vis ?? c.youtubeVisibility
        };
      });

      const targetClip = nextClips.find((c) => c.id === clipId);
      const filteredPosts = s.calendarPosts.filter(
        (p) => p.clipId !== clipId && p.id !== `cp_${clipId}`
      );
      let nextPosts = filteredPosts;
      if (result.status === 'scheduled' && targetClip && targetClip.scheduledAt) {
        const dt = new Date(targetClip.scheduledAt);
        const now = new Date();
        if (
          !Number.isNaN(dt.getTime()) &&
          dt.getFullYear() === now.getFullYear() &&
          dt.getMonth() === now.getMonth()
        ) {
          const matchedAcc = s.youtubeAccounts.find(
            (a) => a.id === result.accountId || a.channelId === result.channelId
          );
          const hh = String(dt.getHours()).padStart(2, '0');
          const mm = String(dt.getMinutes()).padStart(2, '0');
          nextPosts = [
            ...filteredPosts,
            {
              id: `cp_${clipId}`,
              clipId,
              day: dt.getDate(),
              time: `${hh}:${mm}`,
              title: shortWords(targetClip.title, 18),
              platform: 'youtube',
              color: '#FF0033',
              channelId: result.channelId || matchedAcc?.channelId,
              channelName: matchedAcc?.channelName,
              youtubeUrl: result.youtubeUrl || targetClip.youtubeUrl,
              scheduledAt: targetClip.scheduledAt
            }
          ];
        }
      }

      return {
        clips: nextClips,
        calendarPosts: nextPosts
      };
    }),
  setBrandKits: (brandKits) => {
    const normalized = brandKits.map((k) => ({
      ...k,
      captionPreset: normalizeCaptionPresetId(k.captionPreset),
      hookStyle: normalizeHookStyleId(k.hookStyle)
    }));
    set({
      brandKits: normalized.length ? normalized : [clone(DEFAULT_BRAND_KIT)],
      activeBrandKitId: normalized[0]?.id ?? DEFAULT_BRAND_KIT.id
    });
  },

  createBrandKit: () => {
    const s = get();
    const nk: BrandKit = {
      ...clone(DEFAULT_BRAND_KIT),
      id: `bk_${Date.now()}`,
      name: `Brand Kit #${s.brandKits.length + 1}`,
      isDefault: false
    };
    set({ brandKits: [...s.brandKits, nk], activeBrandKitId: nk.id });
    return nk;
  },

  updateBrandKit: (id, patch) =>
    set((s) => ({
      brandKits: s.brandKits.map((k) => (k.id === id ? { ...k, ...patch } : k))
    })),

  deleteBrandKit: (id) =>
    set((s) => {
      const remaining = s.brandKits.filter((k) => k.id !== id);
      const nextList = remaining.length ? remaining : [clone(DEFAULT_BRAND_KIT)];
      return {
        brandKits: nextList,
        activeBrandKitId: s.activeBrandKitId === id ? nextList[0].id : s.activeBrandKitId
      };
    }),

  setDefaultBrandKit: (id) =>
    set((s) => ({
      brandKits: s.brandKits.map((k) => ({ ...k, isDefault: k.id === id }))
    })),

  setSettingsPromptOverride: (val) => set({ settingsPromptOverride: val }),
  clearTempCache: () => set((s) => ({ settingsUi: { ...s.settingsUi, tempSizeMb: 0 } })),
  setRuntimeSnapshot: (patch) => set((s) => ({ runtime: { ...s.runtime, ...patch } })),
  setTempSizeMb: (mb) => set((s) => ({ settingsUi: { ...s.settingsUi, tempSizeMb: mb } })),

  applyRenderProgressEvent: (ev) =>
    set((s) => {
      const prev = s.queue.find((j) => j.id === ev.jobId);
      const updatedJob: RenderJob = {
        id: ev.jobId,
        highlightId: prev?.highlightId ?? (ev.jobId.startsWith('j_') ? ev.jobId.slice(2) : undefined),
        title: prev?.title || ev.title,
        stage: ev.stage,
        progress: ev.progress,
        status: ev.status,
        encoder: prev?.encoder || ev.encoder,
        outputPath: ev.outputPath ?? prev?.outputPath ?? null
      };

      let nextClips = s.clips;
      if (ev.status === 'done' && ev.outputPath) {
        const hl = s.highlights.find((h) => `j_${h.id}` === ev.jobId);
        const activeProj = s.projects[0];
        const clipId = `clip_${ev.jobId}`;
        const clipEntry: ClipItem = {
          id: clipId,
          projectId: activeProj?.id ?? 'local',
          project: activeProj?.title ?? s.create.metadata?.title ?? 'LarcClipper Project',
          title: updatedJob.title,
          duration: hl ? fmtSec(Math.round(hl.endSec - hl.startSec)) : '0:00',
          score: hl?.virality_score ?? 8,
          status: 'rendered',
          date: new Date().toISOString().slice(0, 10),
          thumb: s.create.metadata?.thumbnail ?? '',
          cropPos: '50% 42%',
          sampleCap: hl?.words.slice(0, 3).join(' ') ?? '',
          socialDesc: hl?.description ?? '',
          outputPath: ev.outputPath
        };
        const clipExists = s.clips.some((c) => c.id === clipId);
        nextClips = clipExists
          ? s.clips.map((c) => (c.id === clipId ? { ...c, ...clipEntry } : c))
          : [clipEntry, ...s.clips];
      }

      return {
        queue: prev
          ? s.queue.map((j) => (j.id === ev.jobId ? updatedJob : j))
          : [updatedJob, ...s.queue],
        clips: nextClips
      };
    }),

  applyPipelineProgressEvent: (ev) =>
    set((s) => {
      if (ev.stage === 'proxy') {
        return {
          session: {
            ...s.session,
            proxyProgress: ev.progress,
            proxyMessage: ev.message
          }
        };
      }
      return {
        analyzing: {
          ...s.analyzing,
          progress: ev.progress,
          activeStep: ev.stepIndex,
          logs: ev.message ? [...s.analyzing.logs.slice(-60), `[python-core] ${ev.message}`] : s.analyzing.logs
        }
      };
    }),

  applyDependencyProgressEvent: (ev) =>
    set((s) => ({
      runtime: {
        ...s.runtime,
        depProgress: {
          ...s.runtime.depProgress,
          [ev.name]: ev
        }
      }
    })),

  setUpdaterState: (patch) =>
    set((s) => ({
      updater: { ...s.updater, ...patch }
    })),

  applyUpdateCheckResult: (info, { manual }) =>
    set((s) => {
      const shouldOpen =
        info.updateAvailable &&
        (manual || info.latestVersion !== s.updater.skippedVersion) &&
        !hasActiveRenderJobs(s.queue);
      return {
        updater: {
          ...s.updater,
          checking: false,
          info,
          lastCheckedAt: new Date().toISOString(),
          lastError: null,
          modalOpen: shouldOpen ? true : s.updater.modalOpen,
          ...(s.updater.applying ? {} : { savedDownloadPath: null, progress: null })
        }
      };
    }),

  skipUpdateVersion: (version) =>
    set((s) => ({
      updater: {
        ...s.updater,
        skippedVersion: version,
        modalOpen: false
      }
    })),

  applyUpdateProgressEvent: (ev) =>
    set((s) => {
      if (ev.stage === 'cancelled') {
        return {
          updater: {
            ...s.updater,
            applying: false,
            progress: null,
            lastError: null
          }
        };
      }
      if (ev.stage === 'error') {
        return {
          updater: {
            ...s.updater,
            applying: false,
            progress: ev,
            lastError: ev.message || 'Update failed.'
          }
        };
      }
      if (ev.stage === 'fallback_saved') {
        return {
          updater: {
            ...s.updater,
            applying: false,
            progress: ev,
            lastError: null
          }
        };
      }
      return {
        updater: {
          ...s.updater,
          applying: true,
          progress: ev,
          lastError: null
        }
      };
    })
}));
