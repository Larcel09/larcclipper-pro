import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { buildCaptionGroups, buildCaptionLine, getActiveCaptionGroup } from '@/lib/captionEngine';
import {
  DEFAULT_STYLE_GLOBAL,
  OUTPUT_LANGUAGE_CODES,
  formatOutputLanguageLabel,
  groupSubtitleTracks,
  normalizeCaptionPresetId,
  normalizeHookStyleId,
  sanitizeHexColor
} from '@/lib/defaults';
import { enLocale } from '@/i18n/locales/en';
import { idLocale } from '@/i18n/locales/id';
import {
  StyleScreen,
  clampHookPreviewPosition,
  computePreviewCaptionPx,
  createAudioPreviewController,
  isAudioAbortError
} from '@/screens/StyleScreen';
import { buildRenderOptions, isValidAiBaseUrl, studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { ClipItem, Highlight, SubtitleTrack } from '@/types/domain';

describe('Frontend Bridge, Store & UI Debugging Regressions', () => {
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
  });

  afterEach(() => {
    if (originalWindow === undefined) {
      delete (globalThis as any).window;
    } else {
      (globalThis as any).window = originalWindow;
    }
    vi.restoreAllMocks();
  });

  it('loadSession preserves source_url in metadata.url when backend session omits raw url key', async () => {
    invokeMock.mockResolvedValueOnce({
      session: {
        session_id: '20261205_abc',
        session_dir: 'C:/sessions/20261205_abc',
        video_id: 'abc',
        source_type: 'url',
        source_url: 'https://www.youtube.com/watch?v=abc12345678',
        title: 'Saved Podcast',
        channel: 'Channel X',
        duration: 600,
        highlights: []
      },
      segments: []
    });

    const loaded = await studioApi.loadSession('C:/sessions/20261205_abc');
    expect(loaded.metadata.url).toBe('https://www.youtube.com/watch?v=abc12345678');
  });

  it('startBatchRender wires preset colors, entire hook duration, explicit encoder, per-clip overrides & clean titles', async () => {
    invokeMock.mockResolvedValueOnce({
      session_dir: 'C:/sessions/s1',
      rendered: [],
      failed: [],
      total_requested: 2,
      total_completed: 0
    });

    const highlights: Highlight[] = [
      {
        id: 'hl_1',
        startSec: 10,
        endSec: 45,
        startTime: '00:00:10,000',
        endTime: '00:00:45,000',
        aiStartSec: 10,
        aiEndSec: 45,
        title: 'Clip 1',
        description: 'Desc 1',
        virality_score: 9,
        hook_text: 'Hook 1',
        selected: true,
        words: ['Hook', '1']
      },
      {
        id: 'hl_2',
        startSec: 60,
        endSec: 100,
        startTime: '00:01:00,000',
        endTime: '00:01:40,000',
        aiStartSec: 60,
        aiEndSec: 100,
        title: 'Clip 10',
        description: 'Desc 2',
        virality_score: 8,
        hook_text: 'Hook 2',
        selected: true,
        words: ['Hook', '2']
      }
    ];

    await studioApi.startBatchRender(highlights, 'amf', {
      sessionDir: 'C:/sessions/s1',
      sourceUrlOrPath: 'https://www.youtube.com/watch?v=abc12345678',
      videoTitle: 'Demo',
      filePrefix: 'Larc_',
      fileSuffix: '_1080p',
      outputFolder: 'D:/Exports',
      styleGlobal: {
        ...DEFAULT_STYLE_GLOBAL,
        captionPreset: 'fire_karaoke',
        captionCase: 'lower',
        hookDuration: 'entire'
      },
      styleOverrides: {
        hl_2: {
          ...DEFAULT_STYLE_GLOBAL,
          reframeMode: 'center_blur',
          captionPreset: 'beast_punch'
        }
      }
    });

    const [, payload] = invokeMock.mock.calls[0];
    expect(payload.command).toBe('process_selected_highlights');
    // Hook duration 'entire' must map to 0 (entire clip), NOT 3.5s
    expect(payload.params.options.hook_duration).toBe(0);
    // Explicit encoder must be forwarded
    expect(payload.params.options.encoder).toBe('amf');
    // Preset highlight color for fire_karaoke (#FB7185) & caption_case must be passed
    expect(payload.params.options.caption_highlight_color).toBe('#FB7185');
    expect(payload.params.options.caption_case).toBe('lower');
    // filePrefix/fileSuffix must NOT pollute display highlight.title
    expect(payload.params.highlights[0].title).toBe('Clip 1');
    expect(payload.params.options.file_prefix).toBe('Larc_');
    expect(payload.params.options.file_suffix).toBe('_1080p');
    expect(payload.params.options.output_dir).toBe('D:/Exports');
    // Per-clip override for hl_2 must be forwarded
    expect(payload.params.highlights[1].options?.reframe_mode).toBe('center_blur');
    expect(payload.params.highlights[1].options?.caption_highlight_color).toBe('#4ADE80');
  });

  it('analyzeHighlights preserves 15_45 and auto duration presets and forwards custom analysis range', async () => {
    invokeMock.mockResolvedValueOnce({
      session_id: 's1',
      session_dir: 'C:/sessions/s1',
      video: { title: 'V', url: 'https://youtu.be/abc', duration: 300 },
      segments: [],
      highlights: [],
      model: 'gpt-4o-mini'
    });

    await studioApi.analyzeHighlights({
      url: 'https://youtu.be/abc',
      baseUrl: 'https://api.openai.com/v1',
      model: 'gpt-4o-mini',
      fallbackModels: [],
      numClips: 4,
      outputLanguage: 'auto',
      subtitleLang: 'en',
      durationPreset: '15_45',
      rangeStart: '02:00',
      rangeEnd: '05:00'
    });

    const [, payload] = invokeMock.mock.calls[0];
    expect(payload.params.duration_preset).toBe('15_45');
    expect(payload.params.range_start).toBe('02:00');
    expect(payload.params.range_end).toBe('05:00');
  });

  it('patchConfig calls atomic Rust patch_app_config instead of racy client read-modify-write', async () => {
    invokeMock.mockResolvedValueOnce({ ai_provider: 'groq' });
    await studioApi.patchConfig({ ai_provider: 'groq' });
    expect(invokeMock).toHaveBeenCalledTimes(1);
    expect(invokeMock.mock.calls[0][0]).toBe('patch_app_config');
    expect(invokeMock.mock.calls[0][1]).toEqual({ patch: { ai_provider: 'groq' } });
  });

  it('finalizeBatchRender matches clips by highlightId without substring title collision (Clip 1 vs Clip 10)', () => {
    useStudioStore.setState({
      queue: [
        {
          id: 'j_hl_1',
          highlightId: 'hl_1',
          title: 'Clip 1',
          stage: 'Queued',
          progress: 5,
          status: 'waiting',
          encoder: 'libx264',
          outputPath: null
        },
        {
          id: 'j_hl_2',
          highlightId: 'hl_2',
          title: 'Clip 10',
          stage: 'Queued',
          progress: 5,
          status: 'waiting',
          encoder: 'libx264',
          outputPath: null
        }
      ],
      clips: []
    });

    const rendered: ClipItem[] = [
      {
        id: 's__clip_02',
        highlightId: 'hl_2',
        projectId: 's',
        project: 'Demo',
        title: 'Clip 10',
        duration: '0:40',
        score: 8,
        status: 'rendered',
        date: '2026-12-05',
        thumb: '',
        cropPos: '50% 42%',
        sampleCap: '',
        socialDesc: '',
        outputPath: 'C:/out/clip_10.mp4'
      },
      {
        id: 's__clip_01',
        highlightId: 'hl_1',
        projectId: 's',
        project: 'Demo',
        title: 'Clip 1',
        duration: '0:35',
        score: 9,
        status: 'rendered',
        date: '2026-12-05',
        thumb: '',
        cropPos: '50% 42%',
        sampleCap: '',
        socialDesc: '',
        outputPath: 'C:/out/clip_01.mp4'
      }
    ];

    useStudioStore.getState().finalizeBatchRender(rendered, []);
    const q1 = useStudioStore.getState().queue.find((q) => q.id === 'j_hl_1');
    const q2 = useStudioStore.getState().queue.find((q) => q.id === 'j_hl_2');
    expect(q1?.outputPath).toBe('C:/out/clip_01.mp4');
    expect(q2?.outputPath).toBe('C:/out/clip_10.mp4');
  });

  it('keeps frameless window controls visible below 1220px viewport width', () => {
    const css = fs.readFileSync(path.resolve(process.cwd(), 'src/styles/studio.css'), 'utf8');
    expect(css).not.toMatch(/\.corner-window-controls\s*\{\s*display:\s*none;/);
  });

  it('clamps highlight endSec to video metadata duration when nudging or applying trimmer presets', () => {
    useStudioStore.setState({
      create: {
        ...useStudioStore.getState().create,
        metadata: {
          url: 'https://youtu.be/abc',
          source: 'youtube',
          title: 'Short Video',
          channel: 'Chan',
          durationSec: 120,
          thumbnail: '',
          subtitleLangs: [],
          subtitleTracks: [],
          origCaptionCode: null,
          heatmap: []
        }
      },
      highlights: [
        {
          id: 'h_clamp',
          startSec: 80,
          endSec: 115,
          startTime: '00:01:20,000',
          endTime: '00:01:55,000',
          aiStartSec: 80,
          aiEndSec: 115,
          title: 'End Clip',
          description: '',
          virality_score: 8,
          hook_text: 'Hook',
          selected: true,
          words: ['Hook']
        }
      ]
    });

    useStudioStore.getState().nudgeHighlightTime('h_clamp', 'endSec', 30);
    expect(useStudioStore.getState().highlights[0].endSec).toBeLessThanOrEqual(120);

    useStudioStore.getState().applyTrimmerPreset('h_clamp', '60s');
    expect(useStudioStore.getState().highlights[0].endSec).toBeLessThanOrEqual(120);
  });

  it('forwards Audio tab BGM/SFX/voiceBoost options and calls real Rust cancel_sidecar_jobs', async () => {
    invokeMock.mockResolvedValueOnce({
      session_dir: 'C:/sessions/s1',
      rendered: [],
      failed: [],
      total_requested: 1,
      total_completed: 0
    });

    const hl: Highlight = {
      id: 'hl_audio',
      startSec: 0,
      endSec: 20,
      startTime: '00:00:00,000',
      endTime: '00:00:20,000',
      aiStartSec: 0,
      aiEndSec: 20,
      title: 'Audio Test',
      description: '',
      virality_score: 8,
      hook_text: 'Audio',
      selected: true,
      words: ['Audio']
    };

    await studioApi.startBatchRender([hl], 'cpu', {
      sessionDir: 'C:/sessions/s1',
      sourceUrlOrPath: 'C:/video.mp4',
      styleGlobal: {
        ...DEFAULT_STYLE_GLOBAL,
        bgmName: 'C:/music/lofi.mp3',
        bgmVolume: 25,
        bgmStart: 4,
        bgmFade: true,
        sfxName: 'C:/sfx/pop.wav',
        sfxVolume: 70,
        voiceBoost: 135
      }
    });

    const [, renderPayload] = invokeMock.mock.calls[0];
    expect(renderPayload.params.options.bgm_path).toBe('C:/music/lofi.mp3');
    expect(renderPayload.params.options.bgm_volume).toBeCloseTo(0.25);
    expect(renderPayload.params.options.bgm_start).toBe(4);
    expect(renderPayload.params.options.bgm_fade).toBe(true);
    expect(renderPayload.params.options.sfx_path).toBe('C:/sfx/pop.wav');
    expect(renderPayload.params.options.sfx_volume).toBeCloseTo(0.7);
    expect(renderPayload.params.options.voice_boost).toBeCloseTo(1.35);

    invokeMock.mockResolvedValueOnce(1);
    await studioApi.cancelRenderJob('j_hl_audio');
    expect(invokeMock.mock.calls[1][0]).toBe('cancel_sidecar_jobs');
    expect(invokeMock.mock.calls[1][1]).toEqual({ tag: 'render' });

    invokeMock.mockResolvedValueOnce(1);
    await studioApi.cancelAnalysis();
    expect(invokeMock.mock.calls[2][0]).toBe('cancel_sidecar_jobs');
    expect(invokeMock.mock.calls[2][1]).toEqual({ tag: 'analyze' });
  });

  it('does not falsely promise built-in local Whisper in dropzone or dependencies copy', () => {
    expect(enLocale.create.dropSub.toLowerCase()).not.toContain('whisper');
    expect(idLocale.create.dropSub.toLowerCase()).not.toContain('whisper');
    expect(enLocale.settings.engineEmptyHint.toLowerCase()).not.toContain('whisper');
    expect(idLocale.settings.engineEmptyHint.toLowerCase()).not.toContain('whisper');
    // Ensure clean LarcClipper Pro branding and no Fixed-next-to-exe badge remains
    expect(enLocale.themes.crimson).toBe('Studio Crimson');
    expect(idLocale.themes.crimson).toBe('Studio Crimson');
    expect(enLocale.settings.lockedBadge).toBe('Locked · Production Default');
    const depsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/components/settings/DependenciesManager.tsx'),
      'utf8'
    );
    expect(depsSrc).not.toContain('binariesDirFixedBadge');
  });

  it('avoids duplicate GpuAccelerationCard in SettingsScreen, fixes Dark/Light nav icon, and adds smooth theme transitions', () => {
    const settingsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/SettingsScreen.tsx'),
      'utf8'
    );
    const gpuCardMatches = settingsSrc.match(/<GpuAccelerationCard\s*\/>/g) ?? [];
    expect(gpuCardMatches.length).toBe(1);

    const navSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/components/layout/FloatingPillNav.tsx'),
      'utf8'
    );
    // Dark mode displays Moon icon, Light mode displays Sun icon
    expect(navSrc).toMatch(/mode\s*===\s*'dark'\s*\?\s*<Moon/);

    const css = fs.readFileSync(path.resolve(process.cwd(), 'src/styles/studio.css'), 'utf8');
    expect(css).toContain('::view-transition-new(root)');
    expect(css).toContain('theme-transitioning');

    // All 4 themes must share uniform typography tokens so switching themes causes zero layout shift
    const tokensCss = fs.readFileSync(path.resolve(process.cwd(), 'src/styles/tokens.css'), 'utf8');
    const themeBlocks = tokensCss.split(/html\[data-theme=/).slice(1);
    expect(themeBlocks.length).toBe(8);
    for (const block of themeBlocks) {
      const body = block.split('}')[0];
      expect(body).not.toContain('--font-sans:');
      expect(body).not.toContain('--font-display:');
    }

    const renderSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/RenderScreen.tsx'),
      'utf8'
    );
    // RenderScreen must not hardcode static vendor names into a fixed encoder grid
    expect(renderSrc).not.toContain("name: 'Intel QuickSync'");
  });

  it('starts with empty encoder list and maps only dynamically detected encoders', async () => {
    expect(useStudioStore.getState().runtime.gpuEncoders).toEqual([]);

    invokeMock.mockResolvedValueOnce({
      available: true,
      hardware_detected: true,
      ffmpeg_installed: true,
      encoder: 'h264_nvenc',
      gpu_type: 'nvidia',
      gpu_name: 'NVIDIA GeForce GTX 1050',
      hardware_gpus: [{ name: 'NVIDIA GeForce GTX 1050', vendor: 'nvidia' }],
      encoders: [
        { id: 'h264_nvenc', label: 'NVIDIA NVENC', vendor: 'nvidia', available: true, error: null }
      ],
      status_message: 'NVIDIA GeForce GTX 1050 ready (h264_nvenc)'
    });

    const report = await studioApi.detectGpuReport();
    expect(report?.encoders.map((e) => e.id)).toEqual(['nvenc', 'cpu']);
    expect(report?.recommendedCodec).toBe('h264_nvenc');
  });

  it('maps all 6 reframe modes (original, streamer_split, corner_pip + facecamCorner) and removes manual speaker override', async () => {
    invokeMock.mockResolvedValue({
      session_dir: 'C:/sessions/s1',
      rendered: [],
      failed: [],
      total_requested: 1,
      total_completed: 0
    });

    const hl: Highlight = {
      id: 'hl_reframe',
      startSec: 0,
      endSec: 25,
      startTime: '00:00:00,000',
      endTime: '00:00:25,000',
      aiStartSec: 0,
      aiEndSec: 25,
      title: 'Reframe Test',
      description: '',
      virality_score: 8,
      hook_text: 'Reframe',
      selected: true,
      words: ['Reframe']
    };

    await studioApi.startBatchRender([hl], 'cpu', {
      sessionDir: 'C:/sessions/s1',
      sourceUrlOrPath: 'C:/video.mp4',
      styleGlobal: {
        ...DEFAULT_STYLE_GLOBAL,
        reframeMode: 'split',
        smoothing: 60,
        autoSplit2: true
      }
    });
    expect(invokeMock.mock.calls[0][1].params.options.reframe_mode).toBe('streamer_split');
    expect(invokeMock.mock.calls[0][1].params.options.smoothing).toBe(60);
    expect(invokeMock.mock.calls[0][1].params.options.auto_split_2).toBe(true);

    await studioApi.startBatchRender([hl], 'cpu', {
      sessionDir: 'C:/sessions/s1',
      sourceUrlOrPath: 'C:/video.mp4',
      styleGlobal: {
        ...DEFAULT_STYLE_GLOBAL,
        reframeMode: 'pip',
        facecamCorner: 'top-left'
      }
    });
    expect(invokeMock.mock.calls[1][1].params.options.reframe_mode).toBe('corner_pip');
    expect(invokeMock.mock.calls[1][1].params.options.facecam_corner).toBe('top-left');

    await studioApi.startBatchRender([hl], 'cpu', {
      sessionDir: 'C:/sessions/s1',
      sourceUrlOrPath: 'C:/video.mp4',
      styleGlobal: {
        ...DEFAULT_STYLE_GLOBAL,
        ratio: '9:16',
        reframeMode: 'original' as any
      }
    });
    expect(invokeMock.mock.calls[2][1].params.options.reframe_mode).toBe('original');
    expect(invokeMock.mock.calls[2][1].params.options.aspect_ratio).toBe('16:9');

    const styleSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/StyleScreen.tsx'),
      'utf8'
    );
    expect(styleSrc).not.toContain('speakerOverride');
    expect(styleSrc).not.toContain('setHighlightSpeaker');
    expect(styleSrc).not.toContain('speakerPreset');
    expect(styleSrc).toContain('facecamCorner');
    expect(styleSrc).toContain('modeOriginal');
  });

  it('buildCaptionGroups & getActiveCaptionGroup sync word timings with syncOffset and return null in silence gaps', () => {
    const words = [
      { word: 'Halo', start: 1.0, end: 1.3 },
      { word: 'semua', start: 1.35, end: 1.7 },
      { word: 'selamat', start: 1.75, end: 2.1 },
      { word: 'datang', start: 3.2, end: 3.6 } // gap > 0.7s -> new group
    ];

    const groups = buildCaptionGroups(words, {
      wordsPerLine: 3,
      maxCharsPerLine: 28,
      syncOffset: 0.25
    });
    expect(groups.length).toBe(2);
    expect(groups[0].words.map((w) => w.word)).toEqual(['Halo', 'semua', 'selamat']);

    // Before shifted start (1.0 + 0.25 = 1.25): silence -> null (never hook_text)
    expect(getActiveCaptionGroup(groups, 0.5)).toBeNull();
    expect(getActiveCaptionGroup(groups, 1.2)).toBeNull();

    // Active word 1 ('semua') at 1.35 + 0.25 = 1.60 -> test at 1.65s
    const match1 = getActiveCaptionGroup(groups, 1.65);
    expect(match1).not.toBeNull();
    expect(match1?.activeWordIdx).toBe(1);
    expect(match1?.group.words[match1.activeWordIdx].word).toBe('semua');

    // Silence gap between 2.35s and 3.45s -> null
    expect(getActiveCaptionGroup(groups, 2.8)).toBeNull();

    // Second group at 3.50s
    const match2 = getActiveCaptionGroup(groups, 3.5);
    expect(match2?.activeWordIdx).toBe(0);
    expect(match2?.group.words[0].word).toBe('datang');
  });

  it('setHighlightsResult resets proxyLoading state, pauses playback, and stores word timings', () => {
    useStudioStore.setState({
      hlFilter: {
        ...useStudioStore.getState().hlFilter,
        playing: true
      },
      session: {
        ...useStudioStore.getState().session,
        id: 'old',
        dir: 'C:/sessions/old',
        proxyLoading: true,
        proxyProgress: 48,
        proxyMessage: 'Downloading 480p preview proxy'
      }
    });

    const words = [{ word: 'Halo', start: 1.0, end: 1.4 }];
    useStudioStore.getState().setHighlightsResult(
      [
        {
          id: 'hl_new',
          startSec: 1,
          endSec: 20,
          startTime: '00:00:01,000',
          endTime: '00:00:20,000',
          aiStartSec: 1,
          aiEndSec: 20,
          title: 'New Clip',
          description: '',
          virality_score: 9,
          hook_text: 'NEVER SHOWN AS SUBTITLE',
          selected: true,
          words: ['NEVER', 'SHOWN']
        }
      ],
      undefined,
      {
        id: 'new_sess',
        dir: 'C:/sessions/new_sess',
        segments: [],
        words,
        proxyPath: '',
        thumbs: []
      }
    );

    const state = useStudioStore.getState();
    expect(state.session.proxyLoading).toBe(false);
    expect(state.session.proxyProgress).toBe(0);
    expect(state.session.proxyMessage).toBe('');
    expect(state.session.words).toEqual(words);
    expect(state.hlFilter.playing).toBe(false);
  });

  it('HighlightsScreen fixes proxy self-cancellation & uses 60fps RAF captions; ClipsScreen removes overlays over real thumbs & shows reframeMode', async () => {
    const hlSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/HighlightsScreen.tsx'),
      'utf8'
    );
    expect(hlSrc).toContain('inFlightProxyDirRef');
    expect(hlSrc).not.toMatch(/\[\s*session\.dir\s*,\s*session\.proxyPath\s*,\s*session\.proxyLoading/);
    expect(hlSrc).toContain('requestAnimationFrame');
    expect(hlSrc).not.toContain('active.words.slice');

    const clipsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/ClipsScreen.tsx'),
      'utf8'
    );
    // .poster-mini-hook and .poster-mini-cap must only render when !c.thumb
    expect(clipsSrc).toContain('!c.thumb');
    expect(clipsSrc).not.toMatch(/\{\s*t\('style\.modeSpeaker'\)\s*\}/);

    const projectsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/ProjectsScreen.tsx'),
      'utf8'
    );
    expect(projectsSrc).toContain('openingSessionId');

    const createSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/CreateScreen.tsx'),
      'utf8'
    );
    expect(createSrc).toContain('openingSessionId');

    // api.ts routes loadSession/listSessions/listClips via fast native Rust commands + carries words & reframeMode
    invokeMock.mockResolvedValueOnce({
      sessions: [
        {
          session_id: 's_fast',
          session_dir: 'C:/sessions/s_fast',
          source_url: 'https://youtu.be/fast',
          title: 'Fast',
          duration: 120,
          highlight_count: 1,
          clip_count: 1
        }
      ]
    });
    const sessions = await studioApi.listSessions();
    expect(invokeMock.mock.calls[0][0]).toBe('list_sessions_fast');
    expect(sessions[0].id).toBe('s_fast');

    invokeMock.mockResolvedValueOnce({
      session: {
        session_id: 's_fast',
        session_dir: 'C:/sessions/s_fast',
        source_url: 'https://youtu.be/fast',
        title: 'Fast',
        duration: 120,
        highlights: []
      },
      segments: [],
      words: [{ word: 'Fast', start: 0.5, end: 0.9 }]
    });
    const loaded = await studioApi.loadSession('C:/sessions/s_fast');
    expect(invokeMock.mock.calls[1][0]).toBe('load_session_fast');
    expect(loaded.words).toEqual([{ word: 'Fast', start: 0.5, end: 0.9 }]);

    invokeMock.mockResolvedValueOnce({
      clips: [
        {
          id: 'c1',
          session_id: 's_fast',
          title: 'Clip One',
          duration_seconds: 25,
          reframe_mode: 'streamer_split',
          video_path: 'C:/sessions/s_fast/clips/c1/master.mp4',
          thumbnail_path: 'C:/sessions/s_fast/clips/c1/thumb.jpg'
        }
      ]
    });
    const clips = await studioApi.listClips();
    expect(invokeMock.mock.calls[2][0]).toBe('list_clips_fast');
    expect(clips[0].reframeMode).toBe('streamer_split');
  });

  it('exposes all 15 output languages, groups subtitle tracks into original/manual/auto, and includes cookies logout/SID guidance', () => {
    expect(OUTPUT_LANGUAGE_CODES).toEqual([
      'auto',
      'id',
      'en',
      'ms',
      'es',
      'fr',
      'de',
      'pt',
      'ja',
      'ko',
      'zh',
      'ar',
      'hi',
      'th',
      'vi'
    ]);
    expect(OUTPUT_LANGUAGE_CODES).toHaveLength(15);

    expect(formatOutputLanguageLabel('auto', 'en', 'Same as video')).toBe('Same as video');
    expect(formatOutputLanguageLabel('ja', 'en', 'Same as video')).toBe('Japanese');

    // Fallback when Intl.DisplayNames throws (e.g., stripped ICU data in a WebView)
    const origDisplayNames = Intl.DisplayNames;
    vi.stubGlobal('Intl', {
      ...Intl,
      DisplayNames: function ThrowingDisplayNames() {
        throw new Error('ICU unavailable');
      }
    });
    try {
      expect(formatOutputLanguageLabel('ja', 'en', 'Same as video')).toBe('Japanese');
      expect(formatOutputLanguageLabel('vi', 'id', 'Sama dengan video')).toBe('Vietnamese');
    } finally {
      vi.stubGlobal('Intl', { ...Intl, DisplayNames: origDisplayNames });
    }

    const tracks: SubtitleTrack[] = [
      { code: 'en', name: 'English', auto: false, hasJson3: true },
      { code: 'id', name: 'Indonesian', auto: false, hasJson3: true },
      { code: 'id-orig', name: 'Indonesian (Original)', auto: true, hasJson3: true },
      { code: 'en-US', name: 'English (US)', auto: true, hasJson3: true },
      { code: 'ja', name: 'Japanese', auto: true, hasJson3: false }
    ];
    const grouped = groupSubtitleTracks(tracks);
    expect(grouped.original.map((t) => t.code)).toEqual(['id-orig']);
    expect(grouped.manual.map((t) => t.code)).toEqual(['en', 'id']);
    expect(grouped.auto.map((t) => t.code)).toEqual(['en-US', 'ja']);

    const createSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/CreateScreen.tsx'),
      'utf8'
    );
    expect(createSrc).toContain('<optgroup');
    expect(createSrc).toContain('OUTPUT_LANGUAGE_CODES');
    expect(createSrc).toContain('groupSubtitleTracks');
    expect(createSrc).not.toContain("c.outputLang === 'id' ? 'Indonesian' : 'English'");

    expect(enLocale.onboarding.cookiesGuide3).toMatch(/SID.*HSID.*LOGIN_INFO/);
    expect(idLocale.onboarding.cookiesGuide3).toMatch(/SID.*HSID.*LOGIN_INFO/);
    expect(enLocale.onboarding.cookiesGuide4.toLowerCase()).toContain('do not log out');
    expect(idLocale.onboarding.cookiesGuide4.toLowerCase()).toContain('jangan logout');
  });

  it('wires YouTube progress listener, openYouTubeUrl, and YouTube startup hydration in App.tsx', async () => {
    invokeMock.mockResolvedValueOnce(undefined);
    await studioApi.openYouTubeUrl('https://youtu.be/dQw4w9WgXcQ');
    expect(invokeMock).toHaveBeenCalledWith(
      'open_youtube_url',
      { url: 'https://youtu.be/dQw4w9WgXcQ' },
      undefined
    );

    useStudioStore.getState().setYouTubeUploadProgress({
      clipId: 'c1',
      stage: 'waiting_user_action',
      percent: 72,
      message: 'Complete Monetization / Ad Suitability in YouTube Studio'
    });
    expect(useStudioStore.getState().youtubeUploadProgress).toEqual({
      clipId: 'c1',
      stage: 'waiting_user_action',
      percent: 72,
      message: 'Complete Monetization / Ad Suitability in YouTube Studio'
    });

    const appSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/App.tsx'), 'utf8');
    expect(appSrc).toContain('listYouTubeAccounts');
    expect(appSrc).toContain('probeYouTubeBrowser');
    expect(appSrc).toContain('onYouTubeProgress');
    expect(appSrc).toContain('youtube_default_publish_time');
    expect(appSrc).toContain('youtube_default_visibility');
    expect(appSrc).not.toContain('hasS3Credentials');
    expect(appSrc).not.toContain('s3EndpointUrl');
  });

  it('forwards numClips=0 for Auto clip count and keeps GpuAccelerationCard clean and minimal', () => {
    const createSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/CreateScreen.tsx'),
      'utf8'
    );
    expect(createSrc).toMatch(/clipCountMode\s*===\s*'auto'\s*\?\s*0\s*:\s*c\.clipCount/);

    const gpuSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/components/settings/GpuAccelerationCard.tsx'),
      'utf8'
    );
    expect(gpuSrc.toLowerCase()).not.toContain('cuplik');
    // Simplified card must not render redundant multi-badge encoder chips strip
    expect(gpuSrc).not.toContain('gpuReport.encoders.map');
  });

  it('keeps frameless window controls at identical vertical position between onboarding wizard and main window', () => {
    const css = fs.readFileSync(path.resolve(process.cwd(), 'src/styles/studio.css'), 'utf8');
    // .pill-header hides .pill-nav during onboarding; without min-height it collapses to padding-only (22px)
    // and shifts .corner-window-controls upward relative to the main window (72px / 64px <=1080px).
    expect(css).toMatch(/--pill-header-height:\s*72px;/);
    expect(css).toMatch(/\.pill-header\s*\{[^}]*min-height:\s*var\(--pill-header-height\);/s);
    expect(css).toMatch(/@media\s*\(max-width:\s*1080px\)\s*\{[^}]*--pill-header-height:\s*64px;/s);
    expect(css).toMatch(/\.onboarding-wrap\s*\{[^}]*calc\(100vh\s*-\s*var\(--pill-header-height\)\s*-\s*52px\)/);
  });

  it('uses simplified switch-row GPU acceleration UI on RenderScreen matching Settings card without cramped encoder-grid', () => {
    const renderSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/RenderScreen.tsx'),
      'utf8'
    );
    expect(renderSrc).not.toContain('className="encoder-grid"');
    expect(renderSrc).toContain('className="switch-row card-sub"');
    expect(renderSrc).toContain('setGpuAccelerationEnabled');
    expect(renderSrc).toContain('setEncoder');
    expect(renderSrc.toLowerCase()).not.toContain('cuplik');
    expect(enLocale.render.encoderChoiceLabel).toBeTruthy();
    expect(idLocale.render.encoderChoiceLabel).toBeTruthy();
    expect(enLocale.render.autoShort).toBeTruthy();
    expect(idLocale.render.autoShort).toBeTruthy();
  });

  it('scales caption preview linearly across 40..110 without 22px cap or 64 sentinel and clamps hook preview coordinates', () => {
    expect(typeof StyleScreen).toBe('function');

    const px40 = computePreviewCaptionPx(40, '9:16');
    const px64 = computePreviewCaptionPx(64, '9:16');
    const px76 = computePreviewCaptionPx(76, '9:16');
    const px110 = computePreviewCaptionPx(110, '9:16');
    expect(px40).toBeLessThan(px64);
    expect(px64).toBeLessThan(px76);
    expect(px76).toBeLessThan(px110);
    expect(px110).toBeGreaterThan(22);

    expect(computePreviewCaptionPx(40, '16:9')).toBeLessThan(
      computePreviewCaptionPx(64, '16:9')
    );
    expect(computePreviewCaptionPx(64, '16:9')).toBeLessThan(
      computePreviewCaptionPx(110, '16:9')
    );

    expect(clampHookPreviewPosition(-5, 0)).toEqual({ hookPosX: 10, hookPosY: 4 });
    expect(clampHookPreviewPosition(120, 99)).toEqual({ hookPosX: 90, hookPosY: 85 });
    expect(clampHookPreviewPosition(50, 8)).toEqual({ hookPosX: 50, hookPosY: 8 });

    const styleSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/StyleScreen.tsx'),
      'utf8'
    );
    expect(styleSrc).not.toContain('captionSize !== 64');
    expect(styleSrc).toContain('computePreviewCaptionPx');
    expect(styleSrc).toContain('clampHookPreviewPosition');
    expect(styleSrc).toContain('HOOK_SFX_PRESETS');
    expect(styleSrc).toContain('EDGE_TTS_VOICES');
    expect(styleSrc).toContain('previewHookTts');
    expect(styleSrc).toContain('listTtsVoices');
    expect(styleSrc).toContain('setPointerCapture');

    const settingsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/SettingsScreen.tsx'),
      'utf8'
    );
    expect(settingsSrc).toContain("saveSecretKey('elevenlabs_api_key'");
    expect(settingsSrc).toContain('hasElevenLabsKey');
    expect(settingsSrc).toMatch(/listTtsVoices\(\s*'elevenlabs'/);

    const brandSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/BrandKitScreen.tsx'),
      'utf8'
    );
    expect(brandSrc).toContain('captionSize');
    expect(brandSrc).toContain('hookSfxPreset');
    expect(brandSrc).toContain('hookTtsEnabled');

    const css = fs.readFileSync(path.resolve(process.cwd(), 'src/styles/studio.css'), 'utf8');
    expect(css).toMatch(/\.preview-hook-banner\s*\{[^}]*max-width:\s*86%;/s);
    expect(css).toMatch(/\.preview-hook-banner\s*\{[^}]*pointer-events:\s*auto;/s);
    expect(css).toMatch(/\.preview-hook-banner\.is-dragging\s*\{[^}]*cursor:\s*grabbing;/s);
  });

  it('guards audio preview against stale async TTS results, clip-switch invalidation, and AbortError playback interruption', async () => {
    expect(isAudioAbortError(new DOMException('interrupted', 'AbortError'))).toBe(true);
    expect(isAudioAbortError(new Error('network error'))).toBe(false);

    let mode: 'sfx' | 'tts' | null = null;
    let loadingTts = false;
    let mounted = true;
    const errors: string[] = [];

    let rejectFirstPlay: ((reason?: unknown) => void) | null = null;
    const pauseCalls: string[] = [];
    const playHistory: string[] = [];

    const audio = {
      src: '',
      volume: 1,
      currentTime: 0,
      pause: () => {
        pauseCalls.push(audio.src);
        if (rejectFirstPlay) {
          const rej = rejectFirstPlay;
          rejectFirstPlay = null;
          rej(new DOMException('The play() request was interrupted by a call to pause().', 'AbortError'));
        }
      },
      play: () => {
        playHistory.push(audio.src);
        if (playHistory.length === 1) {
          return new Promise<void>((_resolve, reject) => {
            rejectFirstPlay = reject;
          });
        }
        return Promise.resolve();
      }
    };

    const ctrl = createAudioPreviewController({
      getAudio: () => audio,
      isMounted: () => mounted,
      setMode: (next) => {
        mode = next;
      },
      setLoadingTts: (next) => {
        loadingTts = next;
      },
      onError: (msg) => {
        errors.push(msg);
      }
    });

    // 1. Start SFX #1 whose play() is still pending, then immediately start SFX #2.
    // Pausing SFX #1 triggers AbortError; SFX #2 must keep mode='sfx' with zero error toasts.
    const firstSfx = ctrl.playSfx('/sfx/whoosh.wav', 80);
    const secondSfx = ctrl.playSfx('/sfx/pop.wav', 60);
    await Promise.all([firstSfx, secondSfx]);
    expect(mode).toBe('sfx');
    expect(audio.src).toBe('/sfx/pop.wav');
    expect(audio.volume).toBeCloseTo(0.6);
    expect(errors).toEqual([]);

    // 2. Start in-flight TTS, then interrupt with SFX preview before TTS resolves.
    // Stale TTS must NOT clobber audio.src, mode='sfx', or play stale audio.
    let resolveStaleTts!: (url: string) => void;
    const staleTts = ctrl.playTts(
      () =>
        new Promise<string>((resolve) => {
          resolveStaleTts = resolve;
        }),
      120
    );
    expect(loadingTts).toBe(true);

    await ctrl.playSfx('/sfx/ding.wav', 55);
    expect(loadingTts).toBe(false);
    expect(mode).toBe('sfx');
    expect(audio.src).toBe('/sfx/ding.wav');

    resolveStaleTts('asset://localhost/stale_tts.mp3');
    await staleTts;
    expect(mode).toBe('sfx');
    expect(audio.src).toBe('/sfx/ding.wav');
    expect(playHistory).not.toContain('asset://localhost/stale_tts.mp3');
    expect(errors).toEqual([]);

    // 3. In-flight TTS invalidated by stop() (clip switch) must clear loadingTts and ignore late rejection.
    let rejectClipSwitchTts!: (err: unknown) => void;
    const clipTts = ctrl.playTts(
      () =>
        new Promise<string>((_resolve, reject) => {
          rejectClipSwitchTts = reject;
        }),
      110
    );
    expect(loadingTts).toBe(true);
    ctrl.stop();
    expect(loadingTts).toBe(false);
    expect(mode).toBeNull();
    rejectClipSwitchTts(new Error('late timeout'));
    await clipTts;
    expect(errors).toEqual([]);

    // 4. Real failure on a current request reports error and resets state.
    await ctrl.playTts(async () => {
      throw new Error('ElevenLabs unauthorized');
    }, 100);
    expect(loadingTts).toBe(false);
    expect(mode).toBeNull();
    expect(errors).toEqual(['ElevenLabs unauthorized']);

    // 5. Unmount invalidation clears src safely without touching state after unmount.
    mounted = false;
    ctrl.stop(true);
    expect(pauseCalls.length).toBeGreaterThan(0);
  });

  it('uses full untrimmed hook text for TTS preview, guards non-primary banner drag, keeps BrandKit custom SFX open, and supports explicit ElevenLabs key removal', () => {
    const styleSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/StyleScreen.tsx'),
      'utf8'
    );
    const previewTtsMatch = styleSrc.match(
      /const handlePreviewTts = async \(\) => \{([\s\S]*?)\n  \};/
    );
    expect(previewTtsMatch).toBeTruthy();
    const previewTtsBody = previewTtsMatch![1];
    expect(previewTtsBody).toContain('activeClip?.hook_text');
    expect(previewTtsBody).toContain('st.hookPrefix');
    expect(previewTtsBody).toContain('st.hookSuffix');
    expect(previewTtsBody).not.toContain('hookBannerText');
    expect(previewTtsBody).not.toContain('shortWords');
    expect(styleSrc).toContain("if (e.pointerType === 'mouse' && e.button !== 0) return;");

    const brandSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/BrandKitScreen.tsx'),
      'utf8'
    );
    expect(brandSrc).toMatch(/sfx:\s*e\.target\.value,\s*hookSfxPreset:\s*'custom'/);
    expect(brandSrc).not.toContain("hookSfxPreset: e.target.value.trim() ? 'custom' : 'none'");

    const settingsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/SettingsScreen.tsx'),
      'utf8'
    );
    expect(settingsSrc).toContain('disabled={savingElevenKey || !elevenKeyInput.trim()}');
    expect(settingsSrc).toContain("t('settings.elevenLabsRemoveBtn')");
    expect(settingsSrc).toContain("await persistElevenLabsKey('')");
    expect(enLocale.settings.elevenLabsRemoveBtn).toBeTruthy();
    expect(idLocale.settings.elevenLabsRemoveBtn).toBeTruthy();
  });

  it('shows a loading spinner and disables AI Test Connection while testing in Onboarding and Settings', () => {
    const onboardingSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/OnboardingScreen.tsx'),
      'utf8'
    );
    const settingsSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/SettingsScreen.tsx'),
      'utf8'
    );

    for (const [label, src, testingKey, idleKey] of [
      ['OnboardingScreen', onboardingSrc, "t('onboarding.testingConn')", "t('onboarding.testConn')"],
      ['SettingsScreen', settingsSrc, "t('settings.testingConnBtn')", "t('settings.testConnBtn')"]
    ] as const) {
      expect(src, `${label} defines testingConn state`).toContain(
        'const [testingConn, setTestingConn] = useState(false);'
      );
      expect(src, `${label} resets testingConn in finally`).toContain('setTestingConn(false);');
      expect(src, `${label} renders spinning Loader2 icon`).toContain(
        '{testingConn ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}'
      );
      expect(src, `${label} updates button label while testing`).toContain(
        `{testingConn ? ${testingKey} : ${idleKey}}`
      );
      expect(src, `${label} sets aria-busy while testing`).toContain(
        'aria-busy={testingConn || undefined}'
      );
    }

    expect(enLocale.onboarding.testingConn).toBeTruthy();
    expect(idLocale.onboarding.testingConn).toBeTruthy();
    expect(enLocale.settings.testingConnBtn).toBeTruthy();
    expect(idLocale.settings.testingConnBtn).toBeTruthy();
  });

  it('positions frameless window controls flush at top-right with native Windows geometry and Restore icon support', () => {
    const css = fs.readFileSync(path.resolve(process.cwd(), 'src/styles/studio.css'), 'utf8');
    const navSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/components/layout/FloatingPillNav.tsx'),
      'utf8'
    );

    expect(css).toMatch(/\.corner-window-controls\s*\{[^}]*top:\s*0;[^}]*right:\s*0;[^}]*gap:\s*0;/s);
    expect(css).toMatch(/\.win-btn\s*\{[^}]*width:\s*46px;[^}]*height:\s*32px;[^}]*border-radius:\s*0;/s);
    expect(css).toMatch(/\.win-btn\.is-close:hover\s*\{[^}]*background:\s*#c42b1c;/s);
    expect(navSrc).toContain('studioApi.windowIsMaximized()');
    expect(navSrc).toContain('studioApi.onWindowResized');
    expect(navSrc).toContain("isMaximized ? 'Restore' : 'Maximize'");
  });

  it('hardens prototype lookups, media/AI URL validation, CSS hex colors, and render file affixes', () => {
    // Prototype-chain keys must never resolve to Object.prototype functions
    const line = buildCaptionLine(['constructor', 'toString', 'valueOf'], {
      captionCase: 'caps',
      highlightKeywords: true,
      autoEmoji: true
    });
    expect(typeof line.emoji).toBe('string');
    expect(line.emoji).toBe('🔥');
    expect(normalizeCaptionPresetId('constructor')).toBe('viral_pop');
    expect(normalizeHookStyleId('toString')).toBe('bold_headline');

    // toAssetUrl blocks dangerous schemes and untrusted http:// while keeping safe media URLs
    expect(studioApi.toAssetUrl('javascript:alert(1)')).toBe('');
    expect(studioApi.toAssetUrl('vbscript:msgbox(1)')).toBe('');
    expect(studioApi.toAssetUrl('data:text/html,<script>alert(1)</script>')).toBe('');
    expect(studioApi.toAssetUrl('http://evil.example/img.png')).toBe('');
    expect(studioApi.toAssetUrl('https://i.ytimg.com/vi/abc/hqdefault.jpg')).toBe(
      'https://i.ytimg.com/vi/abc/hqdefault.jpg'
    );
    expect(studioApi.toAssetUrl('http://asset.localhost/C%3A%2Fclip.mp4')).toBe(
      'http://asset.localhost/C%3A%2Fclip.mp4'
    );

    // AI baseUrl validation requires HTTPS for remote endpoints and allows localhost HTTP
    expect(isValidAiBaseUrl('https://api.openai.com/v1')).toBe(true);
    expect(isValidAiBaseUrl('http://127.0.0.1:11434/v1')).toBe(true);
    expect(isValidAiBaseUrl('http://localhost:11434/v1')).toBe(true);
    expect(isValidAiBaseUrl('')).toBe(true);
    expect(isValidAiBaseUrl('http://evil.example/v1')).toBe(false);
    expect(isValidAiBaseUrl('https://user:pass@api.openai.com/v1')).toBe(false);
    expect(isValidAiBaseUrl('file:///etc/passwd')).toBe(false);

    // Hex color validator blocks CSS injection payloads
    expect(sanitizeHexColor('#FACC15')).toBe('#FACC15');
    expect(sanitizeHexColor('#0f0')).toBe('#00FF00');
    expect(sanitizeHexColor('#fff; background: url(https://evil.example)')).toBe('#FACC15');

    // Render options strip path traversal from filePrefix/fileSuffix
    const opts = buildRenderOptions(DEFAULT_STYLE_GLOBAL, {
      useGpu: true,
      quality: 'balanced',
      paddingBefore: 1.5,
      paddingAfter: 2.5,
      filePrefix: '../evil/pre_',
      fileSuffix: '..\\..\\suf'
    });
    expect(opts.file_prefix).toBe('evilpre_');
    expect(opts.file_suffix).toBe('suf');

    // HighlightsScreen must not interpolate CSS backgroundImage url('...')
    const hlSrc = fs.readFileSync(
      path.resolve(process.cwd(), 'src/screens/HighlightsScreen.tsx'),
      'utf8'
    );
    expect(hlSrc).not.toContain("backgroundImage: `url('${bgUrl}')`");
  });
});
