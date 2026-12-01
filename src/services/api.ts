import { invoke } from '@tauri-apps/api/core';
import { listen, type UnlistenFn } from '@tauri-apps/api/event';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { open as openDialog, save as saveDialog } from '@tauri-apps/plugin-dialog';
import type { DurationPreset, EncoderId, Highlight, RenderMode, StyleConfig } from '@/types/domain';
import { buildHighlightPrompt } from '@/lib/prompts';

/**
 * Typed Frontend → Tauri 2 Rust Core IPC bridge (zero Python sidecar).
 * In browser-only preview mode (`npm run dev`), methods fail safely or return
 * empty diagnostics without injecting mock or test data.
 */

export interface BinaryStatusDto {
  name: string;
  available: boolean;
  path: string | null;
  version: string | null;
  source: 'portable' | 'appdata' | 'path' | 'missing' | string;
}

export interface DependencyProgressEventDto {
  name: string;
  stage: string;
  progress: number;
  status: 'downloading' | 'extracting' | 'done' | 'error' | string;
  message: string;
}

export interface GpuEncoderDto {
  id: string;
  ffmpegCodec: string;
  name: string;
  detected: boolean;
  detail: string;
}

export interface GpuHardwareDto {
  gpuType: 'nvidia' | 'amd' | 'intel' | 'apple' | 'none' | string;
  name: string;
  available: boolean;
}

export interface GpuDetectionReportDto {
  primaryGpu: GpuHardwareDto;
  allGpus: GpuHardwareDto[];
  recommendedEncoderId: string;
  recommendedCodec: string;
  recommendedLabel: string;
  hardwareReady: boolean;
  ffmpegInstalled: boolean;
  reason: string;
  encoders: GpuEncoderDto[];
}

export interface CookiesStatusDto {
  valid: boolean;
  path: string;
  foundKeys: string[];
  message: string;
}

export interface StorageStatsDto {
  dataDir: string;
  tempDir: string;
  outputDir: string;
  tempSizeBytes: number;
  tempSizeMb: number;
}

export interface RenderJobEventDto {
  jobId: string;
  title: string;
  stage: string;
  progress: number;
  status: 'waiting' | 'rendering' | 'captions' | 'done' | 'failed';
  encoder: string;
  outputPath: string | null;
}

export interface PipelineProgressEventDto {
  stepIndex: number;
  progress: number;
  message: string;
}

export interface VideoMetadataDto {
  url: string;
  source: string;
  title: string;
  channel: string;
  durationSec: number;
  thumbnail: string;
  subtitleLangs: string[];
  origCaptionCode: string | null;
  heatmap: number[];
}

export interface AnalyzeResponseDto {
  metadata: VideoMetadataDto;
  highlights: Highlight[];
  modelUsed: string;
}

export interface ReplizAccountDto {
  id: string;
  name: string;
  handle: string;
  platform: string;
  connected: boolean;
}

export interface ReplizScheduleResultDto {
  accountId: string;
  success: boolean;
  message: string;
}

export interface ProjectRecordDto {
  id: string;
  title: string;
  channel: string;
  source: string;
  url: string;
  duration: string;
  clipsCount: number;
  renderedCount: number;
  createdAt: string;
}

export interface BrandKitRecordDto {
  id: string;
  name: string;
  isDefault: boolean;
  payloadJson: string;
}

export interface StudioEngineApi {
  isTauriRuntime(): boolean;

  windowMinimize(): Promise<void>;
  windowToggleMaximize(): Promise<void>;
  windowClose(): Promise<void>;

  pickVideoFile(): Promise<string | null>;
  pickCookiesFile(): Promise<string | null>;
  pickSrtFile(): Promise<string | null>;
  pickAudioFile(): Promise<string | null>;
  pickOutputFolder(): Promise<string | null>;
  pickZipSavePath(defaultName: string): Promise<string | null>;
  openFolder(path: string): Promise<void>;
  readTextFile(path: string): Promise<string>;

  probeEngines(): Promise<BinaryStatusDto[]>;
  getBinariesDir(): Promise<string>;
  setBinariesDir(path: string): Promise<string>;
  resetBinariesDir(): Promise<string>;
  downloadOrUpdateDependency(name: string): Promise<BinaryStatusDto[]>;
  downloadAllDependencies(): Promise<BinaryStatusDto[]>;
  detectGpuEncoders(): Promise<GpuEncoderDto[]>;
  detectGpuReport(): Promise<GpuDetectionReportDto | null>;
  getCookiesStatus(): Promise<CookiesStatusDto>;
  saveCookiesFromFile(filePath: string): Promise<CookiesStatusDto>;
  deleteCookies(): Promise<CookiesStatusDto>;
  getStorageStats(): Promise<StorageStatsDto>;
  clearTempCache(): Promise<number>;

