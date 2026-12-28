import * as Dialog from '@radix-ui/react-dialog';
import { Folder, Layers, RefreshCw, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export function QueueDrawer() {
  const open = useStudioStore((s) => s.queueDrawerOpen);
  if (!open) return null;
  return <QueueDrawerContent />;
}

function QueueDrawerContent() {
  const { t } = useTranslation();
  const queue = useStudioStore((s) => s.queue);
  const outputFolder = useStudioStore((s) => s.renderConfig.outputFolder);
  const setOpen = useStudioStore((s) => s.setQueueDrawerOpen);
  const navigate = useStudioStore((s) => s.navigate);
  const clearDone = useStudioStore((s) => s.clearCompletedJobs);

  const handleRetry = async (jobId: string, highlightId?: string) => {
    const st = useStudioStore.getState();
    const hl = st.highlights.find((h) => h.id === highlightId || `j_${h.id}` === jobId);
    if (!hl) {
      st.pushToast('Reopen the project session to retry this clip.', 'info');
      return;
    }
    st.launchBatchRender([hl]);
    try {
      const res = await studioApi.startBatchRender([hl], st.renderConfig.encoder, {
        sessionDir: st.session.dir,
        sourceUrlOrPath:
          st.create.sourceTab === 'local' && st.create.localFileName
            ? st.create.localFileName
            : st.create.metadata?.url || st.create.url,
        videoTitle: st.create.metadata?.title || 'LarcClipper Session',
        channelName: st.create.metadata?.channel || '',
        videoDuration: st.create.metadata?.durationSec || 0,
        mode: 'separate',
        quality: st.renderConfig.quality,
        filePrefix: st.renderConfig.filePrefix,
        fileSuffix: st.renderConfig.fileSuffix,
        outputFolder: st.renderConfig.outputFolder,
        paddingBefore: st.clipPaddingBefore,
        paddingAfter: st.clipPaddingAfter,
        styleGlobal: st.styleGlobal,
        styleOverrides: st.styleOverrides
      });
      st.finalizeBatchRender(res.rendered, res.failed);
      if (res.failed.length > 0) {
        st.pushToast(res.failed[0].error, 'danger');
      }
    } catch (err) {
      const msg = String(err);
      st.finalizeBatchRender([], [{ id: hl.id, title: hl.title, error: msg }]);
      st.pushToast(msg, 'danger');
    }
  };

  return (
    <Dialog.Root open onOpenChange={setOpen}>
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
                            onClick={() => void studioApi.openFolder(job.outputPath || outputFolder)}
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
