import type {
  BrandKit,
  CaptionPreset,
  CaptionPresetId,
  Highlight,
  HookSfxPresetId,
  HookStyleId,
  HookStylePreset,
  StyleConfig,
  SubtitleTrack,
  TranscriptLine,
  TtsVoiceOption
} from '@/types/domain';
import { fmtSec } from '@/lib/format';

export const CAPTION_PRESETS: CaptionPreset[] = [
  {
    id: 'viral_pop',
    name: 'Hormozi Pop',
    sub: 'Bold Yellow Pop',
    sample: 'VIRAL CLIP',
    activeWord: 'CLIP',
    fontFamily: 'Montserrat',
    fontSize: 76,
    defaultCase: 'caps',
    wordsPerLine: 3,
    color: '#FACC15',
    primaryColor: '#FFFFFF',
    outlineColor: '#000000',
    bg: '#101116',
    shadow: '0 2px 6px rgba(0,0,0,0.95), 0 0 10px rgba(250,204,21,0.5)',
    effect: 'pop',
    uppercase: true
  },
  {
    id: 'box_highlight',
    name: 'Active Pill',
    sub: 'Submagic Word Pill',
    sample: 'NEXT LEVEL',
    activeWord: 'LEVEL',
    fontFamily: 'Plus Jakarta Sans',
    fontSize: 72,
    defaultCase: 'caps',
    wordsPerLine: 3,
    color: '#FACC15',
    primaryColor: '#FFFFFF',
    outlineColor: '#0B0D12',
    bg: '#0B0D12',
    shadow: '0 2px 6px rgba(0,0,0,0.9)',
    effect: 'pill_2layer',
    uppercase: true
  },
  {
    id: 'beast_punch',
    name: 'Beast Punch',
    sub: 'High Impact Lime',
    sample: 'INSANE WIN',
    activeWord: 'WIN',
    fontFamily: 'Anton',
    fontSize: 84,
    defaultCase: 'caps',
    wordsPerLine: 2,
    color: '#4ADE80',
    primaryColor: '#FFFFFF',
    outlineColor: '#000000',
    bg: '#0B1310',
    shadow: '0 3px 8px rgba(0,0,0,0.95), 0 0 12px rgba(74,222,128,0.5)',
    effect: 'pop',
    uppercase: true
  },
  {
    id: 'neon_glow',
    name: 'Cyber Neon',
    sub: 'Cyan & Violet Bloom',
    sample: 'NEON GLOW',
    activeWord: 'GLOW',
    fontFamily: 'Plus Jakarta Sans',
    fontSize: 74,
    defaultCase: 'caps',
    wordsPerLine: 3,
    color: '#38BDF8',
    primaryColor: '#F8FAFC',
    glowColor: '#C084FC',
    outlineColor: '#0F172A',
    bg: '#0F111E',
    shadow: '0 0 10px rgba(56,189,248,0.85), 0 0 20px rgba(192,132,252,0.75)',
    effect: 'neon_2layer',
    uppercase: true
  },
  {
    id: 'fire_karaoke',
    name: 'Fire Karaoke',
    sub: 'Coral + Gold Trail',
    sample: 'FIRE FLOW',
    activeWord: 'FLOW',
    fontFamily: 'Montserrat',
    fontSize: 72,
    defaultCase: 'caps',
    wordsPerLine: 4,
    color: '#FB7185',
    primaryColor: '#F8FAFC',
    spokenColor: '#FACC15',
    outlineColor: '#12090D',
    bg: '#1A0D12',
    shadow: '0 2px 6px rgba(0,0,0,0.95), 0 0 12px rgba(251,113,133,0.5)',
    effect: 'karaoke',
    uppercase: true
  },
  {
    id: 'golden_luxury',
    name: 'Editorial Gold',
    sub: 'Warm Cinema Gold',
    sample: 'STUDIO GOLD',
    activeWord: 'GOLD',
    fontFamily: 'Bebas Neue',
    fontSize: 82,
    defaultCase: 'caps',
    wordsPerLine: 3,
    color: '#FBBF24',
    primaryColor: '#F8FAFC',
    outlineColor: '#111827',
    bg: '#19140B',
    shadow: '0 2px 6px rgba(0,0,0,0.92), 0 0 10px rgba(251,191,36,0.45)',
    effect: 'editorial',
    uppercase: true
  },
  {
    id: 'clean_minimal',
    name: 'Minimal Glass',
    sub: 'Soft Obsidian Pill',
    sample: 'Clean Glass',
    activeWord: 'Glass',
    fontFamily: 'Inter',
    fontSize: 56,
    defaultCase: 'title',
    wordsPerLine: 5,
    color: '#38BDF8',
    primaryColor: '#FFFFFF',
    outlineColor: '#0E1016',
    bg: '#171922',
    shadow: '0 1px 4px rgba(0,0,0,0.75)',
    effect: 'minimal',
    uppercase: false
  },
  {
    id: 'gaming_arcade',
    name: 'Streamer Punch',
    sub: 'Yellow / Magenta Flash',
    sample: 'CLUTCH GOD',
    activeWord: 'GOD',
    fontFamily: 'Anton',
    fontSize: 82,
    defaultCase: 'caps',
    wordsPerLine: 2,
    color: '#FACC15',
    primaryColor: '#FFFFFF',
    glowColor: '#EC4899',
    outlineColor: '#000000',
    bg: '#180F1D',
    shadow: '0 0 2px #EC4899, 0 3px 8px rgba(0,0,0,0.95), 0 0 12px rgba(250,204,21,0.5)',
    effect: 'arcade',
    uppercase: true
  },
  {
    id: 'none',
    name: 'None',
    sub: 'No Captions',
    sample: '—',
    activeWord: '',
    fontFamily: 'Inter',
    fontSize: 64,
    defaultCase: 'title',
    wordsPerLine: 4,
    color: '#9CA3AF',
    primaryColor: '#9CA3AF',
    outlineColor: '#000000',
    bg: '#14151A',
    shadow: 'none',
    effect: 'none',
    uppercase: false
  }
];

