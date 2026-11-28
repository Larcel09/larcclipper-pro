import type { BrandKit, CaptionPreset, Highlight, StyleConfig, TranscriptLine } from '@/types/domain';
import { fmtSec } from '@/lib/format';

export const CAPTION_PRESETS: CaptionPreset[] = [
  { id: 'viral_pop', name: 'VIRAL POP', sub: 'Hormozi Yellow Glow', sample: 'VIRAL CLIP', activeWord: 'CLIP', color: '#FACC15', bg: '#101116', shadow: '0 0 10px rgba(250,204,21,0.55)' },
  { id: 'beast_punch', name: 'BEAST PUNCH', sub: 'High Impact Green', sample: 'HIGH IMPACT', activeWord: 'IMPACT', color: '#4ADE80', bg: '#0B1310', shadow: '0 0 10px rgba(74,222,128,0.55)' },
  { id: 'cyber_violet', name: 'CYBER VIOLET', sub: 'Neon Purple Glow', sample: 'NEON GLOW', activeWord: 'GLOW', color: '#C084FC', bg: '#130F1F', shadow: '0 0 10px rgba(192,132,252,0.55)' },
  { id: 'fire_crimson', name: 'FIRE CRIMSON', sub: 'High Energy Red', sample: 'BOLD HOOK', activeWord: 'HOOK', color: '#F87171', bg: '#1A0E10', shadow: '0 0 10px rgba(248,113,113,0.55)' },
  { id: 'electric_cyan', name: 'ELECTRIC CYAN', sub: 'Ice Blue Glow', sample: 'FAST PACE', activeWord: 'PACE', color: '#38BDF8', bg: '#0B1520', shadow: '0 0 10px rgba(56,189,248,0.55)' },
  { id: 'golden_aura', name: 'GOLDEN AURA', sub: 'Luxury Warm Gold', sample: 'STUDIO GOLD', activeWord: 'GOLD', color: '#FBBF24', bg: '#19140B', shadow: '0 0 10px rgba(251,191,36,0.5)' },
  { id: 'clean_minimal', name: 'Clean Minimal', sub: 'Soft Dark Box', sample: 'Clean style', activeWord: 'style', color: '#FFFFFF', bg: '#1B1D24', shadow: 'none' },
  { id: 'none', name: 'NONE', sub: 'No Captions', sample: '—', activeWord: '', color: '#9CA3AF', bg: '#14151A', shadow: 'none' }
];

export const AI_PROVIDER_BASE_URLS: Record<string, { baseUrl: string; defaultModel: string }> = {
  gemini: {
    baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/',
    defaultModel: 'gemini-2.5-flash'
  },
  openai: {
    baseUrl: 'https://api.openai.com/v1',
    defaultModel: 'gpt-4o-mini'
  },
  openrouter: {
    baseUrl: 'https://openrouter.ai/api/v1',
    defaultModel: 'google/gemini-2.5-flash'
  },
  groq: {
    baseUrl: 'https://api.groq.com/openai/v1',
    defaultModel: 'llama-3.3-70b-versatile'
  },
  ollama: {
    baseUrl: 'http://127.0.0.1:11434/v1',
    defaultModel: 'qwen3:14b'
  },
  custom: {
    baseUrl: '',
    defaultModel: ''
  }
};

export const DEFAULT_STYLE_GLOBAL: StyleConfig = {
  ratio: '9:16',
  reframeMode: 'speaker',
  smoothing: 75,
  autoSplit2: true,
  speakerKeyframes: [],
  facecamCorner: 'bottom-right',
  captionPreset: 'viral_pop',
  captionFont: 'Plus Jakarta Sans',
  captionSize: 64,
  captionCase: 'caps',
  oneLineStrict: false,
  captionPosY: 76,
  syncOffset: 0.0,
  autoEmoji: true,
  highlightKeywords: true,
  translateLang: 'none',
  hookPrefix: '',
  hookSuffix: '',
  hookDuration: '5s',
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
  font: 'Plus Jakarta Sans',
  captionSize: 64,
  hookStyle: 'Clean Dark Pill',
  watermark: '',
  credit: '',
  bgm: '',
  sfx: ''
};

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
