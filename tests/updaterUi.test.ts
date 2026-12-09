import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { studioApi } from '@/services/api';
import { hasActiveRenderJobs, useStudioStore } from '@/store/useStudioStore';
import type { AppUpdateInfo, RenderJob } from '@/types/domain';

function makeUpdateInfo(overrides: Partial<AppUpdateInfo> = {}): AppUpdateInfo {
  return {
    currentVersion: '0.4.1',
    latestVersion: '0.5.1',
    updateAvailable: true,
    releaseName: 'LarcClipper Pro v0.5.1',
    releaseNotes: '- Faster auto-updater\n- Bug fixes',
    releaseUrl: 'https://github.com/Larcel09/larcclipper-pro/releases/tag/v0.5.1',
    publishedAt: '2026-12-10T00:00:00Z',
    assetName: 'LarcClipper-Pro-v0.5.1-windows-x64.exe',
    assetDownloadUrl:
      'https://github.com/Larcel09/larcclipper-pro/releases/download/v0.5.1/LarcClipper-Pro-v0.5.1-windows-x64.exe',
    sha256Url:
      'https://github.com/Larcel09/larcclipper-pro/releases/download/v0.5.1/SHA256SUMS.txt',
    assetSizeBytes: 125_829_120,
    canSelfReplace: true,
    ...overrides
  };
}