export const HOOK_STYLE_PRESETS: HookStylePreset[] = [
  {
    id: 'bold_headline',
    name: 'Bold Headline',
    sub: 'White Card + Accent',
    sample: 'Big Truth',
    fontFamily: 'Montserrat',
    uppercase: false,
    swatchBg: '#F8FAFC',
    swatchText: '#0F172A'
  },
  {
    id: 'highlight_tape',
    name: 'Highlight Tape',
    sub: 'Highlighter Marker',
    sample: 'HIGHLIGHT',
    fontFamily: 'Montserrat',
    uppercase: true,
    swatchBg: '#FACC15',
    swatchText: '#0F1115'
  },
  {
    id: 'glass_dark',
    name: 'Glass Dark',
    sub: 'Obsidian Frost',
    sample: 'Pro Insight',
    fontFamily: 'Plus Jakarta Sans',
    uppercase: false,
    swatchBg: '#12141C',
    swatchText: '#F8FAFC'
  },
  {
    id: 'breaking_banner',
    name: 'Breaking Banner',
    sub: 'Crimson Alert Top',
    sample: 'BREAKING',
    fontFamily: 'Montserrat',
    uppercase: true,
    swatchBg: '#DC2626',
    swatchText: '#FFFFFF'
  },
  {
    id: 'neon_pill',
    name: 'Neon Pill',
    sub: 'Glowing Rim Pill',
    sample: 'Neon Hook',
    fontFamily: 'Plus Jakarta Sans',
    uppercase: false,
    swatchBg: '#0E1016',
    swatchText: '#FFFFFF'
  },
  {
    id: 'clean_outline',
    name: 'Clean Outline',
    sub: 'Heavy Stroke Only',
    sample: 'RAW TEXT',
    fontFamily: 'Anton',
    uppercase: true,
    swatchBg: 'transparent',
    swatchText: '#FFFFFF'
  },
  {
    id: 'none',
    name: 'None',
    sub: 'No Hook Banner',
    sample: '—',
    fontFamily: 'Inter',
    uppercase: false,
    swatchBg: '#14151A',
    swatchText: '#9CA3AF'
  }
];

