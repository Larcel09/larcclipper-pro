import { useEffect, useState } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import {
  AlertTriangle,
  ArrowUpCircle,
  CheckCircle2,
  ExternalLink,
  Folder,
  X
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { hasActiveRenderJobs, useStudioStore } from '@/store/useStudioStore';

function formatMb(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0.0';
  return (bytes / (1024 * 1024)).toFixed(1);
}

function formatPublishedDate(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return '';
  const ts = Date.parse(trimmed);
  if (Number.isNaN(ts)) return '';
  return new Date(ts).toISOString().slice(0, 10);
}

export function UpdateModal() {
  const isOpen = useStudioStore((s) => Boolean(s.updater.modalOpen && s.updater.info));
  if (!isOpen) return null;
  return <UpdateModalContent />;
}

function UpdateModalContent() {
  const { t } = useTranslation();
  const updater = useStudioStore((s) => s.updater);
  const queue = useStudioStore((s) => s.queue);
  const setUpdaterState = useStudioStore((s) => s.setUpdaterState);
  const skipUpdateVersion = useStudioStore((s) => s.skipUpdateVersion);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [cancelling, setCancelling] = useState(false);

  const { info, modalOpen, applying, progress, lastError, savedDownloadPath } = updater;
  const renderBusy = hasActiveRenderJobs(queue);

  useEffect(() => {
    if (!applying) {
      setCancelling(false);
    }
  }, [applying]);

  const closeModal = () => {
    if (applying) return;
    setUpdaterState({ modalOpen: false });
  };

  const resolveStageLabel = (stage?: string, fallbackMsg?: string): string => {
    switch (stage) {
      case 'downloading':
        return t('updater.stageDownloading');
      case 'verifying':
        return t('updater.stageVerifying');
      case 'applying':
        return t('updater.stageApplying');
      case 'relaunching':
        return t('updater.stageRelaunching');
      case 'fallback_saved':
        return t('updater.stageFallbackSaved');
      default:
        return fallbackMsg || t('updater.startingDownload');
    }
  };

  const handleUpdateNow = async () => {
    if (!info || applying || renderBusy || !info.assetDownloadUrl) return;
    setCancelling(false);
    setUpdaterState({
      applying: true,
      lastError: null,
      savedDownloadPath: null,
      progress: {
        stage: 'downloading',
        percent: 0,
        downloadedBytes: 0,
        totalBytes: info.assetSizeBytes,
        message: t('updater.startingDownload')
      }
    });

    try {
      const res = await studioApi.downloadAndApplyUpdate(info);
      if (res.mode === 'downloaded') {
        setUpdaterState({
          applying: false,
          savedDownloadPath: res.savedPath ?? null,
          lastError: null
        });
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      const wasCancelled =
        msg.toLowerCase().includes('cancelled') ||
        useStudioStore.getState().updater.progress?.stage === 'cancelled';
      if (wasCancelled) {
        setUpdaterState({ applying: false, progress: null, lastError: null });
        pushToast(t('updater.cancelledToast'), 'info');
      } else {
        setUpdaterState({ applying: false, lastError: msg });
        pushToast(msg, 'danger');
      }
    }
  };

  const canCancel =
    applying && (!progress || progress.stage === 'downloading') && !cancelling;

  const handleCancelDownload = async () => {
    if (!canCancel) return;
    setCancelling(true);
    try {
      await studioApi.cancelAppUpdate();
    } catch (err) {
      setCancelling(false);
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    }
  };

  const handleSkipVersion = () => {
    if (!info || applying) return;
    skipUpdateVersion(info.latestVersion);
    void studioApi
      .patchConfig({ skipped_update_version: info.latestVersion })
      .catch((err) => pushToast(err instanceof Error ? err.message : String(err), 'danger'));
    pushToast(t('updater.skippedToast', { version: info.latestVersion }), 'info');
  };

  const handleOpenRelease = async () => {
    if (!info?.releaseUrl) return;
    try {
      await studioApi.openReleaseUrl(info.releaseUrl);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    }
  };

  const pct = Math.max(0, Math.min(100, Math.round(progress?.percent ?? 0)));
  const downloadedBytes = progress?.downloadedBytes ?? 0;
  const totalBytes = progress?.totalBytes || info?.assetSizeBytes || 0;
  const publishedDate = info ? formatPublishedDate(info.publishedAt) : '';

  return (
    <Dialog.Root
      open={Boolean(modalOpen && info)}
      onOpenChange={(o) => {
        if (!o && !applying) closeModal();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="scrim" />
        {info && (
          <Dialog.Content
            className="modal update-modal"
            aria-describedby={undefined}
            onInteractOutside={(e) => {
              if (applying) e.preventDefault();
            }}
            onEscapeKeyDown={(e) => {
              if (applying) e.preventDefault();
            }}
          >
            <div className="modal-header">
              <div className="flex items-center gap-2.5 min-w-0 flex-wrap">
                <ArrowUpCircle size={18} style={{ color: 'var(--accent-text)', flexShrink: 0 }} />
                <Dialog.Title className="h3 m-0">{t('updater.modalTitle')}</Dialog.Title>
                <span className="badge badge-accent mono">
                  v{info.currentVersion} → v{info.latestVersion}
                </span>
              </div>
              <Dialog.Close asChild>
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  aria-label={t('common.close')}
                  disabled={applying}
                >
                  <X className="lc-icon" />
                </button>
              </Dialog.Close>
            </div>

            <div className="modal-body flex flex-col gap-3.5">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2 flex-wrap" style={{ fontSize: 12 }}>
                  {info.releaseName && info.releaseName !== `v${info.latestVersion}` && (
                    <strong style={{ color: 'var(--text)' }}>{info.releaseName}</strong>
                  )}
                  {info.assetSizeBytes > 0 && (
                    <span className="badge mono">
                      {t('updater.packageSize', { size: formatMb(info.assetSizeBytes) })}
                    </span>
                  )}
                  {publishedDate && (
                    <span className="muted">
                      {t('updater.publishedOn', { date: publishedDate })}
                    </span>
                  )}
                </div>
                {info.releaseUrl && !savedDownloadPath && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm btn-pill"
                    onClick={() => void handleOpenRelease()}
                  >
                    <ExternalLink size={13} />
                    {t('updater.openReleaseBtn')}
                  </button>
                )}
              </div>

              {renderBusy && !savedDownloadPath && (
                <div className="update-warning-banner" role="alert">
                  <AlertTriangle size={16} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>{t('updater.renderInProgressBanner')}</span>
                </div>
              )}

              {!info.canSelfReplace && !savedDownloadPath && !applying && (
                <div className="info-banner">{t('updater.fallbackHint')}</div>
              )}

              {savedDownloadPath ? (
                <div className="update-success-box">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 size={17} style={{ color: 'var(--success-text)', flexShrink: 0 }} />
                    <strong style={{ fontSize: 13.5 }}>{t('updater.downloadedTitle')}</strong>
                  </div>
                  <p className="muted m-0" style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                    {t('updater.downloadedBody')}
                  </p>
                  <code className="update-path-code mono">{savedDownloadPath}</code>
                </div>
              ) : (
                <div className="flex flex-col gap-1.5">
                  <span className="field-label">{t('updater.releaseNotesLabel')}</span>
                  <div className="update-notes-box">
                    {info.releaseNotes.trim() || t('updater.noReleaseNotes')}
                  </div>
                </div>
              )}

              {applying && (
                <div className="card-sub flex flex-col gap-2">
                  <div className="flex items-center justify-between gap-2" style={{ fontSize: 12.5 }}>
                    <span className="font-medium truncate">
                      {resolveStageLabel(progress?.stage, progress?.message)}
                    </span>
                    <span className="mono muted shrink-0">
                      {totalBytes > 0
                        ? `${formatMb(downloadedBytes)} / ${formatMb(totalBytes)} MB (${pct}%)`
                        : `${pct}%`}
                    </span>
                  </div>
                  <div className="progress-track">
                    <div className="progress-fill" style={{ width: `${pct}%` }} />
                  </div>
                </div>
              )}

              {lastError && !applying && (
                <div className="update-error-banner" role="alert">
                  <AlertTriangle size={16} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span className="break-words">{lastError}</span>
                </div>
              )}
            </div>

            <div className="modal-footer justify-between">
              {applying ? (
                <>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {progress?.stage === 'verifying' ||
                    progress?.stage === 'applying' ||
                    progress?.stage === 'relaunching'
                      ? resolveStageLabel(progress?.stage, progress?.message)
                      : ''}
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary btn-pill"
                    disabled={!canCancel}
                    onClick={() => void handleCancelDownload()}
                  >
                    {cancelling ? t('updater.cancellingBtn') : t('common.cancel')}
                  </button>
                </>
              ) : savedDownloadPath ? (
                <>
                  <button
                    type="button"
                    className="btn btn-secondary btn-pill"
                    onClick={() => void handleOpenRelease()}
                    disabled={!info.releaseUrl}
                  >
                    <ExternalLink size={14} />
                    {t('updater.openReleaseBtn')}
                  </button>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      className="btn btn-ghost btn-pill"
                      onClick={closeModal}
                    >
                      {t('common.close')}
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-pill"
                      onClick={() =>
                        void studioApi
                          .openFolder(savedDownloadPath)
                          .catch((err) =>
                            pushToast(err instanceof Error ? err.message : String(err), 'danger')
                          )
                      }
                    >
                      <Folder size={14} />
                      {t('common.openFolder')}
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn btn-ghost btn-pill"
                    onClick={handleSkipVersion}
                  >
                    {t('updater.skipVersionBtn')}
                  </button>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      className="btn btn-secondary btn-pill"
                      onClick={closeModal}
                    >
                      {t('updater.laterBtn')}
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-pill"
                      disabled={renderBusy || applying || !info.assetDownloadUrl}
                      onClick={() => void handleUpdateNow()}
                    >
                      <ArrowUpCircle size={14} />
                      {t('updater.updateNowBtn')}
                    </button>
                  </div>
                </>
              )}
            </div>
          </Dialog.Content>
        )}
      </Dialog.Portal>
    </Dialog.Root>
  );
}