describe('v0.5.0 updater store & guard behavior', () => {
  beforeEach(() => {
    useStudioStore.setState({
      queue: [],
      updater: {
        checking: false,
        info: null,
        modalOpen: false,
        applying: false,
        progress: null,
        lastCheckedAt: null,
        lastError: null,
        autoCheckUpdates: true,
        skippedVersion: '',
        savedDownloadPath: null
      }
    });
  });

  it('suppresses automatic modal when latestVersion matches skippedVersion but allows manual open', () => {
    const update051 = makeUpdateInfo({ latestVersion: '0.5.1' });

    useStudioStore.getState().skipUpdateVersion('0.5.1');
    expect(useStudioStore.getState().updater.skippedVersion).toBe('0.5.1');
    expect(useStudioStore.getState().updater.modalOpen).toBe(false);

    // Automatic startup check for the skipped version stores info (for subtle nav badge) but stays closed
    useStudioStore.getState().applyUpdateCheckResult(update051, { manual: false });
    expect(useStudioStore.getState().updater.info?.latestVersion).toBe('0.5.1');
    expect(useStudioStore.getState().updater.modalOpen).toBe(false);

    // Manual Check for Updates opens the modal even if previously skipped
    useStudioStore.getState().applyUpdateCheckResult(update051, { manual: true });
    expect(useStudioStore.getState().updater.modalOpen).toBe(true);

    // Newer version than skippedVersion opens automatically
    useStudioStore.getState().setUpdaterState({ modalOpen: false });
    const update052 = makeUpdateInfo({ latestVersion: '0.5.2' });
    useStudioStore.getState().applyUpdateCheckResult(update052, { manual: false });
    expect(useStudioStore.getState().updater.modalOpen).toBe(true);
  });

  it('detects active render jobs to block applying update mid-render', () => {
    const doneJob: RenderJob = {
      id: 'j_1',
      title: 'Done Clip',
      stage: 'Completed',
      progress: 100,
      status: 'done',
      encoder: 'libx264',
      outputPath: 'C:/out/done.mp4'
    };
    const failedJob: RenderJob = {
      id: 'j_2',
      title: 'Failed Clip',
      stage: 'Error',
      progress: 100,
      status: 'failed',
      encoder: 'libx264',
      outputPath: null
    };
    const waitingJob: RenderJob = {
      id: 'j_3',
      title: 'Waiting Clip',
      stage: 'Queued',
      progress: 0,
      status: 'waiting',
      encoder: 'libx264',
      outputPath: null
    };
    const renderingJob: RenderJob = {
      id: 'j_4',
      title: 'Rendering Clip',
      stage: 'Encoding',
      progress: 45,
      status: 'rendering',
      encoder: 'h264_nvenc',
      outputPath: null
    };
    const captionsJob: RenderJob = {
      id: 'j_5',
      title: 'Captions Clip',
      stage: 'Burning captions',
      progress: 80,
      status: 'captions',
      encoder: 'h264_nvenc',
      outputPath: null
    };

    expect(hasActiveRenderJobs([])).toBe(false);
    expect(hasActiveRenderJobs([doneJob, failedJob])).toBe(false);
    expect(hasActiveRenderJobs([doneJob, waitingJob])).toBe(true);
    expect(hasActiveRenderJobs([renderingJob])).toBe(true);
    expect(hasActiveRenderJobs([captionsJob])).toBe(true);

    // Automatic check must not pop modal while a render job is active
    useStudioStore.setState({ queue: [doneJob, renderingJob] });
    useStudioStore.getState().applyUpdateCheckResult(makeUpdateInfo(), { manual: false });
    expect(useStudioStore.getState().updater.info?.updateAvailable).toBe(true);
    expect(useStudioStore.getState().updater.modalOpen).toBe(false);
  });

  it('records download progress and resets applying state on cancel or error', () => {
    const store = useStudioStore.getState();
    store.setUpdaterState({
      modalOpen: true,
      info: makeUpdateInfo(),
      applying: true,
      lastError: null
    });

    store.applyUpdateProgressEvent({
      stage: 'downloading',
      percent: 48,
      downloadedBytes: 60_000_000,
      totalBytes: 125_000_000,
      message: 'Downloading LarcClipper-Pro-v0.5.1-windows-x64.exe...'
    });
    expect(useStudioStore.getState().updater.applying).toBe(true);
    expect(useStudioStore.getState().updater.progress?.percent).toBe(48);
    expect(useStudioStore.getState().updater.progress?.downloadedBytes).toBe(60_000_000);

    store.applyUpdateProgressEvent({
      stage: 'verifying',
      percent: 100,
      downloadedBytes: 125_000_000,
      totalBytes: 125_000_000,
      message: 'Verifying SHA-256 checksum...'
    });
    expect(useStudioStore.getState().updater.applying).toBe(true);
    expect(useStudioStore.getState().updater.progress?.stage).toBe('verifying');

    // Cancellation resets applying state cleanly without error
    store.applyUpdateProgressEvent({
      stage: 'cancelled',
      percent: 0,
      downloadedBytes: 60_000_000,
      totalBytes: 125_000_000,
      message: 'Update download cancelled.'
    });
    expect(useStudioStore.getState().updater.applying).toBe(false);
    expect(useStudioStore.getState().updater.progress).toBeNull();
    expect(useStudioStore.getState().updater.lastError).toBeNull();

    // Error resets applying state and records lastError
    store.setUpdaterState({ applying: true, lastError: null });
    store.applyUpdateProgressEvent({
      stage: 'error',
      percent: 100,
      downloadedBytes: 125_000_000,
      totalBytes: 125_000_000,
      message: 'SHA-256 mismatch'
    });
    expect(useStudioStore.getState().updater.applying).toBe(false);
    expect(useStudioStore.getState().updater.lastError).toBe('SHA-256 mismatch');
  });
});