export const HOOK_ACCENT_SWATCHES = [
  '#FACC15',
  '#4ADE80',
  '#38BDF8',
  '#FB7185',
  '#C084FC',
  '#F97316'
];

export const HOOK_SFX_PRESETS: { id: HookSfxPresetId; label: string; previewUrl?: string }[] = [
  { id: 'none', label: 'None' },
  { id: 'whoosh', label: 'Whoosh', previewUrl: '/sfx/whoosh.wav' },
  { id: 'pop', label: 'Pop', previewUrl: '/sfx/pop.wav' },
  { id: 'ding', label: 'Ding', previewUrl: '/sfx/ding.wav' },
  { id: 'boom', label: 'Boom', previewUrl: '/sfx/boom.wav' },
  { id: 'swoosh', label: 'Swoosh', previewUrl: '/sfx/swoosh.wav' },
  { id: 'shutter', label: 'Shutter', previewUrl: '/sfx/shutter.wav' },
  { id: 'sparkle', label: 'Sparkle', previewUrl: '/sfx/sparkle.wav' },
  { id: 'custom', label: 'Custom File' }
];

export const EDGE_TTS_VOICES: TtsVoiceOption[] = [
  {
    id: 'id-ID-GadisNeural',
    name: 'Gadis (Indonesian Female)',
    locale: 'id-ID',
    gender: 'female',
    provider: 'edge'
  },
  {
    id: 'id-ID-ArdiNeural',
    name: 'Ardi (Indonesian Male)',
    locale: 'id-ID',
    gender: 'male',
    provider: 'edge'
  },
  {
    id: 'en-US-AndrewNeural',
    name: 'Andrew (English US Male)',
    locale: 'en-US',
    gender: 'male',
    provider: 'edge'
  },
  {
    id: 'en-US-AriaNeural',
    name: 'Aria (English US Female)',
    locale: 'en-US',
    gender: 'female',
    provider: 'edge'
  },
  {
    id: 'en-US-GuyNeural',
    name: 'Guy (English US Male)',
    locale: 'en-US',
    gender: 'male',
    provider: 'edge'
  },
  {
    id: 'en-GB-SoniaNeural',
    name: 'Sonia (English UK Female)',
    locale: 'en-GB',
    gender: 'female',
    provider: 'edge'
  }
];

const LEGACY_CAPTION_PRESET_MAP: Record<string, CaptionPresetId> = {
  hormozi: 'viral_pop',
  mrbeast: 'beast_punch',
  karaoke: 'fire_karaoke',
  minimal: 'clean_minimal',
  neon: 'neon_glow',
  classic: 'clean_minimal',
  cyber_violet: 'neon_glow',
  fire_crimson: 'fire_karaoke',
  electric_cyan: 'box_highlight',
  golden_aura: 'golden_luxury'
};

const VALID_CAPTION_PRESETS = new Set<CaptionPresetId>([
  'viral_pop',
  'box_highlight',
  'beast_punch',
  'neon_glow',
  'fire_karaoke',
  'golden_luxury',
  'clean_minimal',
  'gaming_arcade',
  'none'
]);

export function normalizeCaptionPresetId(raw: unknown): CaptionPresetId {
  const key = String(raw || '').trim().toLowerCase();
  if (VALID_CAPTION_PRESETS.has(key as CaptionPresetId)) {
    return key as CaptionPresetId;
  }
  return Object.hasOwn(LEGACY_CAPTION_PRESET_MAP, key)
    ? LEGACY_CAPTION_PRESET_MAP[key]
    : 'viral_pop';
}

