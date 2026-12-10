import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  formatLocalDateTimeInput,
  resolveDayScheduleDate,
  resolveTomorrowScheduleDate,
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
  browserChannel: 'msedge',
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
      browserChannel: 'msedge',
      browserPath: 'C:/Edge/msedge.exe',
      detectedBrowsers: ['msedge']
    });
    const probe = await studioApi.probeYouTubeBrowser();
    expect(probe.browserChannel).toBe('msedge');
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
      browserChannel: 'msedge',
      browserPath: 'C:/Edge/msedge.exe',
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
