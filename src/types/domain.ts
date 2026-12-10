export type ThemeId = 'graphite' | 'crimson' | 'neon' | 'lightpro';
export type ColorMode = 'dark' | 'light';
export type LangCode = 'id' | 'en';

export type AppRoute =
  | 'onboarding'
  | 'create'
  | 'analyzing'
  | 'highlights'
  | 'style'
  | 'render'
  | 'projects'
  | 'clips'
  | 'calendar'
  | 'brand'
  | 'settings';

export type SettingsSection =
  | 'general'
  | 'ai'
  | 'cookies'
  | 'engine'
  | 'youtube'
  | 'storage'
  | 'about';

export type SourceTab = 'youtube' | 'twitch' | 'gdrive' | 'local';
export type DurationPreset = 'standard' | 'auto' | '15_45' | '30_60' | '90_180';
export type TranscriptSource = 'youtube' | 'whisper' | 'upload';
export type RangeMode = 'full' | 'custom';
export type OutputLang = 'auto' | string;

export type AspectRatio = '9:16' | '1:1' | '4:5' | '4:3' | '16:9-lb' | '16:9';
export type ReframeMode = 'speaker' | 'center_blur' | 'center_black' | 'split' | 'pip' | 'original';
export type CaptionPresetId =
  | 'viral_pop'
  | 'box_highlight'
  | 'beast_punch'
  | 'neon_glow'
  | 'fire_karaoke'
  | 'golden_luxury'
  | 'clean_minimal'
  | 'gaming_arcade'
  | 'none';
export type HookStyleId =
  | 'bold_headline'
  | 'highlight_tape'
  | 'glass_dark'
  | 'breaking_banner'
  | 'neon_pill'
  | 'clean_outline'
  | 'none';
export type CaptionPreviewEffect =
  | 'pop'
  | 'pill_2layer'
  | 'neon_2layer'
  | 'karaoke'
  | 'editorial'
  | 'minimal'
  | 'arcade'
  | 'none';
export type CaptionCase = 'caps' | 'title' | 'lower';
export type HookDuration = 'entire' | '5s' | '10s';
export type HookSfxPresetId =
  | 'none'
  | 'whoosh'
  | 'pop'
  | 'ding'
  | 'boom'
  | 'swoosh'
  | 'shutter'
  | 'sparkle'
  | 'custom';
export type HookTtsProvider = 'edge' | 'elevenlabs';

export interface TtsVoiceOption {
  id: string;
  name: string;
  locale: string;
  gender: string;
  provider: HookTtsProvider;
}
export type EncoderId = 'auto' | 'nvenc' | 'amf' | 'qsv' | 'videotoolbox' | 'cpu';
export type RenderMode = 'separate' | 'merge';

export interface CaptionPreset {
  id: CaptionPresetId;
  name: string;
  sub: string;
  sample: string;
  activeWord: string;
  fontFamily: string;
  fontSize: number;
  defaultCase: CaptionCase;
  wordsPerLine: number;
  color: string;
  primaryColor: string;
  spokenColor?: string;
  glowColor?: string;
  outlineColor: string;
  bg: string;
  shadow: string;
  effect: CaptionPreviewEffect;
  uppercase: boolean;
}

export interface HookStylePreset {
  id: HookStyleId;
  name: string;
  sub: string;
  sample: string;
  fontFamily: string;
  uppercase: boolean;
  swatchBg: string;
  swatchText: string;
}

export interface Highlight {
  id: string;
  startSec: number;
  endSec: number;
  startTime: string;
  endTime: string;
  aiStartSec: number;
  aiEndSec: number;
  title: string;
  description: string;
  virality_score: number;
  hook_text: string;
  selected: boolean;
  words: string[];
}

export interface TranscriptLine {
  id: string;
  startSec: number;
  endSec: number;
  time: string;
  text: string;
  zone: 'intro' | 'ai' | 'outro';
}

export interface TimedWord {
  word: string;
  start: number;
  end: number;
}

export interface SubtitleTrack {
  code: string;
  name: string;
  auto: boolean;
  hasJson3: boolean;
}

export interface StyleConfig {
  ratio: AspectRatio;
  reframeMode: ReframeMode;
  smoothing: number;
  autoSplit2: boolean;
  facecamCorner: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';
  captionPreset: CaptionPresetId;
  captionFont: string;
  captionSize: number;
  captionCase: CaptionCase;
  oneLineStrict: boolean;
  captionPosY: number;
  syncOffset: number;
  autoEmoji: boolean;
  highlightKeywords: boolean;
  translateLang: 'none' | 'en' | 'id';
  hookStyle: HookStyleId;
  hookAccentColor: string;
  hookPrefix: string;
  hookSuffix: string;
  hookDuration: HookDuration;
  hookScale: number;
  hookPosX: number;
  hookPosY: number;
  hookSfxPreset: HookSfxPresetId;
  hookTtsEnabled: boolean;
  hookTtsProvider: HookTtsProvider;
  hookTtsVoice: string;
  hookTtsRate: number;
  hookTtsVolume: number;
  watermarkType: 'text' | 'image';
  watermarkText: string;
  watermarkLogoPath?: string;
  watermarkOpacity: number;
  watermarkPos: string;
  creditText: string;
  bgmName: string;
  bgmVolume: number;
  bgmStart: number;
  bgmFade: boolean;
  sfxName: string;
  sfxVolume: number;
  voiceBoost: number;
}