const LEGACY_HOOK_STYLE_MAP: Record<string, HookStyleId> = {
  viral_box: 'highlight_tape',
  clean_card: 'bold_headline',
  minimal_bold: 'glass_dark',
  'clean dark pill': 'glass_dark'
};

const VALID_HOOK_STYLES = new Set<HookStyleId>([
  'bold_headline',
  'highlight_tape',
  'glass_dark',
  'breaking_banner',
  'neon_pill',
  'clean_outline',
  'none'
]);

export function normalizeHookStyleId(raw: unknown): HookStyleId {
  const key = String(raw || '').trim().toLowerCase();
  if (VALID_HOOK_STYLES.has(key as HookStyleId)) {
    return key as HookStyleId;
  }
  return Object.hasOwn(LEGACY_HOOK_STYLE_MAP, key)
    ? LEGACY_HOOK_STYLE_MAP[key]
    : 'bold_headline';
}

export function sanitizeHexColor(raw: unknown, fallback = '#FACC15'): string {
  const str = String(raw || '').trim();
  if (/^#[0-9a-fA-F]{6}$/.test(str)) return str.toUpperCase();
  if (/^#[0-9a-fA-F]{3}$/.test(str)) {
    return `#${str[1]}${str[1]}${str[2]}${str[2]}${str[3]}${str[3]}`.toUpperCase();
  }
  return fallback;
}

export function captionFontFamilyCss(fontName?: string): string {
  const norm = (fontName || '').trim().toLowerCase();
  if (norm.includes('anton')) return '"LC Anton", "Anton", Impact, sans-serif';
  if (norm.includes('bebas')) return '"LC Bebas Neue", "Bebas Neue", Impact, sans-serif';
  if (norm.includes('montserrat')) return '"LC Montserrat", "Montserrat", "Plus Jakarta Sans", sans-serif';
  if (norm.includes('inter')) return '"LC Inter", "Inter", system-ui, sans-serif';
  return '"LC Plus Jakarta Sans", "Plus Jakarta Sans", "Inter", sans-serif';
}

export const AI_PROVIDER_BASE_URLS: Record<string, { baseUrl: string }> = {
  gemini: {
    baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/'
  },
  openai: {
    baseUrl: 'https://api.openai.com/v1'
  },
  openrouter: {
    baseUrl: 'https://openrouter.ai/api/v1'
  },
  groq: {
    baseUrl: 'https://api.groq.com/openai/v1'
  },
  ollama: {
    baseUrl: 'http://127.0.0.1:11434/v1'
  },
  custom: {
    baseUrl: ''
  }
};

export const DEFAULT_STYLE_GLOBAL: StyleConfig = {
  ratio: '9:16',
  reframeMode: 'speaker',
  smoothing: 75,
  autoSplit2: true,
  facecamCorner: 'bottom-right',
  captionPreset: 'viral_pop',
  captionFont: 'Montserrat',
  captionSize: 76,
  captionCase: 'caps',
  oneLineStrict: false,
  captionPosY: 76,
  syncOffset: 0.0,
  autoEmoji: true,
  highlightKeywords: true,
  translateLang: 'none',
  hookStyle: 'bold_headline',
  hookAccentColor: '#FACC15',
  hookPrefix: '',
  hookSuffix: '',
  hookDuration: '5s',
  hookScale: 100,
  hookPosX: 50,
  hookPosY: 8,
  hookSfxPreset: 'none',
  hookTtsEnabled: false,
  hookTtsProvider: 'edge',
  hookTtsVoice: 'id-ID-GadisNeural',
  hookTtsRate: 105,
  hookTtsVolume: 110,
  watermarkType: 'text',
  watermarkText: '',
  watermarkOpacity: 85,
  watermarkPos: 'top-right',
  creditText: '',
  bgmName: '',
  bgmVolume: 14,
  bgmStart: 0,
  bgmFade: true,
  sfxName: '',
  sfxVolume: 65,
  voiceBoost: 115
};

export const DEFAULT_BRAND_KIT: BrandKit = {
  id: 'default',
  name: 'Default Studio',
  isDefault: true,
  ratio: '9:16',
  reframeMode: 'speaker',
  captionPreset: 'viral_pop',
  font: 'Montserrat',
  captionSize: 76,
  hookStyle: 'bold_headline',
  hookAccentColor: '#FACC15',
  hookScale: 100,
  hookPosX: 50,
  hookPosY: 8,
  hookSfxPreset: 'none',
  hookTtsEnabled: false,
  hookTtsProvider: 'edge',
  hookTtsVoice: 'id-ID-GadisNeural',
  hookTtsRate: 105,
  hookTtsVolume: 110,
  watermark: '',
  credit: '',
  bgm: '',
  sfx: ''
};

export const OUTPUT_LANGUAGE_CODES = [
  'auto',
  'id',
  'en',
  'ms',
  'es',
  'fr',
  'de',
  'pt',
  'ja',
  'ko',
  'zh',
  'ar',
  'hi',
  'th',
  'vi'
] as const;

export const OUTPUT_LANGUAGE_FALLBACK_NAMES: Record<string, string> = {
  id: 'Indonesian',
  en: 'English',
  ms: 'Malay',
  es: 'Spanish',
  fr: 'French',
  de: 'German',
  pt: 'Portuguese',
  ja: 'Japanese',
  ko: 'Korean',
  zh: 'Chinese',
  ar: 'Arabic',
  hi: 'Hindi',
  th: 'Thai',
  vi: 'Vietnamese'
};

export function formatOutputLanguageLabel(
  code: string,
  uiLang: string,
  autoLabel: string
): string {
  if (code === 'auto') return autoLabel;
  try {
    if (typeof Intl !== 'undefined' && typeof Intl.DisplayNames === 'function') {
      const displayNames = new Intl.DisplayNames([uiLang || 'en'], { type: 'language' });
      const resolved = displayNames.of(code);
      if (resolved && resolved.trim().toLowerCase() !== code.toLowerCase()) {
        return resolved;
      }
    }
  } catch {
    // Fallback to static English names if ICU data is incomplete or unavailable
  }
  return Object.hasOwn(OUTPUT_LANGUAGE_FALLBACK_NAMES, code)
    ? OUTPUT_LANGUAGE_FALLBACK_NAMES[code]
    : code.toUpperCase();
}

export interface GroupedSubtitleTracks {
  original: SubtitleTrack[];
  manual: SubtitleTrack[];
  auto: SubtitleTrack[];
}

export function groupSubtitleTracks(tracks: SubtitleTrack[]): GroupedSubtitleTracks {
  const original: SubtitleTrack[] = [];
  const manual: SubtitleTrack[] = [];
  const auto: SubtitleTrack[] = [];

  for (const track of tracks) {
    if (track.code.toLowerCase().endsWith('-orig')) {
      original.push(track);
    } else if (!track.auto) {
      manual.push(track);
    } else {
      auto.push(track);
    }
  }

  return { original, manual, auto };
}

export function buildTranscriptForHighlight(active: Highlight): TranscriptLine[] {
  const s = active.aiStartSec;
  const e = active.aiEndSec;
  const mid = Math.round((s + e) / 2);
  return [
    {
      id: `${active.id}_t1`,
      startSec: s,
      endSec: mid,
      time: fmtSec(s),
      text: active.hook_text || active.title,
      zone: 'ai'
    },
    {
      id: `${active.id}_t2`,
      startSec: mid,
      endSec: e,
      time: fmtSec(mid),
      text: active.description || active.words.join(' '),
      zone: 'ai'
    }
  ];
}
