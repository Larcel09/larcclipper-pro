import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_STYLE_GLOBAL } from '@/lib/defaults';
import { enLocale } from '@/i18n/locales/en';
import { idLocale } from '@/i18n/locales/id';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { ClipItem, Highlight } from '@/types/domain';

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
        captionPreset: 'fire_crimson',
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
    // Preset highlight color for fire_crimson (#F87171) & caption_case must be passed
    expect(payload.params.options.caption_highlight_color).toBe('#F87171');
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
        accounts: [],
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
        accounts: [],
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
});
