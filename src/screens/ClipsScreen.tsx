import { useEffect, useMemo, useState } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import {
  AlertTriangle,
  Calendar,
  Copy,
  Download,
  ExternalLink,
  Film,
  Folder,
  Loader2,
  Send,
  Sparkles,
  Trash2,
  X,
  Youtube
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import {
  canStartYouTubeUpload,
  deriveYouTubeUploadUiState,
  formatLocalDateTimeInput,
  resolveTomorrowScheduleDate,
  shortWords,
  shouldClearYouTubeUploadProgress,
  validateYouTubePublishPreconditions
} from '@/lib/format';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { ClipStatus, YouTubeVisibility } from '@/types/domain';

const REFRAME_LABEL_KEYS = {
  face_tracking: 'style.modeSpeaker',
  speaker: 'style.modeSpeaker',
  streamer_split: 'style.modeSplit',
  split_screen: 'style.modeSplit',
  split: 'style.modeSplit',
  corner_pip: 'style.modePip',
  pip: 'style.modePip',
  center_blur: 'style.modeCenterBlur',
  center_black: 'style.modeCenterBlack',
  original: 'style.modeOriginal'
} as const;

type ReframeLabelKey = (typeof REFRAME_LABEL_KEYS)[keyof typeof REFRAME_LABEL_KEYS];

function getReframeModeKey(mode?: string): ReframeLabelKey {
  const norm = (mode || '').trim().toLowerCase();
  return Object.hasOwn(REFRAME_LABEL_KEYS, norm)
    ? REFRAME_LABEL_KEYS[norm as keyof typeof REFRAME_LABEL_KEYS]
    : 'style.modeSpeaker';
}

export function ClipsScreen() {
  const { t } = useTranslation();
  const lang = useStudioStore((s) => s.lang);
  const clips = useStudioStore((s) => s.clips);
  const projects = useStudioStore((s) => s.projects);
  const youtubeAccounts = useStudioStore((s) => s.youtubeAccounts);
  const youtubeUploadProgress = useStudioStore((s) => s.youtubeUploadProgress);
  const youtubeDefaultPublishTime = useStudioStore((s) => s.youtubeDefaultPublishTime);
  const youtubeDefaultVisibility = useStudioStore((s) => s.youtubeDefaultVisibility);
  const outputFolder = useStudioStore((s) => s.renderConfig.outputFolder);
  const onboarding = useStudioStore((s) => s.onboarding);
  const cf = useStudioStore((s) => s.clipFilter);
  const drawerId = useStudioStore((s) => s.clipDrawerId);

  const patchClipFilter = useStudioStore((s) => s.patchClipFilter);
  const toggleClipSelected = useStudioStore((s) => s.toggleClipSelected);
  const setClipDrawerId = useStudioStore((s) => s.setClipDrawerId);
  const updateClip = useStudioStore((s) => s.updateClip);
  const removeClip = useStudioStore((s) => s.removeClip);
  const setYouTubeUploadProgress = useStudioStore((s) => s.setYouTubeUploadProgress);
  const recordClipYouTubePublish = useStudioStore((s) => s.recordClipYouTubePublish);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const defaultAccount = youtubeAccounts.find((a) => a.isDefault) ?? youtubeAccounts[0];
  const [selectedAccountId, setSelectedAccountId] = useState('');
  const [visibility, setVisibility] = useState<YouTubeVisibility>(youtubeDefaultVisibility);
  const [scheduleDt, setScheduleDt] = useState(() =>
    formatLocalDateTimeInput(resolveTomorrowScheduleDate(new Date(), youtubeDefaultPublishTime))
  );
  const [publishingClipId, setPublishingClipId] = useState<string | null>(null);

  useEffect(() => {
    if (!drawerId) return;
    const st = useStudioStore.getState();
    const clip = st.clips.find((c) => c.id === drawerId);
    const accs = st.youtubeAccounts;
    const fallbackId = (accs.find((a) => a.isDefault) ?? accs[0])?.id ?? '';
    const matchedAcc = clip
      ? accs.find(
          (a) =>
            (clip.youtubeAccountId && a.id === clip.youtubeAccountId) ||
            (clip.youtubeChannelId && a.channelId === clip.youtubeChannelId)
        )
      : undefined;
    const nextAccId = matchedAcc?.id ?? fallbackId;
    setSelectedAccountId(nextAccId);
    setVisibility(clip?.youtubeVisibility ?? st.youtubeDefaultVisibility);
    if (clip?.scheduledAt) {
      const parsed = new Date(clip.scheduledAt);
      if (!Number.isNaN(parsed.getTime())) {
        setScheduleDt(formatLocalDateTimeInput(parsed));
        return;
      }
    }
    setScheduleDt(
      formatLocalDateTimeInput(resolveTomorrowScheduleDate(new Date(), st.youtubeDefaultPublishTime))
    );
  }, [drawerId]);

  useEffect(() => {
    if (youtubeAccounts.length === 0) {
      if (selectedAccountId) setSelectedAccountId('');
      return;
    }
    if (!youtubeAccounts.some((a) => a.id === selectedAccountId)) {
      setSelectedAccountId(defaultAccount?.id ?? '');
    }
  }, [youtubeAccounts, selectedAccountId, defaultAccount]);

  const list = useMemo(
    () =>
      clips.filter((c) => {
        if (cf.project !== 'all' && c.projectId !== cf.project) return false;
        if (cf.status !== 'all' && c.status !== cf.status) return false;
        return true;
      }),
    [clips, cf.project, cf.status]
  );

  const selectedIdSet = useMemo(() => new Set(cf.selectedIds), [cf.selectedIds]);

  const activeClip = useMemo(
    () => clips.find((c) => c.id === drawerId) ?? null,
    [clips, drawerId]
  );

  const statusChips: { id: 'all' | ClipStatus; label: string }[] = [
    { id: 'all', label: t('clips.statusAll') },
    { id: 'rendered', label: t('clips.statusRendered') },
    { id: 'scheduled', label: t('clips.statusScheduled') },
    { id: 'posted', label: t('clips.statusPosted') }
  ];

  const activeVideoUrl = activeClip?.outputPath ? studioApi.toAssetUrl(activeClip.outputPath) : '';
  const {
    activeUploadClipId,
    isAnyUploadRunning,
    isTargetClipUploading: isPublishingActive,
    bannerProgress: clipProgress
  } = deriveYouTubeUploadUiState(publishingClipId, youtubeUploadProgress, activeClip?.id);
  const isAuthPause = clipProgress?.stage === 'waiting_user_auth';
  const isActionPause = clipProgress?.stage === 'waiting_user_action';
  const uploadingClip = activeUploadClipId
    ? clips.find((c) => c.id === activeUploadClipId) ?? null
    : null;

  async function handlePublishClip(mode: 'now' | 'schedule') {
    if (!activeClip) return;
    if (!canStartYouTubeUpload(publishingClipId, useStudioStore.getState().youtubeUploadProgress)) {
      return;
    }
    const targetClipId = activeClip.id;
    const parsedSchedule = mode === 'schedule' && scheduleDt ? new Date(scheduleDt) : null;

    const check = validateYouTubePublishPreconditions({
      hasAccounts: youtubeAccounts.length > 0,
      targetAccountId: selectedAccountId,
      mode,
      scheduleDate: parsedSchedule,
      hasOutputFile: Boolean(activeClip.outputPath && activeClip.outputPath.trim())
    });

    if (!check.ok) {
      if (check.reason === 'no_account') {
        pushToast(t('clips.connectRequiredToast'), 'info');
        return;
      }
      if (check.reason === 'no_output_file') {
        pushToast(t('clips.noOutputFiles'), 'danger');
        return;
      }
      pushToast(t('clips.youtubeInvalidScheduleToast'), 'danger');
      return;
    }

    if (!studioApi.isTauriRuntime()) {
      pushToast(t('common.desktopRequired'), 'info');
      return;
    }

    setPublishingClipId(targetClipId);
    setYouTubeUploadProgress({
      clipId: targetClipId,
      stage: 'starting',
      percent: 5,
      message: t('clips.youtubePublishingBtn')
    });

    try {
      const res = await studioApi.uploadClipToYouTube({
        accountId: selectedAccountId,
        localFilePath: activeClip.outputPath!,
        title: activeClip.title,
        description: activeClip.socialDesc,
        mode,
        visibility,
        scheduleAt:
          mode === 'schedule' && parsedSchedule
            ? formatLocalDateTimeInput(parsedSchedule)
            : undefined,
        clipDir: activeClip.clipDir,
        clipId: targetClipId
      });
      recordClipYouTubePublish(targetClipId, res);
      pushToast(
        t(res.status === 'scheduled' ? 'clips.youtubeScheduledToast' : 'clips.youtubeUploadedToast'),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    } finally {
      setPublishingClipId((prev) => (prev === targetClipId ? null : prev));
      if (
        shouldClearYouTubeUploadProgress(
          useStudioStore.getState().youtubeUploadProgress,
          targetClipId
        )
      ) {
        setYouTubeUploadProgress(null);
      }
    }
  }

  return (
    <div className="page-scroll">
      <div className="page-container flex flex-col gap-5">
        <div className="flex items-end justify-between gap-4 flex-wrap">
          <div>
            <h1 className="h1">{t('clips.title')}</h1>
            <p className="muted mt-1 mb-0" style={{ fontSize: 13.5 }}>
              {t('clips.subtitle')}
            </p>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {cf.selectedIds.length > 0 && (
              <>
                <span className="badge badge-accent">
                  {cf.selectedIds.length} {t('clips.bulkSelected')}
                </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  onClick={async () => {
                    const selectedPaths = clips
                      .filter((c) => cf.selectedIds.includes(c.id) && c.outputPath)
                      .map((c) => c.outputPath as string);
                    if (selectedPaths.length === 0) {
                      pushToast(t('clips.noOutputFiles'), 'info');
                      return;
                    }
                    const zipDest = await studioApi.pickZipSavePath('LarcClipper_Selected.zip');
                    if (!zipDest) return;
                    try {
                      const outZip = await studioApi.exportBatchZip(selectedPaths, zipDest);
                      pushToast(t('render.zipCreated', { path: outZip }), 'success');
                    } catch (err) {
                      pushToast(String(err), 'danger');
                    }
                  }}
                >
                  <Download size={14} />
                  {t('clips.bulkZip')}
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm btn-pill"
                  onClick={() => navigate('calendar')}
                >
                  <Calendar size={14} />
                  {t('clips.bulkSchedule')}
                </button>
              </>
            )}

            <select
              className="select select-sm"
              style={{ width: 220, borderRadius: 999 }}
              value={cf.project}
              onChange={(e) => patchClipFilter({ project: e.target.value })}
            >
              <option value="all">{t('clips.allProjects')}</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3">
          <div className="chip-row">
            {statusChips.map((st) => (
              <button
                key={st.id}
                type="button"
                className={`chip${cf.status === st.id ? ' is-active' : ''}`}
                onClick={() => patchClipFilter({ status: st.id })}
              >
                {st.label}
              </button>
            ))}
          </div>
          <span className="subtle" style={{ fontSize: 12 }}>
            {list.length} clips
          </span>
        </div>

        {list.length === 0 ? (
          <div className="state-box">
            <div className="state-icon">
              <Film size={22} />
            </div>
            <strong>{t('clips.emptyTitle')}</strong>
            <span className="muted" style={{ fontSize: 12.5 }}>
              {t('clips.emptyDesc')}
            </span>
            <button type="button" className="btn btn-primary btn-sm btn-pill" onClick={() => navigate('create')}>
              {t('create.title')}
            </button>
          </div>
        ) : (
          <div className="clips-poster-grid">
            {list.map((c) => {
              const stCls =
                c.status === 'posted' ? 'badge-success' : c.status === 'scheduled' ? 'badge-info' : '';
              const stLabel =
                c.status === 'posted'
                  ? t('clips.statusPosted')
                  : c.status === 'scheduled'
                  ? t('clips.statusScheduled')
                  : t('clips.statusRendered');
              const checked = selectedIdSet.has(c.id);
              return (
                <article key={c.id} className="clip-poster-item">
                  <div className="clip-poster-frame" onClick={() => setClipDrawerId(c.id)}>
                    {c.thumb ? (
                      <img
                        src={c.thumb}
                        loading="lazy"
                        decoding="async"
                        style={{ objectPosition: c.cropPos }}
                        alt={c.title}
                      />
                    ) : (
                      <div className="flex items-center justify-center w-full h-full muted">
                        <Film size={24} />
                      </div>
                    )}
                    {!c.thumb && (
                      <>
                        <div className="poster-mini-hook">
                          <span>{shortWords(c.title, 26)}</span>
                        </div>
                        {c.sampleCap && <div className="poster-mini-cap">{c.sampleCap}</div>}
                      </>
                    )}
                    <span className="thumb-duration">{c.duration}</span>
                    <input
                      type="checkbox"
                      className="checkbox"
                      checked={checked}
                      style={{ position: 'absolute', top: 10, right: 10 }}
                      aria-label={`Select ${c.title}`}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleClipSelected(c.id)}
                    />
                  </div>
                  <div className="flex flex-col gap-0.5 min-w-0">
                    <div
                      className="font-semibold truncate cursor-pointer"
                      style={{ fontSize: 13.5, lineHeight: 1.35 }}
                      onClick={() => setClipDrawerId(c.id)}
                    >
                      {c.title}
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="subtle" style={{ fontSize: 11.5 }}>
                        {t(getReframeModeKey(c.reframeMode))}
                      </span>
                      <span className={`badge ${stCls}`} style={{ height: 19, fontSize: 10 }}>
                        {stLabel}
                      </span>
                    </div>
                    <div className="subtle truncate" style={{ fontSize: 11 }}>
                      <span className="mono">#{c.id.slice(-8).toUpperCase()}</span> · {c.project}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      {/* Wide Publishing & Real MP4 Playback Drawer */}
      <Dialog.Root open={Boolean(activeClip)} onOpenChange={(o) => !o && setClipDrawerId(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="scrim" />
          {activeClip && (
            <Dialog.Content className="drawer drawer-lg" aria-describedby={undefined}>
              <div className="drawer-header">
                <Dialog.Title className="h3">{t('clips.drawerTitle')}</Dialog.Title>
                <Dialog.Close asChild>
                  <button type="button" className="btn btn-ghost btn-icon" aria-label="Close">
                    <X className="lc-icon" />
                  </button>
                </Dialog.Close>
              </div>

              <div className="drawer-body flex flex-col gap-5">
                <div className="flex gap-4 items-center card-sub">
                  <div
                    style={{
                      width: 150,
                      aspectRatio: '9 / 16',
                      borderRadius: 12,
                      overflow: 'hidden',
                      flexShrink: 0,
                      background: '#000',
                      position: 'relative'
                    }}
                  >
                    {activeVideoUrl ? (
                      <video
                        key={activeVideoUrl}
                        src={activeVideoUrl}
                        controls
                        playsInline
                        style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      />
                    ) : activeClip.thumb ? (
                      <img
                        src={activeClip.thumb}
                        style={{
                          width: '100%',
                          height: '100%',
                          objectFit: 'cover',
                          objectPosition: activeClip.cropPos
                        }}
                        alt=""
                      />
                    ) : (
                      <div className="flex items-center justify-center w-full h-full muted">
                        <Film size={20} />
                      </div>
                    )}
                  </div>
                  <div className="flex flex-col gap-2 min-w-0 flex-1">
                    <strong style={{ fontSize: 15, lineHeight: 1.3 }}>{activeClip.title}</strong>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {activeClip.project}
                    </span>
                    <div className="flex gap-2 flex-wrap">
                      <span className="badge mono">{activeClip.duration}</span>
                      <span className="badge badge-success">MP4</span>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm btn-pill"
                        style={{ height: 23, padding: '0 8px' }}
                        onClick={() => void studioApi.openFolder(activeClip.outputPath || outputFolder)}
                      >
                        <Folder size={13} />
                        {t('common.openFolder')}
                      </button>
                      {activeClip.clipDir && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm btn-pill"
                          style={{ height: 23, padding: '0 8px', color: 'var(--danger)' }}
                          onClick={async () => {
                            if (activeClip.clipDir) {
                              await studioApi.deleteClip(activeClip.clipDir);
                            }
                            removeClip(activeClip.id);
                            setClipDrawerId(null);
                            pushToast(t('clips.deletedToast'), 'info');
                          }}
                        >
                          <Trash2 size={13} />
                          {t('clips.deleteClip')}
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                <div className="card flex flex-col gap-3" style={{ padding: 16 }}>
                  <div className="flex items-center justify-between gap-2">
                    <strong style={{ fontSize: 13.5 }}>{t('clips.aiSocialTitle')}</strong>
                    <button
                      type="button"
                      className="btn btn-outline btn-sm btn-pill"
                      onClick={async () => {
                        try {
                          const res = await studioApi.generateSocialCopy(activeClip.title, lang, {
                            description: activeClip.socialDesc,
                            transcriptExcerpt: activeClip.transcriptExcerpt,
                            baseUrl: onboarding.baseUrl,
                            model: onboarding.model,
                            apiKey: onboarding.apiKey || undefined
                          });
                          updateClip(activeClip.id, {
                            title: res.title || activeClip.title,
                            socialDesc: res.description
                          });
                          pushToast(t('clips.aiGeneratedToast'), 'success');
                        } catch (err) {
                          pushToast(String(err), 'danger');
                        }
                      }}
                    >
                      <Sparkles size={13} />
                      {t('clips.aiGenerate')}
                    </button>
                  </div>

                  <div className="field">
                    <div className="field-label">
                      <span>{t('clips.postTitle')}</span>
                      <span className="mono subtle">
                        {activeClip.title.length} {t('clips.chars')}
                      </span>
                    </div>
                    <input
                      className="input"
                      value={activeClip.title}
                      onChange={(e) => updateClip(activeClip.id, { title: e.target.value })}
                    />
                  </div>

                  <div className="field">
                    <div className="field-label">
                      <span>{t('clips.postDesc')}</span>
                      <span className="mono subtle">
                        {activeClip.socialDesc.length} {t('clips.chars')}
                      </span>
                    </div>
                    <textarea
                      className="textarea"
                      value={activeClip.socialDesc}
                      onChange={(e) => updateClip(activeClip.id, { socialDesc: e.target.value })}
                    />
                  </div>
                </div>

                <div className="card flex flex-col gap-3" style={{ padding: 16 }}>
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2">
                      <Youtube size={16} style={{ color: '#FF0033' }} />
                      <strong style={{ fontSize: 13.5 }}>{t('clips.youtubeChannelLabel')}</strong>
                    </div>
                    {activeClip.status !== 'rendered' && (
                      <span
                        className={`badge ${
                          activeClip.status === 'posted' ? 'badge-success' : 'badge-info'
                        }`}
                      >
                        {activeClip.status === 'posted'
                          ? t('clips.statusPosted')
                          : t('clips.statusScheduled')}
                      </span>
                    )}
                  </div>

                  {activeClip.youtubeUrl && (
                    <div className="card-sub flex items-center justify-between gap-2 flex-wrap">
                      <div className="min-w-0 flex-1">
                        <div className="mono truncate" style={{ fontSize: 12 }}>
                          {activeClip.youtubeUrl}
                        </div>
                        {activeClip.status === 'scheduled' && activeClip.scheduledAt && (
                          <div className="subtle" style={{ fontSize: 11 }}>
                            {new Date(activeClip.scheduledAt).toLocaleString()}
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm btn-pill"
                          onClick={() =>
                            void studioApi
                              .openYouTubeUrl(activeClip.youtubeUrl!)
                              .catch((err) =>
                                pushToast(err instanceof Error ? err.message : String(err), 'danger')
                              )
                          }
                        >
                          <ExternalLink size={12} />
                          {t('clips.youtubeOpenUrlBtn')}
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm btn-pill"
                          onClick={async () => {
                            try {
                              await navigator.clipboard.writeText(activeClip.youtubeUrl!);
                              pushToast(t('clips.youtubeUrlCopiedToast'), 'success');
                            } catch {
                              pushToast(activeClip.youtubeUrl!, 'info');
                            }
                          }}
                        >
                          <Copy size={12} />
                          {t('clips.youtubeCopyUrlBtn')}
                        </button>
                      </div>
                    </div>
                  )}

                  {youtubeAccounts.length === 0 ? (
                    <div className="card-sub flex items-center justify-between gap-2 flex-wrap">
                      <span className="muted" style={{ fontSize: 12 }}>
                        {t('clips.noYoutubeAccounts')}
                      </span>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm btn-pill"
                        onClick={() => {
                          setClipDrawerId(null);
                          navigate('settings', 'youtube');
                        }}
                      >
                        <Youtube size={13} />
                        {t('clips.connectYoutubeBtn')}
                      </button>
                    </div>
                  ) : (
                    <>
                      <div className="field">
                        <label className="field-label" htmlFor="cd-yt-channel">
                          {t('clips.youtubeChannelLabel')}
                        </label>
                        <select
                          id="cd-yt-channel"
                          className="select"
                          value={selectedAccountId}
                          disabled={isAnyUploadRunning}
                          onChange={(e) => setSelectedAccountId(e.target.value)}
                        >
                          {youtubeAccounts.map((acc) => (
                            <option key={acc.id} value={acc.id}>
                              {acc.channelName}
                              {acc.handle ? ` (${acc.handle})` : ''}
                              {acc.isDefault ? ` · ${t('settings.youtubeDefaultBadge')}` : ''}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="options-grid-2">
                        <div className="field">
                          <label className="field-label" htmlFor="cd-yt-vis">
                            {t('clips.youtubeVisibilityLabel')}
                          </label>
                          <select
                            id="cd-yt-vis"
                            className="select"
                            value={visibility}
                            disabled={isAnyUploadRunning}
                            onChange={(e) => setVisibility(e.target.value as YouTubeVisibility)}
                          >
                            <option value="public">{t('clips.youtubeVisibilityPublic')}</option>
                            <option value="unlisted">{t('clips.youtubeVisibilityUnlisted')}</option>
                            <option value="private">{t('clips.youtubeVisibilityPrivate')}</option>
                          </select>
                        </div>

                        <div className="field">
                          <label className="field-label" htmlFor="cd-dt">
                            {t('clips.scheduleDateTime')}
                          </label>
                          <input
                            id="cd-dt"
                            type="datetime-local"
                            className="input mono"
                            value={scheduleDt}
                            disabled={isAnyUploadRunning}
                            onChange={(e) => setScheduleDt(e.target.value)}
                          />
                        </div>
                      </div>
                    </>
                  )}

                  {isAnyUploadRunning && (
                    <div
                      className={`youtube-progress-banner${
                        isAuthPause || isActionPause ? ' is-attention' : ''
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 font-semibold min-w-0" style={{ fontSize: 12.5 }}>
                          {isAuthPause || isActionPause ? (
                            <AlertTriangle size={15} className="shrink-0" />
                          ) : (
                            <Loader2 size={15} className="animate-spin shrink-0" />
                          )}
                          <span className="truncate">
                            {isPublishingActive || !uploadingClip
                              ? t('clips.youtubeProgressTitle')
                              : `${t('clips.youtubeProgressTitle')} · ${uploadingClip.title}`}
                          </span>
                        </div>
                        <span className="mono shrink-0" style={{ fontSize: 11.5 }}>
                          {Math.round(clipProgress?.percent ?? 5)}%
                        </span>
                      </div>
                      <div style={{ fontSize: 12, lineHeight: 1.45 }}>
                        {isAuthPause
                          ? t('clips.waitingUserAuth')
                          : isActionPause
                          ? t('clips.waitingUserAction')
                          : clipProgress?.message || t('clips.youtubePublishingBtn')}
                      </div>
                      {(isAuthPause || isActionPause) && clipProgress?.message && (
                        <div style={{ fontSize: 11.5, opacity: 0.9 }}>
                          {clipProgress.message}
                        </div>
                      )}
                      <div className="progress-track">
                        <div
                          className="progress-fill"
                          style={{
                            width: `${Math.max(4, Math.min(100, clipProgress?.percent ?? 5))}%`
                          }}
                        />
                      </div>
                    </div>
                  )}
                </div>
              </div>

              <div className="drawer-footer">
                <button
                  type="button"
                  className="btn btn-secondary btn-pill"
                  disabled={isAnyUploadRunning}
                  onClick={() => void handlePublishClip('now')}
                >
                  {isAnyUploadRunning ? (
                    <Loader2 size={14} className="animate-spin" />
                  ) : (
                    <Send size={14} />
                  )}
                  {isAnyUploadRunning
                    ? t('clips.youtubePublishingBtn')
                    : t('clips.postNow')}
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-pill"
                  disabled={isAnyUploadRunning}
                  onClick={() => void handlePublishClip('schedule')}
                >
                  {isAnyUploadRunning ? (
                    <Loader2 size={14} className="animate-spin" />
                  ) : (
                    <Calendar size={14} />
                  )}
                  {isAnyUploadRunning
                    ? t('clips.youtubePublishingBtn')
                    : t('clips.scheduleBtn')}
                </button>
              </div>
            </Dialog.Content>
          )}
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