export interface RenderConfig {
  mode: RenderMode;
  filePrefix: string;
  fileSuffix: string;
  quality: '1080p' | '720p' | '4k';
  encoder: EncoderId;
  outputFolder: string;
  started: boolean;
}

export type RenderJobStatus = 'waiting' | 'rendering' | 'captions' | 'done' | 'failed';

export interface RenderJob {
  id: string;
  highlightId?: string;
  title: string;
  stage: string;
  progress: number;
  status: RenderJobStatus;
  encoder: string;
  outputPath?: string | null;
}

export interface ProjectItem {
  id: string;
  sessionDir?: string;
  sourceUrl?: string;
  title: string;
  channel: string;
  source: SourceTab;
  duration: string;
  date: string;
  clipsCount: number;
  renderedCount: number;
  stepReached: 'highlights' | 'style' | 'render';
  thumb: string;
}

export type YouTubeVisibility = 'public' | 'unlisted' | 'private';

export interface YouTubeAccount {
  id: string;
  channelId: string;
  channelName: string;
  handle: string;
  avatarUrl: string;
  profileDir: string;
  browserChannel: string;
  isDefault: boolean;
  connectedAt: string;
}

export interface YouTubeBrowserInfo {
  available: boolean;
  browserChannel: string;
  browserPath: string;
  detectedBrowsers: string[];
}

export interface YouTubeUploadProgress {
  clipId: string;
  stage: string;
  percent: number;
  message: string;
}

export interface YouTubeBeginLoginResult {
  profileId: string;
  profileDir: string;
  browserChannel: string;
  browserPath: string;
  pid: number;
  accountId?: string | null;
}

export interface YouTubeUploadResult {
  ok: boolean;
  status: 'posted' | 'scheduled';
  youtubeUrl: string;
  channelId: string;
  accountId: string;
  scheduledAt?: string | null;
  visibility: string;
}

export type ClipStatus = 'rendered' | 'scheduled' | 'posted';

export interface ClipItem {
  id: string;
  highlightId?: string;
  clipDir?: string;
  projectId: string;
  project: string;
  title: string;
  duration: string;
  score: number;
  status: ClipStatus;
  date: string;
  thumb: string;
  cropPos: string;
  sampleCap: string;
  socialDesc: string;
  outputPath?: string;
  transcriptExcerpt?: string;
  reframeMode?: string;
  youtubeAccountId?: string;
  youtubeChannelId?: string;
  youtubeUrl?: string;
  scheduledAt?: string;
  youtubeVisibility?: YouTubeVisibility;
}

export interface BrandKit {
  id: string;
  name: string;
  isDefault: boolean;
  ratio: AspectRatio;
  reframeMode: ReframeMode;
  captionPreset: CaptionPresetId;
  font: string;
  captionSize: number;
  hookStyle: HookStyleId;
  hookAccentColor?: string;
  hookScale?: number;
  hookPosX?: number;
  hookPosY?: number;
  hookSfxPreset?: HookSfxPresetId;
  hookTtsEnabled?: boolean;
  hookTtsProvider?: HookTtsProvider;
  hookTtsVoice?: string;
  hookTtsRate?: number;
  hookTtsVolume?: number;
  watermark: string;
  credit: string;
  bgm: string;
  sfx: string;
}

export interface CalendarPost {
  id: string;
  clipId?: string;
  day: number;
  time: string;
  title: string;
  platform: 'youtube';
  color: string;
  channelId?: string;
  channelName?: string;
  youtubeUrl?: string;
  scheduledAt?: string;
}

export interface ToastItem {
  id: string;
  message: string;
  kind: 'info' | 'success' | 'danger';
}

export interface ModalConfig {
  title: string;
  body: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  onConfirm?: () => void;
}

export interface AppUpdateInfo {
  currentVersion: string;
  latestVersion: string;
  updateAvailable: boolean;
  releaseName: string;
  releaseNotes: string;
  releaseUrl: string;
  publishedAt: string;
  assetName: string;
  assetDownloadUrl: string;
  sha256Url: string;
  assetSizeBytes: number;
  canSelfReplace: boolean;
}

export type AppUpdateProgressStage =
  | 'downloading'
  | 'verifying'
  | 'applying'
  | 'relaunching'
  | 'fallback_saved'
  | 'cancelled'
  | 'error';

export interface AppUpdateProgress {
  stage: AppUpdateProgressStage | string;
  percent: number;
  downloadedBytes: number;
  totalBytes: number;
  message: string;
}

export interface AppUpdateApplyResult {
  mode: 'relaunching' | 'downloaded';
  savedPath: string | null;
  releaseUrl: string;
}
