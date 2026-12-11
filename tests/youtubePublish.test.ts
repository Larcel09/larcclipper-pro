import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  canStartYouTubeUpload,
  deriveYouTubeUploadUiState,
  formatLocalDateTimeInput,
  resolveDayScheduleDate,
  resolveTomorrowScheduleDate,
  shouldClearYouTubeUploadProgress,
  validateYouTubePublishPreconditions
} from '@/lib/format';
import { studioApi } from '@/services/api';
import { deriveCalendarPostsFromClips, useStudioStore } from '@/store/useStudioStore';
import type { ClipItem, YouTubeAccount } from '@/types/domain';

const ACC_PRIMARY: YouTubeAccount = {
  id: 'yt_acc1',
  channelId: 'UC111',
  channelName: 'Larc Main',
  handle: '@larcmain',
  avatarUrl: 'https://yt3.ggpht.com/a',
  profileDir: 'C:/AppData/youtube_profiles/yt_acc1',
  browserChannel: 'chrome',
  isDefault: false,
  connectedAt: '2026-12-10T10:00:00Z'
};

const ACC_DEFAULT: YouTubeAccount = {
  id: 'yt_acc2',
  channelId: 'UC222',
  channelName: 'Larc Shorts',
  handle: '@larcshorts',
  avatarUrl: 'https://yt3.ggpht.com/b',
  profileDir: 'C:/AppData/youtube_profiles/yt_acc2',
  browserChannel: 'chrome',
  isDefault: true,
  connectedAt: '2026-12-10T11:00:00Z'
};

