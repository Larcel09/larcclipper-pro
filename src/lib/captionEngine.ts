import type { CaptionCase, TimedWord } from '@/types/domain';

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
    const emojiHit = Object.hasOwn(KEYWORD_EMOJI_MAP, key) ? KEYWORD_EMOJI_MAP[key] : undefined;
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

export interface CaptionGroup {
  words: TimedWord[];
  start: number;
  end: number;
  text: string;
}

export interface ActiveCaptionMatch {
  group: CaptionGroup;
  activeWordIdx: number;
}

/**
 * Group word-level timings into short phrase lines matching Python ASS phrase grouping
 * (break on pause > 0.7s, reaching wordsPerLine, or exceeding maxCharsPerLine).
 */
export function buildCaptionGroups(
  words: TimedWord[],
  opts: {
    wordsPerLine: number;
    maxCharsPerLine: number;
    syncOffset?: number;
  }
): CaptionGroup[] {
  if (!words || words.length === 0) return [];
  const wpl = Math.max(1, Math.min(8, Math.round(opts.wordsPerLine || 3)));
  const maxChars = Math.max(8, Math.round(opts.maxCharsPerLine || 28));
  const offset = Number(opts.syncOffset ?? 0) || 0;

  const shifted: TimedWord[] = [];
  for (const raw of words) {
    const text = String(raw.word ?? '').trim();
    if (!text) continue;
    const s = Math.max(0, Number(raw.start) + offset);
    const e = Math.max(s + 0.06, Number(raw.end) + offset);
    shifted.push({ word: text, start: s, end: e });
  }
  shifted.sort((a, b) => a.start - b.start || a.end - b.end);
  if (shifted.length === 0) return [];

  const buckets: TimedWord[][] = [];
  let cur: TimedWord[] = [];
  let curChars = 0;

  for (const w of shifted) {
    if (cur.length > 0) {
      const prev = cur[cur.length - 1];
      const gap = w.start - prev.end;
      const nextChars = curChars + 1 + w.word.length;
      if (cur.length >= wpl || gap > 0.7 || nextChars > maxChars) {
        buckets.push(cur);
        cur = [];
        curChars = 0;
      }
    }
    curChars = cur.length === 0 ? w.word.length : curChars + 1 + w.word.length;
    cur.push(w);
  }
  if (cur.length > 0) {
    buckets.push(cur);
  }

  return buckets.map((grp) => ({
    words: grp,
    start: grp[0].start,
    end: Math.max(grp[0].start + 0.08, grp[grp.length - 1].end),
    text: grp.map((w) => w.word).join(' ')
  }));
}

/**
 * Find the active caption phrase and active word index at `currentTimeSec`.
 * Returns `null` during silence gaps so stale hooks or captions never linger.
 */
export function getActiveCaptionGroup(
  groups: CaptionGroup[],
  currentTimeSec: number
): ActiveCaptionMatch | null {
  if (!groups || groups.length === 0 || !Number.isFinite(currentTimeSec)) return null;

  // Binary search for the rightmost group whose start <= currentTimeSec (O(log N))
  let lo = 0;
  let hi = groups.length - 1;
  let candidateIdx = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    if (groups[mid].start <= currentTimeSec) {
      candidateIdx = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }

  let matchedGroup: CaptionGroup | null = null;
  for (let i = candidateIdx; i >= 0; i--) {
    const g = groups[i];
    if (currentTimeSec >= g.start && currentTimeSec <= g.end) {
      matchedGroup = g;
      break;
    }
    // Groups are time-ordered; if earlier group ended well before currentTimeSec, stop scanning
    if (g.end < currentTimeSec - 1.0) break;
  }
  if (!matchedGroup || matchedGroup.words.length === 0) {
    return null;
  }

  let activeWordIdx = 0;
  for (let j = matchedGroup.words.length - 1; j >= 0; j--) {
    const w = matchedGroup.words[j];
    const nextStart =
      j + 1 < matchedGroup.words.length
        ? Math.max(w.end, matchedGroup.words[j + 1].start)
        : w.end;
    if (currentTimeSec >= w.start && currentTimeSec <= nextStart) {
      activeWordIdx = j;
      break;
    }
  }

  return { group: matchedGroup, activeWordIdx };
}
