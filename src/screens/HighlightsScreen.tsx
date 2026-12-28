import { useEffect, useMemo, useRef, useState } from 'react';
import * as Popover from '@radix-ui/react-popover';
import {
  ArrowRight,
  Copy,
  Download,
  Film,
  Flame,
  Pause,
  Play,
  Quote,
  RotateCcw,
  RotateCw,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
  Zap
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { WizardHeader } from '@/components/layout/WizardHeader';
import { buildCaptionGroups, getActiveCaptionGroup } from '@/lib/captionEngine';
import { buildTranscriptForHighlight } from '@/lib/defaults';
import { copyOrDownloadExport, type ExportFormat } from '@/lib/exporters';
import { fmtSec } from '@/lib/format';
import { serializeHighlightForSession, studioApi } from '@/services/api';
import { useStudioStore, type StudioState } from '@/store/useStudioStore';
import type { Highlight } from '@/types/domain';

function DockHeatmapSvg({ points }: { points: number[] }) {
  const pathD = useMemo(() => {
    if (points.length < 2) return '';
    const w = 1000;
    const h = 62;
    const stepX = w / (points.length - 1);
    let d = `M 0 ${h}`;
    points.forEach((v, i) => {
      const x = (i * stepX).toFixed(1);
      const y = (h - (v / 100) * (h - 14) - 2).toFixed(1);
      d += ` L ${x} ${y}`;
    });
    return `${d} L ${w} ${h} Z`;
  }, [points]);

  if (!pathD) return null;

  return (
    <svg viewBox="0 0 1000 62" preserveAspectRatio="none" style={{ width: '100%', height: '100%', display: 'block' }}>
      <path d={pathD} fill="var(--accent-text)" fillOpacity="0.22" />
    </svg>
  );
}

export function HighlightsScreen() {
  const { t } = useTranslation();
  const highlights = useStudioStore((s) => s.highlights);
  const activeId = useStudioStore((s) => s.activeHighlightId);
  const f = useStudioStore((s) => s.hlFilter);
  const metadata = useStudioStore((s) => s.create.metadata);
  const sourceUrl = useStudioStore((s) => s.create.url);
  const session = useStudioStore((s) => s.session);
  const styleGlobal = useStudioStore((s) => s.styleGlobal);
  const styleOverrides = useStudioStore((s) => s.styleOverrides);
  const padBefore = useStudioStore((s) => s.clipPaddingBefore);
  const padAfter = useStudioStore((s) => s.clipPaddingAfter);

  const patchHlFilter = useStudioStore((s) => s.patchHlFilter);
  const patchSession = useStudioStore((s) => s.patchSession);
  const setActiveHighlightId = useStudioStore((s) => s.setActiveHighlightId);
  const toggleHighlightSelected = useStudioStore((s) => s.toggleHighlightSelected);
  const setAllHighlightsSelected = useStudioStore((s) => s.setAllHighlightsSelected);
  const nudgeHighlightTime = useStudioStore((s) => s.nudgeHighlightTime);
  const setHighlightTime = useStudioStore((s) => s.setHighlightTime);
  const applyTrimmerPreset = useStudioStore((s) => s.applyTrimmerPreset);
  const updateHighlightField = useStudioStore((s) => s.updateHighlightField);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const videoRef = useRef<HTMLVideoElement>(null);
  const inFlightProxyDirRef = useRef<string | null>(null);
  const initialSeekKeyRef = useRef<string>('');
  const autoSaveSessionDirRef = useRef<string>('');
  const lastSavedHighlightsSigRef = useRef<string>('');
  const pendingSaveRef = useRef<{ sessionDir: string; highlights: Highlight[] } | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [muted, setMuted] = useState(false);

  // 400ms debounced auto-save for highlight trims/edits in desktop mode
  // Skips initial mount hydration and session switches until the user actually edits highlights.
  useEffect(() => {
    if (!studioApi.isTauriRuntime()) return;
    const targetDir = session.dir.trim();
    if (!targetDir || highlights.length === 0) {
      const pending = pendingSaveRef.current;
      if (pending && pending.sessionDir !== targetDir) {
        pendingSaveRef.current = null;
        void studioApi.saveSessionHighlights(pending.sessionDir, pending.highlights).catch(() => {});
      }
      autoSaveSessionDirRef.current = targetDir;
      lastSavedHighlightsSigRef.current = '';
      pendingSaveRef.current = null;
      return;
    }

    const sig = JSON.stringify(highlights.map(serializeHighlightForSession));
    if (autoSaveSessionDirRef.current !== targetDir) {
      const pending = pendingSaveRef.current;
      if (pending && pending.sessionDir !== targetDir) {
        pendingSaveRef.current = null;
        void studioApi.saveSessionHighlights(pending.sessionDir, pending.highlights).catch(() => {});
      }
      autoSaveSessionDirRef.current = targetDir;
      lastSavedHighlightsSigRef.current = sig;
      pendingSaveRef.current = null;
      return;
    }

    if (sig === lastSavedHighlightsSigRef.current) {
      pendingSaveRef.current = null;
      return;
    }

    pendingSaveRef.current = { sessionDir: targetDir, highlights };
    const timer = window.setTimeout(() => {
      pendingSaveRef.current = null;
      lastSavedHighlightsSigRef.current = sig;
      void studioApi.saveSessionHighlights(targetDir, highlights).catch(() => {
        if (autoSaveSessionDirRef.current === targetDir && lastSavedHighlightsSigRef.current === sig) {
          lastSavedHighlightsSigRef.current = '';
        }
      });
    }, 400);

    return () => {
      window.clearTimeout(timer);
    };
  }, [session.dir, highlights]);

  // Flush pending dirty highlight save if user navigates away before the 400ms debounce fires
  useEffect(() => {
    return () => {
      const pending = pendingSaveRef.current;
      pendingSaveRef.current = null;
      if (pending && studioApi.isTauriRuntime()) {
        void studioApi.saveSessionHighlights(pending.sessionDir, pending.highlights).catch(() => {});
      }
    };
  }, []);

  // Auto-download lightweight 480p proxy video in desktop mode for real playable preview
  useEffect(() => {
    if (!studioApi.isTauriRuntime()) return;
    const targetDir = session.dir;
    if (!targetDir || session.proxyPath || useStudioStore.getState().session.proxyLoading) return;
    const url = metadata?.url || sourceUrl;
    if (!url) return;
    if (inFlightProxyDirRef.current === targetDir) return;

    inFlightProxyDirRef.current = targetDir;
    patchSession({ proxyLoading: true, proxyProgress: 5, proxyMessage: t('highlights.proxyLoading') });
    studioApi
      .downloadProxy(targetDir, url, metadata?.durationSec ?? 0)
      .then((res) => {
        if (useStudioStore.getState().session.dir !== targetDir) return;
        patchSession({
          proxyPath: res.proxyPath,
          thumbs: res.thumbs,
          proxyLoading: false,
          proxyProgress: 100,
          proxyMessage: ''
        });
      })
      .catch((err) => {
        if (useStudioStore.getState().session.dir !== targetDir) return;
        patchSession({ proxyLoading: false, proxyProgress: 0, proxyMessage: '' });
        pushToast(String(err), 'danger');
      })
      .finally(() => {
        if (inFlightProxyDirRef.current === targetDir) {
          inFlightProxyDirRef.current = null;
        }
      });
  }, [session.dir, session.proxyPath, metadata?.url, metadata?.durationSec, sourceUrl, patchSession, pushToast, t]);

  const filtered = useMemo(() => {
    const q = f.query.trim().toLowerCase();
    const list = highlights.filter((h) => {
      if (f.score === 'high' && h.virality_score < 8) return false;
      if (f.score === 'low' && h.virality_score >= 8) return false;
      if (f.score === 'marked' && !h.selected) return false;
      if (
        q &&
        !h.title.toLowerCase().includes(q) &&
        !h.hook_text.toLowerCase().includes(q) &&
        !h.description.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
    if (f.sort === 'score') return [...list].sort((a, b) => b.virality_score - a.virality_score);
    if (f.sort === 'time') return [...list].sort((a, b) => a.startSec - b.startSec);
    return [...list].sort((a, b) => b.endSec - b.startSec - (a.endSec - a.startSec));
  }, [highlights, f.query, f.score, f.sort]);

  const active = highlights.find((h) => h.id === activeId) ?? highlights[0] ?? null;
  const activeStyle = (active && styleOverrides[active.id]) ?? styleGlobal;

  const captionGroups = useMemo(() => {
    if (!session.words || session.words.length === 0) return [];
    return buildCaptionGroups(session.words, {
      wordsPerLine: activeStyle.oneLineStrict ? 3 : 4,
      maxCharsPerLine: activeStyle.oneLineStrict ? 24 : 34,
      syncOffset: activeStyle.syncOffset
    });
  }, [session.words, activeStyle.oneLineStrict, activeStyle.syncOffset]);

  // 60fps word-sync loop while proxy video is playing
  useEffect(() => {
    if (!f.playing) return;
    let rafId = 0;
    const tick = () => {
      const v = videoRef.current;
      if (v && !v.paused && !v.ended) {
        setCurrentTime(v.currentTime);
        if (active && v.currentTime >= active.endSec) {
          v.pause();
          patchHlFilter({ playing: false });
          return;
        }
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [f.playing, active?.id, active?.endSec, patchHlFilter]);

  useEffect(() => {
    return () => {
      useStudioStore.getState().patchHlFilter({ playing: false });
    };
  }, []);

  // Seek proxy video cleanly whenever the active clip or its start bound changes
  useEffect(() => {
    const v = videoRef.current;
    if (!v || !active) return;
    if (v.readyState >= 1) {
      v.currentTime = active.startSec;
      setCurrentTime(active.startSec);
      initialSeekKeyRef.current = `${session.proxyPath}::${active.id}`;
    }
  }, [active?.id, active?.startSec, session.proxyPath]);

  const transcriptLines = useMemo(() => {
    if (!active) return [];
    if (session.segments.length > 0) {
      const ctxStart = Math.max(0, active.startSec - 45);
      const ctxEnd = active.endSec + 45;
      return session.segments
        .filter((seg) => seg.endSec >= ctxStart && seg.startSec <= ctxEnd)
        .map((seg) => ({
          ...seg,
          zone:
            seg.endSec < active.startSec
              ? ('intro' as const)
              : seg.startSec > active.endSec
              ? ('outro' as const)
              : ('ai' as const)
        }));
    }
    return buildTranscriptForHighlight(active);
  }, [active, session.segments]);

  const highlightIndexById = useMemo(() => {
    const map = new Map<string, number>();
    highlights.forEach((h, idx) => map.set(h.id, idx));
    return map;
  }, [highlights]);

  const filmstripThumbs = useMemo(
    () => session.thumbs.map((p) => studioApi.toAssetUrl(p)),
    [session.thumbs]
  );

  if (!active) {
    return (
      <>
        <WizardHeader activeStep="highlights" backRoute="create" backLabel={t('stepper.step1')} />
        <div className="page-scroll">
          <div className="page-container-narrow">
            <div className="state-box">
              <div className="state-icon">
                <Film size={22} />
              </div>
              <strong>{t('highlights.emptyTitle')}</strong>
              <span className="muted" style={{ fontSize: 12.5, maxWidth: 420 }}>
                {t('highlights.emptyDesc')}
              </span>
              <button type="button" className="btn btn-primary btn-sm btn-pill" onClick={() => navigate('create')}>
                {t('stepper.step1')}
              </button>
            </div>
          </div>
        </div>
      </>
    );
  }

  const activeIdx = highlightIndexById.get(active.id) ?? 0;
  const selCount = highlights.filter((h) => h.selected).length;
  const durSec = active.endSec - active.startSec;
  const srcImg = metadata?.thumbnail || '';
  const proxyVideoUrl = session.proxyPath ? studioApi.toAssetUrl(session.proxyPath) : '';

  const seekVideoTo = (sec: number) => {
    setCurrentTime(sec);
    if (videoRef.current) {
      videoRef.current.currentTime = Math.max(0, sec);
    }
  };

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v || !proxyVideoUrl) {
      patchHlFilter({ playing: !f.playing });
      return;
    }
    if (v.paused) {
      if (v.currentTime < active.startSec || v.currentTime >= active.endSec) {
        v.currentTime = active.startSec;
      }
      void v.play();
      patchHlFilter({ playing: true });
    } else {
      v.pause();
      patchHlFilter({ playing: false });
    }
  };

  const handleExport = async (fmt: ExportFormat) => {
    const targetList = highlights.filter((h) => h.selected);
    await copyOrDownloadExport(fmt, targetList.length ? targetList : [active]);
    pushToast(t('highlights.exportToast', { fmt: fmt.toUpperCase() }), 'success');
  };

  const trimmerPresets: { id: StudioState['hlFilter']['trimmerPreset']; label: string }[] = [
    { id: 'original', label: t('highlights.origPreset') },
    { id: '15s', label: '±15s' },
    { id: '30s', label: '±30s' },
    { id: '60s', label: '±1m' },
    { id: '120s', label: '±2m' }
  ];

  const activeCaptionMatch =
    captionGroups.length > 0 ? getActiveCaptionGroup(captionGroups, currentTime) : null;

  let fallbackSubtitleText = '';
  if (captionGroups.length === 0 && session.segments.length > 0) {
    for (let i = session.segments.length - 1; i >= 0; i--) {
      const seg = session.segments[i];
      if (currentTime >= seg.startSec && currentTime <= seg.endSec) {
        fallbackSubtitleText = seg.text;
        break;
      }
    }
  }

  const rightSlot = (
    <>
      <Popover.Root>
        <Popover.Trigger asChild>
          <button type="button" className="btn btn-secondary btn-sm btn-pill">
            <Copy size={14} />
            {t('highlights.exportBtn')}
          </button>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content sideOffset={8} align="end" className="popover-panel" style={{ width: 240 }}>
            <button type="button" className="menu-item" onClick={() => void handleExport('ts')}>
              <span>{t('highlights.copyOnlyTs')}</span>
              <span className="mono subtle">{fmtSec(active.startSec)}</span>
            </button>
            <button type="button" className="menu-item" onClick={() => void handleExport('title')}>
              {t('highlights.copyWithTitle')}
            </button>
            <button type="button" className="menu-item" onClick={() => void handleExport('chapters')}>
              {t('highlights.copyChapters')}
            </button>
            <div style={{ height: 1, background: 'var(--border)', margin: '4px 0' }} />
            <button type="button" className="menu-item" onClick={() => void handleExport('json')}>
              {t('highlights.dlJson')}
            </button>
            <button type="button" className="menu-item" onClick={() => void handleExport('srt')}>
              {t('highlights.dlSrt')}
            </button>
            <button type="button" className="menu-item" onClick={() => void handleExport('md')}>
              {t('highlights.copyMd')}
            </button>
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>

      <button
        type="button"
        className="btn btn-primary btn-sm btn-pill"
        disabled={selCount === 0}
        onClick={() => navigate('style')}
      >
        <Film size={14} />
        <span>
          {t('stepper.toStyle')} ({selCount})
        </span>
        <ArrowRight size={14} />
      </button>
    </>
  );

  return (
    <>
      <WizardHeader
        activeStep="highlights"
        backRoute="create"
        backLabel={t('stepper.step1')}
        rightSlot={rightSlot}
      />

      <div className="editor-shell">
        <div className="editor-middle-3col">
          {/* Left Rail: AI Highlights */}
          <aside className="editor-rail" aria-label="AI Highlights">
            <div className="editor-rail-head">
              <div className="flex items-center justify-between gap-2">
                <span className="font-bold" style={{ fontSize: 13 }}>
                  AI Highlights <span className="subtle">· {filtered.length}</span>
                </span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    style={{ height: 24, padding: '0 6px', fontSize: 11 }}
                    onClick={() => setAllHighlightsSelected(true)}
                  >
                    {t('highlights.markAll')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    style={{ height: 24, padding: '0 6px', fontSize: 11 }}
                    onClick={() => setAllHighlightsSelected(false)}
                  >
                    {t('highlights.unmarkAll')}
                  </button>
                </div>
              </div>

              <input
                type="search"
                className="input input-sm"
                value={f.query}
                onChange={(e) => patchHlFilter({ query: e.target.value })}
                placeholder={t('highlights.searchPh')}
              />

              <div className="flex gap-2">
                <select
                  className="select select-sm"
                  value={f.score}
                  onChange={(e) =>
                    patchHlFilter({ score: e.target.value as StudioState['hlFilter']['score'] })
                  }
                >
                  <option value="all">{t('highlights.filterAll')}</option>
                  <option value="high">{t('highlights.filterHigh')}</option>
                  <option value="low">{t('highlights.filterLow')}</option>
                  <option value="marked">{t('highlights.filterMarked')}</option>
                </select>
                <select
                  className="select select-sm"
                  value={f.sort}
                  onChange={(e) =>
                    patchHlFilter({ sort: e.target.value as StudioState['hlFilter']['sort'] })
                  }
                >
                  <option value="score">{t('highlights.sortScore')}</option>
                  <option value="time">{t('highlights.sortTime')}</option>
                  <option value="dur">{t('highlights.sortDur')}</option>
                </select>
              </div>
            </div>

            <div className="editor-rail-scroll">
              {filtered.length === 0 ? (
                <div className="p-4 text-center muted text-xs">{t('highlights.emptyFilter')}</div>
              ) : (
                filtered.map((h) => {
                  const num = (highlightIndexById.get(h.id) ?? 0) + 1;
                  const scoreCls =
                    h.virality_score >= 8 ? 'score-high' : h.virality_score >= 5 ? 'score-mid' : 'score-low';
                  return (
                    <div
                      key={h.id}
                      className={`hl-row${h.id === active.id ? ' is-active' : ''}`}
                      onClick={() => setActiveHighlightId(h.id)}
                    >
                      <input
                        type="checkbox"
                        className="checkbox mt-0.5"
                        checked={h.selected}
                        onClick={(e) => e.stopPropagation()}
                        onChange={() => toggleHighlightSelected(h.id)}
                        aria-label={`Select ${h.title}`}
                      />
                      <div className="flex-1 min-w-0">
                        <div className="font-semibold" style={{ fontSize: 13, lineHeight: 1.35 }}>
                          <span className="subtle mono">#{num}</span> {h.title}
                        </div>
                        <div className="flex items-center gap-3 mt-1">
                          <span className={`score-inline ${scoreCls}`}>
                            {h.virality_score >= 8 ? <Flame size={13} /> : <Zap size={13} />}
                            {h.virality_score}
                          </span>
                          <span className="mono subtle" style={{ fontSize: 11.5 }}>
                            {Math.round(h.endSec - h.startSec)}s
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </aside>

          {/* Center Cinema 16:9 Stage — Real Playable 480p Proxy <video> */}
          <section className="cinema-stage" aria-label="Video player">
            {proxyVideoUrl ? (
              <video
                key={proxyVideoUrl}
                ref={videoRef}
                src={proxyVideoUrl}
                muted={muted}
                playsInline
                preload="auto"
                style={{ width: '100%', height: '100%', objectFit: 'contain', background: '#000' }}
                onClick={togglePlay}
                onLoadedMetadata={(e) => {
                  const v = e.currentTarget;
                  const seekKey = `${session.proxyPath}::${active.id}`;
                  if (initialSeekKeyRef.current !== seekKey) {
                    v.currentTime = active.startSec;
                    setCurrentTime(active.startSec);
                    initialSeekKeyRef.current = seekKey;
                  }
                }}
                onCanPlay={(e) => {
                  const v = e.currentTarget;
                  const seekKey = `${session.proxyPath}::${active.id}`;
                  if (initialSeekKeyRef.current !== seekKey) {
                    v.currentTime = active.startSec;
                    setCurrentTime(active.startSec);
                    initialSeekKeyRef.current = seekKey;
                  }
                }}
                onTimeUpdate={(e) => {
                  const v = e.currentTarget;
                  if (!f.playing) {
                    setCurrentTime(v.currentTime);
                  }
                  if (v.currentTime >= active.endSec && !v.paused) {
                    v.pause();
                    patchHlFilter({ playing: false });
                  }
                }}
                onPlay={() => patchHlFilter({ playing: true })}
                onPause={() => patchHlFilter({ playing: false })}
                onEnded={() => patchHlFilter({ playing: false })}
              />
            ) : srcImg ? (
              <img src={srcImg} alt="Active clip video preview" />
            ) : (
              <div className="flex flex-col items-center justify-center w-full h-full gap-2 muted">
                <Film size={32} />
                <span className="mono" style={{ fontSize: 12 }}>
                  {fmtSec(active.startSec)} – {fmtSec(active.endSec)}
                </span>
              </div>
            )}

            {session.proxyLoading && (
              <div
                className="badge badge-accent"
                style={{ position: 'absolute', top: 12, left: 12, zIndex: 4 }}
              >
                <Download size={12} />
                <span>
                  {session.proxyMessage || t('highlights.proxyLoading')} ({session.proxyProgress}%)
                </span>
              </div>
            )}

            {activeCaptionMatch ? (
              <div className="cinema-subtitle-bar" aria-live="off">
                {activeCaptionMatch.group.words.map((w, idx) => (
                  <span
                    key={`${w.start}_${idx}`}
                    className={idx === activeCaptionMatch.activeWordIdx ? 'cinema-word-active' : undefined}
                  >
                    {idx > 0 ? ' ' : ''}
                    {w.word}
                  </span>
                ))}
              </div>
            ) : fallbackSubtitleText ? (
              <div className="cinema-subtitle-bar">{fallbackSubtitleText}</div>
            ) : null}
          </section>

          {/* Right Detail & Transcript Inspector */}
          <aside className="editor-rail" aria-label="Clip detail and transcript">
            <div className="tabs" style={{ padding: '0 12px' }}>
              <button
                type="button"
                className={`tab-btn${f.rightTab === 'detail' ? ' is-active' : ''}`}
                onClick={() => patchHlFilter({ rightTab: 'detail' })}
              >
                {t('highlights.tabDetail')}
              </button>
              <button
                type="button"
                className={`tab-btn${f.rightTab === 'transcript' ? ' is-active' : ''}`}
                onClick={() => patchHlFilter({ rightTab: 'transcript' })}
              >
                {t('highlights.tabTranscript')}
              </button>
            </div>

            <div className="editor-rail-scroll" style={{ padding: 14, gap: 14 }}>
              {f.rightTab === 'detail' ? (
                <>
                  <div className="flex items-start justify-between gap-2">
                    <div className="font-bold" style={{ fontSize: 14.5, lineHeight: 1.35 }}>
                      <span className="subtle mono">#{activeIdx + 1}</span> {active.title}
                    </div>
                    <span className="score-inline score-high shrink-0">
                      <Flame size={13} />
                      {active.virality_score}/10
                    </span>
                  </div>

                  {active.hook_text && (
                    <div className="flex items-start gap-2" style={{ fontSize: 13, lineHeight: 1.45 }}>
                      <span className="subtle mt-0.5">
                        <Quote size={14} />
                      </span>
                      <span>{active.hook_text}</span>
                    </div>
                  )}

                  <div className="trim-micro-box">
                    <div className="trim-micro-row">
                      <span className="muted">Start</span>
                      <span className="mono font-bold">{fmtSec(active.startSec)}</span>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          className="trim-nudge-btn"
                          onClick={() => nudgeHighlightTime(active.id, 'startSec', -5)}
                        >
                          -5s
                        </button>
                        <button
                          type="button"
                          className="trim-nudge-btn"
                          onClick={() => nudgeHighlightTime(active.id, 'startSec', 5)}
                        >
                          +5s
                        </button>
                      </div>
                    </div>
                    <div className="trim-micro-row">
                      <span className="muted">End</span>
                      <span className="mono font-bold">{fmtSec(active.endSec)}</span>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          className="trim-nudge-btn"
                          onClick={() => nudgeHighlightTime(active.id, 'endSec', -5)}
                        >
                          -5s
                        </button>
                        <button
                          type="button"
                          className="trim-nudge-btn"
                          onClick={() => nudgeHighlightTime(active.id, 'endSec', 5)}
                        >
                          +5s
                        </button>
                      </div>
                    </div>
                    <div
                      className="subtle"
                      style={{ fontSize: 11, paddingTop: 4, borderTop: '1px solid var(--border-subtle)' }}
                    >
                      {t('highlights.renderPaddingNote', { before: padBefore, after: padAfter })}
                    </div>
                  </div>

                  <div className="field">
                    <label className="field-label" htmlFor="hl-edit-title">
                      {t('highlights.fieldTitle')}
                    </label>
                    <input
                      id="hl-edit-title"
                      className="input input-sm"
                      value={active.title}
                      onChange={(e) => updateHighlightField(active.id, 'title', e.target.value)}
                    />
                  </div>

                  <div className="field">
                    <label className="field-label" htmlFor="hl-edit-desc">
                      {t('highlights.fieldDesc')}
                    </label>
                    <textarea
                      id="hl-edit-desc"
                      className="textarea"
                      style={{ minHeight: 66, fontSize: 12.5 }}
                      value={active.description}
                      onChange={(e) => updateHighlightField(active.id, 'description', e.target.value)}
                    />
                  </div>
                </>
              ) : (
                transcriptLines.map((line) => {
                  const isAi = line.zone === 'ai';
                  return (
                    <div
                      key={line.id}
                      className={`transcript-line${isAi ? ' is-in-ai' : ''} cursor-pointer`}
                      onClick={() => seekVideoTo(line.startSec)}
                    >
                      <div className="flex items-center justify-between">
                        <span className="mono muted" style={{ fontSize: 11 }}>
                          {line.time}
                        </span>
                        <span
                          className={`badge${isAi ? ' badge-accent' : ''}`}
                          style={{ height: 18, fontSize: 10 }}
                        >
                          {isAi ? t('highlights.aiPickBadge') : t('highlights.ctxBadge')}
                        </span>
                      </div>
                      <div style={{ fontSize: 12.5, lineHeight: 1.45 }}>{line.text}</div>
                      <div className="flex gap-2" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm btn-pill"
                          style={{ height: 24, fontSize: 11 }}
                          onClick={() => {
                            setHighlightTime(active.id, 'startSec', line.startSec);
                            seekVideoTo(line.startSec);
                            pushToast(t('highlights.startSetToast', { time: fmtSec(line.startSec) }), 'info');
                          }}
                        >
                          {t('highlights.setStart')}
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm btn-pill"
                          style={{ height: 24, fontSize: 11 }}
                          onClick={() => {
                            setHighlightTime(active.id, 'endSec', line.endSec);
                            pushToast(t('highlights.endSetToast', { time: fmtSec(line.endSec) }), 'info');
                          }}
                        >
                          {t('highlights.setEnd')}
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </aside>
        </div>

        {/* Full-Width Bottom Transport + Heatmap + Filmstrip Dock */}
        <section className="timeline-dock" aria-label="Transport and timeline">
          <div className="transport-row">
            <div className="mono" style={{ fontSize: 12 }}>
              <strong style={{ color: 'var(--text)' }}>
                {fmtSec(Math.round(currentTime || active.startSec))}
              </strong>
              <span className="subtle">
                {' '}
                · {fmtSec(active.startSec)} – {fmtSec(active.endSec)} ({durSec.toFixed(1)}s)
              </span>
            </div>

            <div className="flex items-center gap-1">
              <button
                type="button"
                className="btn btn-ghost btn-icon-sm"
                aria-label="Previous clip"
                onClick={() => activeIdx > 0 && setActiveHighlightId(highlights[activeIdx - 1].id)}
              >
                <SkipBack size={15} />
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-icon-sm"
                aria-label="-5s"
                onClick={() => seekVideoTo(Math.max(active.startSec, (currentTime || active.startSec) - 5))}
              >
                <RotateCcw size={15} />
              </button>
              <button
                type="button"
                className="transport-play-btn"
                aria-label="Play / Pause"
                onClick={togglePlay}
              >
                {f.playing ? <Pause size={16} /> : <Play size={16} />}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-icon-sm"
                aria-label="+5s"
                onClick={() => seekVideoTo(Math.min(active.endSec, (currentTime || active.startSec) + 5))}
              >
                <RotateCw size={15} />
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-icon-sm"
                aria-label="Next clip"
                onClick={() =>
                  activeIdx < highlights.length - 1 && setActiveHighlightId(highlights[activeIdx + 1].id)
                }
              >
                <SkipForward size={15} />
              </button>
            </div>

            <div className="flex items-center justify-end gap-2">
              <div className="chip-row" style={{ gap: 4 }}>
                {trimmerPresets.map((pr) => (
                  <button
                    key={pr.id}
                    type="button"
                    className={`chip${f.trimmerPreset === pr.id ? ' is-active' : ''}`}
                    style={{ height: 24, padding: '0 8px', fontSize: 11 }}
                    onClick={() => applyTrimmerPreset(active.id, pr.id)}
                  >
                    {pr.label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-icon-sm"
                aria-label="Volume"
                onClick={() => setMuted((m) => !m)}
              >
                {muted ? <VolumeX size={15} /> : <Volume2 size={15} />}
              </button>
            </div>
          </div>

          <div
            className="dock-timeline-track cursor-pointer"
            onClick={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
              seekVideoTo(active.startSec + ratio * durSec);
            }}
          >
            <div className="dock-heatmap-layer">
              <DockHeatmapSvg points={metadata?.heatmap ?? []} />
            </div>
            <div className="dock-context-zone">{t('highlights.introCtx')} (-{padBefore}s)</div>
            <div className="dock-active-bracket">
              {Array.from({ length: 8 }).map((_, i) => {
                const bgUrl = filmstripThumbs[i % Math.max(1, filmstripThumbs.length)] || srcImg;
                return (
                  <div key={i} className="dock-film-cell" style={{ overflow: 'hidden' }}>
                    {bgUrl && (
                      <img
                        src={bgUrl}
                        alt=""
                        loading="lazy"
                        decoding="async"
                        style={{
                          width: '100%',
                          height: '100%',
                          objectFit: 'cover',
                          display: 'block',
                          pointerEvents: 'none'
                        }}
                      />
                    )}
                  </div>
                );
              })}
              <div className="dock-handle is-left" title="Clip start" />
              <div className="dock-handle is-right" title="Clip end" />
            </div>
            <div className="dock-context-zone">{t('highlights.outroCtx')} (+{padAfter}s)</div>
          </div>
        </section>
      </div>
    </>
  );
}