describe('YouTube Studio Bridge, Store & Schedule Helpers', () => {
  const originalWindow = (globalThis as any).window;
  let invokeMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    invokeMock = vi.fn();
    (globalThis as any).window = {
      ...(originalWindow || {}),
      __TAURI_INTERNALS__: {
        invoke: invokeMock,
        convertFileSrc: (p: string) => `asset://localhost/${encodeURIComponent(p)}`
      }
    };
    useStudioStore.setState({
      clips: [],
      calendarPosts: [],
      youtubeAccounts: [],
      youtubeBrowser: null,
      youtubeUploadProgress: null,
      youtubeDefaultPublishTime: '19:00',
      youtubeDefaultVisibility: 'public',
      calendarTargetAccountId: ''
    });
  });

  afterEach(() => {
    if (originalWindow === undefined) {
      delete (globalThis as any).window;
    } else {
      (globalThis as any).window = originalWindow;
    }
    vi.restoreAllMocks();
  });

  it('hydrates persisted YouTube publish metadata in studioApi.listClips()', async () => {
    invokeMock.mockResolvedValueOnce({
      clips: [
        {
          id: 'c_sched',
          session_id: 's1',
          source_title: 'Podcast Ep 1',
          title: 'Scheduled Short',
          duration_seconds: 32,
          virality_score: 9,
          video_path: 'C:/sessions/s1/clips/c_sched/master.mp4',
          clip_dir: 'C:/sessions/s1/clips/c_sched',
          publish_status: 'scheduled',
          youtube_account_id: 'yt_acc2',
          youtube_channel_id: 'UC222',
          youtube_url: 'https://youtu.be/sched123',
          scheduled_at: '2026-12-20T19:00',
          youtube_visibility: 'unlisted'
        },
        {
          id: 'c_rend',
          session_id: 's1',
          source_title: 'Podcast Ep 1',
          title: 'Fresh Clip',
          duration_seconds: 25,
          virality_score: 8,
          video_path: 'C:/sessions/s1/clips/c_rend/master.mp4',
          clip_dir: 'C:/sessions/s1/clips/c_rend'
        }
      ]
    });

    const clips = await studioApi.listClips();
    expect(invokeMock.mock.calls[0][0]).toBe('list_clips_fast');
    expect(clips).toHaveLength(2);
    expect(clips[0]).toMatchObject({
      id: 'c_sched',
      status: 'scheduled',
      youtubeAccountId: 'yt_acc2',
      youtubeChannelId: 'UC222',
      youtubeUrl: 'https://youtu.be/sched123',
      scheduledAt: '2026-12-20T19:00',
      youtubeVisibility: 'unlisted'
    });
    expect(clips[1].status).toBe('rendered');
    expect(clips[1].youtubeUrl).toBeUndefined();
  });

  it('dispatches all YouTube sidecar RPC commands and open_youtube_url with exact parameter names', async () => {
    invokeMock.mockResolvedValueOnce({
      available: true,
      browserChannel: 'chrome',
      browserPath: 'C:/Chrome/chrome.exe',
      detectedBrowsers: ['chrome']
    });
    const probe = await studioApi.probeYouTubeBrowser();
    expect(probe.browserChannel).toBe('chrome');
    expect(invokeMock).toHaveBeenNthCalledWith(
      1,
      'sidecar_invoke',
      { command: 'youtube_probe_browser', params: {} },
      undefined
    );

    invokeMock.mockResolvedValueOnce({ accounts: [ACC_DEFAULT] });
    const listed = await studioApi.listYouTubeAccounts();
    expect(listed).toEqual([ACC_DEFAULT]);
    expect(invokeMock).toHaveBeenNthCalledWith(
      2,
      'sidecar_invoke',
      { command: 'youtube_list_accounts', params: {} },
      undefined
    );

    invokeMock.mockResolvedValueOnce({
      profileId: 'prof_1',
      profileDir: 'C:/profiles/prof_1',
      browserChannel: 'chrome',
      browserPath: 'C:/Chrome/chrome.exe',
      pid: 1234,
      accountId: 'yt_acc2'
    });
    await studioApi.beginYouTubeLogin('yt_acc2');
    expect(invokeMock).toHaveBeenNthCalledWith(
      3,
      'sidecar_invoke',
      { command: 'youtube_begin_login', params: { account_id: 'yt_acc2' } },
      undefined
    );

    invokeMock.mockResolvedValueOnce({ account: ACC_DEFAULT, accounts: [ACC_DEFAULT] });
    await studioApi.confirmYouTubeLogin('prof_1', 'yt_acc2');
    expect(invokeMock).toHaveBeenNthCalledWith(
      4,
      'sidecar_invoke',
      { command: 'youtube_confirm_login', params: { profile_id: 'prof_1', account_id: 'yt_acc2' } },
      undefined
    );

    invokeMock.mockResolvedValueOnce({ cancelled: true, accounts: [] });
    await studioApi.cancelYouTubeLogin('prof_1');
    expect(invokeMock).toHaveBeenNthCalledWith(
      5,
      'sidecar_invoke',
      { command: 'youtube_cancel_login', params: { profile_id: 'prof_1' } },
      undefined
    );

    invokeMock.mockResolvedValueOnce({ accounts: [ACC_PRIMARY] });
    await studioApi.setDefaultYouTubeAccount('yt_acc1');
    expect(invokeMock).toHaveBeenNthCalledWith(
      6,
      'sidecar_invoke',
      { command: 'youtube_set_default_account', params: { account_id: 'yt_acc1' } },
      undefined
    );

    invokeMock.mockResolvedValueOnce({ deleted: true, accounts: [] });
    await studioApi.disconnectYouTubeAccount('yt_acc1');
    expect(invokeMock).toHaveBeenNthCalledWith(
      7,
      'sidecar_invoke',
      { command: 'youtube_disconnect_account', params: { account_id: 'yt_acc1' } },
      undefined
    );

    invokeMock.mockResolvedValueOnce({
      ok: true,
      status: 'scheduled',
      youtubeUrl: 'https://youtu.be/up123',
      channelId: 'UC222',
      accountId: 'yt_acc2',
      scheduledAt: '2026-12-20T19:00',
      visibility: 'public'
    });
    const uploadRes = await studioApi.uploadClipToYouTube({
      accountId: 'yt_acc2',
      localFilePath: 'C:/sessions/s1/clips/c1/master.mp4',
      title: 'Clip Title',
      description: 'Clip Desc #shorts',
      mode: 'schedule',
      visibility: 'public',
      scheduleAt: '2026-12-20T19:00',
      clipDir: 'C:/sessions/s1/clips/c1',
      clipId: 'c1'
    });
    expect(uploadRes.youtubeUrl).toBe('https://youtu.be/up123');
    expect(invokeMock).toHaveBeenNthCalledWith(
      8,
      'sidecar_invoke',
      {
        command: 'youtube_upload_clip',
        params: {
          account_id: 'yt_acc2',
          local_file_path: 'C:/sessions/s1/clips/c1/master.mp4',
          title: 'Clip Title',
          description: 'Clip Desc #shorts',
          mode: 'schedule',
          visibility: 'public',
          schedule_at: '2026-12-20T19:00',
          clip_dir: 'C:/sessions/s1/clips/c1',
          clip_id: 'c1'
        }
      },
      undefined
    );

    invokeMock.mockResolvedValueOnce(undefined);
    await studioApi.openYouTubeUrl('https://youtu.be/up123');
    expect(invokeMock).toHaveBeenNthCalledWith(
      9,
      'open_youtube_url',
      { url: 'https://youtu.be/up123' },
      undefined
    );
  });

  it('auto-selects default YouTube account for calendarTargetAccountId and resets when disconnected', () => {
    useStudioStore.getState().setYouTubeAccounts([ACC_PRIMARY, ACC_DEFAULT]);
    expect(useStudioStore.getState().calendarTargetAccountId).toBe('yt_acc2');

    // Explicit selection stays if still connected
    useStudioStore.getState().setCalendarTargetAccountId('yt_acc1');
    useStudioStore.getState().setYouTubeAccounts([ACC_PRIMARY, ACC_DEFAULT]);
    expect(useStudioStore.getState().calendarTargetAccountId).toBe('yt_acc1');

    // Disconnecting selected account resets cleanly to remaining default/first
    useStudioStore.getState().setYouTubeAccounts([ACC_DEFAULT]);
    expect(useStudioStore.getState().calendarTargetAccountId).toBe('yt_acc2');

    // Disconnecting all resets to empty string
    useStudioStore.getState().setYouTubeAccounts([]);
    expect(useStudioStore.getState().calendarTargetAccountId).toBe('');
  });

  it('recordClipYouTubePublish updates clip metadata + upserts CalendarPost, and deriveCalendarPostsFromClips restores current-month schedules', () => {
    const now = new Date();
    const year = now.getFullYear();
    const monthIdx = now.getMonth();
    const pad2 = (n: number) => String(n).padStart(2, '0');
    const currentMonthSched = `${year}-${pad2(monthIdx + 1)}-22T19:30`;
    const otherMonthSched = `${year + 1}-${pad2(((monthIdx + 1) % 12) + 1)}-05T10:00`;

    const baseClip: ClipItem = {
      id: 'clip_a',
      projectId: 'p1',
      project: 'Demo',
      title: 'Viral Moment Alpha',
      duration: '0:35',
      score: 9,
      status: 'rendered',
      date: '2026-12-10',
      thumb: '',
      cropPos: '50% 50%',
      sampleCap: '',
      socialDesc: '',
      outputPath: 'C:/out/a.mp4'
    };

    const otherMonthClip: ClipItem = {
      ...baseClip,
      id: 'clip_b',
      title: 'Next Year Clip',
      status: 'scheduled',
      scheduledAt: otherMonthSched,
      youtubeAccountId: 'yt_acc2',
      youtubeChannelId: 'UC222'
    };

    useStudioStore.getState().setYouTubeAccounts([ACC_DEFAULT]);
    useStudioStore.getState().setClips([baseClip, otherMonthClip]);
    expect(useStudioStore.getState().calendarPosts).toEqual([]);

    // Record scheduled publish -> updates clip and adds CalendarPost for active month
    useStudioStore.getState().recordClipYouTubePublish('clip_a', {
      ok: true,
      status: 'scheduled',
      youtubeUrl: 'https://youtu.be/schedA',
      channelId: 'UC222',
      accountId: 'yt_acc2',
      scheduledAt: currentMonthSched,
      visibility: 'unlisted'
    });

    const st1 = useStudioStore.getState();
    const updatedClip = st1.clips.find((c) => c.id === 'clip_a');
    expect(updatedClip).toMatchObject({
      status: 'scheduled',
      youtubeUrl: 'https://youtu.be/schedA',
      youtubeChannelId: 'UC222',
      youtubeAccountId: 'yt_acc2',
      scheduledAt: currentMonthSched,
      youtubeVisibility: 'unlisted'
    });
    expect(st1.calendarPosts).toHaveLength(1);
    expect(st1.calendarPosts[0]).toMatchObject({
      clipId: 'clip_a',
      day: 22,
      time: '19:30',
      platform: 'youtube',
      channelId: 'UC222',
      channelName: 'Larc Shorts',
      youtubeUrl: 'https://youtu.be/schedA',
      scheduledAt: currentMonthSched
    });

    // Updating same clip does not duplicate CalendarPost
    useStudioStore.getState().recordClipYouTubePublish('clip_a', {
      ok: true,
      status: 'scheduled',
      youtubeUrl: 'https://youtu.be/schedA_v2',
      channelId: 'UC222',
      accountId: 'yt_acc2',
      scheduledAt: `${year}-${pad2(monthIdx + 1)}-24T21:00`,
      visibility: 'public'
    });
    expect(useStudioStore.getState().calendarPosts).toHaveLength(1);
    expect(useStudioStore.getState().calendarPosts[0].day).toBe(24);
    expect(useStudioStore.getState().calendarPosts[0].time).toBe('21:00');

    // Pure helper derives posts cleanly for a given referenceDate
    const derived = deriveCalendarPostsFromClips(
      useStudioStore.getState().clips,
      [ACC_DEFAULT],
      new Date(year, monthIdx, 1, 12, 0)
    );
    expect(derived).toHaveLength(1);
    expect(derived[0].clipId).toBe('clip_a');
  });

  it('formats local datetime-local values, rolls month/year on tomorrow schedule, and validates publish preconditions', () => {
    expect(formatLocalDateTimeInput(new Date(2026, 11, 31, 19, 30))).toBe('2026-12-31T19:30');
    expect(formatLocalDateTimeInput(new Date(2026, 0, 5, 7, 5))).toBe('2026-01-05T07:05');

    const rolled = resolveTomorrowScheduleDate(new Date(2026, 11, 31, 21, 0), '19:00');
    expect(rolled.getFullYear()).toBe(2027);
    expect(rolled.getMonth()).toBe(0);
    expect(rolled.getDate()).toBe(1);
    expect(rolled.getHours()).toBe(19);
    expect(rolled.getMinutes()).toBe(0);

    const dayDate = resolveDayScheduleDate(new Date(2026, 11, 10, 9, 0), 25, '20:45');
    expect(dayDate.getFullYear()).toBe(2026);
    expect(dayDate.getMonth()).toBe(11);
    expect(dayDate.getDate()).toBe(25);
    expect(dayDate.getHours()).toBe(20);
    expect(dayDate.getMinutes()).toBe(45);

    const now = new Date(2026, 11, 10, 12, 0);
    expect(
      validateYouTubePublishPreconditions({
        hasAccounts: false,
        targetAccountId: '',
        mode: 'now',
        hasOutputFile: true
      })
    ).toEqual({ ok: false, reason: 'no_account' });

    expect(
      validateYouTubePublishPreconditions({
        hasAccounts: true,
        targetAccountId: 'yt_acc2',
        mode: 'now',
        hasOutputFile: false
      })
    ).toEqual({ ok: false, reason: 'no_output_file' });

    expect(
      validateYouTubePublishPreconditions({
        hasAccounts: true,
        targetAccountId: 'yt_acc2',
        mode: 'schedule',
        scheduleDate: null,
        now,
        hasOutputFile: true
      })
    ).toEqual({ ok: false, reason: 'invalid_schedule' });

    expect(
      validateYouTubePublishPreconditions({
        hasAccounts: true,
        targetAccountId: 'yt_acc2',
        mode: 'schedule',
        scheduleDate: new Date(2026, 11, 10, 11, 0),
        now,
        hasOutputFile: true
      })
    ).toEqual({ ok: false, reason: 'past_schedule' });

    expect(
      validateYouTubePublishPreconditions({
        hasAccounts: true,
        targetAccountId: 'yt_acc2',
        mode: 'schedule',
        scheduleDate: new Date(2026, 11, 10, 19, 0),
        now,
        hasOutputFile: true
      })
    ).toEqual({ ok: true });
  });

  it('removes all Repliz and S3/R2 references from domain, api, store, and App hydration', () => {
    const files = [
      'src/types/domain.ts',
      'src/services/api.ts',
      'src/store/useStudioStore.ts',
      'src/App.tsx'
    ];
    for (const rel of files) {
      const src = fs.readFileSync(path.resolve(process.cwd(), rel), 'utf8');
      if (rel === 'src/App.tsx' || rel === 'src/store/useStudioStore.ts') {
        // Legacy #settings/repliz hash redirect is permitted; all Repliz state/types/settings entries must be gone
        expect(src).not.toContain('replizAccounts');
        expect(src).not.toContain('setReplizAccounts');
        expect(src).not.toContain('hasReplizKeys');
        expect(src).not.toMatch(/['"]repliz['"]\s*,/);
      } else {
        expect(src.toLowerCase(), `${rel} still contains repliz`).not.toContain('repliz');
      }
      expect(src, `${rel} still contains s3EndpointUrl`).not.toContain('s3EndpointUrl');
      expect(src, `${rel} still contains testS3Connection`).not.toContain('testS3Connection');
      expect(src, `${rel} still contains scheduleReplizPost`).not.toContain('scheduleReplizPost');
      expect(src, `${rel} still contains hasS3Credentials`).not.toContain('hasS3Credentials');
    }
  });
});

