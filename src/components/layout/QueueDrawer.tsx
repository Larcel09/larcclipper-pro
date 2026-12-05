import * as Dialog from '@radix-ui/react-dialog';
import { Folder, Layers, RefreshCw, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export function QueueDrawer() {
  const { t } = useTranslation();
  const open = useStudioStore((s) => s.queueDrawerOpen);
  const queue = useStudioStore((s) => s.queue);
  const rc = useStudioStore((s) => s.renderConfig);
  const createState = useStudioStore((s) => s.create);
  const session = useStudioStore((s) => s.session);
  const padBefore = useStudioStore((s) => s.clipPaddingBefore);
  const padAfter = useStudioStore((s) => s.clipPaddingAfter);
  const styleGlobal = useStudioStore((s) => s.styleGlobal);
  const styleOverrides = useStudioStore((s) => s.styleOverrides);
  const highlights = useStudioStore((s) => s.highlights);
  const setOpen = useStudioStore((s) => s.setQueueDrawerOpen);
  const navigate = useStudioStore((s) => s.navigate);
  const launchBatchRender = useStudioStore((s) => s.launchBatchRender);
  const finalizeBatchRender = useStudioStore((s) => s.finalizeBatchRender);
  const clearDone = useStudioStore((s) => s.clearCompletedJobs);
  const pushToast = useStudioStore((s) => s.pushToast);

  const handleRetry = async (jobId: string, highlightId?: string) => {
    const hl = highlights.find((h) => h.id === highlightId || `j_${h.id}` === jobId);
    if (!hl) {
      pushToast('Reopen the project session to retry this clip.', 'info');
      return;
    }
    launchBatchRender([hl]);
    try {
      const res = await studioApi.startBatchRender([hl], rc.encoder, {
        sessionDir: session.dir,
        sourceUrlOrPath:
          createState.sourceTab === 'local' && createState.localFileName
            ? createState.localFileName
            : createState.metadata?.url || createState.url,
        videoTitle: createState.metadata?.title || 'LarcClipper Session',
        channelName: createState.metadata?.channel || '',
        videoDuration: createState.metadata?.durationSec || 0,
        mode: 'separate',
        quality: rc.quality,
        filePrefix: rc.filePrefix,
        fileSuffix: rc.fileSuffix,
        outputFolder: rc.outputFolder,
        paddingBefore: padBefore,
        paddingAfter: padAfter,
        styleGlobal,
        styleOverrides
      });
      finalizeBatchRender(res.rendered, res.failed);
      if (res.failed.length > 0) {
        pushToast(res.failed[0].error, 'danger');
      }
    } catch (err) {
      const msg = String(err);
      finalizeBatchRender([], [{ id: hl.id, title: hl.title, error: msg }]);
      pushToast(msg, 'danger');
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="scrim" />
        <Dialog.Content className="drawer" aria-describedby={undefined}>
          <div className="drawer-header">
            <div className="flex items-center gap-2">
              <Layers size={18} style={{ color: 'var(--accent-text)' }} />
              <Dialog.Title className="h3">{t('queueDrawer.title')}</Dialog.Title>
            </div>
            <Dialog.Close asChild>
              <button type="button" className="btn btn-ghost btn-icon" aria-label={t('common.close')}>
                <X className="lc-icon" />
              </button>
            </Dialog.Close>
          </div>

          <div className="drawer-body flex flex-col gap-3">
            <div className="info-banner">{t('render.bgNote')}</div>
            {queue.length === 0 ? (
              <div className="state-box">
                <p className="muted text-sm">{t('queueDrawer.empty')}</p>
              </div>
            ) : (
              queue.map((job) => {
                const badgeCls =
                  job.status === 'done'
                    ? 'badge-success'
                    : job.status === 'failed'
                    ? 'badge-danger'
                    : job.status === 'waiting'
                    ? ''
                    : 'badge-accent';
                return (
                  <div key={job.id} className="card-sub flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-semibold" style={{ fontSize: 13 }}>
                        {job.title}
                      </span>
                      <span className={`badge ${badgeCls}`}>{job.status.toUpperCase()}</span>
                    </div>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {job.stage}
                    </div>
                    <div className="progress-track">
                      <div className="progress-fill" style={{ width: `${job.progress}%` }} />
                    </div>
                    <div className="flex items-center justify-between" style={{ fontSize: 11 }}>
                      <span className="mono subtle">{job.encoder}</span>
                      <div className="flex gap-2">
                        {job.status === 'failed' && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm btn-pill"
                            onClick={() => void handleRetry(job.id, job.highlightId)}
                          >
                            <RefreshCw size={13} />
                            {t('render.retry')}
                          </button>
                        )}
                        {job.status === 'done' && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm btn-pill"
                            onClick={() => void studioApi.openFolder(job.outputPath || rc.outputFolder)}
                          >
                            <Folder size={13} />
                            {t('render.openFolder')}
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>

          <div className="drawer-footer">
            <button
              type="button"
              className="btn btn-secondary btn-pill"
              onClick={() => {
                setOpen(false);
                navigate('render');
              }}
            >
              {t('stepper.step4')}
            </button>
            <button type="button" className="btn btn-primary btn-pill" onClick={clearDone}>
              {t('queueDrawer.clearDone')}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
