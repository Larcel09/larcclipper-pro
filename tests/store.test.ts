import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_STYLE_GLOBAL, normalizeCaptionPresetId, normalizeHookStyleId } from '@/lib/defaults';
import { mapStyleToPythonOptions, studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { CaptionPresetId, ClipItem, Highlight, HookStyleId, RenderJob } from '@/types/domain';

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
    words: ['Sample', 'hook', 'two']
  }
];

const TEST_QUEUE: RenderJob[] = [
  { id: 'q1', title: 'Clip 1', stage: 'Done', progress: 100, status: 'done', encoder: 'libx264', outputPath: 'C:/out/clip1.mp4' },
  { id: 'q2', title: 'Clip 2', stage: 'Waiting', progress: 0, status: 'waiting', encoder: 'libx264', outputPath: null }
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
    thumb: '',
    cropPos: '50% 50%',
    sampleCap: '',
    socialDesc: '',
    outputPath: 'C:/out/c1.mp4'
  }
];

describe('useStudioStore — Clean Boot & Studio Workflows', () => {
  it('boots into Setup Wizard on first launch in English with zero preloaded dummy data', () => {
    const s = useStudioStore.getState();
    expect(s.lang).toBe('en');
    expect(s.setupCompleted).toBe(false);
    expect(s.route).toBe('onboarding');
    expect(s.projects).toEqual([]);
    expect(s.highlights).toEqual([]);
    expect(s.clips).toEqual([]);
    expect(s.queue).toEqual([]);
    expect(s.calendarPosts).toEqual([]);
    expect(s.youtubeAccounts).toEqual([]);
    expect(s.youtubeDefaultPublishTime).toBe('19:00');
    expect(s.youtubeDefaultVisibility).toBe('public');
    expect(s.calendarTargetAccountId).toBe('');
    expect(s.create.url).toBe('');
    expect(s.create.aiModel).toBe('');
    expect(s.onboarding.apiKey).toBe('');
    expect(s.onboarding.model).toBe('');
    expect(s.onboarding.availableModels).toEqual([]);
  });

  it('completes onboarding and transitions to create screen', () => {
    useStudioStore.getState().completeSetup();
    const s = useStudioStore.getState();
    expect(s.setupCompleted).toBe(true);
    expect(s.route).toBe('create');
  });

  it('syncs GPU acceleration toggle with render encoder selection', () => {
    useStudioStore.getState().setGpuAccelerationEnabled(false);
    expect(useStudioStore.getState().gpuAccelerationEnabled).toBe(false);
    expect(useStudioStore.getState().renderConfig.encoder).toBe('cpu');

    useStudioStore.getState().setGpuAccelerationEnabled(true);
    expect(useStudioStore.getState().gpuAccelerationEnabled).toBe(true);
    expect(useStudioStore.getState().renderConfig.encoder).toBe('auto');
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
      useStudioStore.getState().patchActiveStyle({ captionPreset: 'neon_glow' });

      const s = useStudioStore.getState();
      expect(s.styleGlobal.captionPreset).toBe(beforeGlobal);
      expect(s.styleOverrides.h1?.captionPreset).toBe('neon_glow');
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

    it('seeds batch render jobs, records outputPath on done, and auto-adds rendered clip to Clips library', () => {
      useStudioStore.getState().launchBatchRender();
      expect(useStudioStore.getState().queue.some((j) => j.id === 'j_h1')).toBe(true);

      useStudioStore.getState().applyRenderProgressEvent({
        jobId: 'j_h1',
        title: 'Sample Highlight One',
        stage: 'Completed · MP4 ready',
        progress: 100,
        status: 'done',
        encoder: 'nvenc',
        outputPath: 'C:/exports/sample_1.mp4'
      });

      const finishedJob = useStudioStore.getState().queue.find((j) => j.id === 'j_h1');
      expect(finishedJob?.outputPath).toBe('C:/exports/sample_1.mp4');
      expect(useStudioStore.getState().clips.some((c) => c.outputPath === 'C:/exports/sample_1.mp4')).toBe(true);

      useStudioStore.getState().clearCompletedJobs();
      expect(useStudioStore.getState().queue.some((j) => j.status === 'done')).toBe(false);
    });

    it('schedules a rendered clip onto a calendar day and updates its status', () => {
      useStudioStore.getState().scheduleClipToDay('c1', 15, '20:00');
      const s = useStudioStore.getState();
      expect(s.clips.find((c) => c.id === 'c1')?.status).toBe('scheduled');
      expect(s.calendarPosts.some((p) => p.day === 15 && p.time === '20:00')).toBe(true);
    });

    it('removes manual speaker override state/actions for 100% automatic framing', () => {
      const s = useStudioStore.getState() as unknown as Record<string, unknown>;
      expect(s.setHighlightSpeaker).toBeUndefined();
      expect((s.styleGlobal as Record<string, unknown>).speakerKeyframes).toBeUndefined();
    });

    it('mapStyleToPythonOptions forwards every StyleConfig control, exact caption_pos_y, 8 caption presets, 6 hook styles, and normalizes legacy IDs', () => {
      const allCaptionPresets: Exclude<CaptionPresetId, 'none'>[] = [
        'viral_pop',
        'box_highlight',
        'beast_punch',
        'neon_glow',
        'fire_karaoke',
        'golden_luxury',
        'clean_minimal',
        'gaming_arcade'
      ];
      for (const preset of allCaptionPresets) {
        const mapped = mapStyleToPythonOptions(
          { ...DEFAULT_STYLE_GLOBAL, captionPreset: preset },
          { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
        );
        expect(mapped.captions_enabled).toBe(true);
        expect(mapped.caption_style).toBe(preset);
      }

      const noneMapped = mapStyleToPythonOptions(
        { ...DEFAULT_STYLE_GLOBAL, captionPreset: 'none' },
        { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
      );
      expect(noneMapped.captions_enabled).toBe(false);

      const allHookStyles: Exclude<HookStyleId, 'none'>[] = [
        'bold_headline',
        'highlight_tape',
        'glass_dark',
        'breaking_banner',
        'neon_pill',
        'clean_outline'
      ];
      for (const hs of allHookStyles) {
        const mapped = mapStyleToPythonOptions(
          { ...DEFAULT_STYLE_GLOBAL, hookStyle: hs, hookAccentColor: '#38BDF8' },
          { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
        );
        expect(mapped.hook_enabled).toBe(true);
        expect(mapped.hook_style).toBe(hs);
        expect(mapped.hook_accent_color).toBe('#38BDF8');
      }

      const fullMapped = mapStyleToPythonOptions(
        {
          ...DEFAULT_STYLE_GLOBAL,
          ratio: '4:5',
          reframeMode: 'split',
          smoothing: 58,
          autoSplit2: false,
          facecamCorner: 'top-left',
          captionPreset: 'box_highlight',
          captionFont: 'Anton',
          captionSize: 72,
          captionCase: 'title',
          oneLineStrict: true,
          captionPosY: 68,
          syncOffset: -0.35,
          autoEmoji: false,
          highlightKeywords: true,
          translateLang: 'id',
          hookStyle: 'neon_pill',
          hookAccentColor: '#C084FC',
          hookDuration: '10s',
          watermarkText: '@larc',
          watermarkOpacity: 75,
          watermarkPos: 'top-left',
          creditText: 'Source: {channel}',
          bgmName: 'D:/bgm.mp3',
          bgmVolume: 22,
          bgmStart: 6,
          bgmFade: false,
          sfxName: 'D:/sfx.wav',
          sfxVolume: 80,
          voiceBoost: 140
        },
        {
          useGpu: true,
          encoder: 'nvenc',
          mode: 'merge',
          quality: '4k',
          paddingBefore: 1.5,
          paddingAfter: 2.5,
          filePrefix: 'Pre_',
          fileSuffix: '_Fin',
          outputFolder: 'D:/Out'
        }
      );

      expect(fullMapped.aspect_ratio).toBe('4:5');
      expect(fullMapped.reframe_mode).toBe('streamer_split');
      expect(fullMapped.smoothing).toBe(58);
      expect(fullMapped.auto_split_2).toBe(false);
      expect(fullMapped.facecam_corner).toBe('top-left');
      expect(fullMapped.caption_pos_y).toBe(68);
      expect(fullMapped.caption_font).toBe('Anton');
      expect(fullMapped.caption_font_size).toBe(72);
      expect(fullMapped.caption_case).toBe('title');
      expect(fullMapped.one_line_strict).toBe(true);
      expect(fullMapped.sync_offset).toBeCloseTo(-0.35);
      expect(fullMapped.auto_emoji).toBe(false);
      expect(fullMapped.highlight_keywords).toBe(true);
      expect(fullMapped.translate_lang).toBe('id');
      expect(fullMapped.hook_style).toBe('neon_pill');
      expect(fullMapped.hook_accent_color).toBe('#C084FC');
      expect(fullMapped.hook_duration).toBe(10.0);
      expect(fullMapped.credit_text).toBe('Source: {channel}');
      expect(fullMapped.watermark_text).toBe('@larc');
      expect(fullMapped.voice_boost).toBeCloseTo(1.4);

      const origMapped = mapStyleToPythonOptions(
        { ...DEFAULT_STYLE_GLOBAL, ratio: '9:16', reframeMode: 'original' },
        { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
      );
      expect(origMapped.reframe_mode).toBe('original');
      expect(origMapped.aspect_ratio).toBe('16:9');

      // Legacy persisted preset IDs normalize cleanly
      expect(normalizeCaptionPresetId('cyber_violet')).toBe('neon_glow');
      expect(normalizeCaptionPresetId('fire_crimson')).toBe('fire_karaoke');
      expect(normalizeCaptionPresetId('electric_cyan')).toBe('box_highlight');
      expect(normalizeCaptionPresetId('golden_aura')).toBe('golden_luxury');
      expect(normalizeHookStyleId('viral_box')).toBe('highlight_tape');
      expect(normalizeHookStyleId('clean_card')).toBe('bold_headline');
      expect(normalizeHookStyleId('minimal_bold')).toBe('glass_dark');
    });

    it('matches Live Preview for watermark/credit precedence and transparent center_blur foreground', () => {
      // 1. bottom-right watermark avoids colliding with credit by moving credit_position to bottom-left
      const bottomRightMapped = mapStyleToPythonOptions(
        {
          ...DEFAULT_STYLE_GLOBAL,
          watermarkType: 'text',
          watermarkText: '@larc',
          watermarkPos: 'bottom-right',
          creditText: 'Source: {channel}'
        },
        { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
      );
      expect(bottomRightMapped.watermark_position).toBe('bottom-right');
      expect(bottomRightMapped.credit_position).toBe('bottom-left');
      expect(bottomRightMapped.credit_enabled).toBe(true);
      expect(bottomRightMapped.credit_text).toBe('Source: {channel}');

      // 2. image logo hides stale watermarkText when creditText is blank (prevents overlapping logo.png + credit.png)
      const imageLogoMapped = mapStyleToPythonOptions(
        {
          ...DEFAULT_STYLE_GLOBAL,
          watermarkType: 'image',
          watermarkLogoPath: 'C:/assets/logo.png',
          watermarkPos: 'top-right',
          watermarkText: '@stale_handle',
          creditText: ''
        },
        { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
      );
      expect(imageLogoMapped.logo_path).toBe('C:/assets/logo.png');
      expect(imageLogoMapped.logo_position).toBe('top-right');
      expect(imageLogoMapped.watermark_text).toBe('');
      expect(imageLogoMapped.credit_enabled).toBe(false);
      expect(imageLogoMapped.credit_text).toBe('');

      // 3. image logo + explicit creditText keeps logo and places credit cleanly (and avoids bottom-right collision)
      const imageAndCreditMapped = mapStyleToPythonOptions(
        {
          ...DEFAULT_STYLE_GLOBAL,
          watermarkType: 'image',
          watermarkLogoPath: 'C:/assets/logo.png',
          watermarkPos: 'bottom-right',
          watermarkText: '@stale_handle',
          creditText: 'Clip: {title}'
        },
        { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
      );
      expect(imageAndCreditMapped.logo_path).toBe('C:/assets/logo.png');
      expect(imageAndCreditMapped.watermark_text).toBe('');
      expect(imageAndCreditMapped.credit_enabled).toBe(true);
      expect(imageAndCreditMapped.credit_text).toBe('Clip: {title}');
      expect(imageAndCreditMapped.credit_position).toBe('bottom-left');

      // 4. center_blur preview foreground must use transparent background rather than black letterbox bars
      const styleCss = fs.readFileSync(path.resolve(process.cwd(), 'src/styles/studio.css'), 'utf8');
      const styleScreenSrc = fs.readFileSync(
        path.resolve(process.cwd(), 'src/screens/StyleScreen.tsx'),
        'utf8'
      );
      expect(styleCss).toMatch(/\.preview-video-main\.is-blur-fg\s*\{[^}]*object-fit:\s*contain;[^}]*background:\s*transparent;/);
      expect(styleScreenSrc).toContain("const isLetterbox = effectiveMode === 'center_black';");
      expect(styleScreenSrc).toContain("const isBlurFg = effectiveMode === 'center_blur';");
    });

    it('uses v0.4.0 default clip padding (1.5s before / 2.5s after)', () => {
      const s = useStudioStore.getState();
      expect(s.clipPaddingBefore).toBe(1.5);
      expect(s.clipPaddingAfter).toBe(2.5);
    });
  });

  describe('Task 8 persistence: saveSessionHighlights, debounced trim auto-save & AppData Brand Kits migration', () => {
    const originalWindow = (globalThis as any).window;
    const originalLocalStorage = (globalThis as any).localStorage;
    let invokeMock: ReturnType<typeof vi.fn>;
    let storageMap: Map<string, string>;

    beforeEach(() => {
      invokeMock = vi.fn();
      storageMap = new Map<string, string>();
      (globalThis as any).localStorage = {
        getItem: (k: string) => storageMap.get(k) ?? null,
        setItem: (k: string, v: string) => {
          storageMap.set(k, String(v));
        },
        removeItem: (k: string) => {
          storageMap.delete(k);
        },
        clear: () => {
          storageMap.clear();
        }
      };
      (globalThis as any).window = {
        ...(originalWindow || {}),
        __TAURI_INTERNALS__: {
          invoke: invokeMock,
          convertFileSrc: (p: string) => `asset://localhost/${encodeURIComponent(p)}`
        }
      };
    });

    afterEach(() => {
      if (originalWindow === undefined) {
        delete (globalThis as any).window;
      } else {
        (globalThis as any).window = originalWindow;
      }
      if (originalLocalStorage === undefined) {
        delete (globalThis as any).localStorage;
      } else {
        (globalThis as any).localStorage = originalLocalStorage;
      }
      vi.restoreAllMocks();
    });

    it('saveSessionHighlights invokes native save_session_highlights_fast with snake_case trim bounds and loadSession restores aiStartSec/aiEndSec', async () => {
      invokeMock.mockResolvedValueOnce({ saved: true, highlight_count: 1 });

      const edited: Highlight[] = [
        {
          ...TEST_HIGHLIGHTS[0],
          startSec: 115,
          endSec: 210,
          aiStartSec: 120,
          aiEndSec: 205,
          selected: false
        }
      ];

      await studioApi.saveSessionHighlights('C:/sessions/s1', edited);
      expect(invokeMock).toHaveBeenCalledTimes(1);
      expect(invokeMock.mock.calls[0][0]).toBe('save_session_highlights_fast');
      expect(invokeMock.mock.calls[0][1]).toEqual({
        sessionDir: 'C:/sessions/s1',
        highlights: [
          expect.objectContaining({
            id: 'h1',
            start_seconds: 115,
            end_seconds: 210,
            ai_start_seconds: 120,
            ai_end_seconds: 205,
            selected: false
          })
        ]
      });

      invokeMock.mockResolvedValueOnce({
        session: {
          session_id: 's1',
          session_dir: 'C:/sessions/s1',
          source_url: 'https://youtu.be/abc',
          title: 'Demo',
          duration: 300,
          highlights: [
            {
              id: 'h1',
              title: 'Sample Highlight One',
              start_seconds: 115,
              end_seconds: 210,
              ai_start_seconds: 120,
              ai_end_seconds: 205,
              selected: false
            }
          ]
        },
        segments: [],
        words: []
      });
      const loaded = await studioApi.loadSession('C:/sessions/s1');
      expect(loaded.highlights[0].startSec).toBe(115);
      expect(loaded.highlights[0].endSec).toBe(210);
      expect(loaded.highlights[0].aiStartSec).toBe(120);
      expect(loaded.highlights[0].aiEndSec).toBe(205);
      expect(loaded.highlights[0].selected).toBe(false);
    });

    it('migrates legacy localStorage lc_brand_kits into AppData once via Rust commands and routes save/delete to AppData', async () => {
      const legacyKit = {
        id: 'bk_legacy',
        name: 'Legacy Kit',
        isDefault: true,
        payloadJson: JSON.stringify({ id: 'bk_legacy', name: 'Legacy Kit', isDefault: true })
      };
      storageMap.set('lc_brand_kits', JSON.stringify([legacyKit]));

      const diskState: typeof legacyKit[] = [];
      invokeMock.mockImplementation(async (cmd: string, args?: any) => {
        if (cmd === 'load_brand_kits') return [...diskState];
        if (cmd === 'save_brand_kit') {
          const idx = diskState.findIndex((k) => k.id === args.kit.id);
          if (idx >= 0) diskState[idx] = args.kit;
          else diskState.push(args.kit);
          return [...diskState];
        }
        if (cmd === 'delete_brand_kit') {
          const idx = diskState.findIndex((k) => k.id === args.id);
          if (idx >= 0) diskState.splice(idx, 1);
          return [...diskState];
        }
        return null;
      });

      const migrated = await studioApi.dbListBrandKits();
      expect(migrated).toHaveLength(1);
      expect(migrated[0].id).toBe('bk_legacy');
      expect(invokeMock).toHaveBeenCalledWith('save_brand_kit', { kit: legacyKit }, undefined);

      // Deleting migrated kit must NOT re-migrate it on subsequent load
      await studioApi.dbDeleteBrandKit('bk_legacy');
      expect(invokeMock).toHaveBeenCalledWith('delete_brand_kit', { id: 'bk_legacy' }, undefined);
      const afterDelete = await studioApi.dbListBrandKits();
      expect(afterDelete).toHaveLength(0);

      // Saving a new kit routes directly to save_brand_kit
      const newKit = {
        id: 'bk_new',
        name: 'Studio Kit',
        isDefault: false,
        payloadJson: JSON.stringify({ id: 'bk_new', name: 'Studio Kit', isDefault: false })
      };
      await studioApi.dbSaveBrandKit(newKit);
      expect(invokeMock).toHaveBeenCalledWith('save_brand_kit', { kit: newKit }, undefined);
      expect((await studioApi.dbListBrandKits()).map((k) => k.id)).toEqual(['bk_new']);
    });

    it('saveSessionHighlights rethrows root-escape errors without sidecar fallback', async () => {
      invokeMock.mockRejectedValueOnce(
        'Access denied: session_dir resolves outside configured sessions directory.'
      );
      await expect(
        studioApi.saveSessionHighlights('C:/outside/evil', TEST_HIGHLIGHTS)
      ).rejects.toContain('Access denied');
      expect(invokeMock).toHaveBeenCalledTimes(1);
    });

    it('wires 400ms debounced trim auto-save in HighlightsScreen with hydration/session-switch guard', () => {
      const hlSrc = fs.readFileSync(
        path.resolve(process.cwd(), 'src/screens/HighlightsScreen.tsx'),
        'utf8'
      );
      expect(hlSrc).toContain('saveSessionHighlights');
      expect(hlSrc).toContain('400');
      expect(hlSrc).toContain('autoSaveSessionDirRef');
    });
  });
});
