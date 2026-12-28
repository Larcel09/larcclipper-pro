import { convertFileSrc, invoke } from '@tauri-apps/api/core';
import { listen, type UnlistenFn } from '@tauri-apps/api/event';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { open as openDialog, save as saveDialog } from '@tauri-apps/plugin-dialog';
import type {
  AppUpdateApplyResult,
  AppUpdateInfo,
  AppUpdateProgress,
  ClipItem,
  DurationPreset,
  EncoderId,
  Highlight,
  HookSfxPresetId,
  HookTtsProvider,
  ProjectItem,
  RenderMode,
  StyleConfig,
  SubtitleTrack,
  TimedWord,
  TranscriptLine,
  TranscriptSource,
  TtsVoiceOption,
  YouTubeAccount,
  YouTubeBeginLoginResult,
  YouTubeBrowserInfo,
  YouTubeUploadProgress,
  YouTubeUploadResult,
  YouTubeVisibility
} from '@/types/domain';
import {
  CAPTION_PRESETS,
  EDGE_TTS_VOICES,
  normalizeCaptionPresetId,
  normalizeHookStyleId,
  sanitizeHexColor
} from '@/lib/defaults';
import { fmtSec } from '@/lib/format';
import { buildHighlightPrompt } from '@/lib/prompts';

let inflightGpuReport: Promise<GpuDetectionReportDto | null> | null = null;

