import { beforeEach, describe, expect, it } from 'vitest';
import { useStudioStore } from '@/store/useStudioStore';
import type { ClipItem, Highlight, RenderJob } from '@/types/domain';

const TEST_HIGHLIGHTS: Highlight[] = [
  {
    id: 'h1',
    startSec: 120,
    endSec: 205,
    startTime: '00:02:00,000',
    endTime: '00:03:25,000',
    aiStartSec: 120,
    aiEndSec: 205,
    title: 'Sample Highlight One',
    description: 'First unit test highlight.',
    virality_score: 9,
    hook_text: 'Sample hook one',
    selected: true,
    speakerPreset: 'a',
    words: ['Sample', 'hook', 'one']
  },
  {
    id: 'h2',
    startSec: 400,
    endSec: 490,
    startTime: '00:06:40,000',
    endTime: '00:08:10,000',
    aiStartSec: 400,
    aiEndSec: 490,
    title: 'Sample Highlight Two',
    description: 'Second unit test highlight.',
    virality_score: 8,
    hook_text: 'Sample hook two',
    selected: true,
    speakerPreset: 'dual',
    words: ['Sample', 'hook', 'two']
  }
];

const TEST_QUEUE: RenderJob[] = [
  { id: 'q1', title: 'Clip 1', stage: 'Done', progress: 100, status: 'done', encoder: 'libx264' },
  { id: 'q2', title: 'Clip 2', stage: 'Waiting', progress: 0, status: 'waiting', encoder: 'libx264' },
  { id: 'q3', title: 'Clip 3', stage: 'Failed', progress: 10, status: 'failed', encoder: 'libx264' }
];

const TEST_CLIPS: ClipItem[] = [
  {
    id: 'c1',
    projectId: 'p1',
    project: 'Test Project',
    title: 'Test Clip',
    duration: '1:25',
    score: 9,
    status: 'rendered',
    date: '',
    accounts: [],
    thumb: '',
    cropPos: '50% 50%',
    sampleCap: '',
    socialDesc: ''
  }
];

describe('useStudioStore — Clean Boot & Studio Workflows', () => {
  it('boots cleanly in English with zero preloaded dummy data, credentials, or AI models', () => {
    const s = useStudioStore.getState();
    expect(s.lang).toBe('en');
    expect(s.projects).toEqual([]);
    expect(s.highlights).toEqual([]);
    expect(s.clips).toEqual([]);
    expect(s.queue).toEqual([]);
    expect(s.calendarPosts).toEqual([]);
    expect(s.replizAccounts).toEqual([]);
    expect(s.create.url).toBe('');
    expect(s.create.aiModel).toBe('');
    expect(s.onboarding.apiKey).toBe('');
    expect(s.onboarding.model).toBe('');
    expect(s.onboarding.availableModels).toEqual([]);
  });

  describe('workflow state transitions (with isolated test fixtures)', () => {
    beforeEach(() => {
      useStudioStore.setState({
        highlights: JSON.parse(JSON.stringify(TEST_HIGHLIGHTS)),
        queue: JSON.parse(JSON.stringify(TEST_QUEUE)),
        clips: JSON.parse(JSON.stringify(TEST_CLIPS)),
        calendarPosts: [],
        styleScope: 'all',
        styleOverrides: {},
        activeStyleClipId: 'h1'
      });
    });

    it('isolates per-clip style overrides without mutating global style', () => {
      const beforeGlobal = useStudioStore.getState().styleGlobal.captionPreset;
      useStudioStore.getState().setStyleScope('one');
      useStudioStore.getState().patchActiveStyle({ captionPreset: 'cyber_violet' });

      const s = useStudioStore.getState();
      expect(s.styleGlobal.captionPreset).toBe(beforeGlobal);
      expect(s.styleOverrides.h1?.captionPreset).toBe('cyber_violet');
    });

    it('clamps startSec and endSec so a clip never collapses below 10 seconds', () => {
      const h = useStudioStore.getState().highlights[0];
      useStudioStore.getState().setHighlightTime(h.id, 'startSec', h.endSec + 500);
      const updated = useStudioStore.getState().highlights[0];
      expect(updated.endSec - updated.startSec).toBe(10);
    });

    it('applies ±30s trimmer preset relative to original AI bounds', () => {
      const h2 = useStudioStore.getState().highlights.find((x) => x.id === 'h2')!;
      useStudioStore.getState().applyTrimmerPreset('h2', '30s');
      const updated = useStudioStore.getState().highlights.find((x) => x.id === 'h2')!;
      expect(updated.startSec).toBe(h2.aiStartSec - 30);
      expect(updated.endSec).toBe(h2.aiEndSec + 30);
    });

    it('moves waiting/failed queue jobs into rendering on batch launch and clears completed jobs', () => {
      useStudioStore.getState().launchBatchRender();
      const afterLaunch = useStudioStore.getState().queue;
      expect(afterLaunch.some((j) => j.status === 'waiting')).toBe(false);
      expect(afterLaunch.some((j) => j.status === 'failed')).toBe(false);

      useStudioStore.getState().clearCompletedJobs();
      expect(useStudioStore.getState().queue.some((j) => j.status === 'done')).toBe(false);
    });

    it('schedules a rendered clip onto a calendar day and updates its status', () => {
      useStudioStore.getState().scheduleClipToDay('c1', 15, '20:00');
      const s = useStudioStore.getState();
      expect(s.clips.find((c) => c.id === 'c1')?.status).toBe('scheduled');
      expect(s.calendarPosts.some((p) => p.day === 15 && p.time === '20:00')).toBe(true);
    });
  });
});