  saveSecretKey(key: string, value: string): Promise<void>;
  hasSecretKey(key: string): Promise<boolean>;

  testAiConnection(
    provider: string,
    model: string,
    opts?: { apiKey?: string; baseUrl?: string }
  ): Promise<{ ok: boolean; latencyMs: number; message?: string }>;
  fetchAiModels(opts: { apiKey?: string; baseUrl: string }): Promise<string[]>;
  fetchVideoMetadata(url: string): Promise<VideoMetadataDto | null>;
  analyzeHighlights(req: {
    url: string;
    apiKey?: string | null;
    baseUrl: string;
    model: string;
    fallbackModels: string[];
    numClips: number;
    outputLanguage: string;
    durationPreset: DurationPreset;
    userDirection?: string | null;
    customTemplate?: string | null;
    rangeStart?: string | null;
    rangeEnd?: string | null;
    suppliedSrt?: string | null;
    transcriptSource?: string | null;
  }): Promise<AnalyzeResponseDto>;
  generateSocialCopy(
    title: string,
    lang: 'id' | 'en',
    opts?: { description?: string; baseUrl?: string; model?: string; apiKey?: string }
  ): Promise<{ description: string }>;
  previewCompiledPrompt(input: {
    numClips: number;
    outputLanguage: string;
    durationPreset: DurationPreset;
    userDirection: string;
    videoContext?: string;
    transcript?: string;
    customTemplate?: string;
  }): string;

  startBatchRender(
    highlights: Highlight[],
    encoder: EncoderId,
    opts?: {
      sourceUrlOrPath?: string;
      mode?: RenderMode;
      quality?: string;
      filePrefix?: string;
      fileSuffix?: string;
      outputFolder?: string;
      styleGlobal?: StyleConfig;
      styleOverrides?: Record<string, StyleConfig>;
    }
  ): Promise<{ accepted: number }>;
  cancelRenderJob(jobId: string): Promise<boolean>;
  exportBatchZip(clipPaths: string[], zipPath: string): Promise<string>;

  listReplizAccounts(opts?: { accessKey?: string; secretKey?: string }): Promise<ReplizAccountDto[]>;
  scheduleReplizPost(args: {
    accessKey?: string;
    secretKey?: string;
    accountIds: string[];
    title: string;
    description: string;
    videoUrl: string;
    scheduleIso: string;
  }): Promise<ReplizScheduleResultDto[]>;

  dbListProjects(): Promise<ProjectRecordDto[]>;
  dbSaveProject(project: ProjectRecordDto): Promise<void>;
  dbListBrandKits(): Promise<BrandKitRecordDto[]>;
  dbSaveBrandKit(kit: BrandKitRecordDto): Promise<void>;
  dbDeleteBrandKit(id: string): Promise<void>;
  dbGetSetting(key: string): Promise<string | null>;
  dbSetSetting(key: string, value: string): Promise<void>;

  onRenderProgress(cb: (ev: RenderJobEventDto) => void): Promise<UnlistenFn>;
  onPipelineProgress(cb: (ev: PipelineProgressEventDto) => void): Promise<UnlistenFn>;
  onDependencyProgress(cb: (ev: DependencyProgressEventDto) => void): Promise<UnlistenFn>;
}

function hasTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

function requireDesktopError(): Error {
  return new Error('Run LarcClipper Pro as a desktop app (Tauri) to use this native feature.');
}

function toStylePayload(style: StyleConfig) {
  return {
    ratio: style.ratio,
    reframeMode: style.reframeMode,
    smoothing: style.smoothing,
    autoSplit2: style.autoSplit2,
    facecamCorner: style.facecamCorner,
    captionPreset: style.captionPreset,
    captionFont: style.captionFont,
    captionSize: style.captionSize,
    captionCase: style.captionCase,
    oneLineStrict: style.oneLineStrict,
    captionPosY: style.captionPosY,
    syncOffset: style.syncOffset,
    autoEmoji: style.autoEmoji,
    highlightKeywords: style.highlightKeywords,
    hookPrefix: style.hookPrefix,
    hookSuffix: style.hookSuffix,
    hookDuration: style.hookDuration,
    watermarkText: style.watermarkText,
    watermarkOpacity: style.watermarkOpacity,
    creditText: style.creditText,
    bgmPath: style.bgmName.trim() ? style.bgmName.trim() : null,
    bgmVolume: style.bgmVolume,
    bgmStart: style.bgmStart,
    bgmFade: style.bgmFade,
    sfxPath: style.sfxName.trim() ? style.sfxName.trim() : null,
    sfxVolume: style.sfxVolume,
    voiceBoost: style.voiceBoost
  };
}

