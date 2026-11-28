import type { CaptionCase } from '@/types/domain';

const KEYWORD_EMOJI_MAP: Record<string, string> = {
  bangkrut: '💥',
  gagal: '⚠️',
  omzet: '💰',
  cashflow: '💸',
  profit: '📈',
  modal: '💵',
  utang: '🏦',
  bank: '🏦',
  rahasia: '🤫',
  percaya: '🔥',
  hemat: '✨',
  ruko: '🏢',
  tim: '👥',
  rekening: '💳',
  ribuan: '💸',
  juta: '💰',
  clutch: '⚡',
  boss: '🐉',
  comeback: '🏆',
  viral: '🔥',
  resign: '🚪',
  ego: '🎯',
  realita: '💡',
  broke: '💥',
  money: '💰',
  secret: '🤫',
  mistake: '⚠️',
  win: '🏆'
};

export interface CaptionToken {
  text: string;
  isKeyword: boolean;
}

export interface CaptionRenderResult {
  tokens: CaptionToken[];
  emoji: string | null;
}

function normalizeWord(word: string): string {
  return word.toLowerCase().replace(/[^a-z0-9]/g, '');
}

export function formatWordCase(word: string, mode: CaptionCase): string {
  if (mode === 'caps') return word.toUpperCase();
  if (mode === 'lower') return word.toLowerCase();
  return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();
}

/**
 * Pure local dictionary-based caption keyword highlighter & emoji matcher.
 * Never consumes extra LLM tokens or touches the locked highlight prompt.
 */
export function buildCaptionLine(
  words: string[],
  options: {
    captionCase: CaptionCase;
    highlightKeywords: boolean;
    autoEmoji: boolean;
  }
): CaptionRenderResult {
  let detectedEmoji: string | null = null;
  let matchedIndex = -1;

  const tokens: CaptionToken[] = words.map((raw, idx) => {
    const key = normalizeWord(raw);
    const emojiHit = KEYWORD_EMOJI_MAP[key];
    if (emojiHit && !detectedEmoji) {
      detectedEmoji = emojiHit;
    }
    const isKeyword = Boolean(options.highlightKeywords && emojiHit);
    if (isKeyword && matchedIndex === -1) {
      matchedIndex = idx;
    }
    return {
      text: formatWordCase(raw, options.captionCase),
      isKeyword
    };
  });

  // Fallback highlight on last word when highlightKeywords is enabled and no dictionary hit exists
  if (options.highlightKeywords && matchedIndex === -1 && tokens.length > 0) {
    tokens[tokens.length - 1].isKeyword = true;
  }

  return {
    tokens,
    emoji: options.autoEmoji ? detectedEmoji ?? '🔥' : null
  };
}