describe('v0.5.0 updater IPC bridge & UI wiring', () => {
  const originalWindow = (globalThis as any).window;
  let invokeMock: ReturnType<typeof vi.fn>;
  let callbackMap: Map<number, (ev: any) => void>;

  beforeEach(() => {
    invokeMock = vi.fn();
    callbackMap = new Map<number, (ev: any) => void>();
    let nextCbId = 1;
    (globalThis as any).window = {
      ...(originalWindow || {}),
      __TAURI_INTERNALS__: {
        invoke: invokeMock,
        transformCallback: (fn: (ev: any) => void) => {
          const id = nextCbId++;
          callbackMap.set(id, fn);
          return id;
        },
        convertFileSrc: (p: string) => `asset://localhost/${encodeURIComponent(p)}`
      },
      __TAURI_EVENT_PLUGIN_INTERNALS__: {
        unregisterListener: vi.fn()
      }
    };
  });

  afterEach(() => {
    if (originalWindow === undefined) {
      delete (globalThis as any).window;
    } else {
      (globalThis as any).window = originalWindow;
    }
    vi.restoreAllMocks();
  });

  it('routes updater API commands and config patch fields to Rust Tauri commands', async () => {
    const info = makeUpdateInfo();
    invokeMock.mockResolvedValueOnce(info);
    const checkRes = await studioApi.checkAppUpdate();
    expect(checkRes).toEqual(info);
    expect(invokeMock).toHaveBeenLastCalledWith('check_app_update', {}, undefined);

    invokeMock.mockResolvedValueOnce({
      mode: 'downloaded',
      savedPath: 'C:/Users/test/Downloads/LarcClipper-Pro-v0.5.1-windows-x64.exe',
      releaseUrl: info.releaseUrl
    });
    const applyRes = await studioApi.downloadAndApplyUpdate(info);
    expect(applyRes.mode).toBe('downloaded');
    expect(invokeMock).toHaveBeenLastCalledWith(
      'download_and_apply_update',
      {
        info: {
          latestVersion: info.latestVersion,
          assetName: info.assetName,
          assetDownloadUrl: info.assetDownloadUrl,
          sha256Url: info.sha256Url,
          releaseUrl: info.releaseUrl
        }
      },
      undefined
    );

    invokeMock.mockResolvedValueOnce(true);
    const cancelled = await studioApi.cancelAppUpdate();
    expect(cancelled).toBe(true);
    expect(invokeMock).toHaveBeenLastCalledWith('cancel_app_update', {}, undefined);

    invokeMock.mockResolvedValueOnce(null);
    await studioApi.openReleaseUrl(info.releaseUrl);
    expect(invokeMock).toHaveBeenLastCalledWith('open_release_url', { url: info.releaseUrl }, undefined);

    invokeMock.mockResolvedValueOnce(77);
    const received: string[] = [];
    const unlisten = await studioApi.onAppUpdateProgress((ev) => {
      received.push(`${ev.stage}:${ev.percent}`);
    });
    expect(invokeMock).toHaveBeenLastCalledWith(
      'plugin:event|listen',
      expect.objectContaining({ event: 'app-update-progress' }),
      undefined
    );
    const listenArgs = invokeMock.mock.calls.at(-1)?.[1] as { handler?: number };
    const handler = listenArgs?.handler ? callbackMap.get(listenArgs.handler) : undefined;
    handler?.({ payload: { stage: 'downloading', percent: 55, downloadedBytes: 55, totalBytes: 100, message: 'dl' } });
    expect(received).toEqual(['downloading:55']);
    invokeMock.mockResolvedValueOnce(null);
    await unlisten();

    invokeMock.mockResolvedValueOnce({});
    await studioApi.patchConfig({ auto_check_updates: false, skipped_update_version: '0.5.1' });
    expect(invokeMock).toHaveBeenLastCalledWith(
      'patch_app_config',
      { patch: { auto_check_updates: false, skipped_update_version: '0.5.1' } },
      undefined
    );
  });

  it('wires startup check, UpdateModal, FloatingPillNav badge, and Settings About controls', () => {
    const root = process.cwd();
    const appSrc = fs.readFileSync(path.resolve(root, 'src/App.tsx'), 'utf8');
    const navSrc = fs.readFileSync(path.resolve(root, 'src/components/layout/FloatingPillNav.tsx'), 'utf8');
    const settingsSrc = fs.readFileSync(path.resolve(root, 'src/screens/SettingsScreen.tsx'), 'utf8');
    const modalSrc = fs.readFileSync(path.resolve(root, 'src/components/layout/UpdateModal.tsx'), 'utf8');

    expect(appSrc).toContain('UpdateModal');
    expect(appSrc).toContain('onAppUpdateProgress');
    expect(appSrc).toContain('auto_check_updates');
    expect(appSrc).toContain('skipped_update_version');
    expect(appSrc).toContain('3000');
    expect(appSrc).toContain('clearTimeout');

    expect(navSrc).toContain('updateAvailable');
    expect(navSrc).toContain('latestVersion');

    expect(settingsSrc).toContain('checkAppUpdate');
    expect(settingsSrc).toContain('auto_check_updates');

    expect(modalSrc).toContain('@radix-ui/react-dialog');
    expect(modalSrc).toContain('hasActiveRenderJobs');
    expect(modalSrc).toContain('cancelAppUpdate');
    expect(modalSrc).toContain('openFolder');
    expect(modalSrc).toContain('openReleaseUrl');
    expect(modalSrc).toContain('skipped_update_version');
  });
});