export const studioApi: StudioEngineApi = {
  isTauriRuntime: hasTauri,

  async windowMinimize() {
    if (!hasTauri()) return;
    await getCurrentWindow().minimize();
  },

  async windowToggleMaximize() {
    if (!hasTauri()) return;
    await getCurrentWindow().toggleMaximize();
  },

  async windowClose() {
    if (!hasTauri()) return;
    await getCurrentWindow().close();
  },

  async pickVideoFile() {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select Local Video',
      filters: [{ name: 'Video', extensions: ['mp4', 'mkv', 'mov', 'webm', 'avi'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickCookiesFile() {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select cookies.txt',
      filters: [{ name: 'Cookies Text', extensions: ['txt'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickSrtFile() {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select Subtitle File (.srt)',
      filters: [{ name: 'SubRip Subtitle', extensions: ['srt'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickAudioFile() {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select Audio File',
      filters: [{ name: 'Audio', extensions: ['mp3', 'wav', 'm4a', 'ogg', 'flac', 'aac'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickOutputFolder() {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      directory: true,
      multiple: false,
      title: 'Select Folder'
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickZipSavePath(defaultName) {
    if (!hasTauri()) return null;
    const selected = await saveDialog({
      title: 'Save Clips ZIP Archive',
      defaultPath: defaultName,
      filters: [{ name: 'ZIP Archive', extensions: ['zip'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async openFolder(path) {
    if (!hasTauri() || !path.trim()) return;
    await invoke('open_folder_in_explorer', { path });
  },

  async readTextFile(path) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<string>('read_text_file', { path });
  },

  async probeEngines() {
    if (!hasTauri()) return [];
    return invoke<BinaryStatusDto[]>('probe_engines');
  },

  async getBinariesDir() {
    if (!hasTauri()) return '';
    return invoke<string>('get_binaries_dir');
  },

  async setBinariesDir(path) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<string>('set_binaries_dir', { path });
  },

  async resetBinariesDir() {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<string>('reset_binaries_dir');
  },

  async downloadOrUpdateDependency(name) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<BinaryStatusDto[]>('download_or_update_dependency', { name });
  },

  async downloadAllDependencies() {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<BinaryStatusDto[]>('download_all_dependencies');
  },

  async detectGpuEncoders() {
    if (!hasTauri()) return [];
    return invoke<GpuEncoderDto[]>('detect_gpu_encoders');
  },

  async detectGpuReport() {
    if (!hasTauri()) return null;
    return invoke<GpuDetectionReportDto>('detect_gpu_report');
  },

  async getCookiesStatus() {
    if (!hasTauri()) {
      return {
        valid: false,
        path: '',
        foundKeys: [],
        message: 'cookies.txt is not configured yet.'
      };
    }
    return invoke<CookiesStatusDto>('get_cookies_status');
  },

  async saveCookiesFromFile(filePath) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<CookiesStatusDto>('save_cookies_from_file', { filePath });
  },

  async deleteCookies() {
    if (!hasTauri()) {
      return { valid: false, path: '', foundKeys: [], message: 'cookies.txt is not configured yet.' };
    }
    return invoke<CookiesStatusDto>('delete_cookies');
  },

  async getStorageStats() {
    if (!hasTauri()) {
      return {
        dataDir: '',
        tempDir: '',
        outputDir: '',
        tempSizeBytes: 0,
        tempSizeMb: 0
      };
    }
    return invoke<StorageStatsDto>('get_storage_stats');
  },

  async clearTempCache() {
    if (!hasTauri()) return 0;
    return invoke<number>('clear_temp_cache');
  },

  async saveSecretKey(key, value) {
    if (!hasTauri()) return;
    await invoke('save_secret_key', { key, value });
  },

  async hasSecretKey(key) {
    if (!hasTauri()) return false;
    return invoke<boolean>('has_secret_key', { key });
  },

  async testAiConnection(_provider, model, opts) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<{ ok: boolean; latencyMs: number; message: string }>('test_ai_connection', {
      args: {
        apiKey: opts?.apiKey ?? null,
        baseUrl: opts?.baseUrl ?? '',
        model
      }
    });
  },

  async fetchAiModels(opts) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<string[]>('fetch_ai_models', {
      args: {
        apiKey: opts.apiKey ?? null,
        baseUrl: opts.baseUrl
      }
    });
  },

  async fetchVideoMetadata(url) {
    if (!hasTauri()) return null;
    return invoke<VideoMetadataDto>('fetch_video_metadata', { url });
  },

  async analyzeHighlights(req) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<AnalyzeResponseDto>('analyze_highlights', { req });
  },

  async generateSocialCopy(title, lang, opts) {
    if (!hasTauri()) throw requireDesktopError();
    const description = await invoke<string>('generate_social_copy', {
      args: {
        apiKey: opts?.apiKey ?? null,
        baseUrl: opts?.baseUrl ?? '',
        model: opts?.model ?? '',
        title,
        description: opts?.description ?? '',
        lang
      }
    });
    return { description };
  },

  previewCompiledPrompt(input) {
    return buildHighlightPrompt({
      numClips: input.numClips,
      outputLanguage: input.outputLanguage,
      videoContext: input.videoContext ?? '',
      transcript: input.transcript ?? '',
      durationPreset: input.durationPreset,
      userDirection: input.userDirection,
      customTemplate: input.customTemplate
    });
  },

  async startBatchRender(highlights, encoder, opts) {
    if (!hasTauri()) throw requireDesktopError();
    if (!opts?.styleGlobal || !opts?.sourceUrlOrPath) {
      throw new Error('Video source and style configuration are required to start rendering.');
    }
    const accepted = await invoke<number>('start_batch_render', {
      req: {
        sourceUrlOrPath: opts.sourceUrlOrPath,
        mode: opts.mode ?? 'separate',
        encoder,
        quality: opts.quality ?? '1080p',
        filePrefix: opts.filePrefix ?? '',
        fileSuffix: opts.fileSuffix ?? '',
        outputFolder: opts.outputFolder ?? '',
        clips: highlights.map((h) => {
          const st = opts.styleOverrides?.[h.id] ?? opts.styleGlobal!;
          const dur = Math.max(1, h.endSec - h.startSec);
          const wordStep = h.words.length ? dur / h.words.length : 0.4;
          return {
            jobId: `j_${h.id}`,
            title: h.title,
            startSec: h.startSec,
            endSec: h.endSec,
            hookText: h.hook_text,
            speakerPreset: h.speakerPreset,
            style: toStylePayload(st),
            words: h.words.map((w, idx) => ({
              word: w,
              start: idx * wordStep,
              end: (idx + 1) * wordStep
            }))
          };
        })
      }
    });
    return { accepted };
  },

  async cancelRenderJob(jobId) {
    if (!hasTauri()) return true;
    return invoke<boolean>('cancel_render_job', { jobId });
  },

  async exportBatchZip(clipPaths, zipPath) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<string>('export_batch_zip', { clipPaths, zipPath });
  },

  async listReplizAccounts(opts) {
    if (!hasTauri()) return [];
    return invoke<ReplizAccountDto[]>('list_repliz_accounts', {
      accessKey: opts?.accessKey ?? null,
      secretKey: opts?.secretKey ?? null
    });
  },

  async scheduleReplizPost(args) {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<ReplizScheduleResultDto[]>('schedule_repliz_post', { args });
  },

  async dbListProjects() {
    if (!hasTauri()) return [];
    return invoke<ProjectRecordDto[]>('db_list_projects');
  },

  async dbSaveProject(project) {
    if (!hasTauri()) return;
    await invoke('db_save_project', { project });
  },

  async dbListBrandKits() {
    if (!hasTauri()) return [];
    return invoke<BrandKitRecordDto[]>('db_list_brand_kits');
  },

  async dbSaveBrandKit(kit) {
    if (!hasTauri()) return;
    await invoke('db_save_brand_kit', { kit });
  },

  async dbDeleteBrandKit(id) {
    if (!hasTauri()) return;
    await invoke('db_delete_brand_kit', { id });
  },

  async dbGetSetting(key) {
    if (!hasTauri()) return null;
    return invoke<string | null>('db_get_setting', { key });
  },

  async dbSetSetting(key, value) {
    if (!hasTauri()) return;
    await invoke('db_set_setting', { key, value });
  },

  async onRenderProgress(cb) {
    if (!hasTauri()) return () => {};
    return listen<RenderJobEventDto>('render:progress', (ev) => cb(ev.payload));
  },

  async onPipelineProgress(cb) {
    if (!hasTauri()) return () => {};
    return listen<PipelineProgressEventDto>('pipeline:progress', (ev) => cb(ev.payload));
  },

  async onDependencyProgress(cb) {
    if (!hasTauri()) return () => {};
    return listen<DependencyProgressEventDto>('dependency:progress', (ev) => cb(ev.payload));
  }
};
