import { useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  ChevronRight,
  Film,
  HardDrive,
  Link2,
  Loader2,
  Minus,
  Play,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Subtitles,
  Upload,
  Youtube
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { BrandMark } from '@/components/brand/BrandMark';
import {
  OUTPUT_LANGUAGE_CODES,
  formatOutputLanguageLabel,
  groupSubtitleTracks
} from '@/lib/defaults';
import { fmtSec } from '@/lib/format';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { DurationPreset, OutputLang, SourceTab, TranscriptSource } from '@/types/domain';

function MiniHeatmapWave({ points }: { points: number[] }) {
  const pathD = useMemo(() => {
    if (points.length < 2) return '';
    const w = 480;
    const h = 24;
    const stepX = w / (points.length - 1);
    let d = `M 0 ${h}`;
    points.forEach((v, i) => {
      const x = (i * stepX).toFixed(1);
      const y = (h - (v / 100) * (h - 3) - 1).toFixed(1);
      d += ` L ${x} ${y}`;
    });
    return `${d} L ${w} ${h} Z`;
  }, [points]);

  if (!pathD) return null;

  return (
    <svg
      viewBox="0 0 480 24"
      preserveAspectRatio="none"
      style={{ width: '100%', height: 24, display: 'block', marginTop: 8 }}
      aria-hidden="true"
    >
      <path d={pathD} fill="var(--accent-text)" fillOpacity="0.24" />
    </svg>
  );
}

export function CreateScreen() {
  const { t } = useTranslation();
  const lang = useStudioStore((s) => s.lang);
  const c = useStudioStore((s) => s.create);
  const onboarding = useStudioStore((s) => s.onboarding);
  const engines = useStudioStore((s) => s.runtime.engines);
  const fallbackChain = useStudioStore((s) => s.settingsUi.fallbackChain);
  const customPrompt = useStudioStore((s) => s.settingsPromptOverride);
  const projects = useStudioStore((s) => s.projects);
  const patchCreate = useStudioStore((s) => s.patchCreate);
  const patchOnboarding = useStudioStore((s) => s.patchOnboarding);
  const startAnalyzing = useStudioStore((s) => s.startAnalyzing);
  const setHighlightsResult = useStudioStore((s) => s.setHighlightsResult);
  const addProject = useStudioStore((s) => s.addProject);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);
  const fileRef = useRef<HTMLInputElement>(null);
  const srtFileRef = useRef<HTMLInputElement>(null);
  const [loadingMeta, setLoadingMeta] = useState(false);
  const [fetchingModels, setFetchingModels] = useState(false);
  const [openingSessionId, setOpeningSessionId] = useState<string | null>(null);

  const meta = c.metadata;
  const whisperReady = useMemo(
    () =>
      engines.some((e) => e.name === 'whisper_cli' && e.available) &&
      engines.some((e) => e.name === 'whisper_model' && e.available),
    [engines]
  );
  const groupedSubtitles = useMemo(
    () => groupSubtitleTracks(meta?.subtitleTracks ?? []),
    [meta?.subtitleTracks]
  );

  const sourceTabs: { id: SourceTab; label: string; icon: typeof Youtube }[] = [
    { id: 'youtube', label: t('create.sourceTabs.youtube'), icon: Youtube },
    { id: 'twitch', label: t('create.sourceTabs.twitch'), icon: Play },
    { id: 'gdrive', label: t('create.sourceTabs.gdrive'), icon: HardDrive },
    { id: 'local', label: t('create.sourceTabs.local'), icon: Upload }
  ];

  const urlPh =
    c.sourceTab === 'twitch'
      ? t('create.twitchPlaceholder')
      : c.sourceTab === 'gdrive'
      ? t('create.gdrivePlaceholder')
      : t('create.urlPlaceholder');

  const handleFetchModels = async () => {
    setFetchingModels(true);
    try {
      const list = await studioApi.fetchAiModels({
        apiKey: onboarding.apiKey || undefined,
        baseUrl: onboarding.baseUrl
      });
      const chosen = onboarding.model || list[0] || '';
      patchOnboarding({
        availableModels: list,
        model: chosen
      });
      if (!c.aiModel && list.length > 0) {
        patchCreate({ aiModel: list[0] });
      }
      void studioApi.dbSetSetting('ai_models_list', JSON.stringify(list));
      void studioApi.dbSetSetting('ai_model', c.aiModel || chosen);
      pushToast(t('create.modelsLoaded', { n: list.length }), 'success');
    } catch (err) {
      pushToast(String(err), 'danger');
    } finally {
      setFetchingModels(false);
    }
  };

  const handleFetchMetadata = async (targetUrl?: string) => {
    const u = (targetUrl ?? c.url).trim();
    if (!u) return;
    if (!studioApi.isTauriRuntime()) {
      pushToast(t('common.desktopRequired'), 'info');
      return;
    }
    setLoadingMeta(true);
    try {
      const m = await studioApi.fetchVideoMetadata(u);
      if (m) {
        patchCreate({
          metadata: m,
          selectedSubtitleLang: m.origCaptionCode || m.subtitleTracks[0]?.code || ''
        });
        pushToast(t('create.metaLoaded'), 'success');
      }
    } catch (err) {
      pushToast(String(err), 'danger');
    } finally {
      setLoadingMeta(false);
    }
  };

  const handleOpenRecentSession = async (sessionDir?: string, projectId?: string) => {
    if (!sessionDir || !studioApi.isTauriRuntime()) {
      navigate('highlights');
      return;
    }
    if (openingSessionId) return;
    setOpeningSessionId(projectId || sessionDir);
    try {
      const loaded = await studioApi.loadSession(sessionDir);
      const isLocal = loaded.metadata.source === 'local';
      patchCreate({
        sourceTab: isLocal ? 'local' : 'youtube',
        url: loaded.metadata.url,
        localFileName: isLocal ? loaded.metadata.url : '',
        metadata: loaded.metadata
      });
      setHighlightsResult(loaded.highlights, loaded.metadata, {
        id: loaded.sessionId,
        dir: loaded.sessionDir,
        segments: loaded.segments,
        words: loaded.words,
        proxyPath: loaded.proxyPath,
        thumbs: loaded.thumbs
      });
      navigate('highlights');
    } catch (err) {
      pushToast(String(err), 'danger');
    } finally {
      setOpeningSessionId(null);
    }
  };

  const handleAnalyze = async () => {
    const target = c.sourceTab === 'local' ? c.localFileName.trim() : c.url.trim();
    if (!target) {
      pushToast(t('create.errNoSource'), 'danger');
      return;
    }
    if (c.sourceTab !== 'local' && !/^https?:\/\//i.test(target) && !/^[A-Za-z0-9_-]{11}$/.test(target)) {
      pushToast('Please enter a valid http:// or https:// video URL.', 'danger');
      return;
    }
    const chosenModel = (c.aiModel || onboarding.model).trim();
    if (!chosenModel) {
      pushToast(t('create.errNoModel'), 'danger');
      return;
    }
    if (!studioApi.isTauriRuntime()) {
      pushToast(t('common.desktopRequired'), 'info');
      return;
    }
    startAnalyzing();
    try {
      const subLang =
        c.selectedSubtitleLang ||
        meta?.origCaptionCode ||
        meta?.subtitleTracks?.[0]?.code ||
        '';
      const outLang = c.outputLang === 'auto' ? (subLang || 'auto') : c.outputLang;

      const res = await studioApi.analyzeHighlights({
        url: target,
        apiKey: onboarding.apiKey || null,
        baseUrl: onboarding.baseUrl,
        model: chosenModel,
        fallbackModels: fallbackChain,
        numClips: c.clipCountMode === 'auto' ? 0 : c.clipCount,
        outputLanguage: outLang,
        subtitleLang: subLang || undefined,
        transcriptSource: c.transcriptSource,
        durationPreset: c.durationPreset,
        userDirection: c.direction.trim() || null,
        customTemplate: customPrompt.trim() || null,
        localSrtPath: c.transcriptSource === 'upload' && c.suppliedSrtPath ? c.suppliedSrtPath : null,
        rangeStart: c.rangeMode === 'custom' && c.rangeStart.trim() ? c.rangeStart.trim() : null,
        rangeEnd: c.rangeMode === 'custom' && c.rangeEnd.trim() ? c.rangeEnd.trim() : null
      });

      // Respect user cancellation if they navigated away from AnalyzingScreen while sidecar ran
      if (useStudioStore.getState().route !== 'analyzing') {
        return;
      }

      setHighlightsResult(res.highlights, res.metadata, {
        id: res.sessionId,
        dir: res.sessionDir,
        segments: res.segments,
        words: res.words,
        proxyPath: '',
        thumbs: []
      });

      const durStr = fmtSec(Math.round(res.metadata.durationSec));
      const createdAt = new Date().toISOString().slice(0, 10);
      addProject({
        id: res.sessionId || `p_${Date.now()}`,
        sessionDir: res.sessionDir,
        sourceUrl: target,
        title: res.metadata.title,
        channel: res.metadata.channel,
        source: c.sourceTab,
        duration: durStr,
        date: createdAt,
        clipsCount: res.highlights.length,
        renderedCount: 0,
        stepReached: 'highlights',
        thumb: res.metadata.thumbnail
      });

      pushToast(
        t('create.highlightsFound', { n: res.highlights.length, model: res.modelUsed }),
        'success'
      );
      navigate('highlights');
    } catch (err) {
      pushToast(String(err), 'danger');
      navigate('create');
    }
  };

  return (
    <div className="page-scroll">
      <div className="create-spotlight">
        {/* Centered Brand Hero + Source Pill Tabs */}
        <div className="create-hero-head">
          <div className="hero-brand-lockup">
            <BrandMark size={42} tile />
            <h1 className="hero-wordmark">
              <strong>Larc</strong>
              <span className="hero-wordmark-clipper">Clipper</span>
            </h1>
            <span className="hero-pro-pill">PRO</span>
          </div>
          <p className="muted m-0" style={{ fontSize: 14, maxWidth: 520 }}>
            {t('create.subtitle')}
          </p>
          <div className="flex items-center justify-center gap-3 flex-wrap mt-2">
            <div className="source-pill-tabs" role="tablist">
              {sourceTabs.map((st) => {
                const Icon = st.icon;
                return (
                  <button
                    key={st.id}
                    type="button"
                    role="tab"
                    aria-selected={c.sourceTab === st.id}
                    className={`source-pill-btn${c.sourceTab === st.id ? ' is-active' : ''}`}
                    onClick={() => patchCreate({ sourceTab: st.id })}
                  >
                    <Icon size={14} />
                    <span>{st.label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* Full-Pill URL Bar OR Local File Dropzone */}
        {c.sourceTab === 'local' ? (
          <div
            className="dropzone"
            role="button"
            tabIndex={0}
            onClick={async () => {
              if (studioApi.isTauriRuntime()) {
                const picked = await studioApi.pickVideoFile();
                if (picked) {
                  patchCreate({
                    localFileName: picked,
                    url: picked,
                    transcriptSource: c.transcriptSource === 'whisper' ? 'whisper' : 'upload'
                  });
                  void handleFetchMetadata(picked);
                }
                return;
              }
              fileRef.current?.click();
            }}
            onKeyDown={async (e) => {
              if (e.key !== 'Enter' && e.key !== ' ') return;
              e.preventDefault();
              if (studioApi.isTauriRuntime()) {
                const picked = await studioApi.pickVideoFile();
                if (picked) {
                  patchCreate({
                    localFileName: picked,
                    url: picked,
                    transcriptSource: c.transcriptSource === 'whisper' ? 'whisper' : 'upload'
                  });
                  void handleFetchMetadata(picked);
                }
                return;
              }
              fileRef.current?.click();
            }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const f = e.dataTransfer.files?.[0];
              if (f) {
                patchCreate({
                  localFileName: f.name,
                  transcriptSource: c.transcriptSource === 'whisper' ? 'whisper' : 'upload'
                });
              }
            }}
          >
            <input
              ref={fileRef}
              type="file"
              accept="video/*"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) {
                  patchCreate({ localFileName: f.name, transcriptSource: 'upload' });
                }
              }}
            />
            <Upload size={26} style={{ color: 'var(--accent-text)' }} />
            <strong>{t('create.dropTitle')}</strong>
            <span className="muted" style={{ fontSize: 12.5 }}>
              {t('create.dropSub')}
            </span>
            {c.localFileName && <span className="badge badge-accent">{c.localFileName}</span>}
          </div>
        ) : (
          <div className="url-pill-bar">
            <span className="subtle">
              <Link2 className="lc-icon" />
            </span>
            <input
              type="text"
              className="url-pill-input mono"
              value={c.url}
              onChange={(e) => patchCreate({ url: e.target.value })}
              onKeyDown={(e) => e.key === 'Enter' && void handleFetchMetadata()}
              placeholder={urlPh}
              aria-label="Video URL"
            />
            <button
              type="button"
              className="btn btn-ghost btn-sm btn-pill"
              disabled={loadingMeta || !c.url.trim()}
              onClick={() => void handleFetchMetadata()}
            >
              <Search size={13} />
              {loadingMeta ? '...' : t('common.check')}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-pill"
              onClick={async () => {
                try {
                  const clip = await navigator.clipboard?.readText();
                  if (clip?.trim()) {
                    patchCreate({ url: clip.trim() });
                    if (studioApi.isTauriRuntime()) void handleFetchMetadata(clip.trim());
                  }
                } catch {
                  // ignore clipboard permission errors
                }
              }}
            >
              {t('create.pasteBtn')}
            </button>
          </div>
        )}

        {/* Dynamic Video Metadata Card + Live Subtitle Track Picker */}
        {meta && (
          <div className="video-preview-card">
            <div className="video-preview-thumb">
              {meta.thumbnail ? (
                <img src={meta.thumbnail} alt={meta.title} />
              ) : (
                <div className="flex items-center justify-center w-full h-full muted">
                  <Film size={28} />
                </div>
              )}
              {meta.durationSec > 0 && (
                <span className="thumb-duration">{fmtSec(Math.round(meta.durationSec))}</span>
              )}
            </div>
            <div className="flex flex-col justify-between flex-1 min-w-0 py-0.5">
              <div>
                <div className="font-bold truncate" style={{ fontSize: 15.5, lineHeight: 1.35 }}>
                  {meta.title}
                </div>
                <div className="muted" style={{ fontSize: 13, marginTop: 2 }}>
                  {meta.channel} · {meta.source.toUpperCase()}
                </div>
              </div>
              <div className="flex items-center gap-3 flex-wrap mt-2" style={{ fontSize: 12.5 }}>
                <button
                  type="button"
                  className="flex items-center gap-2 bg-transparent border-0 p-0"
                  style={{ color: 'var(--text-muted)' }}
                  onClick={() => navigate('settings', 'cookies')}
                >
                  <span className={`status-dot ${c.cookiesValid ? 'is-ok' : 'is-warn'}`} />
                  <span>{c.cookiesValid ? t('create.cookiesReady') : t('create.cookiesMissing')}</span>
                </button>
                {meta.subtitleTracks && meta.subtitleTracks.length > 0 && (
                  <label className="flex items-center gap-1.5 muted">
                    <Subtitles size={13} />
                    <select
                      className="select select-sm"
                      style={{ height: 26, fontSize: 11.5, borderRadius: 999, width: 'auto', minWidth: 150 }}
                      value={c.selectedSubtitleLang || meta.origCaptionCode || ''}
                      onChange={(e) => patchCreate({ selectedSubtitleLang: e.target.value })}
                    >
                      {[
                        { key: 'orig', label: t('create.subGroupOriginal'), items: groupedSubtitles.original },
                        { key: 'man', label: t('create.subGroupManual'), items: groupedSubtitles.manual },
                        { key: 'auto', label: t('create.subGroupAuto'), items: groupedSubtitles.auto }
                      ].map(
                        (grp) =>
                          grp.items.length > 0 && (
                            <optgroup key={grp.key} label={grp.label}>
                              {grp.items.map((tr) => (
                                <option key={`${tr.code}_${grp.key}`} value={tr.code}>
                                  {tr.name} ({tr.code})
                                </option>
                              ))}
                            </optgroup>
                          )
                      )}
                    </select>
                  </label>
                )}
              </div>
              <MiniHeatmapWave points={meta.heatmap} />
            </div>
          </div>
        )}

        {/* 4-Column Pill Options Row */}
        <div className="create-options-row">
          <div className="field">
            <label className="field-label" htmlFor="create-dur-sel">
              {t('create.targetDuration')}
            </label>
            <select
              id="create-dur-sel"
              className="select select-pill"
              value={c.durationPreset}
              onChange={(e) => patchCreate({ durationPreset: e.target.value as DurationPreset })}
            >
              <option value="standard">{t('create.durStandard')} ★</option>
              <option value="auto">{t('create.durAuto')}</option>
              <option value="15_45">{t('create.dur15_45')}</option>
              <option value="30_60">{t('create.dur30_60')}</option>
              <option value="90_180">{t('create.dur90_180')}</option>
            </select>
          </div>

          <div className="field">
            <span className="field-label">{t('create.clipCount')}</span>
            <div className="pill-stepper">
              <button
                type="button"
                className="btn btn-ghost btn-icon-sm"
                aria-label="Decrease"
                onClick={() =>
                  patchCreate({ clipCountMode: 'custom', clipCount: Math.max(1, c.clipCount - 1) })
                }
              >
                <Minus size={14} />
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                style={{ fontWeight: 700, color: 'var(--text)' }}
                title={t('create.clipCountAutoHint')}
                onClick={() =>
                  patchCreate({ clipCountMode: c.clipCountMode === 'auto' ? 'custom' : 'auto' })
                }
              >
                {c.clipCountMode === 'auto' ? t('create.durAuto') : `${c.clipCount} ${t('create.clipsUnit')}`}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-icon-sm"
                aria-label="Increase"
                onClick={() =>
                  patchCreate({ clipCountMode: 'custom', clipCount: Math.min(20, c.clipCount + 1) })
                }
              >
                <Plus size={14} />
              </button>
            </div>
          </div>

          <div className="field">
            <label className="field-label" htmlFor="create-out-lang">
              {t('create.outputLang')}
            </label>
            <select
              id="create-out-lang"
              className="select select-pill"
              value={c.outputLang}
              onChange={(e) => patchCreate({ outputLang: e.target.value as OutputLang })}
            >
              {OUTPUT_LANGUAGE_CODES.map((code) => (
                <option key={code} value={code}>
                  {formatOutputLanguageLabel(code, lang, t('create.langSame'))}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label className="field-label" htmlFor="create-ai-model">
              <span>{t('create.aiModel')}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                style={{ height: 20, padding: '0 6px', fontSize: 11 }}
                disabled={fetchingModels}
                onClick={() => void handleFetchModels()}
              >
                <RefreshCw size={11} />
                {fetchingModels ? '...' : t('create.fetchBtn')}
              </button>
            </label>
            <select
              id="create-ai-model"
              className="select select-pill"
              value={c.aiModel}
              onChange={(e) => {
                patchCreate({ aiModel: e.target.value });
                patchOnboarding({ model: e.target.value });
                void studioApi.dbSetSetting('ai_model', e.target.value);
              }}
            >
              <option value="">{t('create.selectModelPh')}</option>
              {onboarding.availableModels.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Seamless AI Direction + Transcript/Range Drawer */}
        <div className="create-advanced-drawer">
          <div className="field">
            <div className="field-label">
              <span>{t('create.aiDirection')}</span>
              <span className="subtle" style={{ fontWeight: 500 }}>
                {t('create.aiDirectionPriority')}
              </span>
            </div>
            <textarea
              className="textarea"
              style={{ minHeight: 60 }}
              value={c.direction}
              onChange={(e) => patchCreate({ direction: e.target.value })}
              placeholder={t('create.aiDirectionPh')}
            />
          </div>

          <div className="options-grid-2 pt-2.5" style={{ borderTop: '1px solid var(--border-subtle)' }}>
            <div className="field">
              <span className="field-label">{t('create.transcriptSource')}</span>
              <div className="segmented w-full">
                {(
                  [
                    { id: 'youtube', label: t('create.trYoutube') },
                    { id: 'whisper', label: t('create.trWhisper') },
                    { id: 'upload', label: t('create.trUpload') }
                  ] as { id: TranscriptSource; label: string }[]
                ).map((tr) => (
                  <button
                    key={tr.id}
                    type="button"
                    className={`segmented-btn${c.transcriptSource === tr.id ? ' is-active' : ''}`}
                    onClick={() => patchCreate({ transcriptSource: tr.id })}
                  >
                    {tr.label}
                  </button>
                ))}
              </div>
              {c.transcriptSource === 'whisper' && (
                <div className="flex items-center justify-between gap-2 mt-1.5 flex-wrap">
                  {whisperReady ? (
                    <span className="badge badge-success">{t('create.whisperReadyHint')}</span>
                  ) : (
                    <>
                      <span className="muted" style={{ fontSize: 11.5 }}>
                        {t('create.whisperMissingHint')}
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill"
                        onClick={() => navigate('settings', 'engine')}
                      >
                        {t('create.whisperInstallBtn')}
                      </button>
                    </>
                  )}
                </div>
              )}
              {c.transcriptSource === 'upload' && (
                <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                  <input
                    ref={srtFileRef}
                    type="file"
                    accept=".srt,.vtt,text/plain"
                    className="hidden"
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      if (!f) return;
                      const txt = await f.text();
                      patchCreate({ suppliedSrtName: f.name, suppliedSrtContent: txt });
                    }}
                  />
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm btn-pill"
                    onClick={async () => {
                      if (studioApi.isTauriRuntime()) {
                        const picked = await studioApi.pickSrtFile();
                        if (!picked) return;
                        try {
                          const content = await studioApi.readTextFile(picked);
                          const base = picked.split(/[\\/]/).pop() || picked;
                          patchCreate({
                            suppliedSrtName: base,
                            suppliedSrtPath: picked,
                            suppliedSrtContent: content
                          });
                          pushToast(t('create.srtLoaded', { name: base }), 'success');
                        } catch (err) {
                          pushToast(String(err), 'danger');
                        }
                        return;
                      }
                      srtFileRef.current?.click();
                    }}
                  >
                    <Upload size={13} />
                    {t('create.uploadSrtBtn')}
                  </button>
                  {c.suppliedSrtName && (
                    <span className="badge badge-success mono">{c.suppliedSrtName}</span>
                  )}
                </div>
              )}
            </div>

            <div className="field">
              <span className="field-label">{t('create.analysisRange')}</span>
              <div className="segmented w-full">
                <button
                  type="button"
                  className={`segmented-btn${c.rangeMode === 'full' ? ' is-active' : ''}`}
                  onClick={() => patchCreate({ rangeMode: 'full' })}
                >
                  {t('create.rangeFull')}
                </button>
                <button
                  type="button"
                  className={`segmented-btn${c.rangeMode === 'custom' ? ' is-active' : ''}`}
                  onClick={() => patchCreate({ rangeMode: 'custom' })}
                >
                  {t('create.rangeCustom')}
                </button>
              </div>
              {c.rangeMode === 'custom' && (
                <div className="flex items-center gap-2 mt-1.5">
                  <input
                    className="input input-sm mono"
                    placeholder="00:00"
                    value={c.rangeStart}
                    onChange={(e) => patchCreate({ rangeStart: e.target.value })}
                  />
                  <span className="muted">–</span>
                  <input
                    className="input input-sm mono"
                    placeholder="10:00"
                    value={c.rangeEnd}
                    onChange={(e) => patchCreate({ rangeEnd: e.target.value })}
                  />
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Bottom CTA Row */}
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <button
              type="button"
              className="btn btn-ghost btn-sm btn-pill"
              onClick={() => navigate('onboarding')}
            >
              <Sparkles size={14} />
              {t('nav.onboarding')}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm btn-pill"
              onClick={() => navigate('settings', 'cookies')}
            >
              <span className={`status-dot ${c.cookiesValid ? 'is-ok' : 'is-warn'}`} />
              <span>{c.cookiesValid ? t('create.cookiesReady') : t('create.cookiesMissing')}</span>
            </button>
          </div>
          <button type="button" className="btn btn-primary btn-lg" onClick={() => void handleAnalyze()}>
            <span>{t('create.ctaAnalyze')}</span>
            <ArrowRight size={16} />
          </button>
        </div>

        {/* Recent Projects Strip */}
        {projects.length > 0 && (
          <div className="flex flex-col gap-3 mt-1">
            <div className="flex items-center justify-between">
              <span className="muted font-semibold" style={{ fontSize: 12 }}>
                {t('create.recentProjects')}
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-sm btn-pill"
                onClick={() => navigate('projects')}
              >
                {t('create.openAllProjects')}
                <ChevronRight size={14} />
              </button>
            </div>
            <div className="recent-projects-strip">
              {projects.slice(0, 3).map((p) => {
                const isOpening = openingSessionId === p.id;
                return (
                <button
                  key={p.id}
                  type="button"
                  className="recent-item"
                  disabled={Boolean(openingSessionId)}
                  aria-busy={isOpening}
                  onClick={() => void handleOpenRecentSession(p.sessionDir, p.id)}
                >
                  {p.thumb ? (
                    <img src={p.thumb} alt="" />
                  ) : (
                    <div
                      className="flex items-center justify-center muted"
                      style={{ width: 64, height: 38, borderRadius: 6, background: 'var(--surface-2)' }}
                    >
                      <Film size={16} />
                    </div>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="font-semibold truncate" style={{ fontSize: 12.5 }}>
                      {p.title}
                    </div>
                    <div className="muted flex items-center gap-1" style={{ fontSize: 11 }}>
                      {isOpening ? (
                        <>
                          <Loader2 size={11} className="animate-spin" />
                          <span>{t('projects.opening')}</span>
                        </>
                      ) : (
                        <span>
                          {p.channel} · {p.clipsCount} {t('create.clipsUnit')}
                        </span>
                      )}
                    </div>
                  </div>
                </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