describe('Task 5 UI Screens — YouTube Studio Settings, Clips Drawer & Calendar', () => {
  it('handles edge cases for local schedule helpers, precondition guards, and posted state cleanup', () => {
    // Non-leap Feb 28 -> Mar 1 rollover
    const mar1 = resolveTomorrowScheduleDate(new Date(2026, 1, 28, 22, 15), '08:45');
    expect(mar1.getFullYear()).toBe(2026);
    expect(mar1.getMonth()).toBe(2);
    expect(mar1.getDate()).toBe(1);
    expect(mar1.getHours()).toBe(8);
    expect(mar1.getMinutes()).toBe(45);
    expect(formatLocalDateTimeInput(mar1)).toBe('2026-03-01T08:45');

    // Malformed time falls back to 19:00
    const fallbackDay = resolveDayScheduleDate(new Date(2026, 5, 10, 9, 0), 15, 'invalid');
    expect(fallbackDay.getHours()).toBe(19);
    expect(fallbackDay.getMinutes()).toBe(0);

    // Preconditions: whitespace-only targetAccountId rejected; now mode passes without scheduleDate
    expect(
      validateYouTubePublishPreconditions({
        hasAccounts: true,
        targetAccountId: '   ',
        mode: 'now',
        hasOutputFile: true
      })
    ).toEqual({ ok: false, reason: 'no_account' });

    expect(
      validateYouTubePublishPreconditions({
        hasAccounts: true,
        targetAccountId: 'yt_acc2',
        mode: 'now',
        scheduleDate: null,
        hasOutputFile: true
      })
    ).toEqual({ ok: true });

    // Transitioning a scheduled clip to posted removes CalendarPost and clears scheduledAt
    const now = new Date();
    const pad2 = (n: number) => String(n).padStart(2, '0');
    const schedIso = `${now.getFullYear()}-${pad2(now.getMonth() + 1)}-20T19:00`;
    useStudioStore.setState({
      youtubeAccounts: [ACC_DEFAULT],
      clips: [
        {
          id: 'clip_t5',
          projectId: 'p1',
          project: 'Proj',
          title: 'Clip T5',
          duration: '0:30',
          score: 8,
          status: 'scheduled',
          date: '2026-12-10',
          thumb: '',
          cropPos: '50% 50%',
          sampleCap: '',
          socialDesc: '',
          outputPath: 'C:/out/t5.mp4',
          scheduledAt: schedIso,
          youtubeAccountId: 'yt_acc2',
          youtubeChannelId: 'UC222'
        }
      ],
      calendarPosts: [
        {
          id: 'cp_clip_t5',
          clipId: 'clip_t5',
          day: 20,
          time: '19:00',
          title: 'Clip T5',
          platform: 'youtube',
          color: '#FF0033',
          scheduledAt: schedIso
        }
      ]
    });

    useStudioStore.getState().recordClipYouTubePublish('clip_t5', {
      ok: true,
      status: 'posted',
      youtubeUrl: 'https://youtu.be/liveNow',
      channelId: 'UC222',
      accountId: 'yt_acc2',
      visibility: 'public'
    });
    const updated = useStudioStore.getState().clips.find((c) => c.id === 'clip_t5');
    expect(updated?.status).toBe('posted');
    expect(updated?.scheduledAt).toBeUndefined();
    expect(updated?.youtubeUrl).toBe('https://youtu.be/liveNow');
    expect(useStudioStore.getState().calendarPosts).toHaveLength(0);
  });

  it('removes all Repliz and BYO S3/R2 leftovers from SettingsScreen, ClipsScreen, CalendarScreen, and studio.css', () => {
    const uiFiles = [
      'src/screens/SettingsScreen.tsx',
      'src/screens/ClipsScreen.tsx',
      'src/screens/CalendarScreen.tsx',
      'src/styles/studio.css'
    ];
    for (const rel of uiFiles) {
      const src = fs.readFileSync(path.resolve(process.cwd(), rel), 'utf8');
      expect(src.toLowerCase(), `${rel} still contains repliz`).not.toContain('repliz');
      expect(src, `${rel} still contains s3Endpoint`).not.toContain('s3Endpoint');
      expect(src, `${rel} still contains s3Bucket`).not.toContain('s3Bucket');
      expect(src, `${rel} still contains s3Region`).not.toContain('s3Region');
      expect(src, `${rel} still contains s3PublicBase`).not.toContain('s3PublicBase');
      expect(src, `${rel} still contains s3KeyPrefix`).not.toContain('s3KeyPrefix');
      expect(src, `${rel} still contains hasS3Credentials`).not.toContain('hasS3Credentials');
      expect(src, `${rel} still contains s3Ready`).not.toContain('s3Ready');
      expect(src, `${rel} still contains mediaUrlInput`).not.toContain('mediaUrlInput');
      expect(src, `${rel} still contains markedPosted`).not.toContain('markedPosted');
      expect(src, `${rel} still contains markedScheduled`).not.toContain('markedScheduled');
      expect(src, `${rel} still contains toggleClipAccount`).not.toContain('toggleClipAccount');
    }
  });

  it('implements Settings -> YouTube two-step login, channel management, and upload defaults', () => {
    const src = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/SettingsScreen.tsx'),
      'utf8'
    );
    expect(src).toContain("id: 'youtube'");
    expect(src).toContain("sec === 'youtube'");
    expect(src).toContain('probeYouTubeBrowser');
    expect(src).toContain('beginYouTubeLogin');
    expect(src).toContain('confirmYouTubeLogin');
    expect(src).toContain('cancelYouTubeLogin');
    expect(src).toContain('setDefaultYouTubeAccount');
    expect(src).toContain('disconnectYouTubeAccount');
    expect(src).toContain('openModal');
    expect(src).toContain('youtube_default_publish_time');
    expect(src).toContain('youtube_default_visibility');
  });

  it('implements single-channel YouTube upload drawer, local-time formatting, and auth/YPP pause banners in ClipsScreen', () => {
    const src = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/ClipsScreen.tsx'),
      'utf8'
    );
    expect(src).toContain('formatLocalDateTimeInput');
    expect(src).toContain('resolveTomorrowScheduleDate');
    expect(src).toContain('validateYouTubePublishPreconditions');
    expect(src).not.toContain('.toISOString().slice(0, 16)');
    expect(src).toContain('uploadClipToYouTube');
    expect(src).toContain('recordClipYouTubePublish');
    expect(src).toContain('openYouTubeUrl');
    expect(src).toContain("navigate('settings', 'youtube')");
    expect(src).toContain('waiting_user_auth');
    expect(src).toContain('waiting_user_action');
    expect(src).toContain('Loader2');
    expect(src).toContain('animate-spin');
    expect(src).toContain('youtube-progress-banner');
    // Must use a single target channel <select>, never multi-account checkboxes
    expect(src).toContain('<select');
    expect(src).toContain('youtubeVisibilityPublic');
    expect(src).not.toContain('acc.id)');
  });

  it('implements Calendar target channel selector, default time picker, disconnected guard, and pause banner in CalendarScreen', () => {
    const src = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/CalendarScreen.tsx'),
      'utf8'
    );
    expect(src).toContain('formatLocalDateTimeInput');
    expect(src).toContain('resolveDayScheduleDate');
    expect(src).toContain('resolveTomorrowScheduleDate');
    expect(src).toContain('validateYouTubePublishPreconditions');
    expect(src).toContain('calendarTargetAccountId');
    expect(src).toContain('setCalendarTargetAccountId');
    expect(src).toContain('youtubeDefaultPublishTime');
    expect(src).toContain('youtube_default_publish_time');
    expect(src).toContain('type="time"');
    expect(src).toContain('uploadClipToYouTube');
    expect(src).toContain('recordClipYouTubePublish');
    expect(src).toContain("navigate('settings', 'youtube')");
    expect(src).toContain('waiting_user_auth');
    expect(src).toContain('waiting_user_action');
    expect(src).toContain('youtube-progress-banner');
    expect(src).not.toContain('scheduleClipToDay');
  });

  it('defines YouTube channel and progress banner styles in studio.css without Repliz rules', () => {
    const css = fs.readFileSync(path.resolve(process.cwd(), 'src/styles/studio.css'), 'utf8');
    expect(css).toContain('.youtube-channel-list');
    expect(css).toContain('.youtube-channel-card');
    expect(css).toContain('.youtube-progress-banner');
  });

  it('persists upload lock, cross-screen guard, ownership-checked cleanup, and pause banner across unmount/remount via global youtubeUploadProgress', () => {
    // 1. Fresh idle state allows starting
    expect(canStartYouTubeUpload(null, useStudioStore.getState().youtubeUploadProgress)).toBe(true);
    expect(deriveYouTubeUploadUiState(null, null, 'clip_a')).toEqual({
      activeUploadClipId: null,
      isAnyUploadRunning: false,
      isTargetClipUploading: false,
      bannerProgress: null
    });

    // 2. Active global progress (e.g. ClipsScreen started clip_a, then user navigated away & returned so local state is null)
    useStudioStore.getState().setYouTubeUploadProgress({
      clipId: 'clip_a',
      stage: 'waiting_user_auth',
      percent: 10,
      message: 'Complete Google sign-in in opened Edge window'
    });
    const globalAuth = useStudioStore.getState().youtubeUploadProgress;

    // ClipsScreen drawer reopened for clip_a -> lock & auth pause banner are preserved!
    expect(deriveYouTubeUploadUiState(null, globalAuth, 'clip_a')).toEqual({
      activeUploadClipId: 'clip_a',
      isAnyUploadRunning: true,
      isTargetClipUploading: true,
      bannerProgress: globalAuth
    });

    // ClipsScreen drawer opened for a different clip_b -> still locked and exposes active upload pause!
    expect(deriveYouTubeUploadUiState(null, globalAuth, 'clip_b')).toEqual({
      activeUploadClipId: 'clip_a',
      isAnyUploadRunning: true,
      isTargetClipUploading: false,
      bannerProgress: globalAuth
    });

    // CalendarScreen mounted while ClipsScreen upload is paused on YPP action -> locked & banner visible!
    useStudioStore.getState().setYouTubeUploadProgress({
      clipId: 'clip_a',
      stage: 'waiting_user_action',
      percent: 65,
      message: 'Complete Monetization / Ad Suitability'
    });
    const globalAction = useStudioStore.getState().youtubeUploadProgress;
    expect(deriveYouTubeUploadUiState(null, globalAction)).toEqual({
      activeUploadClipId: 'clip_a',
      isAnyUploadRunning: true,
      isTargetClipUploading: false,
      bannerProgress: globalAction
    });

    // Cross-screen concurrent upload start is blocked even when local state is null
    expect(canStartYouTubeUpload(null, globalAction)).toBe(false);
    expect(canStartYouTubeUpload('clip_a', null)).toBe(false);

    // 3. finally cleanup only clears youtubeUploadProgress if clipId still matches ownClipId
    expect(shouldClearYouTubeUploadProgress(globalAction, 'clip_b')).toBe(false);
    expect(shouldClearYouTubeUploadProgress(globalAction, 'clip_a')).toBe(true);
    if (shouldClearYouTubeUploadProgress(useStudioStore.getState().youtubeUploadProgress, 'clip_a')) {
      useStudioStore.getState().setYouTubeUploadProgress(null);
    }
    expect(useStudioStore.getState().youtubeUploadProgress).toBeNull();
    expect(canStartYouTubeUpload(null, useStudioStore.getState().youtubeUploadProgress)).toBe(true);

    // 4. Both screens wire global deriveYouTubeUploadUiState, canStartYouTubeUpload & ownership-checked cleanup
    const clipsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/ClipsScreen.tsx'),
      'utf8'
    );
    const calSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/CalendarScreen.tsx'),
      'utf8'
    );
    for (const [name, src] of [
      ['ClipsScreen.tsx', clipsSrc],
      ['CalendarScreen.tsx', calSrc]
    ] as const) {
      expect(src, `${name} must use deriveYouTubeUploadUiState`).toContain(
        'deriveYouTubeUploadUiState'
      );
      expect(src, `${name} must guard starts with canStartYouTubeUpload`).toContain(
        'canStartYouTubeUpload'
      );
      expect(src, `${name} must guard finally cleanup with shouldClearYouTubeUploadProgress`).toContain(
        'shouldClearYouTubeUploadProgress'
      );
      expect(src, `${name} must read store youtubeUploadProgress before starting`).toContain(
        'useStudioStore.getState().youtubeUploadProgress'
      );
      expect(src, `${name} must disable controls via isAnyUploadRunning`).toContain(
        'disabled={isAnyUploadRunning}'
      );
      expect(src, `${name} must not lock exclusively on local useState`).not.toContain(
        'disabled={publishingClipId !== null}'
      );
      expect(src, `${name} must not lock exclusively on local useState`).not.toContain(
        'disabled={schedulingClipId !== null}'
      );
    }
  });

  it('hardens Calendar time width, Settings Disconnect pending/upload guards, and openYouTubeUrl error toasts', () => {
    const settingsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/SettingsScreen.tsx'),
      'utf8'
    );
    const clipsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/ClipsScreen.tsx'),
      'utf8'
    );
    const calSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/CalendarScreen.tsx'),
      'utf8'
    );

    // Important 6: Calendar <input type="time"> must not clip 12h time + icon at 106px
    expect(calSrc).not.toContain('width: 106');
    expect(calSrc).toContain('minWidth: 128');

    // Important 7: SettingsScreen Disconnect must guard against pendingLogin & active uploads, and clear matching pendingLogin
    expect(settingsSrc).toContain('youtubeUploadProgress');
    expect(settingsSrc).toContain('Boolean(pendingLogin) ||');
    expect(settingsSrc).toContain('Boolean(youtubeUploadProgress)');
    expect(settingsSrc).toContain('setPendingLogin(');

    // Co-located polish: openYouTubeUrl failures surface via pushToast(..., 'danger')
    expect(clipsSrc).toMatch(/openYouTubeUrl\([^)]+\)[\s\S]*?\.catch\(/);
    expect(calSrc).toMatch(/openYouTubeUrl\(p\.youtubeUrl\)[\s\S]*?\.catch\(/);
    expect(calSrc).toMatch(/openYouTubeUrl\(p\.youtubeUrl!\)[\s\S]*?\.catch\(/);
  });
});