function sanitizeFileAffix(raw: string | undefined): string {
  return String(raw ?? '')
    .replace(/[/\\<>:"|?*\x00-\x1f]/g, '')
    .replace(/\.\.+/g, '')
    .trim()
    .slice(0, 48);
}

export function isValidAiBaseUrl(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed) return true;
  try {
    const parsed = new URL(trimmed);
    if (parsed.username || parsed.password) return false;
    if (parsed.protocol === 'https:') return true;
    if (parsed.protocol === 'http:') {
      const host = parsed.hostname.toLowerCase();
      return host === 'localhost' || host === '127.0.0.1' || host === '[::1]' || host === '::1';
    }
    return false;
  } catch {
    return false;
  }
}

/**
 * Typed Frontend -> Thin Tauri 2 Rust Shell -> Python Sidecar Core (`larcclipper_core`) bridge.
 * In browser-only dev preview (`npm run dev`), methods fail safely without injecting fake/seed data.
 */

export interface AppConfigDto {
  schema_version?: number;
  onboarding_completed: boolean;
  language: string;
  theme: string;
  color_mode: string;
  binaries_dir: string;
  sessions_dir: string;
  ai_provider: string;
  ai_base_url: string;
  ai_model: string;
  ai_fallback_models: string[];
  custom_highlight_prompt: string;
  use_gpu: boolean;
  quality_preset: string;
  clip_padding_before: number;
  clip_padding_after: number;
  default_aspect_ratio: string;
  default_reframe_mode: string;
  default_duration_preset: string;
  default_num_clips: number;
  captions_enabled: boolean;
  caption_style: string;
  caption_position: string;
  caption_words_per_line: number;
  caption_primary_color: string;
  caption_highlight_color: string;
  hook_enabled: boolean;
  hook_style: string;
  hook_duration: number;
  hook_accent_color: string;
  logo_path: string;
  logo_position: string;
  logo_scale: number;
  logo_opacity: number;
  credit_enabled: boolean;
  credit_prefix: string;
  credit_text: string;
  credit_position: string;
  youtube_default_publish_time?: string;
  youtube_default_visibility?: string;
  auto_check_updates?: boolean;
  skipped_update_version?: string;
}

export interface SecretStatusDto {
  has_ai_api_key: boolean;
  has_elevenlabs_api_key: boolean;
}

export interface RuntimeInfoDto {
  version: string;
  exe_dir?: string;
  app_data_dir: string;
  default_binaries_dir: string;
  binaries_dir: string;
  default_sessions_dir: string;
  sessions_dir: string;
  config_path: string;
  sidecar_mode: string;
}

export interface BinaryStatusDto {
  name: string;
  available: boolean;
  path: string | null;
  version: string | null;
  source: 'managed' | 'missing' | 'broken' | string;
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
  stage?: string;
}

export interface VideoMetadataDto {
  videoId?: string;
  url: string;
  source: string;
  title: string;
  channel: string;
  durationSec: number;
  thumbnail: string;
  subtitleLangs: string[];
  subtitleTracks: SubtitleTrack[];
  origCaptionCode: string | null;
  heatmap: number[];
}

export interface AnalyzeResponseDto {
  sessionId: string;
  sessionDir: string;
  metadata: VideoMetadataDto;
  segments: TranscriptLine[];
  words: TimedWord[];
  highlights: Highlight[];
  modelUsed: string;
  transcriptSource?: string;
}

export interface ProxyDownloadDto {
  proxyPath: string;
  thumbs: string[];
  cached: boolean;
}

export interface BrandKitRecordDto {
  id: string;
  name: string;
  isDefault: boolean;
  payloadJson: string;
}

function hasTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

function requireDesktopError(): Error {
  return new Error('Run LarcClipper Pro as a desktop app to use this feature.');
}

async function sidecarCall<T = Record<string, unknown>>(
  command: string,
  params: Record<string, unknown> = {}
): Promise<T> {
  if (!hasTauri()) throw requireDesktopError();
  return invoke<T>('sidecar_invoke', { command, params });
}

function mapDependenciesPayload(raw: Record<string, any>): BinaryStatusDto[] {
  const entries = [
    { key: 'yt_dlp', name: 'yt-dlp' },
    { key: 'ffmpeg', name: 'ffmpeg' },
    { key: 'ffprobe', name: 'ffprobe' },
    { key: 'deno', name: 'deno' },
    { key: 'face_landmarker', name: 'face_landmarker' },
    { key: 'whisper_cli', name: 'whisper_cli' },
    { key: 'whisper_model', name: 'whisper_model' }
  ];
  return entries.map(({ key, name }) => {
    const item = raw?.[key] ?? {};
    return {
      name,
      available: Boolean(item.installed),
      path: item.path ?? null,
      version: item.version ?? null,
      source: item.source ?? 'missing'
    };
  });
}

function mapGpuPayload(raw: Record<string, any>): GpuDetectionReportDto {
  const hwList: GpuHardwareDto[] = Array.isArray(raw.hardware_gpus)
    ? raw.hardware_gpus.map((g: any) => ({
        gpuType: String(g.vendor || 'none'),
        name: String(g.name || 'Unknown GPU'),
        available: true
      }))
    : [];

  const primaryGpu: GpuHardwareDto = hwList[0] ?? {
    gpuType: raw.gpu_type || 'none',
    name: raw.gpu_name || 'CPU (libx264)',
    available: Boolean(raw.hardware_detected)
  };

  const codecToId = (codec: string): string => {
    if (codec.includes('nvenc')) return 'nvenc';
    if (codec.includes('amf')) return 'amf';
    if (codec.includes('qsv')) return 'qsv';
    if (codec.includes('videotoolbox')) return 'videotoolbox';
    return 'cpu';
  };

  const encoders: GpuEncoderDto[] = Array.isArray(raw.encoders)
    ? raw.encoders.map((e: any) => ({
        id: codecToId(String(e.id || '')),
        ffmpegCodec: String(e.id || 'libx264'),
        name: String(e.label || e.id || 'Encoder'),
        detected: Boolean(e.available),
        detail: e.available ? 'Verified' : String(e.error || 'Unavailable')
      }))
    : [];

  if (raw.ffmpeg_installed) {
    encoders.push({
      id: 'cpu',
      ffmpegCodec: 'libx264',
      name: 'CPU (libx264)',
      detected: true,
      detail: 'Software fallback ready'
    });
  }

  const recCodec = String(raw.encoder || 'libx264');
  const recEnc = encoders.find((e) => e.ffmpegCodec === recCodec);

  return {
    primaryGpu,
    allGpus: hwList,
    recommendedEncoderId: codecToId(recCodec),
    recommendedCodec: recCodec,
    recommendedLabel: recEnc?.name || (recCodec === 'libx264' ? 'CPU (libx264)' : recCodec),
    hardwareReady: Boolean(raw.available),
    ffmpegInstalled: Boolean(raw.ffmpeg_installed),
    reason: String(raw.status_message || ''),
    encoders
  };
}

function mapVideoMetadata(raw: Record<string, any>): VideoMetadataDto {
  const manual: SubtitleTrack[] = Array.isArray(raw.subtitles)
    ? raw.subtitles.map((t: any) => ({
        code: String(t.code || ''),
        name: String(t.name || t.code || ''),
        auto: false,
        hasJson3: Boolean(t.has_json3)
      }))
    : [];
  const auto: SubtitleTrack[] = Array.isArray(raw.automatic_captions)
    ? raw.automatic_captions.map((t: any) => ({
        code: String(t.code || ''),
        name: String(t.name || t.code || ''),
        auto: true,
        hasJson3: Boolean(t.has_json3)
      }))
    : [];

  const allTracks = [...manual, ...auto];
  const rawHeat = Array.isArray(raw.heatmap) ? raw.heatmap : [];
  const maxVal = rawHeat.reduce((mx: number, p: any) => Math.max(mx, Number(p?.value ?? 0)), 0.001);
  const heatmap = rawHeat.map((p: any) => Math.round((Number(p?.value ?? 0) / maxVal) * 100));

  return {
    videoId: String(raw.video_id || ''),
    url: String(raw.url || raw.source_url || ''),
    source: String(raw.source_type === 'local' ? 'local' : 'youtube'),
    title: String(raw.title || 'Untitled Video'),
    channel: String(raw.channel || ''),
    durationSec: Number(raw.duration || 0),
    thumbnail: String(raw.thumbnail || ''),
    subtitleLangs: allTracks.map((t) => t.code),
    subtitleTracks: allTracks,
    origCaptionCode: raw.recommended_subtitle ? String(raw.recommended_subtitle) : allTracks[0]?.code ?? null,
    heatmap
  };
}

function mapHighlight(raw: Record<string, any>, idx: number): Highlight {
  const startSec = Number(raw.start_seconds ?? raw.startSec ?? 0);
  const endSec = Number(raw.end_seconds ?? raw.endSec ?? startSec + 60);
  const aiStartSec = Number(raw.ai_start_seconds ?? raw.aiStartSec ?? startSec);
  const aiEndSec = Number(raw.ai_end_seconds ?? raw.aiEndSec ?? endSec);
  const hook = String(raw.hook_text || raw.title || '');
  return {
    id: String(raw.id || `hl_${idx + 1}`),
    startSec,
    endSec,
    startTime: String(raw.start_time || fmtSec(Math.round(startSec))),
    endTime: String(raw.end_time || fmtSec(Math.round(endSec))),
    aiStartSec,
    aiEndSec,
    title: String(raw.title || `Clip ${idx + 1}`),
    description: String(raw.description || ''),
    virality_score: Number(raw.virality_score ?? 7),
    hook_text: hook,
    selected: raw.selected !== false,
    words: hook.split(/\s+/).filter(Boolean)
  };
}

export function serializeHighlightForSession(h: Highlight): Record<string, unknown> {
  return {
    id: h.id,
    title: h.title,
    description: h.description,
    hook_text: h.hook_text,
    virality_score: h.virality_score,
    start_seconds: h.startSec,
    end_seconds: h.endSec,
    start_time: h.startTime,
    end_time: h.endTime,
    ai_start_seconds: h.aiStartSec,
    ai_end_seconds: h.aiEndSec,
    selected: h.selected
  };
}

function mapSegments(rawSegments: any[]): TranscriptLine[] {
  if (!Array.isArray(rawSegments)) return [];
  return rawSegments.map((seg, i) => ({
    id: `seg_${seg.index ?? i + 1}`,
    startSec: Number(seg.start ?? 0),
    endSec: Number(seg.end ?? 0),
    time: String(seg.start_time || fmtSec(Math.round(Number(seg.start ?? 0)))),
    text: String(seg.text || ''),
    zone: 'ai'
  }));
}

function mapWords(rawWords: any[]): TimedWord[] {
  if (!Array.isArray(rawWords)) return [];
  return rawWords
    .map((w) => ({
      word: String(w?.word ?? '').trim(),
      start: Number(w?.start ?? 0),
      end: Number(w?.end ?? 0)
    }))
    .filter((w) => w.word.length > 0);
}

function clampFiniteNumber(val: unknown, fallback: number, min: number, max: number): number {
  if (val === undefined || val === null || val === '') return fallback;
  const num = Number(val);
  const safe = Number.isFinite(num) ? num : fallback;
  return Math.max(min, Math.min(max, safe));
}

export function buildRenderOptions(
  style: StyleConfig,
  opts: {
    useGpu: boolean;
    encoder?: EncoderId;
    mode?: RenderMode;
    quality: string;
    paddingBefore: number;
    paddingAfter: number;
    filePrefix?: string;
    fileSuffix?: string;
    outputFolder?: string;
  }
): Record<string, unknown> {
  const reframeMap: Record<StyleConfig['reframeMode'], string> = {
    speaker: 'face_tracking',
    center_blur: 'center_blur',
    center_black: 'center_black',
    split: 'streamer_split',
    pip: 'corner_pip',
    original: 'original'
  };

  const aspectMap: Record<string, string> = {
    '9:16': '9:16',
    '1:1': '1:1',
    '4:5': '4:5',
    '4:3': '4:3',
    '16:9': '16:9',
    '16:9-lb': '9:16'
  };

  const presetId = normalizeCaptionPresetId(style.captionPreset);
  const presetObj = CAPTION_PRESETS.find((p) => p.id === presetId) ?? CAPTION_PRESETS[0];
  const hookStyleId = normalizeHookStyleId(style.hookStyle);
  const position = style.captionPosY < 35 ? 'top' : style.captionPosY < 62 ? 'center' : 'bottom';
  const hookDuration = style.hookDuration === '10s' ? 10.0 : style.hookDuration === '5s' ? 5.0 : 0;
  const qualityTier = opts.quality === '4k' ? 'high' : opts.quality === '720p' ? 'fast' : 'balanced';
  const creditOnly = style.creditText.trim();
  const wmOnly = style.watermarkText.trim();
  const hasLogo = Boolean(style.watermarkLogoPath && style.watermarkType === 'image');
  const effectiveCredit = creditOnly || (hasLogo ? '' : wmOnly);
  const creditPos = creditOnly
    ? style.watermarkPos === 'bottom-right'
      ? 'bottom-left'
      : 'bottom-right'
    : style.watermarkPos || 'top-right';

  const isOriginal = style.reframeMode === 'original';
  const rawCaptionSize = Number(style.captionSize);
  const captionFontSize = Math.max(
    40,
    Math.min(
      110,
      Math.round(Number.isFinite(rawCaptionSize) && rawCaptionSize > 0 ? rawCaptionSize : presetObj.fontSize)
    )
  );
  const hookSfxPreset: HookSfxPresetId =
    style.hookSfxPreset || (style.sfxName.trim() ? 'custom' : 'none');
  const hookTtsProvider: HookTtsProvider =
    style.hookTtsProvider === 'elevenlabs' ? 'elevenlabs' : 'edge';
  const hookTtsVoice = String(
    style.hookTtsVoice || (hookTtsProvider === 'elevenlabs' ? '' : 'id-ID-GadisNeural')
  ).trim();
  const hookTtsVolumePct = clampFiniteNumber(style.hookTtsVolume, 110, 50, 150);

  return {
    aspect_ratio: isOriginal ? '16:9' : aspectMap[style.ratio] || '9:16',
    reframe_mode: isOriginal
      ? 'original'
      : style.ratio === '16:9-lb'
      ? 'center_black'
      : reframeMap[style.reframeMode] || 'face_tracking',
    smoothing: style.smoothing,
    auto_split_2: Boolean(style.autoSplit2),
    facecam_corner: style.facecamCorner || 'bottom-right',
    quality: qualityTier,
    use_gpu: opts.useGpu,
    encoder: opts.encoder && opts.encoder !== 'auto' ? opts.encoder : undefined,
    mode: opts.mode ?? 'separate',
    padding_before: opts.paddingBefore,
    padding_after: opts.paddingAfter,
    file_prefix: sanitizeFileAffix(opts.filePrefix),
    file_suffix: sanitizeFileAffix(opts.fileSuffix),
    output_dir: opts.outputFolder ?? '',
    captions_enabled: presetId !== 'none',
    caption_style: presetId,
    caption_font: style.captionFont || presetObj.fontFamily,
    caption_primary_color: presetObj.primaryColor,
    caption_highlight_color: presetObj.color,
    caption_case: style.captionCase,
    caption_position: position,
    caption_pos_y: Number(style.captionPosY),
    caption_font_size: captionFontSize,
    caption_words_per_line: style.oneLineStrict
      ? Math.min(3, presetObj.wordsPerLine)
      : presetObj.wordsPerLine,
    one_line_strict: Boolean(style.oneLineStrict),
    sync_offset: Number(style.syncOffset || 0),
    auto_emoji: Boolean(style.autoEmoji),
    highlight_keywords: Boolean(style.highlightKeywords),
    translate_lang: style.translateLang || 'none',
    hook_enabled: hookStyleId !== 'none',
    hook_style: hookStyleId,
    hook_accent_color: sanitizeHexColor(style.hookAccentColor, '#FACC15'),
    hook_duration: hookDuration,
    hook_scale: clampFiniteNumber(style.hookScale, 100, 60, 150),
    hook_pos_x: clampFiniteNumber(style.hookPosX, 50, 10, 90),
    hook_pos_y: clampFiniteNumber(style.hookPosY, 8, 4, 85),
    hook_sfx_preset: hookSfxPreset,
    hook_tts_enabled: Boolean(style.hookTtsEnabled),
    hook_tts_provider: hookTtsProvider,
    hook_tts_voice: hookTtsVoice,
    hook_tts_rate: Math.round(clampFiniteNumber(style.hookTtsRate, 105, 75, 135)),
    hook_tts_volume: Math.round((hookTtsVolumePct / 100) * 1000) / 1000,
    logo_path: hasLogo ? style.watermarkLogoPath || '' : '',
    logo_position: style.watermarkPos || 'top-right',
    logo_opacity: Math.max(0.1, Math.min(1, style.watermarkOpacity / 100)),
    watermark_text: hasLogo ? '' : wmOnly,
    watermark_position: style.watermarkPos || 'top-right',
    credit_enabled: Boolean(effectiveCredit),
    credit_text: effectiveCredit,
    credit_position: creditPos,
    credit_opacity: Math.max(0.15, Math.min(1, style.watermarkOpacity / 100)),
    bgm_path: style.bgmName.trim(),
    bgm_volume: Math.max(0, Math.min(1, style.bgmVolume / 100)),
    bgm_start: Math.max(0, Number(style.bgmStart || 0)),
    bgm_fade: Boolean(style.bgmFade),
    sfx_path: style.sfxName.trim(),
    sfx_volume: Math.max(0, Math.min(1.5, style.sfxVolume / 100)),
    voice_boost: Math.max(0.1, Math.min(3.0, style.voiceBoost / 100))
  };
}

export const mapStyleToPythonOptions = buildRenderOptions;

function mapDurationPresetToPython(preset: DurationPreset): string {
  if (preset === '15_45') return '15_45';
  if (preset === '30_60') return 'short';
  if (preset === '90_180') return 'long';
  if (preset === 'auto') return 'auto';
  return 'medium';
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

export const studioApi = {
  isTauriRuntime: hasTauri,

  toAssetUrl(filePath: string | null | undefined): string {
    if (!filePath) return '';
    const trimmed = filePath.trim();
    if (!trimmed) return '';
    const lower = trimmed.toLowerCase();
    if (lower.startsWith('javascript:') || lower.startsWith('vbscript:')) {
      return '';
    }
    if (lower.startsWith('data:')) {
      return /^data:image\/(?:png|jpeg|jpg|webp|gif);base64,[a-z0-9+/=\s]+$/i.test(trimmed)
        ? trimmed
        : '';
    }
    if (lower.startsWith('https://') || lower.startsWith('blob:') || lower.startsWith('asset:')) {
      return trimmed;
    }
    if (lower.startsWith('http://')) {
      return lower.startsWith('http://asset.localhost/') ? trimmed : '';
    }
    if (!hasTauri()) return trimmed;
    return convertFileSrc(trimmed);
  },

  async windowMinimize() {
    if (!hasTauri()) return;
    await getCurrentWindow().minimize();
  },

  async windowToggleMaximize() {
    if (!hasTauri()) return;
    await getCurrentWindow().toggleMaximize();
  },

  async windowIsMaximized(): Promise<boolean> {
    if (!hasTauri()) return false;
    try {
      return await getCurrentWindow().isMaximized();
    } catch {
      return false;
    }
  },

  async onWindowResized(callback: () => void): Promise<() => void> {
    if (!hasTauri()) return () => {};
    try {
      return await getCurrentWindow().onResized(() => {
        callback();
      });
    } catch {
      return () => {};
    }
  },

  async windowClose() {
    if (!hasTauri()) return;
    await getCurrentWindow().close();
  },

  async pickVideoFile(): Promise<string | null> {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select Local Video',
      filters: [{ name: 'Video', extensions: ['mp4', 'mkv', 'mov', 'webm', 'avi'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickLogoImage(): Promise<string | null> {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select Watermark Logo Image',
      filters: [{ name: 'Image', extensions: ['png', 'jpg', 'jpeg', 'webp'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickCookiesFile(): Promise<string | null> {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select cookies.txt',
      filters: [{ name: 'Cookies Text', extensions: ['txt'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickSrtFile(): Promise<string | null> {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select Subtitle File (.srt)',
      filters: [{ name: 'SubRip Subtitle', extensions: ['srt', 'vtt'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickAudioFile(): Promise<string | null> {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      multiple: false,
      title: 'Select Audio File',
      filters: [{ name: 'Audio', extensions: ['mp3', 'wav', 'm4a', 'ogg', 'flac', 'aac'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickOutputFolder(): Promise<string | null> {
    if (!hasTauri()) return null;
    const selected = await openDialog({
      directory: true,
      multiple: false,
      title: 'Select Folder'
    });
    return typeof selected === 'string' ? selected : null;
  },

  async pickZipSavePath(defaultName: string): Promise<string | null> {
    if (!hasTauri()) return null;
    const selected = await saveDialog({
      title: 'Save Clips ZIP Archive',
      defaultPath: defaultName,
      filters: [{ name: 'ZIP Archive', extensions: ['zip'] }]
    });
    return typeof selected === 'string' ? selected : null;
  },

  async openFolder(path: string): Promise<void> {
    if (!hasTauri() || !path.trim()) return;
    await invoke('open_path_in_explorer', { path });
  },

  async readTextFile(path: string): Promise<string> {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<string>('read_text_file', { path });
  },

  async getConfig(): Promise<AppConfigDto | null> {
    if (!hasTauri()) return null;
    return invoke<AppConfigDto>('get_app_config');
  },

  async saveConfig(config: AppConfigDto): Promise<AppConfigDto> {
    if (!hasTauri()) return config;
    return invoke<AppConfigDto>('save_app_config', { config });
  },

  async patchConfig(patch: Partial<AppConfigDto>): Promise<AppConfigDto | null> {
    if (!hasTauri()) return null;
    return invoke<AppConfigDto>('patch_app_config', { patch });
  },

  async getRuntimeInfo(): Promise<RuntimeInfoDto | null> {
    if (!hasTauri()) return null;
    return invoke<RuntimeInfoDto>('get_runtime_info');
  },

  async getSecretStatus(): Promise<SecretStatusDto> {
    if (!hasTauri()) {
      return {
        has_ai_api_key: false,
        has_elevenlabs_api_key: false
      };
    }
    return invoke<SecretStatusDto>('get_secret_status');
  },

  async saveSecretKey(key: string, value: string): Promise<void> {
    if (!hasTauri()) return;
    await invoke('set_secret', { key, value });
  },

  async hasSecretKey(key: string): Promise<boolean> {
    const st = await this.getSecretStatus();
    if (key === 'ai_api_key') return st.has_ai_api_key;
    if (key === 'elevenlabs_api_key') return st.has_elevenlabs_api_key;
    return false;
  },

  async pingSidecar(): Promise<Record<string, any> | null> {
    if (!hasTauri()) return null;
    return sidecarCall('ping');
  },

  async listTtsVoices(provider: HookTtsProvider, apiKey?: string): Promise<TtsVoiceOption[]> {
    if (!hasTauri()) {
      if (provider === 'edge') return [...EDGE_TTS_VOICES];
      throw requireDesktopError();
    }
    const raw = await sidecarCall<{ voices?: any[] }>('tts_list_voices', {
      provider,
      elevenlabs_api_key: apiKey ?? ''
    });
    const voices = Array.isArray(raw.voices) ? raw.voices : [];
    return voices
      .map((v: any) => ({
        id: String(v?.id || ''),
        name: String(v?.name || v?.id || ''),
        locale: String(v?.locale || ''),
        gender: String(v?.gender || ''),
        provider: (v?.provider === 'elevenlabs' ? 'elevenlabs' : 'edge') as HookTtsProvider
      }))
      .filter((v) => v.id.length > 0);
  },

  async previewHookTts(params: {
    text: string;
    provider: HookTtsProvider;
    voice: string;
    ratePct: number;
    apiKey?: string;
  }): Promise<{ audioPath: string; cached: boolean; provider: HookTtsProvider; voice: string }> {
    const ratePct = Math.round(clampFiniteNumber(params.ratePct, 105, 75, 135));
    const raw = await sidecarCall<Record<string, any>>('tts_preview', {
      text: params.text,
      provider: params.provider,
      voice: params.voice,
      rate_pct: ratePct,
      elevenlabs_api_key: params.apiKey ?? ''
    });
    return {
      audioPath: String(raw.audio_path || ''),
      cached: Boolean(raw.cached),
      provider: (raw.provider === 'elevenlabs' ? 'elevenlabs' : params.provider) as HookTtsProvider,
      voice: String(raw.voice || params.voice)
    };
  },

  async probeEngines(): Promise<BinaryStatusDto[]> {
    if (!hasTauri()) return [];
    const raw = await sidecarCall<Record<string, any>>('probe_dependencies');
    return mapDependenciesPayload(raw);
  },

  async getBinariesDir(): Promise<string> {
    if (!hasTauri()) return '';
    const info = await invoke<RuntimeInfoDto>('get_runtime_info');
    return info.binaries_dir;
  },

  async setBinariesDir(path: string): Promise<string> {
    if (!hasTauri()) throw requireDesktopError();
    await this.patchConfig({ binaries_dir: path });
    return path;
  },

  async resetBinariesDir(): Promise<string> {
    if (!hasTauri()) throw requireDesktopError();
    await invoke<AppConfigDto>('reset_binaries_dir');
    const info = await invoke<RuntimeInfoDto>('get_runtime_info');
    return info.binaries_dir;
  },

  async downloadOrUpdateDependency(name: string): Promise<BinaryStatusDto[]> {
    const raw = await sidecarCall<Record<string, any>>('download_dependency', { id: name });
    return mapDependenciesPayload(raw.dependencies ?? raw);
  },

  async downloadAllDependencies(): Promise<BinaryStatusDto[]> {
    const raw = await sidecarCall<Record<string, any>>('download_dependency', { id: 'all' });
    return mapDependenciesPayload(raw.dependencies ?? raw);
  },

  async detectGpuReport(): Promise<GpuDetectionReportDto | null> {
    if (!hasTauri()) return null;
    if (inflightGpuReport) return inflightGpuReport;
    inflightGpuReport = sidecarCall<Record<string, any>>('detect_gpu')
      .then((raw) => mapGpuPayload(raw))
      .finally(() => {
        inflightGpuReport = null;
      });
    return inflightGpuReport;
  },

  async detectGpuEncoders(): Promise<GpuEncoderDto[]> {
    const report = await this.detectGpuReport();
    return report?.encoders ?? [];
  },

  async getCookiesStatus(): Promise<CookiesStatusDto> {
    if (!hasTauri()) {
      return { valid: false, path: '', foundKeys: [], message: 'cookies.txt is not configured yet.' };
    }
    const raw = await sidecarCall<Record<string, any>>('load_cookies_status');
    const valid = Boolean(raw.configured && raw.valid);
    return {
      valid,
      path: String(raw.path || ''),
      foundKeys: [
        ...(raw.has_youtube ? ['youtube.com'] : []),
        ...(raw.has_google ? ['google.com'] : [])
      ],
      message: valid
        ? `cookies.txt active (${raw.cookie_count || 0} entries, 1080p unlocked).`
        : String(raw.error || 'cookies.txt is not configured yet.')
    };
  },

  async saveCookiesFromFile(filePath: string): Promise<CookiesStatusDto> {
    const content = await this.readTextFile(filePath);
    const raw = await sidecarCall<Record<string, any>>('save_cookies', { content });
    const valid = Boolean(raw.saved && raw.valid);
    return {
      valid,
      path: String(raw.path || ''),
      foundKeys: [
        ...(raw.has_youtube ? ['youtube.com'] : []),
        ...(raw.has_google ? ['google.com'] : [])
      ],
      message: valid
        ? `Saved ${raw.cookie_count || 0} Netscape cookies (1080p unlocked).`
        : String(raw.error || 'Invalid Netscape cookies.txt format.')
    };
  },

  async deleteCookies(): Promise<CookiesStatusDto> {
    if (!hasTauri()) {
      return { valid: false, path: '', foundKeys: [], message: 'cookies.txt is not configured yet.' };
    }
    await sidecarCall('clear_cookies');
    return { valid: false, path: '', foundKeys: [], message: 'Cookies removed.' };
  },

  async getStorageStats(): Promise<StorageStatsDto> {
    if (!hasTauri()) {
      return { dataDir: '', tempDir: '', outputDir: '', tempSizeBytes: 0, tempSizeMb: 0 };
    }
    const [info, stats] = await Promise.all([
      invoke<RuntimeInfoDto>('get_runtime_info'),
      sidecarCall<Record<string, any>>('get_storage_stats').catch(() => ({} as Record<string, any>))
    ]);
    const bytes = Number(stats.temp_size_bytes || 0);
    return {
      dataDir: info.app_data_dir,
      tempDir: info.sessions_dir,
      outputDir: info.sessions_dir,
      tempSizeBytes: bytes,
      tempSizeMb: Number(stats.temp_size_mb ?? Math.round((bytes / (1024 * 1024)) * 100) / 100)
    };
  },

  async clearTempCache(): Promise<number> {
    if (!hasTauri()) return 0;
    const raw = await sidecarCall<Record<string, any>>('clear_temp_cache');
    return Number(raw.freed_bytes || 0);
  },

  async fetchAiModels(opts: { apiKey?: string; baseUrl: string }): Promise<string[]> {
    const raw = await sidecarCall<{ models?: { id: string }[] }>('list_ai_models', {
      api_key: opts.apiKey ?? '',
      base_url: opts.baseUrl
    });
    return (raw.models ?? []).map((m) => m.id).filter(Boolean);
  },

  async testAiConnection(
    _provider: string,
    model: string,
    opts?: { apiKey?: string; baseUrl?: string }
  ): Promise<{ ok: boolean; latencyMs: number; message?: string }> {
    const started = performance.now();
    const raw = await sidecarCall<Record<string, any>>('test_ai_connection', {
      api_key: opts?.apiKey ?? '',
      base_url: opts?.baseUrl ?? '',
      model
    });
    return {
      ok: Boolean(raw.ok),
      latencyMs: Math.max(1, Math.round(performance.now() - started)),
      message: String(raw.reply || '')
    };
  },

  async fetchVideoMetadata(url: string): Promise<VideoMetadataDto | null> {
    if (!hasTauri()) return null;
    const raw = await sidecarCall<Record<string, any>>('get_subtitles', { url });
    return mapVideoMetadata(raw);
  },

  async analyzeHighlights(req: {
    url: string;
    apiKey?: string | null;
    baseUrl: string;
    model: string;
    fallbackModels: string[];
    numClips: number;
    outputLanguage: string;
    subtitleLang?: string;
    transcriptSource?: TranscriptSource;
    durationPreset: DurationPreset;
    userDirection?: string | null;
    customTemplate?: string | null;
    localSrtPath?: string | null;
    rangeStart?: string | null;
    rangeEnd?: string | null;
    videoMeta?: Record<string, unknown> | null;
  }): Promise<AnalyzeResponseDto> {
    const raw = await sidecarCall<Record<string, any>>('analyze_video', {
      url: req.url,
      api_key: req.apiKey ?? '',
      base_url: req.baseUrl,
      model: req.model,
      fallback_models: req.fallbackModels,
      num_clips: req.numClips,
      output_language: req.outputLanguage,
      subtitle_lang: req.subtitleLang ?? '',
      transcript_source: req.transcriptSource ?? 'auto',
      duration_preset: mapDurationPresetToPython(req.durationPreset),
      user_direction: req.userDirection ?? '',
      custom_prompt: req.customTemplate ?? '',
      local_srt_path: req.localSrtPath ?? '',
      range_start: req.rangeStart ?? '',
      range_end: req.rangeEnd ?? '',
      video_meta: req.videoMeta ?? undefined
    });

    const metadata = mapVideoMetadata(raw.video ?? {});
    const highlights = Array.isArray(raw.highlights)
      ? raw.highlights.map((h: any, i: number) => mapHighlight(h, i))
      : [];
    const segments = mapSegments(raw.segments ?? []);
    const words = mapWords(raw.words ?? []);

    return {
      sessionId: String(raw.session_id || ''),
      sessionDir: String(raw.session_dir || ''),
      metadata,
      segments,
      words,
      highlights,
      modelUsed: String(raw.model || req.model),
      transcriptSource: typeof raw.transcript_source === 'string' ? raw.transcript_source : undefined
    };
  },

  async downloadProxy(sessionDir: string, url: string, duration = 0): Promise<ProxyDownloadDto> {
    const raw = await sidecarCall<Record<string, any>>('download_proxy', {
      session_dir: sessionDir,
      url,
      duration
    });
    return {
      proxyPath: String(raw.proxy_path || ''),
      thumbs: Array.isArray(raw.thumbs) ? raw.thumbs.map(String) : [],
      cached: Boolean(raw.cached)
    };
  },

  async startBatchRender(
    highlights: Highlight[],
    encoder: EncoderId,
    opts?: {
      sessionDir?: string;
      sourceUrlOrPath?: string;
      videoTitle?: string;
      channelName?: string;
      videoDuration?: number;
      mode?: RenderMode;
      quality?: string;
      filePrefix?: string;
      fileSuffix?: string;
      outputFolder?: string;
      paddingBefore?: number;
      paddingAfter?: number;
      styleGlobal?: StyleConfig;
      styleOverrides?: Record<string, StyleConfig>;
    }
  ): Promise<{ accepted: number; rendered: ClipItem[]; failed: { id: string; title: string; error: string }[] }> {
    if (!opts?.styleGlobal || !opts?.sourceUrlOrPath) {
      throw new Error('Video source and style configuration are required to start rendering.');
    }
    if (!opts.sessionDir) {
      throw new Error('Analyze a video first so a session directory exists.');
    }

    const useGpu = encoder !== 'cpu';
    const baseOpts = {
      useGpu,
      encoder,
      mode: opts.mode ?? 'separate',
      quality: opts.quality ?? '1080p',
      paddingBefore: opts.paddingBefore ?? 1.5,
      paddingAfter: opts.paddingAfter ?? 2.5,
      filePrefix: opts.filePrefix ?? '',
      fileSuffix: opts.fileSuffix ?? '',
      outputFolder: opts.outputFolder ?? ''
    };
    const pyOpts = mapStyleToPythonOptions(opts.styleGlobal, baseOpts);

    const raw = await sidecarCall<Record<string, any>>('process_selected_highlights', {
      session_dir: opts.sessionDir,
      source_url: opts.sourceUrlOrPath,
      video_title: opts.videoTitle || 'Untitled Video',
      channel_name: opts.channelName || '',
      video_duration: opts.videoDuration || 0,
      highlights: highlights.map((h) => {
        const clipStyle = opts.styleOverrides?.[h.id];
        const effStyle = clipStyle ?? opts.styleGlobal!;
        return {
          id: h.id,
          title: h.title,
          description: h.description,
          hook_text: `${effStyle.hookPrefix ?? ''}${h.hook_text || h.title}${effStyle.hookSuffix ?? ''}`,
          virality_score: h.virality_score,
          start_seconds: h.startSec,
          end_seconds: h.endSec,
          ...(clipStyle ? { options: mapStyleToPythonOptions(clipStyle, baseOpts) } : {})
        };
      }),
      options: pyOpts
    });

    const renderedRaw = Array.isArray(raw.rendered) ? raw.rendered : [];
    const rendered: ClipItem[] = renderedRaw.map((c: any) => ({
      id: String(c.id || `clip_${Date.now()}`),
      highlightId: c.highlight_id ? String(c.highlight_id) : undefined,
      clipDir: String(c.clip_dir || ''),
      projectId: String(c.session_id || 'local'),
      project: String(c.source_title || opts.videoTitle || 'Session'),
      title: String(c.title || 'Clip'),
      duration: fmtSec(Math.round(Number(c.duration_seconds || 0))),
      score: Number(c.virality_score || 8),
      status: 'rendered',
      date: c.created_at ? new Date(Number(c.created_at) * 1000).toISOString().slice(0, 10) : '',
      thumb: c.thumbnail_path ? this.toAssetUrl(String(c.thumbnail_path)) : '',
      cropPos: '50% 42%',
      sampleCap: String(c.hook_text || '').split(/\s+/).slice(0, 3).join(' '),
      socialDesc: String(c.description || ''),
      outputPath: String(c.video_path || ''),
      transcriptExcerpt: String(c.transcript_excerpt || ''),
      reframeMode: c.reframe_mode ? String(c.reframe_mode) : undefined
    }));

    const failed = Array.isArray(raw.failed)
      ? raw.failed.map((f: any) => ({
          id: String(f.id || ''),
          title: String(f.title || ''),
          error: String(f.error || 'Failed')
        }))
      : [];

    return { accepted: highlights.length, rendered, failed };
  },

  async cancelRenderJob(_jobId: string): Promise<boolean> {
    if (!hasTauri()) return true;
    const killed = await invoke<number>('cancel_sidecar_jobs', { tag: 'render' });
    return killed >= 0;
  },

  async cancelAnalysis(): Promise<boolean> {
    if (!hasTauri()) return true;
    const killed = await invoke<number>('cancel_sidecar_jobs', { tag: 'analyze' });
    return killed >= 0;
  },

  async exportBatchZip(clipPaths: string[], zipPath: string): Promise<string> {
    if (!hasTauri()) throw requireDesktopError();
    await invoke<number>('export_clips_zip', { clipPaths, destZipPath: zipPath });
    return zipPath;
  },

  async generateSocialCopy(
    title: string,
    lang: 'id' | 'en',
    opts?: {
      description?: string;
      hookText?: string;
      transcriptExcerpt?: string;
      baseUrl?: string;
      model?: string;
      apiKey?: string;
    }
  ): Promise<{ title: string; description: string; hashtags: string[] }> {
    const raw = await sidecarCall<Record<string, any>>('generate_social_title', {
      title,
      hook_text: opts?.hookText ?? title,
      transcript_excerpt: opts?.transcriptExcerpt ?? opts?.description ?? title,
      output_language: lang === 'id' ? 'Indonesian' : 'English',
      base_url: opts?.baseUrl ?? '',
      model: opts?.model ?? '',
      api_key: opts?.apiKey ?? ''
    });
    const tags = Array.isArray(raw.hashtags) ? raw.hashtags.map(String) : [];
    const cap = String(raw.social_caption || '');
    const fullDesc = tags.length > 0 ? `${cap}\n\n${tags.join(' ')}`.trim() : cap;
    return {
      title: String(raw.social_title || title),
      description: fullDesc,
      hashtags: tags
    };
  },

  previewCompiledPrompt(input: {
    numClips: number;
    outputLanguage: string;
    durationPreset: DurationPreset;
    userDirection: string;
    videoContext?: string;
    transcript?: string;
    customTemplate?: string;
  }): string {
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

  async listSessions(): Promise<ProjectItem[]> {
    if (!hasTauri()) return [];
    let raw: { sessions?: any[] };
    try {
      raw = await invoke<{ sessions?: any[] }>('list_sessions_fast');
    } catch {
      raw = await sidecarCall<{ sessions?: any[] }>('list_sessions');
    }
    return (raw.sessions ?? []).map((s: any) => ({
      id: String(s.session_id || ''),
      sessionDir: String(s.session_dir || ''),
      sourceUrl: String(s.source_url || ''),
      title: String(s.title || s.session_id || 'Untitled'),
      channel: String(s.channel || ''),
      source: String(s.source_url || '').startsWith('http') ? 'youtube' : 'local',
      duration: fmtSec(Math.round(Number(s.duration || 0))),
      date: s.created_at ? new Date(Number(s.created_at) * 1000).toISOString().slice(0, 10) : '',
      clipsCount: Number(s.highlight_count || 0),
      renderedCount: Number(s.clip_count || 0),
      stepReached: Number(s.clip_count || 0) > 0 ? 'render' : 'highlights',
      thumb: String(s.thumbnail || '')
    }));
  },

  async loadSession(sessionDir: string): Promise<{
    sessionId: string;
    sessionDir: string;
    metadata: VideoMetadataDto;
    highlights: Highlight[];
    segments: TranscriptLine[];
    words: TimedWord[];
    proxyPath: string;
    thumbs: string[];
  }> {
    if (!hasTauri()) throw requireDesktopError();
    let raw: Record<string, any>;
    try {
      raw = await invoke<Record<string, any>>('load_session_fast', { sessionDir });
    } catch (err) {
      const msg = String(err).toLowerCase();
      if (msg.includes('access denied') || msg.includes('outside')) {
        throw err;
      }
      raw = await sidecarCall<Record<string, any>>('load_session', { session_dir: sessionDir });
    }
    const s = raw.session ?? {};
    return {
      sessionId: String(s.session_id || ''),
      sessionDir: String(s.session_dir || sessionDir),
      metadata: mapVideoMetadata(s),
      highlights: Array.isArray(s.highlights) ? s.highlights.map((h: any, i: number) => mapHighlight(h, i)) : [],
      segments: mapSegments(raw.segments ?? []),
      words: mapWords(raw.words ?? []),
      proxyPath: String(s.proxy_path || ''),
      thumbs: Array.isArray(s.thumbs) ? s.thumbs.map(String) : []
    };
  },

  async saveSessionHighlights(sessionDir: string, highlights: Highlight[]): Promise<void> {
    if (!hasTauri() || !sessionDir.trim()) return;
    const payload = highlights.map(serializeHighlightForSession);
    try {
      await invoke('save_session_highlights_fast', { sessionDir, highlights: payload });
    } catch (err) {
      const msg = String(err).toLowerCase();
      if (msg.includes('access denied') || msg.includes('outside')) {
        throw err;
      }
      await sidecarCall('save_session_highlights', {
        session_dir: sessionDir,
        highlights: payload
      });
    }
  },

  async listClips(): Promise<ClipItem[]> {
    if (!hasTauri()) return [];
    let raw: { clips?: any[] };
    try {
      raw = await invoke<{ clips?: any[] }>('list_clips_fast');
    } catch {
      raw = await sidecarCall<{ clips?: any[] }>('list_clips');
    }
    return (raw.clips ?? []).map((c: any) => {
      const pubStatus = c.publish_status;
      const status: ClipItem['status'] =
        pubStatus === 'posted' || pubStatus === 'scheduled' ? pubStatus : 'rendered';
      const vis = c.youtube_visibility;
      const youtubeVisibility: YouTubeVisibility | undefined =
        vis === 'public' || vis === 'unlisted' || vis === 'private' ? vis : undefined;
      return {
        id: String(c.id || ''),
        clipDir: String(c.clip_dir || ''),
        projectId: String(c.session_id || ''),
        project: String(c.source_title || 'Session'),
        title: String(c.title || 'Clip'),
        duration: fmtSec(Math.round(Number(c.duration_seconds || 0))),
        score: Number(c.virality_score || 8),
        status,
        date: c.created_at ? new Date(Number(c.created_at) * 1000).toISOString().slice(0, 10) : '',
        thumb: c.thumbnail_path ? this.toAssetUrl(String(c.thumbnail_path)) : '',
        cropPos: '50% 42%',
        sampleCap: String(c.hook_text || '').split(/\s+/).slice(0, 3).join(' '),
        socialDesc: String(c.description || ''),
        outputPath: String(c.video_path || ''),
        transcriptExcerpt: String(c.transcript_excerpt || ''),
        reframeMode: c.reframe_mode ? String(c.reframe_mode) : undefined,
        youtubeAccountId: c.youtube_account_id ? String(c.youtube_account_id) : undefined,
        youtubeChannelId: c.youtube_channel_id ? String(c.youtube_channel_id) : undefined,
        youtubeUrl: c.youtube_url ? String(c.youtube_url) : undefined,
        scheduledAt: c.scheduled_at ? String(c.scheduled_at) : undefined,
        youtubeVisibility
      };
    });
  },

  async deleteClip(clipDir: string): Promise<boolean> {
    if (!hasTauri()) return false;
    const raw = await sidecarCall<{ deleted?: boolean }>('delete_clip', { clip_dir: clipDir });
    return Boolean(raw.deleted);
  },

  async probeYouTubeBrowser(preferred?: string): Promise<YouTubeBrowserInfo> {
    if (!hasTauri()) {
      return { available: false, browserChannel: '', browserPath: '', detectedBrowsers: [] };
    }
    return sidecarCall<YouTubeBrowserInfo>(
      'youtube_probe_browser',
      preferred ? { preferred } : {}
    );
  },

  async listYouTubeAccounts(): Promise<YouTubeAccount[]> {
    if (!hasTauri()) return [];
    const raw = await sidecarCall<{ accounts?: YouTubeAccount[] }>('youtube_list_accounts');
    return Array.isArray(raw.accounts) ? raw.accounts : [];
  },

  async beginYouTubeLogin(accountId?: string): Promise<YouTubeBeginLoginResult> {
    const params: Record<string, unknown> = {};
    if (accountId && accountId.trim()) params.account_id = accountId.trim();
    return sidecarCall<YouTubeBeginLoginResult>('youtube_begin_login', params);
  },

  async confirmYouTubeLogin(
    profileId: string,
    accountId?: string,
    browserChannel?: string
  ): Promise<{ account: YouTubeAccount; accounts: YouTubeAccount[] }> {
    const params: Record<string, unknown> = { profile_id: profileId };
    if (accountId && accountId.trim()) params.account_id = accountId.trim();
    if (browserChannel && browserChannel.trim()) params.browser_channel = browserChannel.trim();
    return sidecarCall<{ account: YouTubeAccount; accounts: YouTubeAccount[] }>(
      'youtube_confirm_login',
      params
    );
  },

  async cancelYouTubeLogin(
    profileId: string
  ): Promise<{ cancelled: boolean; accounts?: YouTubeAccount[] }> {
    return sidecarCall<{ cancelled: boolean; accounts?: YouTubeAccount[] }>(
      'youtube_cancel_login',
      { profile_id: profileId }
    );
  },

  async setDefaultYouTubeAccount(accountId: string): Promise<YouTubeAccount[]> {
    const raw = await sidecarCall<{ accounts?: YouTubeAccount[] }>(
      'youtube_set_default_account',
      { account_id: accountId }
    );
    return Array.isArray(raw.accounts) ? raw.accounts : [];
  },

  async disconnectYouTubeAccount(
    accountId: string
  ): Promise<{ deleted: boolean; accounts: YouTubeAccount[] }> {
    return sidecarCall<{ deleted: boolean; accounts: YouTubeAccount[] }>(
      'youtube_disconnect_account',
      { account_id: accountId }
    );
  },

  async uploadClipToYouTube(args: {
    accountId: string;
    localFilePath: string;
    title: string;
    description: string;
    mode: 'now' | 'schedule';
    visibility?: YouTubeVisibility;
    scheduleAt?: string;
    clipDir?: string;
    clipId?: string;
  }): Promise<YouTubeUploadResult> {
    return sidecarCall<YouTubeUploadResult>('youtube_upload_clip', {
      account_id: args.accountId,
      local_file_path: args.localFilePath,
      title: args.title,
      description: args.description,
      mode: args.mode,
      visibility: args.visibility ?? 'public',
      schedule_at: args.scheduleAt ?? '',
      clip_dir: args.clipDir ?? '',
      clip_id: args.clipId ?? ''
    });
  },

  async openYouTubeUrl(url: string): Promise<void> {
    if (!hasTauri() || !url.trim()) return;
    await invoke('open_youtube_url', { url });
  },

  async onYouTubeProgress(cb: (ev: YouTubeUploadProgress) => void): Promise<UnlistenFn> {
    if (!hasTauri()) return () => {};
    return listen<YouTubeUploadProgress>('youtube:progress', (ev) => {
      if (ev.payload) cb(ev.payload);
    });
  },

  // Persisted setting helpers mapped onto config.json + localStorage
  async dbSetSetting(key: string, value: string): Promise<void> {
    safeLocalSet(`lc_cfg_${key}`, value);
    if (!hasTauri()) return;
    const patchMap: Record<string, Partial<AppConfigDto>> = {
      setup_completed: { onboarding_completed: value === 'true' },
      ai_provider: { ai_provider: value },
      ai_base_url: { ai_base_url: value },
      ai_model: { ai_model: value },
      prompt_override: { custom_highlight_prompt: value },
      gpu_acceleration_enabled: { use_gpu: value !== 'false' },
      language: { language: value },
      theme: { theme: value },
      color_mode: { color_mode: value },
      auto_check_updates: { auto_check_updates: value !== 'false' },
      skipped_update_version: { skipped_update_version: value }
    };
    const patch = Object.hasOwn(patchMap, key) ? patchMap[key] : undefined;
    if (patch) {
      await this.patchConfig(patch);
    }
  },

  async dbGetSetting(key: string): Promise<string | null> {
    return safeLocalGet(`lc_cfg_${key}`);
  },

  async dbListBrandKits(): Promise<BrandKitRecordDto[]> {
    const readLocalKits = (): BrandKitRecordDto[] => {
      try {
        const raw = safeLocalGet('lc_brand_kits');
        const parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed)
          ? parsed.filter(
              (k): k is BrandKitRecordDto =>
                Boolean(k) && typeof k.id === 'string' && k.id.trim().length > 0
            )
          : [];
      } catch {
        return [];
      }
    };

    if (!hasTauri()) {
      return readLocalKits();
    }

    try {
      let diskKits = await invoke<BrandKitRecordDto[]>('load_brand_kits');
      if (!Array.isArray(diskKits)) diskKits = [];

      // One-time auto-migration of legacy browser localStorage Brand Kits into AppData brand_kits.json
      if (safeLocalGet('lc_brand_kits_migrated') !== 'true') {
        const legacyKits = readLocalKits();
        if (legacyKits.length > 0) {
          const existingIds = new Set(diskKits.map((k) => k.id));
          let hasDiskDefault = diskKits.some((k) => k.isDefault);
          for (const legacy of legacyKits) {
            if (!existingIds.has(legacy.id)) {
              const kitToSave =
                hasDiskDefault && legacy.isDefault ? { ...legacy, isDefault: false } : legacy;
              const saved = await invoke<BrandKitRecordDto[]>('save_brand_kit', { kit: kitToSave });
              if (Array.isArray(saved)) {
                diskKits = saved;
              } else {
                diskKits = [...diskKits, kitToSave];
              }
              if (kitToSave.isDefault) hasDiskDefault = true;
              existingIds.add(legacy.id);
            }
          }
        }
        safeLocalSet('lc_brand_kits_migrated', 'true');
      }

      return diskKits;
    } catch {
      return readLocalKits();
    }
  },

  async dbSaveBrandKit(kit: BrandKitRecordDto): Promise<void> {
    if (hasTauri()) {
      await invoke<BrandKitRecordDto[]>('save_brand_kit', { kit });
      return;
    }
    const list = await this.dbListBrandKits();
    const exists = list.some((k) => k.id === kit.id);
    const base = kit.isDefault
      ? list.map((k) => (k.id === kit.id ? k : { ...k, isDefault: false }))
      : list;
    const next = exists ? base.map((k) => (k.id === kit.id ? kit : k)) : [...base, kit];
    safeLocalSet('lc_brand_kits', JSON.stringify(next));
  },

  async dbDeleteBrandKit(id: string): Promise<void> {
    if (hasTauri()) {
      await invoke<BrandKitRecordDto[]>('delete_brand_kit', { id });
      return;
    }
    const list = await this.dbListBrandKits();
    safeLocalSet('lc_brand_kits', JSON.stringify(list.filter((k) => k.id !== id)));
  },

  async checkAppUpdate(): Promise<AppUpdateInfo> {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<AppUpdateInfo>('check_app_update');
  },

  async downloadAndApplyUpdate(
    info: Pick<
      AppUpdateInfo,
      'latestVersion' | 'assetName' | 'assetDownloadUrl' | 'sha256Url' | 'releaseUrl'
    >
  ): Promise<AppUpdateApplyResult> {
    if (!hasTauri()) throw requireDesktopError();
    return invoke<AppUpdateApplyResult>('download_and_apply_update', {
      info: {
        latestVersion: info.latestVersion,
        assetName: info.assetName,
        assetDownloadUrl: info.assetDownloadUrl,
        sha256Url: info.sha256Url,
        releaseUrl: info.releaseUrl
      }
    });
  },

  async cancelAppUpdate(): Promise<boolean> {
    if (!hasTauri()) return false;
    return invoke<boolean>('cancel_app_update');
  },

  async openReleaseUrl(url: string): Promise<void> {
    if (!hasTauri() || !url.trim()) return;
    await invoke('open_release_url', { url });
  },

  async onAppUpdateProgress(cb: (ev: AppUpdateProgress) => void): Promise<UnlistenFn> {
    if (!hasTauri()) return () => {};
    return listen<AppUpdateProgress>('app-update-progress', (ev) => {
      if (ev.payload) cb(ev.payload);
    });
  },

  async onSidecarLog(cb: (msg: string) => void): Promise<UnlistenFn> {
    if (!hasTauri()) return () => {};
    return listen<{ message?: string }>('sidecar:log', (ev) => {
      if (ev.payload?.message) cb(ev.payload.message);
    });
  },

  async onPipelineProgress(cb: (ev: PipelineProgressEventDto) => void): Promise<UnlistenFn> {
    if (!hasTauri()) return () => {};
    return listen<{ percent?: number; message?: string; stage?: string }>('sidecar:progress', (ev) => {
      const stage = ev.payload?.stage || '';
      const stepMap: Record<string, number> = {
        metadata: 0,
        subtitles: 2,
        ai: 3,
        saving: 4,
        done: 4,
        proxy: 4
      };
      cb({
        stepIndex: stepMap[stage] ?? 1,
        progress: Math.round(Number(ev.payload?.percent ?? 0)),
        message: String(ev.payload?.message || ''),
        stage
      });
    });
  },

  async onDependencyProgress(cb: (ev: DependencyProgressEventDto) => void): Promise<UnlistenFn> {
    if (!hasTauri()) return () => {};
    return listen<{ id?: string; percent?: number; message?: string }>('dependency:progress', (ev) => {
      const pct = Math.round(Number(ev.payload?.percent ?? 0));
      const msg = String(ev.payload?.message || '');
      const status =
        pct >= 100
          ? 'done'
          : msg.toLowerCase().includes('extract')
          ? 'extracting'
          : 'downloading';
      cb({
        name: String(ev.payload?.id || ''),
        stage: msg,
        progress: pct,
        status,
        message: msg
      });
    });
  },

  async onRenderProgress(cb: (ev: RenderJobEventDto) => void): Promise<UnlistenFn> {
    if (!hasTauri()) return () => {};
    return listen<{
      clip_id?: string;
      index?: number;
      total?: number;
      percent?: number;
      status?: string;
      message?: string;
    }>('render:progress', (ev) => {
      const rawStatus = String(ev.payload?.status || 'rendering');
      const status: RenderJobEventDto['status'] =
        rawStatus === 'completed'
          ? 'done'
          : rawStatus === 'failed'
          ? 'failed'
          : rawStatus === 'compositing'
          ? 'captions'
          : 'rendering';
      const cid = String(ev.payload?.clip_id || '');
      cb({
        jobId: cid.startsWith('j_') ? cid : `j_${cid}`,
        title: String(ev.payload?.message || cid),
        stage: String(ev.payload?.message || rawStatus),
        progress: Math.round(Number(ev.payload?.percent ?? 0)),
        status,
        encoder: 'python-core',
        outputPath: null
      });
    });
  }
};
