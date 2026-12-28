import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import {
  ArrowRight,
  Check,
  Crop,
  Film,
  FolderOpen,
  KeyRound,
  Layers,
  Maximize2,
  Mic,
  Monitor,
  Music,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Smartphone,
  Type,
  User,
  Volume2,
  VolumeX
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { WizardHeader } from '@/components/layout/WizardHeader';
import {
  buildCaptionGroups,
  buildCaptionLine,
  formatWordCase,
  getActiveCaptionGroup
} from '@/lib/captionEngine';
import {
  CAPTION_PRESETS,
  EDGE_TTS_VOICES,
  HOOK_ACCENT_SWATCHES,
  HOOK_SFX_PRESETS,
  HOOK_STYLE_PRESETS,
  captionFontFamilyCss,
  normalizeCaptionPresetId,
  normalizeHookStyleId,
  sanitizeHexColor
} from '@/lib/defaults';
import { fmtSec, shortWords } from '@/lib/format';
import { studioApi } from '@/services/api';
import { useStudioStore, type StudioState } from '@/store/useStudioStore';
import type {
  AspectRatio,
  CaptionCase,
  CaptionPreset,
  HookDuration,
  HookSfxPresetId,
  HookStyleId,
  HookTtsProvider,
  ReframeMode,
  StyleConfig,
  TtsVoiceOption
} from '@/types/domain';

function contrastInk(hexColor: string): string {
  const raw = (hexColor || '#FACC15').trim().replace(/^#/, '');
  const full = raw.length === 3 ? raw.split('').map((c) => c + c).join('') : raw;
  if (!/^[0-9a-fA-F]{6}$/.test(full)) return '#0F1115';
  const r = parseInt(full.slice(0, 2), 16);
  const g = parseInt(full.slice(2, 4), 16);
  const b = parseInt(full.slice(4, 6), 16);
  const lum = 0.299 * r + 0.587 * g + 0.114 * b;
  return lum > 145 ? '#0B0D12' : '#F8FAFC';
}

function resolveCreditPreviewText(template: string, channelName: string, videoTitle: string): string {
  const raw = (template || '').trim();
  if (!raw) return '';
  const chan = (channelName || '').trim();
  const title = (videoTitle || '').trim();
  const usesChannel = /\{channel(?:_name)?\}/.test(raw);
  const usesTitle = /\{(?:video_)?title\}/.test(raw);
  if (usesChannel && !chan && !(usesTitle && title)) return '';
  if (usesTitle && !title && !(usesChannel && chan)) return '';
  return raw
    .replace(/\{channel(?:_name)?\}/g, chan)
    .replace(/\{(?:video_)?title\}/g, title)
    .replace(/\s*[—–|-]\s*$/, '')
    .replace(/^\s*[—–|-]\s*/, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function getCaptionTokenStyle(
  preset: CaptionPreset,
  state: 'active' | 'spoken' | 'keyword' | 'idle',
  fontCss: string
): CSSProperties {
  const baseShadow =
    '0 2px 6px rgba(0,0,0,0.95), -1px -1px 0 rgba(0,0,0,0.9), 1px -1px 0 rgba(0,0,0,0.9), -1px 1px 0 rgba(0,0,0,0.9), 1px 1px 0 rgba(0,0,0,0.9)';

  if (state === 'active') {
    if (preset.effect === 'pill_2layer') {
      return {
        fontFamily: fontCss,
        background: preset.color,
        color: contrastInk(preset.color),
        padding: '1px 7px',
        borderRadius: 6,
        boxShadow: '0 2px 8px rgba(0,0,0,0.55)',
        textShadow: 'none',
        transform: 'scale(1.06)'
      };
    }
    if (preset.effect === 'neon_2layer') {
      const glow = preset.glowColor || '#C084FC';
      return {
        fontFamily: fontCss,
        color: preset.color,
        textShadow: `0 0 8px ${preset.color}, 0 0 18px ${glow}, 0 1px 3px #0F172A`,
        transform: 'scale(1.07)'
      };
    }
    if (preset.effect === 'arcade') {
      const flash = preset.glowColor || '#EC4899';
      return {
        fontFamily: fontCss,
        color: preset.color,
        textShadow: `0 0 3px ${flash}, 0 2px 6px #000, 0 0 12px ${preset.color}`,
        transform: 'scale(1.1)'
      };
    }
    return {
      fontFamily: fontCss,
      color: preset.color,
      textShadow: `${baseShadow}, 0 0 10px ${preset.color}66`,
      transform: preset.effect === 'minimal' ? 'scale(1.03)' : 'scale(1.09)'
    };
  }

  if (state === 'spoken' && preset.effect === 'karaoke') {
    return {
      fontFamily: fontCss,
      color: preset.spokenColor || '#FACC15',
      textShadow: baseShadow
    };
  }

  if (state === 'keyword') {
    const kwTint = preset.color.toUpperCase() !== '#FACC15' ? '#FDE68A' : '#E0F2FE';
    return {
      fontFamily: fontCss,
      color: kwTint,
      textShadow: baseShadow
    };
  }

  if (preset.effect === 'neon_2layer') {
    return {
      fontFamily: fontCss,
      color: preset.primaryColor,
      textShadow: `0 0 6px ${preset.color}88, 0 1px 3px #0F172A`
    };
  }

  return {
    fontFamily: fontCss,
    color: preset.primaryColor,
    textShadow: preset.effect === 'minimal' ? '0 1px 4px rgba(0,0,0,0.85)' : baseShadow
  };
}

function renderHookBannerContent(
  text: string,
  hookStyle: HookStyleId,
  accentColor: string,
  compact = false
) {
  const accent = sanitizeHexColor(accentColor, '#FACC15');
  const fs = compact ? 9.5 : 11;

  if (hookStyle === 'bold_headline') {
    return (
      <div
        style={{
          background: 'rgba(248, 250, 252, 0.96)',
          color: '#0F172A',
          borderRadius: compact ? 7 : 10,
          padding: compact ? '4px 8px 5px' : '6px 12px 7px',
          border: '1px solid #E2E8F0',
          boxShadow: '0 4px 14px rgba(0,0,0,0.42)',
          maxWidth: '100%'
        }}
      >
        <div
          style={{
            width: compact ? 22 : 34,
            height: compact ? 2.5 : 3.5,
            borderRadius: 999,
            background: accent,
            margin: '0 auto 3px'
          }}
        />
        <div
          style={{
            fontFamily: captionFontFamilyCss('Montserrat'),
            fontSize: fs,
            fontWeight: 800,
            lineHeight: 1.2
          }}
        >
          {text}
        </div>
      </div>
    );
  }

  if (hookStyle === 'highlight_tape') {
    return (
      <div style={{ maxWidth: '100%', lineHeight: 1.45 }}>
        <span
          style={{
            display: 'inline',
            background: accent,
            color: contrastInk(accent),
            fontFamily: captionFontFamilyCss('Montserrat'),
            fontSize: fs,
            fontWeight: 800,
            padding: compact ? '1px 5px' : '2px 7px',
            borderRadius: 4,
            textTransform: 'uppercase',
            letterSpacing: '0.01em',
            boxDecorationBreak: 'clone',
            WebkitBoxDecorationBreak: 'clone',
            boxShadow: '0 3px 10px rgba(0,0,0,0.45)'
          }}
        >
          {text}
        </span>
      </div>
    );
  }

  if (hookStyle === 'glass_dark') {
    return (
      <div
        style={{
          background: 'linear-gradient(180deg, rgba(20, 23, 32, 0.92), rgba(11, 13, 19, 0.94))',
          color: '#F8FAFC',
          borderRadius: compact ? 7 : 10,
          padding: compact ? '4px 8px 5px' : '6px 12px 7px',
          border: '1px solid rgba(255,255,255,0.18)',
          boxShadow: '0 4px 16px rgba(0,0,0,0.55)',
          maxWidth: '100%'
        }}
      >
        <div
          style={{
            width: '72%',
            height: 2.5,
            borderRadius: 999,
            background: accent,
            boxShadow: `0 0 8px ${accent}`,
            margin: '0 auto 4px'
          }}
        />
        <div
          style={{
            fontFamily: captionFontFamilyCss('Plus Jakarta Sans'),
            fontSize: fs,
            fontWeight: 800,
            lineHeight: 1.2
          }}
        >
          {text}
        </div>
      </div>
    );
  }

  if (hookStyle === 'breaking_banner') {
    return (
      <div
        style={{
          background: 'rgba(14, 16, 22, 0.95)',
          color: '#FFFFFF',
          borderRadius: compact ? 6 : 8,
          overflow: 'hidden',
          border: '1px solid rgba(255,255,255,0.16)',
          boxShadow: '0 4px 16px rgba(0,0,0,0.6)',
          maxWidth: '100%'
        }}
      >
        <div style={{ height: compact ? 4 : 6, background: '#DC2626' }} />
        <div style={{ height: 2, background: accent }} />
        <div
          style={{
            fontFamily: captionFontFamilyCss('Montserrat'),
            fontSize: fs,
            fontWeight: 800,
            lineHeight: 1.2,
            textTransform: 'uppercase',
            padding: compact ? '3px 7px 4px' : '5px 11px 6px'
          }}
        >
          {text}
        </div>
      </div>
    );
  }

  if (hookStyle === 'neon_pill') {
    return (
      <div
        style={{
          background: 'rgba(14, 16, 22, 0.88)',
          color: '#FFFFFF',
          borderRadius: 999,
          border: `2px solid ${accent}`,
          boxShadow: `0 0 12px ${accent}, inset 0 0 6px rgba(255,255,255,0.08)`,
          padding: compact ? '3px 9px' : '5px 13px',
          fontFamily: captionFontFamilyCss('Plus Jakarta Sans'),
          fontSize: fs,
          fontWeight: 800,
          lineHeight: 1.2,
          textShadow: `0 1px 4px ${accent}99`,
          maxWidth: '100%'
        }}
      >
        {text}
      </div>
    );
  }

  if (hookStyle === 'clean_outline') {
    return (
      <div
        style={{
          fontFamily: captionFontFamilyCss('Anton'),
          fontSize: compact ? 10.5 : 12.5,
          fontWeight: 800,
          lineHeight: 1.18,
          color: '#FFFFFF',
          textTransform: 'uppercase',
          letterSpacing: '0.02em',
          textShadow:
            '-1.5px -1.5px 0 #000, 1.5px -1.5px 0 #000, -1.5px 1.5px 0 #000, 1.5px 1.5px 0 #000, 0 3px 8px rgba(0,0,0,0.9)',
          maxWidth: '100%'
        }}
      >
        {text}
      </div>
    );
  }

  return null;
}

export function computePreviewCaptionPx(
  captionSize: number,
  effectiveRatio: AspectRatio
): number {
  const safe = Number.isFinite(captionSize) && captionSize > 0 ? captionSize : 76;
  const clamped = Math.max(40, Math.min(110, safe));
  const ratioScale =
    effectiveRatio === '16:9'
      ? 0.16
      : effectiveRatio === '1:1' || effectiveRatio === '4:3'
      ? 0.19
      : 0.225;
  return Math.round(clamped * ratioScale * 10) / 10;
}

export function clampHookPreviewPosition(
  xPct: number,
  yPct: number
): { hookPosX: number; hookPosY: number } {
  const safeX = Number.isFinite(xPct) ? xPct : 50;
  const safeY = Number.isFinite(yPct) ? yPct : 8;
  return {
    hookPosX: Math.round(Math.max(10, Math.min(90, safeX))),
    hookPosY: Math.round(Math.max(4, Math.min(85, safeY)))
  };
}

export function isAudioAbortError(err: unknown): boolean {
  return (
    typeof err === 'object' &&
    err !== null &&
    (err as { name?: unknown }).name === 'AbortError'
  );
}

export interface AudioPreviewElementLike {
  src: string;
  volume: number;
  currentTime: number;
  pause: () => void;
  play: () => Promise<void> | void;
  removeAttribute?: (name: string) => void;
  load?: () => void;
}

export interface AudioPreviewControllerDeps {
  getAudio: () => AudioPreviewElementLike | null;
  isMounted: () => boolean;
  setMode: (mode: 'sfx' | 'tts' | null) => void;
  setLoadingTts: (loading: boolean) => void;
  onError: (message: string) => void;
}

export function createAudioPreviewController(deps: AudioPreviewControllerDeps) {
  let reqId = 0;

  const isCurrent = (id: number) => deps.isMounted() && id === reqId;

  const stop = (clearSrc = false) => {
    reqId += 1;
    const audio = deps.getAudio();
    if (audio) {
      audio.pause();
      try {
        audio.currentTime = 0;
      } catch {
        // ignore if audio has no loaded metadata
      }
      if (clearSrc) {
        audio.removeAttribute?.('src');
        audio.load?.();
      }
    }
    if (deps.isMounted()) {
      deps.setMode(null);
      deps.setLoadingTts(false);
    }
  };

  const startAudio = async (
    myId: number,
    mode: 'sfx' | 'tts',
    assetUrl: string,
    volumePct: number
  ) => {
    if (!isCurrent(myId)) return;
    const audio = deps.getAudio();
    if (!audio || !assetUrl) return;
    audio.src = assetUrl;
    audio.volume = Math.max(0, Math.min(1, volumePct / 100));
    deps.setMode(mode);
    await audio.play();
  };

  const handleError = (myId: number, err: unknown) => {
    if (!isCurrent(myId)) return;
    deps.setMode(null);
    if (!isAudioAbortError(err)) {
      deps.onError(err instanceof Error ? err.message : String(err));
    }
  };

  return {
    stop,
    playSfx: async (srcUrl: string, volumePct: number) => {
      if (!srcUrl || !deps.getAudio()) return;
      stop();
      const myId = reqId;
      try {
        await startAudio(myId, 'sfx', srcUrl, volumePct);
      } catch (err) {
        handleError(myId, err);
      }
    },
    playTts: async (synthesizeAssetUrl: () => Promise<string>, volumePct: number) => {
      stop();
      const myId = reqId;
      deps.setLoadingTts(true);
      try {
        const assetUrl = await synthesizeAssetUrl();
        await startAudio(myId, 'tts', assetUrl, volumePct);
      } catch (err) {
        handleError(myId, err);
      } finally {
        if (isCurrent(myId)) deps.setLoadingTts(false);
      }
    }
  };
}

export function StyleScreen() {
  const { t } = useTranslation();
  const highlights = useStudioStore((s) => s.highlights);
  const metadata = useStudioStore((s) => s.create.metadata);
  const session = useStudioStore((s) => s.session);
  const styleScope = useStudioStore((s) => s.styleScope);
  const styleTab = useStudioStore((s) => s.styleTab);
  const activeStyleClipId = useStudioStore((s) => s.activeStyleClipId);
  const styleGlobal = useStudioStore((s) => s.styleGlobal);
  const styleOverrides = useStudioStore((s) => s.styleOverrides);
  const brandKits = useStudioStore((s) => s.brandKits);
  const activeBrandKitId = useStudioStore((s) => s.activeBrandKitId);
  const showFaceBoxes = useStudioStore((s) => s.showFaceBoxes);
  const runtime = useStudioStore((s) => s.runtime);

  const setStyleScope = useStudioStore((s) => s.setStyleScope);
  const setStyleTab = useStudioStore((s) => s.setStyleTab);
  const setActiveStyleClipId = useStudioStore((s) => s.setActiveStyleClipId);
  const setShowFaceBoxes = useStudioStore((s) => s.setShowFaceBoxes);
  const patchActiveStyle = useStudioStore((s) => s.patchActiveStyle);
  const applyBrandKit = useStudioStore((s) => s.applyBrandKit);
  const createBrandKit = useStudioStore((s) => s.createBrandKit);
  const updateBrandKit = useStudioStore((s) => s.updateBrandKit);
  const updateHighlightField = useStudioStore((s) => s.updateHighlightField);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const selectedClips = highlights.filter((h) => h.selected);
  const activeClip =
    selectedClips.find((h) => h.id === activeStyleClipId) ?? selectedClips[0] ?? highlights[0] ?? null;
  const hasOverride = Boolean(activeClip && styleOverrides[activeClip.id]);
  const st =
    styleScope === 'one' && activeClip ? styleOverrides[activeClip.id] ?? styleGlobal : styleGlobal;

  const activeCaptionId = normalizeCaptionPresetId(st.captionPreset);
  const activeHookStyleId = normalizeHookStyleId(st.hookStyle);
  const presetObj = CAPTION_PRESETS.find((p) => p.id === activeCaptionId) ?? CAPTION_PRESETS[0];

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const secondaryVideoRef = useRef<HTMLVideoElement | null>(null);
  const previewFrameRef = useRef<HTMLDivElement | null>(null);
  const hookDragRef = useRef<{ pointerId: number; offsetX: number; offsetY: number } | null>(null);
  const suppressVideoClickRef = useRef(false);
  const audioPreviewRef = useRef<HTMLAudioElement | null>(null);
  const isMountedRef = useRef(true);

  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [currentTime, setCurrentTime] = useState<number>(() => activeClip?.startSec ?? 0);
  const [draggingHook, setDraggingHook] = useState(false);
  const [previewAudioMode, setPreviewAudioMode] = useState<'sfx' | 'tts' | null>(null);
  const [loadingTtsPreview, setLoadingTtsPreview] = useState(false);
  const [loadingVoices, setLoadingVoices] = useState(false);
  const [elevenVoices, setElevenVoices] = useState<TtsVoiceOption[]>([]);
  const playingRef = useRef(playing);
  playingRef.current = playing;
  const currentTimeRef = useRef(currentTime);
  currentTimeRef.current = currentTime;

  const audioHandlersRef = useRef({
    pushToast,
    setMode: setPreviewAudioMode,
    setLoadingTts: setLoadingTtsPreview
  });
  audioHandlersRef.current = {
    pushToast,
    setMode: setPreviewAudioMode,
    setLoadingTts: setLoadingTtsPreview
  };

  const audioControllerRef = useRef<ReturnType<typeof createAudioPreviewController> | null>(null);
  if (!audioControllerRef.current) {
    audioControllerRef.current = createAudioPreviewController({
      getAudio: () => audioPreviewRef.current,
      isMounted: () => isMountedRef.current,
      setMode: (mode) => audioHandlersRef.current.setMode(mode),
      setLoadingTts: (loading) => audioHandlersRef.current.setLoadingTts(loading),
      onError: (msg) => audioHandlersRef.current.pushToast(msg, 'danger')
    });
  }

  const stopAudioPreview = () => {
    audioControllerRef.current?.stop();
  };

  useEffect(() => {
    const audio = audioPreviewRef.current;
    if (!audio || !previewAudioMode) return;
    const rawPct = previewAudioMode === 'tts' ? st.hookTtsVolume : st.sfxVolume;
    audio.volume = Math.max(0, Math.min(1, rawPct / 100));
  }, [previewAudioMode, st.sfxVolume, st.hookTtsVolume]);

  const hookDragRafRef = useRef<number | null>(null);
  const hookDragPendingRef = useRef<{ hookPosX: number; hookPosY: number } | null>(null);

  const finishHookDrag = (
    target: HTMLDivElement,
    pointerId: number,
    deferUnsuppress: boolean
  ) => {
    const drag = hookDragRef.current;
    if (!drag || drag.pointerId !== pointerId) return;
    if (hookDragRafRef.current !== null) {
      window.cancelAnimationFrame(hookDragRafRef.current);
      hookDragRafRef.current = null;
    }
    if (hookDragPendingRef.current) {
      patchActiveStyle(hookDragPendingRef.current);
      hookDragPendingRef.current = null;
    }
    hookDragRef.current = null;
    setDraggingHook(false);
    if (target.hasPointerCapture?.(pointerId)) {
      target.releasePointerCapture(pointerId);
    }
    if (deferUnsuppress) {
      window.setTimeout(() => {
        suppressVideoClickRef.current = false;
      }, 0);
    } else {
      suppressVideoClickRef.current = false;
    }
  };

  const srcImg = metadata?.thumbnail || '';
  const proxyVideoUrl = session.proxyPath ? studioApi.toAssetUrl(session.proxyPath) : '';

  const clipStart = activeClip?.startSec ?? 0;
  const clipEnd = activeClip?.endSec ?? Math.max(clipStart + 10, 30);

  useEffect(() => {
    playingRef.current = false;
    currentTimeRef.current = clipStart;
    setPlaying(false);
    setCurrentTime(clipStart);
    const v = videoRef.current;
    if (v && v.readyState >= 1) {
      v.pause();
      v.currentTime = clipStart;
    }
    const sec = secondaryVideoRef.current;
    if (sec && sec.readyState >= 1) {
      sec.pause();
      sec.currentTime = clipStart;
    }
    stopAudioPreview();
  }, [activeClip?.id, clipStart, proxyVideoUrl]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (hookDragRafRef.current !== null) {
        window.cancelAnimationFrame(hookDragRafRef.current);
        hookDragRafRef.current = null;
      }
      for (const el of [videoRef.current, secondaryVideoRef.current]) {
        if (el) {
          el.pause();
          el.removeAttribute('src');
          el.load();
        }
      }
      audioControllerRef.current?.stop(true);
    };
  }, []);

  // 60fps word-sync loop (uses proxy <video> time or RAF clock fallback when proxy isn't ready yet)
  useEffect(() => {
    if (!playing) return;
    let rafId = 0;
    let lastTs = performance.now();
    const tick = (now: number) => {
      const v = videoRef.current;
      if (proxyVideoUrl && v) {
        if (!v.paused && !v.ended) {
          setCurrentTime(v.currentTime);
          const sec = secondaryVideoRef.current;
          if (sec) {
            if (sec.paused && sec.readyState >= 2) {
              sec.currentTime = v.currentTime;
              void sec.play().catch(() => {});
            } else if (Math.abs(sec.currentTime - v.currentTime) > 0.14) {
              sec.currentTime = v.currentTime;
            }
          }
          if (v.currentTime >= clipEnd) {
            v.pause();
            secondaryVideoRef.current?.pause();
            v.currentTime = clipStart;
            if (secondaryVideoRef.current) secondaryVideoRef.current.currentTime = clipStart;
            setCurrentTime(clipStart);
            setPlaying(false);
            return;
          }
        }
      } else {
        const dt = (now - lastTs) / 1000;
        lastTs = now;
        setCurrentTime((prev) => {
          const next = prev + dt;
          if (next >= clipEnd) {
            setPlaying(false);
            return clipStart;
          }
          return next;
        });
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [playing, proxyVideoUrl, clipStart, clipEnd]);

  const togglePlay = () => {
    const v = videoRef.current;
    const sec = secondaryVideoRef.current;
    if (!proxyVideoUrl || !v) {
      setPlaying((prev) => {
        if (!prev && currentTime >= clipEnd) {
          setCurrentTime(clipStart);
        }
        return !prev;
      });
      return;
    }
    if (v.paused) {
      if (v.currentTime < clipStart || v.currentTime >= clipEnd) {
        v.currentTime = clipStart;
      }
      if (sec) {
        sec.currentTime = v.currentTime;
        void sec.play().catch(() => {});
      }
      void v.play().catch(() => {
        setPlaying(false);
      });
      setPlaying(true);
    } else {
      v.pause();
      sec?.pause();
      setPlaying(false);
    }
  };

  const seekPreview = (targetSec: number) => {
    const clamped = Math.max(clipStart, Math.min(clipEnd, targetSec));
    currentTimeRef.current = clamped;
    setCurrentTime(clamped);
    if (videoRef.current && videoRef.current.readyState >= 1) {
      videoRef.current.currentTime = clamped;
    }
    if (secondaryVideoRef.current && secondaryVideoRef.current.readyState >= 1) {
      secondaryVideoRef.current.currentTime = clamped;
    }
  };

  const captionGroups = useMemo(() => {
    if (!session.words || session.words.length === 0) return [];
    const wpl = st.oneLineStrict ? Math.min(3, presetObj.wordsPerLine) : presetObj.wordsPerLine;
    return buildCaptionGroups(session.words, {
      wordsPerLine: wpl,
      maxCharsPerLine: st.oneLineStrict ? 22 : 28,
      syncOffset: st.syncOffset
    });
  }, [session.words, st.oneLineStrict, st.syncOffset, presetObj.wordsPerLine]);

  const activeCaptionView = useMemo(() => {
    if (activeCaptionId === 'none') return null;

    if (captionGroups.length > 0) {
      const liveMatch = getActiveCaptionGroup(captionGroups, currentTime);
      if (liveMatch) {
        const lineData = buildCaptionLine(
          liveMatch.group.words.map((w) => w.word),
          {
            captionCase: st.captionCase,
            highlightKeywords: st.highlightKeywords,
            autoEmoji: st.autoEmoji
          }
        );
        return {
          tokens: liveMatch.group.words.map((w, idx) => ({
            text: formatWordCase(w.word, st.captionCase),
            isKeyword: lineData.tokens[idx]?.isKeyword ?? false
          })),
          activeWordIdx: liveMatch.activeWordIdx,
          emoji: lineData.emoji
        };
      }
      // During live playback, honor silence gaps cleanly (zero stale caption linger)
      if (playing) return null;

      // While paused at clip start/gap, show nearest clip group so style edits remain visible
      const clipGroup =
        captionGroups.find((g) => g.end >= clipStart && g.start <= clipEnd) ?? captionGroups[0];
      if (clipGroup) {
        const lineData = buildCaptionLine(
          clipGroup.words.map((w) => w.word),
          {
            captionCase: st.captionCase,
            highlightKeywords: st.highlightKeywords,
            autoEmoji: st.autoEmoji
          }
        );
        const kwIdx = lineData.tokens.findIndex((tk) => tk.isKeyword);
        return {
          tokens: clipGroup.words.map((w, idx) => ({
            text: formatWordCase(w.word, st.captionCase),
            isKeyword: lineData.tokens[idx]?.isKeyword ?? false
          })),
          activeWordIdx: kwIdx >= 0 ? kwIdx : Math.floor(clipGroup.words.length / 2),
          emoji: lineData.emoji
        };
      }
    }

    const fallbackWords =
      activeClip && activeClip.words.length >= 2
        ? activeClip.words.slice(0, st.oneLineStrict ? 3 : presetObj.wordsPerLine)
        : presetObj.sample.split(/\s+/).filter(Boolean);
    const fallbackData = buildCaptionLine(fallbackWords, {
      captionCase: st.captionCase,
      highlightKeywords: st.highlightKeywords,
      autoEmoji: st.autoEmoji
    });
    const kwIdx = fallbackData.tokens.findIndex((tk) => tk.isKeyword);
    return {
      tokens: fallbackData.tokens,
      activeWordIdx: kwIdx >= 0 ? kwIdx : Math.max(0, fallbackData.tokens.length - 1),
      emoji: fallbackData.emoji
    };
  }, [
    activeCaptionId,
    captionGroups,
    currentTime,
    playing,
    clipStart,
    clipEnd,
    activeClip,
    presetObj.sample,
    presetObj.wordsPerLine,
    st.captionCase,
    st.highlightKeywords,
    st.autoEmoji,
    st.oneLineStrict
  ]);

  const effectiveRatio = st.reframeMode === 'original' ? '16:9' : st.ratio;
  const frameCls =
    effectiveRatio === '1:1'
      ? ' ratio-1-1'
      : effectiveRatio === '4:5'
      ? ' ratio-4-5'
      : effectiveRatio === '4:3'
      ? ' ratio-4-3'
      : effectiveRatio === '16:9'
      ? ' ratio-16-9'
      : '';
  const effectiveMode: ReframeMode =
    st.reframeMode === 'original'
      ? 'original'
      : st.ratio === '16:9-lb'
      ? 'center_black'
      : st.reframeMode;

  // Keep primary and secondary <video> elements synced & playing when switching reframe modes mid-playback
  useEffect(() => {
    if (!proxyVideoUrl) return;
    const v = videoRef.current;
    const sec = secondaryVideoRef.current;
    const targetTime =
      v && v.readyState >= 1
        ? v.currentTime
        : Math.max(clipStart, Math.min(clipEnd, currentTimeRef.current));

    const shouldPlay = playing && playingRef.current;
    if (v && v.readyState >= 1) {
      if (Math.abs(v.currentTime - targetTime) > 0.08) {
        v.currentTime = targetTime;
      }
      if (shouldPlay && v.paused) {
        void v.play().catch(() => {
          setPlaying(false);
        });
      } else if (!shouldPlay && !v.paused) {
        v.pause();
      }
    }

    if (sec && sec.readyState >= 1) {
      if (Math.abs(sec.currentTime - targetTime) > 0.08) {
        sec.currentTime = targetTime;
      }
      if (shouldPlay && sec.paused) {
        void sec.play().catch(() => {});
      } else if (!shouldPlay && !sec.paused) {
        sec.pause();
      }
    }
  }, [effectiveMode, playing, proxyVideoUrl, clipStart, clipEnd]);
  const isLetterbox = effectiveMode === 'center_black';
  const isBlurFg = effectiveMode === 'center_blur';
  const showAutoTrackingReticle =
    showFaceBoxes && (effectiveMode === 'speaker' || effectiveMode === 'split');

  const hookElapsed = Math.max(0, currentTime - clipStart);
  const maxHookSec = st.hookDuration === '10s' ? 10 : st.hookDuration === '5s' ? 5 : Infinity;
  const hookVisible = activeHookStyleId !== 'none' && (!playing || hookElapsed <= maxHookSec);
  const hookBannerText = activeClip
    ? `${st.hookPrefix}${shortWords(activeClip.hook_text || activeClip.title, 42)}${st.hookSuffix}`
    : '';

  const previewFontCss = captionFontFamilyCss(st.captionFont || presetObj.fontFamily);
  const previewCaptionPx = computePreviewCaptionPx(st.captionSize, effectiveRatio);

  const refreshElevenVoices = async (silent = false) => {
    setLoadingVoices(true);
    try {
      const voices = await studioApi.listTtsVoices('elevenlabs');
      if (!isMountedRef.current) return;
      setElevenVoices(voices);
      const currentState = useStudioStore.getState();
      const activeSt =
        currentState.styleScope === 'one' && activeClip
          ? currentState.styleOverrides[activeClip.id] ?? currentState.styleGlobal
          : currentState.styleGlobal;
      if (
        activeSt.hookTtsProvider === 'elevenlabs' &&
        voices.length > 0 &&
        !voices.some((v) => v.id === activeSt.hookTtsVoice)
      ) {
        patchActiveStyle({ hookTtsVoice: voices[0].id });
      }
      if (!silent) {
        pushToast(t('style.hookTtsVoicesLoaded', { n: voices.length }), 'success');
      }
    } catch (err) {
      if (!isMountedRef.current || silent) return;
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    } finally {
      if (isMountedRef.current) setLoadingVoices(false);
    }
  };

  useEffect(() => {
    if (
      st.hookTtsProvider === 'elevenlabs' &&
      runtime.hasElevenLabsKey &&
      elevenVoices.length === 0 &&
      studioApi.isTauriRuntime()
    ) {
      void refreshElevenVoices(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [st.hookTtsProvider, runtime.hasElevenLabsKey]);

  const handleSwitchTtsProvider = (nextProvider: HookTtsProvider) => {
    if (nextProvider === st.hookTtsProvider) return;
    if (nextProvider === 'edge') {
      const matchesEdge = EDGE_TTS_VOICES.some((v) => v.id === st.hookTtsVoice);
      patchActiveStyle({
        hookTtsProvider: 'edge',
        hookTtsVoice: matchesEdge ? st.hookTtsVoice : EDGE_TTS_VOICES[0].id
      });
    } else {
      const matchesEl = elevenVoices.some((v) => v.id === st.hookTtsVoice);
      patchActiveStyle({
        hookTtsProvider: 'elevenlabs',
        hookTtsVoice: matchesEl ? st.hookTtsVoice : elevenVoices[0]?.id ?? ''
      });
    }
  };

  const handlePreviewSfx = async () => {
    const presetEntry = HOOK_SFX_PRESETS.find((p) => p.id === st.hookSfxPreset);
    const srcUrl =
      st.hookSfxPreset === 'custom'
        ? st.sfxName.trim()
          ? studioApi.toAssetUrl(st.sfxName.trim())
          : ''
        : presetEntry?.previewUrl ?? '';
    await audioControllerRef.current?.playSfx(srcUrl, st.sfxVolume);
  };

  const handlePreviewTts = async () => {
    const baseHook = activeClip?.hook_text?.trim() || activeClip?.title?.trim() || '';
    const fullHook = baseHook ? `${st.hookPrefix}${baseHook}${st.hookSuffix}`.trim() : '';
    const ttsText = fullHook || t('style.hookTtsSampleText');
    const provider = st.hookTtsProvider;
    const voice = st.hookTtsVoice;
    const ratePct = st.hookTtsRate;
    const volumePct = st.hookTtsVolume;
    await audioControllerRef.current?.playTts(async () => {
      const res = await studioApi.previewHookTts({
        text: ttsText,
        provider,
        voice,
        ratePct
      });
      return res.audioPath ? studioApi.toAssetUrl(res.audioPath) : '';
    }, volumePct);
  };

  const resolvedCredit = resolveCreditPreviewText(
    st.creditText,
    metadata?.channel || 'Channel',
    metadata?.title || activeClip?.title || ''
  );
  const wmPosCls = `pos-${st.watermarkPos || 'top-right'}`;
  const creditPosCls =
    st.watermarkPos === 'bottom-right' ? 'pos-bottom-left' : 'pos-bottom-right';

  const reframeModes: { id: ReframeMode; icon: typeof User; title: string; speed: string; desc: string }[] = [
    {
      id: 'speaker',
      icon: User,
      title: t('style.modeSpeaker'),
      speed: t('style.modeSpeakerSpeed'),
      desc: t('style.modeSpeakerDesc')
    },
    {
      id: 'center_blur',
      icon: Smartphone,
      title: t('style.modeCenterBlur'),
      speed: t('style.modeFast'),
      desc: t('style.modeCenterBlurDesc')
    },
    {
      id: 'center_black',
      icon: Smartphone,
      title: t('style.modeCenterBlack'),
      speed: t('style.modeFast'),
      desc: t('style.modeCenterBlackDesc')
    },
    {
      id: 'split',
      icon: Layers,
      title: t('style.modeSplit'),
      speed: t('style.modeSplitSpeed'),
      desc: t('style.modeSplitDesc')
    },
    {
      id: 'pip',
      icon: Monitor,
      title: t('style.modePip'),
      speed: t('style.modePipSpeed'),
      desc: t('style.modePipDesc')
    },
    {
      id: 'original',
      icon: Maximize2,
      title: t('style.modeOriginal'),
      speed: t('style.modeOriginalSpeed'),
      desc: t('style.modeOriginalDesc')
    }
  ];

  const rightSlot = (
    <>
      <select
        className="select select-sm"
        aria-label="Brand Kit"
        style={{ width: 'clamp(185px,21vw,232px)', borderRadius: 999, lineHeight: 1 }}
        value={activeBrandKitId}
        onChange={(e) => {
          const kit = brandKits.find((k) => k.id === e.target.value);
          applyBrandKit(e.target.value);
          if (kit) pushToast(t('style.kitApplied', { name: kit.name }), 'success');
        }}
      >
        {brandKits.map((bk) => (
          <option key={bk.id} value={bk.id}>
            {bk.name}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="btn btn-primary btn-sm btn-pill"
        onClick={() => navigate('render')}
      >
        <span>{t('stepper.toRender')}</span>
        <ArrowRight size={14} />
      </button>
    </>
  );

  const styleTabs: { id: StudioState['styleTab']; label: string; icon: typeof Crop }[] = [
    { id: 'reframe', label: t('style.tabs.reframe'), icon: Crop },
    { id: 'caption', label: t('style.tabs.caption'), icon: Type },
    { id: 'overlay', label: t('style.tabs.overlay'), icon: Layers },
    { id: 'audio', label: t('style.tabs.audio'), icon: Music }
  ];

  const renderPrimaryMedia = (className: string, objPos: string) => {
    if (proxyVideoUrl) {
      return (
        <video
          key={`${proxyVideoUrl}::main`}
          ref={videoRef}
          className={className}
          src={proxyVideoUrl}
          muted={muted}
          playsInline
          preload="auto"
          style={{ objectPosition: objPos }}
          onClick={() => {
            if (suppressVideoClickRef.current) return;
            togglePlay();
          }}
          onLoadedMetadata={(e) => {
            const target = Math.max(clipStart, Math.min(clipEnd, currentTimeRef.current));
            e.currentTarget.currentTime = target;
            setCurrentTime(target);
            if (playingRef.current && e.currentTarget.paused) {
              void e.currentTarget.play().catch(() => {
                setPlaying(false);
              });
            }
          }}
          onTimeUpdate={(e) => {
            if (!playingRef.current) {
              setCurrentTime(e.currentTarget.currentTime);
            }
          }}
          onEnded={() => {
            setPlaying(false);
            secondaryVideoRef.current?.pause();
          }}
        />
      );
    }
    if (srcImg) {
      return <img className={className} src={srcImg} style={{ objectPosition: objPos }} alt="" />;
    }
    return null;
  };

  const renderSecondaryMedia = (className: string, objPos: string) => {
    if (proxyVideoUrl) {
      return (
        <video
          key={`${proxyVideoUrl}::sec`}
          ref={secondaryVideoRef}
          className={className}
          src={proxyVideoUrl}
          muted
          playsInline
          preload="auto"
          style={{ objectPosition: objPos }}
          onLoadedMetadata={(e) => {
            const v = videoRef.current;
            const target =
              v && v.readyState >= 1
                ? v.currentTime
                : Math.max(clipStart, Math.min(clipEnd, currentTimeRef.current));
            e.currentTarget.currentTime = target;
            if (playingRef.current && e.currentTarget.paused) {
              void e.currentTarget.play().catch(() => {});
            }
          }}
        />
      );
    }
    if (srcImg) {
      return <img className={className} src={srcImg} style={{ objectPosition: objPos }} alt="" />;
    }
    return null;
  };

  const renderHookSfxCard = (idSuffix: 'overlay' | 'audio') => {
    const canPreviewSfx =
      st.hookSfxPreset !== 'none' &&
      (st.hookSfxPreset !== 'custom' || st.sfxName.trim().length > 0);
    return (
      <div className="card-sub flex flex-col gap-3">
        <div className="field">
          <label className="field-label" htmlFor={`st-sfx-preset-${idSuffix}`}>
            <span>{idSuffix === 'audio' ? t('style.sfxTitle') : t('style.hookSfxTitle')}</span>
          </label>
          <div className="input-group">
            <select
              id={`st-sfx-preset-${idSuffix}`}
              className="select select-sm"
              value={st.hookSfxPreset}
              onChange={(e) => {
                const nextPreset = e.target.value as HookSfxPresetId;
                const patch: Partial<StyleConfig> = { hookSfxPreset: nextPreset };
                if (nextPreset !== 'none' && st.sfxVolume === 0) {
                  patch.sfxVolume = 55;
                }
                patchActiveStyle(patch);
              }}
            >
              {HOOK_SFX_PRESETS.map((p) => (
                <option key={p.id} value={p.id}>
                  {t(`style.hookSfxPresets.${p.id}`)}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-pill shrink-0"
              disabled={!canPreviewSfx}
              onClick={() => void handlePreviewSfx()}
            >
              <Play size={12} />
              {previewAudioMode === 'sfx' ? t('style.hookSfxPlaying') : t('style.hookSfxPreview')}
            </button>
          </div>
        </div>

        {st.hookSfxPreset === 'custom' && (
          <div className="field">
            <label className="field-label" htmlFor={`st-sfx-${idSuffix}`}>
              {t('style.hookSfxCustomFile')}
            </label>
            <div className="input-group">
              <input
                id={`st-sfx-${idSuffix}`}
                className="input input-sm mono"
                placeholder={t('style.sfxPlaceholder')}
                value={st.sfxName}
                onChange={(e) => {
                  const val = e.target.value;
                  const patch: Partial<StyleConfig> = { sfxName: val, hookSfxPreset: 'custom' };
                  if (val.trim() && st.sfxVolume === 0) patch.sfxVolume = 55;
                  patchActiveStyle(patch);
                }}
              />
              <button
                type="button"
                className="btn btn-secondary btn-sm btn-pill shrink-0"
                onClick={async () => {
                  const picked = await studioApi.pickAudioFile();
                  if (picked) {
                    const patch: Partial<StyleConfig> = { sfxName: picked, hookSfxPreset: 'custom' };
                    if (st.sfxVolume === 0) patch.sfxVolume = 55;
                    patchActiveStyle(patch);
                  }
                }}
              >
                <FolderOpen size={13} />
                {t('render.browse')}
              </button>
            </div>
          </div>
        )}

        <div className="field">
          <div className="field-label">
            <span>{t('style.sfxVol')}</span>
            <span className="mono">{st.sfxVolume}%</span>
          </div>
          <input
            type="range"
            className="slider"
            min={0}
            max={100}
            value={st.sfxVolume}
            onChange={(e) => patchActiveStyle({ sfxVolume: Number(e.target.value) })}
          />
        </div>
      </div>
    );
  };

  return (
    <>
      <audio
        ref={audioPreviewRef}
        preload="none"
        style={{ display: 'none' }}
        onEnded={() => {
          if (isMountedRef.current) setPreviewAudioMode(null);
        }}
        onError={() => {
          if (isMountedRef.current) setPreviewAudioMode(null);
        }}
      />
      <WizardHeader
        activeStep="style"
        backRoute="highlights"
        backLabel={t('stepper.step2')}
        rightSlot={rightSlot}
      />

      <div className="style-studio-shell">
        {/* Left Controls Card */}
        <section className="style-controls-pane" aria-label="Style controls">
          <div className="style-controls-head">
            <div className="flex items-center justify-between gap-3">
              <div className="segmented" style={{ flex: 1, maxWidth: 340 }}>
                <button
                  type="button"
                  className={`segmented-btn${styleScope === 'all' ? ' is-active' : ''}`}
                  onClick={() => setStyleScope('all')}
                >
                  {t('style.scopeAll')}
                </button>
                <button
                  type="button"
                  className={`segmented-btn${styleScope === 'one' ? ' is-active' : ''}`}
                  disabled={!activeClip}
                  onClick={() => setStyleScope('one')}
                >
                  {t('style.scopeOne')}
                </button>
              </div>
              <div className="flex items-center gap-2">
                {hasOverride && styleScope === 'one' && (
                  <span className="badge badge-warning">{t('style.overrideBadge')}</span>
                )}
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  onClick={async () => {
                    const kit = createBrandKit();
                    const patch = {
                      ratio: st.ratio,
                      reframeMode: st.reframeMode,
                      captionPreset: activeCaptionId,
                      font: st.captionFont,
                      captionSize: st.captionSize,
                      hookStyle: activeHookStyleId,
                      hookAccentColor: st.hookAccentColor,
                      hookScale: st.hookScale,
                      hookPosX: st.hookPosX,
                      hookPosY: st.hookPosY,
                      hookSfxPreset: st.hookSfxPreset,
                      hookTtsEnabled: st.hookTtsEnabled,
                      hookTtsProvider: st.hookTtsProvider,
                      hookTtsVoice: st.hookTtsVoice,
                      hookTtsRate: st.hookTtsRate,
                      hookTtsVolume: st.hookTtsVolume,
                      watermark: st.watermarkText,
                      credit: st.creditText,
                      bgm: st.bgmName,
                      sfx: st.hookSfxPreset === 'custom' ? st.sfxName : ''
                    };
                    updateBrandKit(kit.id, patch);
                    const saved = { ...kit, ...patch };
                    await studioApi.dbSaveBrandKit({
                      id: saved.id,
                      name: saved.name,
                      isDefault: saved.isDefault,
                      payloadJson: JSON.stringify(saved)
                    });
                    pushToast(t('brand.savedToast', { name: saved.name }), 'success');
                    navigate('brand');
                  }}
                >
                  {t('style.saveKitBtn')}
                </button>
              </div>
            </div>

            <div className="tabs">
              {styleTabs.map((tb) => {
                const Icon = tb.icon;
                return (
                  <button
                    key={tb.id}
                    type="button"
                    className={`tab-btn${styleTab === tb.id ? ' is-active' : ''}`}
                    onClick={() => setStyleTab(tb.id)}
                  >
                    <Icon size={14} />
                    <span>{tb.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="style-controls-scroll">
            {styleTab === 'reframe' && (
              <>
                <div className="field">
                  <span className="field-label">{t('style.aspectTitle')}</span>
                  <div className="chip-row">
                    {(['9:16', '1:1', '4:3', '16:9-lb', '16:9'] as AspectRatio[]).map((r) => (
                      <button
                        key={r}
                        type="button"
                        className={`chip${st.ratio === r ? ' is-active' : ''}`}
                        onClick={() => patchActiveStyle({ ratio: r })}
                      >
                        {r.replace('-lb', ' Letterbox')}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="field">
                  <span className="field-label">{t('style.reframeModeTitle')}</span>
                  <div className="flex flex-col gap-2">
                    {reframeModes.map((m) => {
                      const on = st.reframeMode === m.id;
                      const Icon = m.icon;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          className={`choice-card${on ? ' is-active' : ''}`}
                          onClick={() => patchActiveStyle({ reframeMode: m.id })}
                        >
                          <span className="choice-glyph">
                            <Icon size={16} />
                          </span>
                          <span className="flex-1 min-w-0">
                            <span className="flex items-center gap-2">
                              <strong style={{ fontSize: 13 }}>{m.title}</strong>
                              <span className="subtle" style={{ fontSize: 11 }}>
                                {m.speed}
                              </span>
                            </span>
                            <span className="muted block mt-0.5" style={{ fontSize: 11.5 }}>
                              {m.desc}
                            </span>
                          </span>
                          <span className="choice-radio">{on && <Check size={11} />}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="options-grid-2">
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.smoothingLabel')}</span>
                      <span className="mono">{st.smoothing}%</span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={0}
                      max={100}
                      value={st.smoothing}
                      onChange={(e) => patchActiveStyle({ smoothing: Number(e.target.value) })}
                    />
                  </div>
                  <label className="switch-row card-sub">
                    <span className="font-semibold" style={{ fontSize: 12 }}>
                      {t('style.autoSplit2')}
                    </span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.autoSplit2}
                      onChange={(e) => patchActiveStyle({ autoSplit2: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                </div>

                {st.reframeMode === 'pip' && (
                  <div className="card-sub flex flex-col gap-2">
                    <span className="field-label">{t('style.facecamCornerLabel')}</span>
                    <div className="chip-row">
                      {(
                        [
                          { id: 'top-left', label: t('style.cornerTopLeft') },
                          { id: 'top-right', label: t('style.cornerTopRight') },
                          { id: 'bottom-left', label: t('style.cornerBottomLeft') },
                          { id: 'bottom-right', label: t('style.cornerBottomRight') }
                        ] as const
                      ).map((corner) => (
                        <button
                          key={corner.id}
                          type="button"
                          className={`chip${st.facecamCorner === corner.id ? ' is-active' : ''}`}
                          onClick={() => patchActiveStyle({ facecamCorner: corner.id })}
                        >
                          {corner.label}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}

            {styleTab === 'caption' && (
              <>
                <div className="field">
                  <span className="field-label">{t('style.captionPresetTitle')}</span>
                  <div className="caption-preset-grid">
                    {CAPTION_PRESETS.map((p) => {
                      const words = p.sample.split(/\s+/);
                      const pFontCss = captionFontFamilyCss(p.fontFamily);
                      return (
                        <button
                          key={p.id}
                          type="button"
                          className={`caption-preset-card${activeCaptionId === p.id ? ' is-active' : ''}`}
                          onClick={() =>
                            patchActiveStyle(
                              p.id === 'none'
                                ? { captionPreset: p.id }
                                : {
                                    captionPreset: p.id,
                                    captionFont: p.fontFamily,
                                    captionCase: p.defaultCase,
                                    captionSize: p.fontSize
                                  }
                            )
                          }
                        >
                          <div
                            className="caption-sample-stage"
                            style={{
                              background: p.bg,
                              letterSpacing: p.effect === 'editorial' ? '0.06em' : '0.01em'
                            }}
                          >
                            {p.id === 'none' ? (
                              <span style={{ color: p.color }}>—</span>
                            ) : (
                              <span
                                style={
                                  p.effect === 'minimal'
                                    ? {
                                        background: 'rgba(14,16,22,0.88)',
                                        padding: '2px 7px',
                                        borderRadius: 6
                                      }
                                    : undefined
                                }
                              >
                                {words.map((w, idx) => {
                                  const isAct = w === p.activeWord;
                                  const state = isAct
                                    ? 'active'
                                    : p.effect === 'karaoke' && idx === 0
                                    ? 'spoken'
                                    : 'idle';
                                  return (
                                    <span
                                      key={idx}
                                      className="preview-caption-token"
                                      style={{
                                        ...getCaptionTokenStyle(p, state, pFontCss),
                                        fontSize: 10.5
                                      }}
                                    >
                                      {w}
                                    </span>
                                  );
                                })}
                              </span>
                            )}
                          </div>
                          <div style={{ fontSize: 11, fontWeight: 700, lineHeight: 1.2 }}>{p.name}</div>
                          <div className="subtle" style={{ fontSize: 9.5, lineHeight: 1.1 }}>
                            {p.sub}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="options-grid-2">
                  <div className="field">
                    <label className="field-label" htmlFor="st-font">
                      {t('style.captionFont')}
                    </label>
                    <select
                      id="st-font"
                      className="select select-sm"
                      value={st.captionFont}
                      onChange={(e) => patchActiveStyle({ captionFont: e.target.value })}
                    >
                      <option>Plus Jakarta Sans</option>
                      <option>Montserrat</option>
                      <option>Anton</option>
                      <option>Bebas Neue</option>
                      <option>Inter</option>
                    </select>
                  </div>
                  <div className="field">
                    <span className="field-label">{t('style.captionCase')}</span>
                    <div className="segmented w-full">
                      {(
                        [
                          { id: 'caps', label: 'ABC' },
                          { id: 'title', label: 'Abc' },
                          { id: 'lower', label: 'abc' }
                        ] as { id: CaptionCase; label: string }[]
                      ).map((cc) => (
                        <button
                          key={cc.id}
                          type="button"
                          className={`segmented-btn${st.captionCase === cc.id ? ' is-active' : ''}`}
                          onClick={() => patchActiveStyle({ captionCase: cc.id })}
                        >
                          {cc.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="field">
                  <div className="field-label">
                    <span>{t('style.captionSize')}</span>
                    <span className="mono">{st.captionSize}px</span>
                  </div>
                  <input
                    type="range"
                    className="slider"
                    min={40}
                    max={110}
                    step={2}
                    value={st.captionSize}
                    onChange={(e) => patchActiveStyle({ captionSize: Number(e.target.value) })}
                  />
                </div>

                <div className="options-grid-2">
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.captionPosY')}</span>
                      <span className="mono">{st.captionPosY}%</span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={20}
                      max={88}
                      value={st.captionPosY}
                      onChange={(e) => patchActiveStyle({ captionPosY: Number(e.target.value) })}
                    />
                  </div>
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.syncOffset')}</span>
                      <span className="mono">
                        {st.syncOffset >= 0 ? '+' : ''}
                        {st.syncOffset.toFixed(2)}s
                      </span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={-1}
                      max={1}
                      step={0.05}
                      value={st.syncOffset}
                      onChange={(e) => patchActiveStyle({ syncOffset: Number(e.target.value) })}
                    />
                  </div>
                </div>

                <div className="card-sub flex flex-col gap-3">
                  <label className="switch-row">
                    <span style={{ fontSize: 12.5 }}>{t('style.oneLineStrict')}</span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.oneLineStrict}
                      onChange={(e) => patchActiveStyle({ oneLineStrict: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                  <label className="switch-row">
                    <span style={{ fontSize: 12.5 }}>{t('style.autoEmoji')}</span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.autoEmoji}
                      onChange={(e) => patchActiveStyle({ autoEmoji: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                  <label className="switch-row">
                    <span style={{ fontSize: 12.5 }}>{t('style.highlightKeywords')}</span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.highlightKeywords}
                      onChange={(e) => patchActiveStyle({ highlightKeywords: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                </div>

                <div className="field">
                  <label className="field-label" htmlFor="st-trans">
                    {t('style.translateCaption')}
                  </label>
                  <select
                    id="st-trans"
                    className="select select-sm"
                    value={st.translateLang}
                    onChange={(e) =>
                      patchActiveStyle({ translateLang: e.target.value as 'none' | 'en' | 'id' })
                    }
                  >
                    <option value="none">{t('style.origVideoLang')}</option>
                    <option value="en">{t('create.langEn')}</option>
                    <option value="id">{t('create.langId')}</option>
                  </select>
                </div>
              </>
            )}

            {styleTab === 'overlay' && (
              <>
                <div className="field">
                  <span className="field-label">{t('style.hookStyleTitle')}</span>
                  <div className="hook-style-grid">
                    {HOOK_STYLE_PRESETS.map((hs) => (
                      <button
                        key={hs.id}
                        type="button"
                        className={`caption-preset-card${activeHookStyleId === hs.id ? ' is-active' : ''}`}
                        onClick={() => patchActiveStyle({ hookStyle: hs.id })}
                      >
                        <div
                          className="caption-sample-stage"
                          style={{ background: '#101218', minHeight: 40, padding: '5px 4px' }}
                        >
                          {hs.id === 'none' ? (
                            <span style={{ color: '#9CA3AF' }}>—</span>
                          ) : (
                            renderHookBannerContent(hs.sample, hs.id, st.hookAccentColor, true)
                          )}
                        </div>
                        <div style={{ fontSize: 11, fontWeight: 700, lineHeight: 1.2 }}>{hs.name}</div>
                        <div className="subtle" style={{ fontSize: 9.5, lineHeight: 1.1 }}>
                          {hs.sub}
                        </div>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="field">
                  <div className="field-label">
                    <span>{t('style.hookAccentColor')}</span>
                    <span className="mono">{st.hookAccentColor.toUpperCase()}</span>
                  </div>
                  <div className="hook-accent-row">
                    {HOOK_ACCENT_SWATCHES.map((hex) => {
                      const active = st.hookAccentColor.toUpperCase() === hex.toUpperCase();
                      return (
                        <button
                          key={hex}
                          type="button"
                          className={`hook-accent-swatch${active ? ' is-active' : ''}`}
                          style={{ background: hex }}
                          aria-label={`Accent ${hex}`}
                          onClick={() => patchActiveStyle({ hookAccentColor: hex })}
                        >
                          {active && <Check size={12} color={contrastInk(hex)} />}
                        </button>
                      );
                    })}
                    <input
                      type="color"
                      aria-label={t('style.hookAccentColor')}
                      value={st.hookAccentColor}
                      onChange={(e) => patchActiveStyle({ hookAccentColor: e.target.value.toUpperCase() })}
                      style={{
                        width: 28,
                        height: 24,
                        padding: 0,
                        border: '1px solid var(--border)',
                        borderRadius: 6,
                        background: 'transparent',
                        cursor: 'pointer'
                      }}
                    />
                  </div>
                </div>

                {activeClip && (
                  <div className="field">
                    <label className="field-label" htmlFor="st-hook-txt">
                      {t('style.hookTextClip')}
                    </label>
                    <textarea
                      id="st-hook-txt"
                      className="textarea"
                      value={activeClip.hook_text}
                      onChange={(e) => updateHighlightField(activeClip.id, 'hook_text', e.target.value)}
                    />
                  </div>
                )}
                <div className="options-grid-2">
                  <div className="field">
                    <label className="field-label" htmlFor="st-hprefix">
                      {t('style.hookPrefix')}
                    </label>
                    <input
                      id="st-hprefix"
                      className="input input-sm"
                      value={st.hookPrefix}
                      placeholder="PART 1: "
                      onChange={(e) => patchActiveStyle({ hookPrefix: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="st-hsuffix">
                      {t('style.hookSuffix')}
                    </label>
                    <input
                      id="st-hsuffix"
                      className="input input-sm"
                      value={st.hookSuffix}
                      placeholder=" | Clip"
                      onChange={(e) => patchActiveStyle({ hookSuffix: e.target.value })}
                    />
                  </div>
                </div>
                <div className="field">
                  <span className="field-label">{t('style.hookDuration')}</span>
                  <div className="segmented w-full">
                    {(
                      [
                        { id: 'entire', label: t('style.durEntire') },
                        { id: '5s', label: t('style.dur5s') },
                        { id: '10s', label: t('style.dur10s') }
                      ] as { id: HookDuration; label: string }[]
                    ).map((hd) => (
                      <button
                        key={hd.id}
                        type="button"
                        className={`segmented-btn${st.hookDuration === hd.id ? ' is-active' : ''}`}
                        onClick={() => patchActiveStyle({ hookDuration: hd.id })}
                      >
                        {hd.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="card-sub flex flex-col gap-3">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div>
                      <div className="font-semibold" style={{ fontSize: 12.5 }}>
                        {t('style.hookLayoutTitle')}
                      </div>
                      <div className="subtle" style={{ fontSize: 11 }}>
                        {t('style.hookDragHint')}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm btn-pill"
                      onClick={() => patchActiveStyle({ hookScale: 100, hookPosX: 50, hookPosY: 8 })}
                    >
                      <RotateCcw size={12} />
                      {t('style.hookResetPos')}
                    </button>
                  </div>
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.hookScale')}</span>
                      <span className="mono">{st.hookScale}%</span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={60}
                      max={150}
                      step={5}
                      value={st.hookScale}
                      onChange={(e) => patchActiveStyle({ hookScale: Number(e.target.value) })}
                    />
                  </div>
                  <div className="options-grid-2">
                    <div className="field">
                      <div className="field-label">
                        <span>{t('style.hookPosX')}</span>
                        <span className="mono">{st.hookPosX}%</span>
                      </div>
                      <input
                        type="range"
                        className="slider"
                        min={10}
                        max={90}
                        value={st.hookPosX}
                        onChange={(e) =>
                          patchActiveStyle(clampHookPreviewPosition(Number(e.target.value), st.hookPosY))
                        }
                      />
                    </div>
                    <div className="field">
                      <div className="field-label">
                        <span>{t('style.hookPosY')}</span>
                        <span className="mono">{st.hookPosY}%</span>
                      </div>
                      <input
                        type="range"
                        className="slider"
                        min={4}
                        max={85}
                        value={st.hookPosY}
                        onChange={(e) =>
                          patchActiveStyle(clampHookPreviewPosition(st.hookPosX, Number(e.target.value)))
                        }
                      />
                    </div>
                  </div>
                </div>

                {renderHookSfxCard('overlay')}

                <div className="card-sub flex flex-col gap-3">
                  <label className="switch-row">
                    <span className="flex items-center gap-2 font-semibold" style={{ fontSize: 12.5 }}>
                      <Mic size={14} style={{ color: 'var(--accent-text)' }} />
                      {t('style.hookTtsTitle')}
                    </span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.hookTtsEnabled}
                      onChange={(e) => patchActiveStyle({ hookTtsEnabled: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>

                  <div className="field">
                    <span className="field-label">{t('style.hookTtsProvider')}</span>
                    <div className="segmented w-full">
                      <button
                        type="button"
                        className={`segmented-btn${st.hookTtsProvider === 'edge' ? ' is-active' : ''}`}
                        onClick={() => handleSwitchTtsProvider('edge')}
                      >
                        {t('style.hookTtsEdgeLabel')}
                      </button>
                      <button
                        type="button"
                        className={`segmented-btn${st.hookTtsProvider === 'elevenlabs' ? ' is-active' : ''}`}
                        onClick={() => handleSwitchTtsProvider('elevenlabs')}
                      >
                        {t('style.hookTtsElevenLabsLabel')}
                      </button>
                    </div>
                  </div>

                  <div className="field">
                    <label className="field-label" htmlFor="st-tts-voice">
                      {t('style.hookTtsVoice')}
                    </label>
                    <div className="input-group">
                      <select
                        id="st-tts-voice"
                        className="select select-sm"
                        value={st.hookTtsVoice}
                        onChange={(e) => patchActiveStyle({ hookTtsVoice: e.target.value })}
                      >
                        {st.hookTtsProvider === 'edge' ? (
                          <>
                            {st.hookTtsVoice &&
                              !EDGE_TTS_VOICES.some((v) => v.id === st.hookTtsVoice) && (
                                <option value={st.hookTtsVoice}>{st.hookTtsVoice}</option>
                              )}
                            {EDGE_TTS_VOICES.map((v) => (
                              <option key={v.id} value={v.id}>
                                {v.name}
                              </option>
                            ))}
                          </>
                        ) : (
                          <>
                            {elevenVoices.length === 0 && (
                              <option value="">{t('style.hookTtsSelectVoicePh')}</option>
                            )}
                            {st.hookTtsVoice &&
                              !elevenVoices.some((v) => v.id === st.hookTtsVoice) && (
                                <option value={st.hookTtsVoice}>{st.hookTtsVoice}</option>
                              )}
                            {elevenVoices.map((v) => (
                              <option key={v.id} value={v.id}>
                                {v.name}
                                {v.locale ? ` (${v.locale})` : ''}
                              </option>
                            ))}
                          </>
                        )}
                      </select>
                      {st.hookTtsProvider === 'elevenlabs' && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm btn-pill shrink-0"
                          disabled={loadingVoices}
                          onClick={() => void refreshElevenVoices(false)}
                        >
                          <RefreshCw
                            size={12}
                            className={loadingVoices ? 'animate-spin' : undefined}
                          />
                          {t('style.hookTtsRefreshVoices')}
                        </button>
                      )}
                    </div>
                  </div>

                  {st.hookTtsProvider === 'elevenlabs' && !runtime.hasElevenLabsKey && (
                    <div className="flex items-center justify-between gap-2 flex-wrap px-2.5 py-2 rounded-md border border-[var(--border)] bg-[var(--surface)]">
                      <span className="muted" style={{ fontSize: 11.5 }}>
                        {t('style.hookTtsNoKeyHint')}
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill shrink-0"
                        onClick={() => navigate('settings', 'ai')}
                      >
                        <KeyRound size={12} />
                        {t('style.hookTtsConfigureKeyBtn')}
                      </button>
                    </div>
                  )}

                  <div className="options-grid-2">
                    <div className="field">
                      <div className="field-label">
                        <span>{t('style.hookTtsRate')}</span>
                        <span className="mono">{(st.hookTtsRate / 100).toFixed(2)}x</span>
                      </div>
                      <input
                        type="range"
                        className="slider"
                        min={75}
                        max={135}
                        step={5}
                        value={st.hookTtsRate}
                        onChange={(e) => patchActiveStyle({ hookTtsRate: Number(e.target.value) })}
                      />
                    </div>
                    <div className="field">
                      <div className="field-label">
                        <span>{t('style.hookTtsVolume')}</span>
                        <span className="mono">{st.hookTtsVolume}%</span>
                      </div>
                      <input
                        type="range"
                        className="slider"
                        min={50}
                        max={150}
                        step={5}
                        value={st.hookTtsVolume}
                        onChange={(e) => patchActiveStyle({ hookTtsVolume: Number(e.target.value) })}
                      />
                    </div>
                  </div>

                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm btn-pill"
                      disabled={loadingTtsPreview}
                      onClick={() => void handlePreviewTts()}
                    >
                      {loadingTtsPreview ? (
                        <RefreshCw size={12} className="animate-spin" />
                      ) : (
                        <Play size={12} />
                      )}
                      {loadingTtsPreview
                        ? t('style.hookTtsGeneratingBtn')
                        : previewAudioMode === 'tts'
                        ? t('style.hookSfxPlaying')
                        : t('style.hookTtsPreviewBtn')}
                    </button>
                  </div>
                  <p className="subtle m-0" style={{ fontSize: 11, lineHeight: 1.45 }}>
                    {t('style.hookTtsFreezeNote')}
                  </p>
                </div>
                <div className="options-grid-2">
                  <div className="field">
                    <label className="field-label" htmlFor="st-wm-txt">
                      {t('style.watermarkTitle')}
                    </label>
                    <input
                      id="st-wm-txt"
                      className="input input-sm"
                      placeholder="@yourhandle"
                      value={st.watermarkText}
                      onChange={(e) => patchActiveStyle({ watermarkText: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="st-credit">
                      {t('style.creditLabel')}
                    </label>
                    <input
                      id="st-credit"
                      className="input input-sm"
                      placeholder={t('style.creditPlaceholder')}
                      value={st.creditText}
                      onChange={(e) => patchActiveStyle({ creditText: e.target.value })}
                    />
                  </div>
                </div>
                <div className="field">
                  <span className="field-label">{t('style.watermarkPosLabel')}</span>
                  <div className="chip-row">
                    {(
                      [
                        { id: 'top-left', label: t('style.cornerTopLeft') },
                        { id: 'top-right', label: t('style.cornerTopRight') },
                        { id: 'bottom-left', label: t('style.cornerBottomLeft') },
                        { id: 'bottom-right', label: t('style.cornerBottomRight') }
                      ] as const
                    ).map((pos) => (
                      <button
                        key={pos.id}
                        type="button"
                        className={`chip${st.watermarkPos === pos.id ? ' is-active' : ''}`}
                        onClick={() => patchActiveStyle({ watermarkPos: pos.id })}
                      >
                        {pos.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="field">
                  <label className="field-label" htmlFor="st-wm-logo">
                    <span>{t('style.watermarkTitle')} (PNG / WebP)</span>
                  </label>
                  <div className="input-group">
                    <input
                      id="st-wm-logo"
                      className="input input-sm mono"
                      placeholder="logo.png"
                      value={st.watermarkLogoPath || ''}
                      readOnly
                    />
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm btn-pill"
                      onClick={async () => {
                        const picked = await studioApi.pickLogoImage();
                        if (picked) patchActiveStyle({ watermarkLogoPath: picked, watermarkType: 'image' });
                      }}
                    >
                      <FolderOpen size={13} />
                      {t('render.browse')}
                    </button>
                    {st.watermarkLogoPath && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm btn-pill"
                        onClick={() => patchActiveStyle({ watermarkLogoPath: '', watermarkType: 'text' })}
                      >
                        ×
                      </button>
                    )}
                  </div>
                </div>
                <div className="field">
                  <div className="field-label">
                    <span>{t('style.watermarkOpacity')}</span>
                    <span className="mono">{st.watermarkOpacity}%</span>
                  </div>
                  <input
                    type="range"
                    className="slider"
                    min={10}
                    max={100}
                    value={st.watermarkOpacity}
                    onChange={(e) => patchActiveStyle({ watermarkOpacity: Number(e.target.value) })}
                  />
                </div>
              </>
            )}

            {styleTab === 'audio' && (
              <>
                <div className="card-sub flex flex-col gap-3">
                  <div className="field">
                    <label className="field-label" htmlFor="st-bgm">
                      {t('style.bgmTitle')}
                    </label>
                    <div className="input-group">
                      <input
                        id="st-bgm"
                        className="input input-sm mono"
                        placeholder={t('style.bgmPlaceholder')}
                        value={st.bgmName}
                        onChange={(e) => patchActiveStyle({ bgmName: e.target.value })}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill"
                        onClick={async () => {
                          const picked = await studioApi.pickAudioFile();
                          if (picked) patchActiveStyle({ bgmName: picked });
                        }}
                      >
                        <FolderOpen size={13} />
                        {t('render.browse')}
                      </button>
                    </div>
                  </div>
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.bgmVol')}</span>
                      <span className="mono">{st.bgmVolume}%</span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={0}
                      max={60}
                      value={st.bgmVolume}
                      onChange={(e) => patchActiveStyle({ bgmVolume: Number(e.target.value) })}
                    />
                  </div>
                  <label className="switch-row">
                    <span style={{ fontSize: 12.5 }}>{t('style.bgmFade')}</span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.bgmFade}
                      onChange={(e) => patchActiveStyle({ bgmFade: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                </div>

                {renderHookSfxCard('audio')}

                <div className="field">
                  <div className="field-label">
                    <span>{t('style.voiceBoost')}</span>
                    <span className="mono">{st.voiceBoost}%</span>
                  </div>
                  <input
                    type="range"
                    className="slider"
                    min={80}
                    max={200}
                    step={5}
                    value={st.voiceBoost}
                    onChange={(e) => patchActiveStyle({ voiceBoost: Number(e.target.value) })}
                  />
                </div>
              </>
            )}
          </div>
        </section>

        {/* Right Live Preview Pane */}
        <aside className="style-preview-pane" aria-label="Live result preview">
          <div className="flex items-center justify-between w-full">
            <span className="font-bold" style={{ fontSize: 12.5 }}>
              {t('style.previewTitle')} <span className="mono subtle">· {effectiveRatio}</span>
            </span>
            <label className="flex items-center gap-2 cursor-pointer muted" style={{ fontSize: 11.5 }}>
              <input
                type="checkbox"
                className="checkbox"
                checked={showFaceBoxes}
                onChange={(e) => setShowFaceBoxes(e.target.checked)}
              />
              <span>{t('style.faceBox')}</span>
            </label>
          </div>

          <div ref={previewFrameRef} className={`preview-device-frame${frameCls}`}>
            {proxyVideoUrl || srcImg ? (
              <>
                {effectiveMode === 'center_blur' && renderSecondaryMedia('preview-video-bg', '50% 50%')}
                {effectiveMode === 'split' ? (
                  <div className="preview-split-stack">
                    {renderSecondaryMedia('preview-split-top', '78% 72%')}
                    {renderPrimaryMedia('preview-split-bottom', '50% 50%')}
                  </div>
                ) : (
                  renderPrimaryMedia(
                    `preview-video-main${isLetterbox ? ' is-letterbox' : ''}${isBlurFg ? ' is-blur-fg' : ''}${effectiveMode === 'original' ? ' is-original' : ''}`,
                    effectiveMode === 'speaker' ? '50% 38%' : '50% 50%'
                  )
                )}
              </>
            ) : (
              <div
                className="flex flex-col items-center justify-end w-full h-full gap-1.5 muted pb-4"
                style={{
                  background: 'radial-gradient(circle at 50% 35%, rgba(120,130,180,0.14), #0c0d11 75%)'
                }}
              >
                <Film size={22} style={{ opacity: 0.45 }} />
                <span className="mono" style={{ fontSize: 10.5, opacity: 0.65 }}>
                  {effectiveRatio} · {effectiveMode}
                </span>
              </div>
            )}

            {effectiveMode === 'pip' && (
              <div className={`preview-pip-box corner-${st.facecamCorner}${showFaceBoxes ? ' is-tracked' : ''}`}>
                {proxyVideoUrl || srcImg ? (
                  renderSecondaryMedia('', '78% 72%')
                ) : (
                  <div className="flex items-center justify-center w-full h-full muted" style={{ fontSize: 9.5 }}>
                    CAM
                  </div>
                )}
                {showFaceBoxes && (
                  <span className="asd-pill" style={{ bottom: 4 }}>
                    {t('style.autoTrackingBadge')}
                  </span>
                )}
              </div>
            )}

            {st.watermarkLogoPath && st.watermarkType === 'image' ? (
              <img
                className={`preview-watermark-img ${wmPosCls}`}
                src={studioApi.toAssetUrl(st.watermarkLogoPath)}
                style={{ opacity: st.watermarkOpacity / 100 }}
                alt=""
              />
            ) : (
              st.watermarkText && (
                <div
                  className={`preview-watermark-pill ${wmPosCls}`}
                  style={{ opacity: st.watermarkOpacity / 100 }}
                >
                  {st.watermarkText}
                </div>
              )
            )}

            {resolvedCredit && (
              <div
                className={`preview-credit-pill ${creditPosCls}`}
                style={{ opacity: st.watermarkOpacity / 100 }}
              >
                {resolvedCredit}
              </div>
            )}

            {activeClip && activeHookStyleId !== 'none' && (
              <div
                className={`preview-hook-banner${draggingHook ? ' is-dragging' : ''}`}
                style={{
                  opacity: hookVisible ? 1 : 0,
                  pointerEvents: hookVisible ? undefined : 'none',
                  left: `${st.hookPosX}%`,
                  top: `${st.hookPosY}%`,
                  transform: `translate(-50%, 0) scale(${st.hookScale / 100})`,
                  transformOrigin: 'top center'
                }}
                onClick={(e) => e.stopPropagation()}
                onPointerDown={(e) => {
                  if (e.pointerType === 'mouse' && e.button !== 0) return;
                  if (!hookVisible || !previewFrameRef.current) return;
                  e.stopPropagation();
                  e.preventDefault();
                  const rect = previewFrameRef.current.getBoundingClientRect();
                  if (rect.width <= 0 || rect.height <= 0) return;
                  const anchorX = rect.left + (st.hookPosX / 100) * rect.width;
                  const anchorY = rect.top + (st.hookPosY / 100) * rect.height;
                  hookDragRef.current = {
                    pointerId: e.pointerId,
                    offsetX: e.clientX - anchorX,
                    offsetY: e.clientY - anchorY
                  };
                  suppressVideoClickRef.current = true;
                  setDraggingHook(true);
                  e.currentTarget.setPointerCapture?.(e.pointerId);
                }}
                onPointerMove={(e) => {
                  const drag = hookDragRef.current;
                  if (!drag || drag.pointerId !== e.pointerId || !previewFrameRef.current) return;
                  const rect = previewFrameRef.current.getBoundingClientRect();
                  if (rect.width <= 0 || rect.height <= 0) return;
                  const rawX = ((e.clientX - drag.offsetX - rect.left) / rect.width) * 100;
                  const rawY = ((e.clientY - drag.offsetY - rect.top) / rect.height) * 100;
                  hookDragPendingRef.current = clampHookPreviewPosition(rawX, rawY);
                  if (hookDragRafRef.current === null) {
                    hookDragRafRef.current = window.requestAnimationFrame(() => {
                      hookDragRafRef.current = null;
                      if (hookDragPendingRef.current) {
                        patchActiveStyle(hookDragPendingRef.current);
                        hookDragPendingRef.current = null;
                      }
                    });
                  }
                }}
                onPointerUp={(e) => finishHookDrag(e.currentTarget, e.pointerId, true)}
                onPointerCancel={(e) => finishHookDrag(e.currentTarget, e.pointerId, false)}
              >
                {renderHookBannerContent(hookBannerText, activeHookStyleId, st.hookAccentColor, false)}
              </div>
            )}

            {showAutoTrackingReticle && (
              <div
                className="asd-reticle"
                style={
                  effectiveMode === 'split'
                    ? { top: '8%', left: '33%' }
                    : { top: '31%', left: '32%' }
                }
              >
                <span className="asd-pill">{t('style.autoTrackingBadge')}</span>
              </div>
            )}

            {activeCaptionView && (
              <div
                className="preview-caption-box"
                style={{
                  top: `${st.captionPosY}%`,
                  transform: 'translateY(-50%)',
                  fontSize: previewCaptionPx,
                  letterSpacing: presetObj.effect === 'editorial' ? '0.06em' : '0.01em'
                }}
              >
                <span
                  style={
                    presetObj.effect === 'minimal'
                      ? {
                          display: 'inline-block',
                          background: 'rgba(14, 16, 22, 0.78)',
                          padding: '4px 10px',
                          borderRadius: 8
                        }
                      : undefined
                  }
                >
                  {activeCaptionView.tokens.map((tk, i) => {
                    const tokenState =
                      i === activeCaptionView.activeWordIdx
                        ? 'active'
                        : presetObj.effect === 'karaoke' && i < activeCaptionView.activeWordIdx
                        ? 'spoken'
                        : tk.isKeyword
                        ? 'keyword'
                        : 'idle';
                    return (
                      <span
                        key={i}
                        className="preview-caption-token"
                        style={getCaptionTokenStyle(presetObj, tokenState, previewFontCss)}
                      >
                        {tk.text}
                      </span>
                    );
                  })}
                  {activeCaptionView.emoji && (
                    <span className="preview-caption-token">{activeCaptionView.emoji}</span>
                  )}
                </span>
              </div>
            )}
          </div>

          {activeClip && (
            <div className="preview-transport">
              <button
                type="button"
                className="btn btn-primary btn-icon-sm"
                aria-label={playing ? t('style.previewPause') : t('style.previewPlay')}
                onClick={togglePlay}
              >
                {playing ? <Pause size={13} /> : <Play size={13} />}
              </button>
              <input
                type="range"
                className="slider flex-1"
                min={clipStart}
                max={clipEnd}
                step={0.05}
                value={Math.max(clipStart, Math.min(clipEnd, currentTime))}
                aria-label="Preview scrub"
                onChange={(e) => seekPreview(Number(e.target.value))}
              />
              <span className="mono subtle" style={{ fontSize: 10.5, whiteSpace: 'nowrap' }}>
                {fmtSec(Math.round(currentTime))} / {fmtSec(Math.round(clipEnd))}
              </span>
              {proxyVideoUrl && (
                <button
                  type="button"
                  className="btn btn-ghost btn-icon-sm"
                  aria-label="Mute preview"
                  onClick={() => setMuted((m) => !m)}
                >
                  {muted ? <VolumeX size={13} /> : <Volume2 size={13} />}
                </button>
              )}
              <span className="badge" style={{ height: 20, fontSize: 9.5, flexShrink: 0 }}>
                {proxyVideoUrl ? t('style.previewProxyReady') : t('style.previewThumbFallback')}
              </span>
            </div>
          )}

          {selectedClips.length > 0 && (
            <div className="clip-strip">
              {selectedClips.map((cl, idx) => (
                <button
                  key={cl.id}
                  type="button"
                  className={`clip-strip-item${activeClip && cl.id === activeClip.id ? ' is-active' : ''}`}
                  onClick={() => setActiveStyleClipId(cl.id)}
                >
                  <span className="mono">#{idx + 1}</span>
                  <span className="truncate" style={{ maxWidth: 110 }}>
                    {cl.title}
                  </span>
                </button>
              ))}
            </div>
          )}
        </aside>
      </div>
    </>
  );
}
