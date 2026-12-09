import { useEffect, useState } from 'react';
import { Cpu, RefreshCw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export function GpuAccelerationCard() {
  const { t } = useTranslation();
  const gpuEnabled = useStudioStore((s) => s.gpuAccelerationEnabled);
  const selectedEncoder = useStudioStore((s) => s.renderConfig.encoder);
  const gpuReport = useStudioStore((s) => s.runtime.gpuReport);
  const setGpuAccelerationEnabled = useStudioStore((s) => s.setGpuAccelerationEnabled);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [detecting, setDetecting] = useState(false);

  const runDetect = async (notify = false) => {
    setDetecting(true);
    setRuntimeSnapshot({ gpuReport: null, gpuEncoders: [] });
    try {
      const report = await studioApi.detectGpuReport();
      if (report) {
        setRuntimeSnapshot({
          gpuReport: report,
          gpuEncoders: report.encoders
        });
        if (notify) {
          pushToast(
            report.hardwareReady
              ? t('settings.gpu.detectedToast', {
                  gpu: report.primaryGpu.name,
                  codec: report.recommendedCodec
                })
              : report.reason,
            report.hardwareReady ? 'success' : 'info'
          );
        }
      } else if (notify) {
        pushToast(t('common.desktopRequired'), 'info');
      }
    } catch (err) {
      pushToast(String(err), 'danger');
    } finally {
      setDetecting(false);
    }
  };

  useEffect(() => {
    if (!gpuReport && studioApi.isTauriRuntime()) {
      void runDetect(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const hardwareReady = gpuReport?.hardwareReady ?? false;
  const gpuOn = gpuEnabled && selectedEncoder !== 'cpu' && hardwareReady;
  const selectedHw = gpuReport?.encoders.find(
    (e) => e.detected && e.id !== 'cpu' && e.id === selectedEncoder
  );

  const handleToggle = async (next: boolean) => {
    setGpuAccelerationEnabled(next);
    void studioApi.dbSetSetting('gpu_acceleration_enabled', next ? 'true' : 'false');
    pushToast(next ? t('settings.gpu.enabledToast') : t('settings.gpu.disabledToast'), 'success');
  };

  const statusBadgeText = detecting
    ? t('settings.gpu.detectingShort')
    : gpuOn && selectedHw
    ? selectedHw.name
    : gpuOn && gpuReport
    ? gpuReport.recommendedLabel
    : 'CPU (libx264)';

  const summaryLine = detecting
    ? t('settings.gpu.detecting')
    : !gpuReport
    ? t('settings.gpu.notChecked')
    : gpuOn && selectedHw
    ? selectedHw.id === gpuReport.recommendedEncoderId
      ? `${gpuReport.primaryGpu.name} · ${selectedHw.ffmpegCodec}`
      : `${selectedHw.name} · ${selectedHw.ffmpegCodec}`
    : gpuOn
    ? `${gpuReport.primaryGpu.name} · ${gpuReport.recommendedCodec}`
    : hardwareReady
    ? t('settings.gpu.disabledLine')
    : gpuReport.reason || t('settings.gpu.noGpu');

  return (
    <div className="card flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2">
          <Cpu size={16} style={{ color: 'var(--accent-text)' }} />
          <h2 className="h3 m-0">{t('settings.gpu.title')}</h2>
          <span
            className={`badge ${
              detecting ? 'badge-accent' : gpuOn ? 'badge-success' : ''
            }`}
          >
            {statusBadgeText}
          </span>
        </div>

        <button
          type="button"
          className="btn btn-secondary btn-sm btn-pill shrink-0"
          disabled={detecting}
          onClick={() => void runDetect(true)}
        >
          <RefreshCw size={12} className={detecting ? 'animate-spin' : undefined} />
          {detecting ? t('settings.gpu.detectingShort') : t('settings.gpu.redetectBtn')}
        </button>
      </div>

      <label
        className="switch-row card-sub"
        style={{ cursor: hardwareReady && !detecting ? 'pointer' : 'not-allowed' }}
      >
        <div className="flex flex-col gap-0.5 pr-3 min-w-0">
          <strong style={{ fontSize: 13 }}>{t('settings.gpu.toggleTitle')}</strong>
          <span className="muted truncate" style={{ fontSize: 12, lineHeight: 1.4 }} title={summaryLine}>
            {summaryLine}
          </span>
        </div>
        <input
          type="checkbox"
          className="switch-input"
          checked={gpuOn}
          disabled={!hardwareReady || detecting}
          onChange={(e) => void handleToggle(e.target.checked)}
        />
        <span className="switch-track" />
      </label>
    </div>
  );
}
