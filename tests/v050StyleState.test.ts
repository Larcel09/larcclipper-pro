import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  DEFAULT_BRAND_KIT,
  DEFAULT_STYLE_GLOBAL,
  EDGE_TTS_VOICES,
  HOOK_SFX_PRESETS
} from '@/lib/defaults';
import { buildRenderOptions, studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { BrandKit } from '@/types/domain';

describe('v0.5.0 style payload, defaults, BrandKit hydration & TTS API plumbing', () => {
  it('exposes v0.5.0 defaults, 7 bundled SFX presets, and 6 curated Edge TTS voices', () => {
    expect(DEFAULT_STYLE_GLOBAL.captionSize).toBe(76);
    expect(DEFAULT_STYLE_GLOBAL.hookScale).toBe(100);
    expect(DEFAULT_STYLE_GLOBAL.hookPosX).toBe(50);
    expect(DEFAULT_STYLE_GLOBAL.hookPosY).toBe(8);
    expect(DEFAULT_STYLE_GLOBAL.hookSfxPreset).toBe('none');
    expect(DEFAULT_STYLE_GLOBAL.hookTtsEnabled).toBe(false);
    expect(DEFAULT_STYLE_GLOBAL.hookTtsProvider).toBe('edge');
    expect(DEFAULT_STYLE_GLOBAL.hookTtsVoice).toBe('id-ID-GadisNeural');
    expect(DEFAULT_STYLE_GLOBAL.hookTtsRate).toBe(105);
    expect(DEFAULT_STYLE_GLOBAL.hookTtsVolume).toBe(110);

    expect(DEFAULT_BRAND_KIT.captionSize).toBe(76);
    expect(DEFAULT_BRAND_KIT.hookScale).toBe(100);
    expect(DEFAULT_BRAND_KIT.hookPosX).toBe(50);
    expect(DEFAULT_BRAND_KIT.hookPosY).toBe(8);
    expect(DEFAULT_BRAND_KIT.hookSfxPreset).toBe('none');
    expect(DEFAULT_BRAND_KIT.hookTtsEnabled).toBe(false);
    expect(DEFAULT_BRAND_KIT.hookTtsProvider).toBe('edge');
    expect(DEFAULT_BRAND_KIT.hookTtsVoice).toBe('id-ID-GadisNeural');
    expect(DEFAULT_BRAND_KIT.hookTtsRate).toBe(105);
    expect(DEFAULT_BRAND_KIT.hookTtsVolume).toBe(110);

    expect(HOOK_SFX_PRESETS.map((p) => p.id)).toEqual([
      'none',
      'whoosh',
      'pop',
      'ding',
      'boom',
      'swoosh',
      'shutter',
      'sparkle',
      'custom'
    ]);
    for (const preset of HOOK_SFX_PRESETS) {
      if (preset.id !== 'none' && preset.id !== 'custom') {
        expect(preset.previewUrl).toBe(`/sfx/${preset.id}.wav`);
      }
    }

    expect(EDGE_TTS_VOICES.map((v) => v.id)).toEqual([
      'id-ID-GadisNeural',
      'id-ID-ArdiNeural',
      'en-US-AndrewNeural',
      'en-US-AriaNeural',
      'en-US-GuyNeural',
      'en-GB-SoniaNeural'
    ]);
  });

  it('preserves explicit captionSize=64 without dropping to undefined', () => {
    const opts = buildRenderOptions(
      { ...DEFAULT_STYLE_GLOBAL, captionSize: 64 },
      { useGpu: true, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
    );
    expect(opts.caption_font_size).toBe(64);
  });

  it('clamps captionSize safely to 40..110 and serializes all hook/SFX/TTS fields to Python snake_case', () => {
    const opts = buildRenderOptions(
      {
        ...DEFAULT_STYLE_GLOBAL,
        captionSize: 92,
        hookScale: 125,
        hookPosX: 30,
        hookPosY: 22,
        hookSfxPreset: 'whoosh',
        hookTtsEnabled: true,
        hookTtsProvider: 'elevenlabs',
        hookTtsVoice: 'voice_123',
        hookTtsRate: 115,
        hookTtsVolume: 120
      },
      { useGpu: true, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
    );
    expect(opts).toMatchObject({
      caption_font_size: 92,
      hook_scale: 125,
      hook_pos_x: 30,
      hook_pos_y: 22,
      hook_sfx_preset: 'whoosh',
      hook_tts_enabled: true,
      hook_tts_provider: 'elevenlabs',
      hook_tts_voice: 'voice_123',
      hook_tts_rate: 115,
      hook_tts_volume: 1.2
    });

    const lowClamped = buildRenderOptions(
      {
        ...DEFAULT_STYLE_GLOBAL,
        captionSize: 12,
        hookScale: 20,
        hookPosX: 0,
        hookPosY: -5,
        hookTtsRate: 30,
        hookTtsVolume: 10
      },
      { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
    );
    expect(lowClamped.caption_font_size).toBe(40);
    expect(lowClamped.hook_scale).toBe(60);
    expect(lowClamped.hook_pos_x).toBe(10);
    expect(lowClamped.hook_pos_y).toBe(4);
    expect(lowClamped.hook_tts_rate).toBe(75);
    expect(lowClamped.hook_tts_volume).toBe(0.5);

    const highClamped = buildRenderOptions(
      {
        ...DEFAULT_STYLE_GLOBAL,
        captionSize: 240,
        hookScale: 300,
        hookPosX: 120,
        hookPosY: 110,
        hookTtsRate: 220,
        hookTtsVolume: 300
      },
      { useGpu: false, quality: '1080p', paddingBefore: 1.5, paddingAfter: 2.5 }
    );
    expect(highClamped.caption_font_size).toBe(110);
    expect(highClamped.hook_scale).toBe(150);
    expect(highClamped.hook_pos_x).toBe(90);
    expect(highClamped.hook_pos_y).toBe(85);
    expect(highClamped.hook_tts_rate).toBe(135);
    expect(highClamped.hook_tts_volume).toBe(1.5);
  });

  it('hydrates legacy saved BrandKit lacking v0.5.0 fields with safe finite defaults', () => {
    const legacyNoSfx = {
      id: 'bk_legacy_none',
      name: 'Legacy No SFX',
      isDefault: false,
      ratio: '9:16',
      reframeMode: 'speaker',
      captionPreset: 'viral_pop',
      font: 'Montserrat',
      captionSize: 76,
      hookStyle: 'bold_headline',
      watermark: '@legacy',
      credit: '',
      bgm: '',
      sfx: ''
    } as BrandKit;

    const legacyWithSfx = {
      ...legacyNoSfx,
      id: 'bk_legacy_sfx',
      name: 'Legacy With SFX',
      sfx: 'C:/audio/custom_whoosh.wav'
    } as BrandKit;

    useStudioStore.setState({
      brandKits: [legacyNoSfx, legacyWithSfx],
      styleScope: 'all',
      styleGlobal: { ...DEFAULT_STYLE_GLOBAL, hookScale: 140, hookTtsEnabled: true }
    });

    useStudioStore.getState().applyBrandKit('bk_legacy_none');
    const s1 = useStudioStore.getState().styleGlobal;
    expect(s1.hookScale).toBe(100);
    expect(s1.hookPosX).toBe(50);
    expect(s1.hookPosY).toBe(8);
    expect(s1.hookSfxPreset).toBe('none');
    expect(s1.hookTtsEnabled).toBe(false);
    expect(s1.hookTtsProvider).toBe('edge');
    expect(s1.hookTtsVoice).toBe('id-ID-GadisNeural');
    expect(s1.hookTtsRate).toBe(105);
    expect(s1.hookTtsVolume).toBe(110);
    expect(Number.isFinite(s1.hookScale)).toBe(true);
    expect(Number.isFinite(s1.hookPosX)).toBe(true);
    expect(Number.isFinite(s1.hookPosY)).toBe(true);
    expect(Number.isFinite(s1.hookTtsRate)).toBe(true);
    expect(Number.isFinite(s1.hookTtsVolume)).toBe(true);

    useStudioStore.getState().applyBrandKit('bk_legacy_sfx');
    const s2 = useStudioStore.getState().styleGlobal;
    expect(s2.hookSfxPreset).toBe('custom');
    expect(s2.sfxName).toBe('C:/audio/custom_whoosh.wav');
  });

  it('round-trips new v0.5.0 BrandKit fields when saved and applied', () => {
    const customKit: BrandKit = {
      ...DEFAULT_BRAND_KIT,
      id: 'bk_v050',
      name: 'v0.5.0 Pro Kit',
      isDefault: false,
      captionSize: 88,
      hookScale: 130,
      hookPosX: 25,
      hookPosY: 60,
      hookSfxPreset: 'boom',
      hookTtsEnabled: true,
      hookTtsProvider: 'elevenlabs',
      hookTtsVoice: 'voice_pro_99',
      hookTtsRate: 120,
      hookTtsVolume: 135
    };

    useStudioStore.setState({
      brandKits: [customKit],
      styleScope: 'all',
      styleGlobal: { ...DEFAULT_STYLE_GLOBAL }
    });

    useStudioStore.getState().applyBrandKit('bk_v050');
    const applied = useStudioStore.getState().styleGlobal;
    expect(applied.captionSize).toBe(88);
    expect(applied.hookScale).toBe(130);
    expect(applied.hookPosX).toBe(25);
    expect(applied.hookPosY).toBe(60);
    expect(applied.hookSfxPreset).toBe('boom');
    expect(applied.hookTtsEnabled).toBe(true);
    expect(applied.hookTtsProvider).toBe('elevenlabs');
    expect(applied.hookTtsVoice).toBe('voice_pro_99');
    expect(applied.hookTtsRate).toBe(120);
    expect(applied.hookTtsVolume).toBe(135);
  });

  describe('TTS API bridge and SecretStatus', () => {
    const originalWindow = (globalThis as any).window;
    let invokeMock: ReturnType<typeof vi.fn>;

    beforeEach(() => {
      invokeMock = vi.fn();
    });

    afterEach(() => {
      if (originalWindow === undefined) {
        delete (globalThis as any).window;
      } else {
        (globalThis as any).window = originalWindow;
      }
      vi.restoreAllMocks();
    });

    it('falls back to EDGE_TTS_VOICES and has_elevenlabs_api_key=false in non-Tauri web preview', async () => {
      delete (globalThis as any).window;
      const voices = await studioApi.listTtsVoices('edge');
      expect(voices).toEqual(EDGE_TTS_VOICES);

      const secrets = await studioApi.getSecretStatus();
      expect(secrets.has_elevenlabs_api_key).toBe(false);
      expect(useStudioStore.getState().runtime.hasElevenLabsKey).toBe(false);
    });

    it('invokes sidecar tts_list_voices and tts_preview in Tauri runtime', async () => {
      (globalThis as any).window = {
        ...(originalWindow || {}),
        __TAURI_INTERNALS__: {
          invoke: invokeMock,
          convertFileSrc: (p: string) => `asset://localhost/${encodeURIComponent(p)}`
        }
      };

      invokeMock.mockResolvedValueOnce({
        provider: 'elevenlabs',
        voices: [
          {
            id: '21m00Tcm4TlvDq8ikWAM',
            name: 'Rachel',
            locale: 'en',
            gender: 'female',
            provider: 'elevenlabs'
          }
        ]
      });
      const voices = await studioApi.listTtsVoices('elevenlabs', 'el_key_test');
      expect(invokeMock).toHaveBeenCalledWith(
        'sidecar_invoke',
        {
          command: 'tts_list_voices',
          params: { provider: 'elevenlabs', elevenlabs_api_key: 'el_key_test' }
        },
        undefined
      );
      expect(voices).toEqual([
        {
          id: '21m00Tcm4TlvDq8ikWAM',
          name: 'Rachel',
          locale: 'en',
          gender: 'female',
          provider: 'elevenlabs'
        }
      ]);

      invokeMock.mockResolvedValueOnce({
        audio_path: 'C:/AppData/temp/tts_preview_abc123.mp3',
        cached: true,
        provider: 'edge',
        voice: 'id-ID-GadisNeural'
      });
      const preview = await studioApi.previewHookTts({
        text: 'Jangan lewatkan ini!',
        provider: 'edge',
        voice: 'id-ID-GadisNeural',
        ratePct: 110
      });
      expect(invokeMock).toHaveBeenCalledWith(
        'sidecar_invoke',
        {
          command: 'tts_preview',
          params: {
            text: 'Jangan lewatkan ini!',
            provider: 'edge',
            voice: 'id-ID-GadisNeural',
            rate_pct: 110,
            elevenlabs_api_key: ''
          }
        },
        undefined
      );
      expect(preview).toEqual({
        audioPath: 'C:/AppData/temp/tts_preview_abc123.mp3',
        cached: true,
        provider: 'edge',
        voice: 'id-ID-GadisNeural'
      });
    });
  });
});
