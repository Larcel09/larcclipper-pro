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
  | 'repliz'
  | 'storage'
  | 'about';

export type SourceTab = 'youtube' | 'twitch' | 'gdrive' | 'local';
export type DurationPreset = 'standard' | 'auto' | '15_45' | '30_60' | '90_180';
export type TranscriptSource = 'youtube' | 'whisper' | 'upload';
export type RangeMode = 'full' | 'custom';
export type OutputLang = 'auto' | 'id' | 'en';

export type AspectRatio = '9:16' | '1:1' | '4:5' | '4:3' | '16:9-lb' | '16:9';
export type ReframeMode = 'speaker' | 'center_blur' | 'center_black' | 'split' | 'pip';
export type SpeakerPreset = 'a' | 'b' | 'dual';
export type CaptionPresetId =
  | 'viral_pop'
  | 'beast_punch'
  | 'cyber_violet'
  | 'fire_crimson'
  | 'electric_cyan'
  | 'golden_aura'
  | 'clean_minimal'
  | 'none';
export type CaptionCase = 'caps' | 'title' | 'lower';
export type HookDuration = 'entire' | '5s' | '10s';
export type EncoderId = 'auto' | 'nvenc' | 'amf' | 'qsv' | 'videotoolbox' | 'cpu';
export type RenderMode = 'separate' | 'merge';

export interface CaptionPreset {
  id: CaptionPresetId;
  name: string;
  sub: string;
  sample: string;
  activeWord: string;
  color: string;
  bg: string;
  shadow: string;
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
  speakerPreset: SpeakerPreset;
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

export interface SubtitleTrack {
  code: string;
  name: string;
  auto: boolean;
  hasJson3: boolean;
}

export interface SpeakerKeyframe {
  t: string;
  speaker: SpeakerPreset;
}

export interface StyleConfig {
  ratio: AspectRatio;
  reframeMode: ReframeMode;
  smoothing: number;
  autoSplit2: boolean;
  speakerKeyframes: SpeakerKeyframe[];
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
  hookPrefix: string;
  hookSuffix: string;
  hookDuration: HookDuration;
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

export interface ReplizAccount {
  id: string;
  name: string;
  handle: string;
  platform: 'tiktok' | 'instagram' | 'youtube';
  color: string;
  connected: boolean;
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
  accounts: string[];
  thumb: string;
  cropPos: string;
  sampleCap: string;
  socialDesc: string;
  outputPath?: string;
  transcriptExcerpt?: string;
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
  hookStyle: string;
  watermark: string;
  credit: string;
  bgm: string;
  sfx: string;
}

export interface CalendarPost {
  id: string;
  day: number;
  time: string;
  title: string;
  platform: 'tiktok' | 'instagram' | 'youtube';
  color: string;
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
