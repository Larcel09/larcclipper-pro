import { lazy, Suspense, useEffect, useRef } from 'react';
import i18n from '@/i18n';
import { FloatingPillNav } from '@/components/layout/FloatingPillNav';
import { GlobalModal } from '@/components/layout/GlobalModal';
import { QueueDrawer } from '@/components/layout/QueueDrawer';
import { ToastStack } from '@/components/layout/ToastStack';
import { UpdateModal } from '@/components/layout/UpdateModal';
import {
  AI_PROVIDER_BASE_URLS,
  DEFAULT_BRAND_KIT,
  normalizeCaptionPresetId,
  normalizeHookStyleId,
  sanitizeHexColor
} from '@/lib/defaults';
import { CreateScreen } from '@/screens/CreateScreen';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { AppRoute, BrandKit, SettingsSection } from '@/types/domain';

const AnalyzingScreen = lazy(() =>
  import('@/screens/AnalyzingScreen').then((m) => ({ default: m.AnalyzingScreen }))
);
const BrandKitScreen = lazy(() =>
  import('@/screens/BrandKitScreen').then((m) => ({ default: m.BrandKitScreen }))
);
const CalendarScreen = lazy(() =>
  import('@/screens/CalendarScreen').then((m) => ({ default: m.CalendarScreen }))
);
const ClipsScreen = lazy(() =>
  import('@/screens/ClipsScreen').then((m) => ({ default: m.ClipsScreen }))
);
const HighlightsScreen = lazy(() =>
  import('@/screens/HighlightsScreen').then((m) => ({ default: m.HighlightsScreen }))
);
const OnboardingScreen = lazy(() =>
  import('@/screens/OnboardingScreen').then((m) => ({ default: m.OnboardingScreen }))
);
const ProjectsScreen = lazy(() =>
  import('@/screens/ProjectsScreen').then((m) => ({ default: m.ProjectsScreen }))
);
const RenderScreen = lazy(() =>
  import('@/screens/RenderScreen').then((m) => ({ default: m.RenderScreen }))
);
const SettingsScreen = lazy(() =>
  import('@/screens/SettingsScreen').then((m) => ({ default: m.SettingsScreen }))
);
const StyleScreen = lazy(() =>
  import('@/screens/StyleScreen').then((m) => ({ default: m.StyleScreen }))
);

const VALID_ROUTES: AppRoute[] = [
  'onboarding',
  'create',
  'analyzing',
  'highlights',
  'style',
  'render',
  'projects',
  'clips',
  'calendar',
  'brand',
  'settings'
];

const VALID_SETTINGS: SettingsSection[] = [
  'general',
  'ai',
  'cookies',
  'engine',
  'youtube',
  'storage',
  'about'
];

export function App() {
  const theme = useStudioStore((s) => s.theme);
  const mode = useStudioStore((s) => s.mode);
  const lang = useStudioStore((s) => s.lang);
  const route = useStudioStore((s) => s.route);
  const appearanceMountedRef = useRef(false);
  const transitionTimerRef = useRef<number | null>(null);
  const startupUpdateCheckedRef = useRef(false);

  useEffect(() => {
    if (!studioApi.isTauriRuntime()) return;
    let active = true;
    let updateTimer: number | null = null;
    const actions = useStudioStore.getState();
    actions.setRuntimeSnapshot({ isNative: true });

    // Phase 1: Fast native Rust IPC hydration (paints theme, route, sessions, clips, brand kits immediately)
    Promise.allSettled([
      studioApi.getConfig(),
      studioApi.getRuntimeInfo(),
      studioApi.getSecretStatus(),
      studioApi.listSessions(),
      studioApi.listClips(),
      studioApi.dbListBrandKits(),
      studioApi.dbGetSetting('ai_models_list')
    ]).then(([rCfg, rRuntimeInfo, rSecrets, rSessions, rClips, rDbKits, rSavedModels]) => {
      if (!active) return;

      const cfg = rCfg.status === 'fulfilled' ? rCfg.value : null;
      const runtimeInfo = rRuntimeInfo.status === 'fulfilled' ? rRuntimeInfo.value : null;
      const secrets =
        rSecrets.status === 'fulfilled'
          ? rSecrets.value
          : { has_ai_api_key: false, has_elevenlabs_api_key: false };
      const sessions = rSessions.status === 'fulfilled' ? rSessions.value : [];
      const clips = rClips.status === 'fulfilled' ? rClips.value : [];
      const dbKits = rDbKits.status === 'fulfilled' ? rDbKits.value : [];
      const savedModelsJson = rSavedModels.status === 'fulfilled' ? rSavedModels.value : null;

      actions.setRuntimeSnapshot({
        isNative: true,
        version: runtimeInfo?.version ?? '0.5.6',
        exeDir: runtimeInfo?.exe_dir ?? '',
        appDataDir: runtimeInfo?.app_data_dir ?? '',
        sessionsDir: runtimeInfo?.sessions_dir ?? '',
        configPath: runtimeInfo?.config_path ?? '',
        binariesDir: runtimeInfo?.binaries_dir ?? '',
        sidecarMode: runtimeInfo?.sidecar_mode ?? '',
        hasAiKey: secrets.has_ai_api_key,
        hasElevenLabsKey: Boolean(secrets.has_elevenlabs_api_key)
      });

      if (cfg) {
        const validThemes = ['graphite', 'crimson', 'neon', 'lightpro'] as const;
        if (validThemes.includes(cfg.theme as (typeof validThemes)[number])) {
          actions.setTheme(cfg.theme as (typeof validThemes)[number]);
        }
        if (cfg.color_mode === 'dark' || cfg.color_mode === 'light') {
          actions.setMode(cfg.color_mode);
        }
        if (cfg.language === 'en' || cfg.language === 'id') {
          actions.setLang(cfg.language);
        }

        if (cfg.onboarding_completed) {
          actions.setSetupCompleted(true);
          if (!window.location.hash && useStudioStore.getState().route === 'onboarding') {
            actions.navigate('create');
          }
        } else {
          actions.setSetupCompleted(false);
          if (!window.location.hash) {
            actions.navigate('onboarding');
          }
        }

        const provider = cfg.ai_provider || 'gemini';
        const baseUrl =
          cfg.ai_base_url ||
          (Object.hasOwn(AI_PROVIDER_BASE_URLS, provider)
            ? AI_PROVIDER_BASE_URLS[provider].baseUrl
            : AI_PROVIDER_BASE_URLS.gemini.baseUrl);
        let availableModels: string[] = [];
        if (savedModelsJson) {
          try {
            const parsed = JSON.parse(savedModelsJson);
            if (Array.isArray(parsed)) availableModels = parsed.filter((x) => typeof x === 'string');
          } catch {
            // ignore malformed list
          }
        }
        const model = cfg.ai_model || '';
        if (model && !availableModels.includes(model)) {
          availableModels = [model, ...availableModels];
        }
        actions.patchOnboarding({ provider, baseUrl, model, availableModels });
        if (model) actions.patchCreate({ aiModel: model });

        if (cfg.custom_highlight_prompt) {
          actions.setSettingsPromptOverride(cfg.custom_highlight_prompt);
        }
        actions.setGpuAccelerationEnabled(cfg.use_gpu !== false);
        actions.setClipPadding(cfg.clip_padding_before ?? 1.5, cfg.clip_padding_after ?? 2.5);

        const outFolder = cfg.sessions_dir?.trim() || runtimeInfo?.sessions_dir || '';
        if (outFolder) {
          actions.patchRenderConfig({ outputFolder: outFolder });
        }

        actions.setUpdaterState({
          autoCheckUpdates: cfg.auto_check_updates !== false,
          skippedVersion: cfg.skipped_update_version ?? ''
        });

        const ytTime = cfg.youtube_default_publish_time || '19:00';
        const ytVis =
          cfg.youtube_default_visibility === 'unlisted' || cfg.youtube_default_visibility === 'private'
            ? cfg.youtube_default_visibility
            : 'public';
        actions.setYouTubePublishDefaults(ytTime, ytVis);
      }

      const shouldAutoCheck = cfg
        ? cfg.auto_check_updates !== false
        : useStudioStore.getState().updater.autoCheckUpdates;
      if (shouldAutoCheck && !startupUpdateCheckedRef.current) {
        updateTimer = window.setTimeout(() => {
          if (!active || startupUpdateCheckedRef.current) return;
          const st = useStudioStore.getState();
          if (!st.updater.autoCheckUpdates) return;
          startupUpdateCheckedRef.current = true;
          actions.setUpdaterState({ checking: true });
          void studioApi
            .checkAppUpdate()
            .then((res) => {
              if (!active) return;
              actions.applyUpdateCheckResult(res, { manual: false });
            })
            .catch(() => {
              if (!active) return;
              actions.setUpdaterState({ checking: false });
            });
        }, 3000);
      }

      if (sessions.length > 0) actions.setProjects(sessions);
      if (clips.length > 0) actions.setClips(clips);

      if (dbKits.length > 0) {
        const parsed: BrandKit[] = dbKits
          .map((k) => {
            try {
              const raw = JSON.parse(k.payloadJson);
              if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
              return {
                ...DEFAULT_BRAND_KIT,
                ...raw,
                id: k.id,
                name: k.name,
                isDefault: k.isDefault,
                captionPreset: normalizeCaptionPresetId(raw?.captionPreset),
                hookStyle: normalizeHookStyleId(raw?.hookStyle),
                hookAccentColor: sanitizeHexColor(raw?.hookAccentColor, DEFAULT_BRAND_KIT.hookAccentColor),
                captionSize: Number.isFinite(Number(raw?.captionSize))
                  ? Math.max(40, Math.min(110, Number(raw.captionSize)))
                  : DEFAULT_BRAND_KIT.captionSize,
                hookScale: Number.isFinite(Number(raw?.hookScale))
                  ? Math.max(60, Math.min(150, Number(raw.hookScale)))
                  : DEFAULT_BRAND_KIT.hookScale,
                hookPosX: Number.isFinite(Number(raw?.hookPosX))
                  ? Math.max(10, Math.min(90, Number(raw.hookPosX)))
                  : DEFAULT_BRAND_KIT.hookPosX,
                hookPosY: Number.isFinite(Number(raw?.hookPosY))
                  ? Math.max(4, Math.min(85, Number(raw.hookPosY)))
                  : DEFAULT_BRAND_KIT.hookPosY
              } as BrandKit;
            } catch {
              return null;
            }
          })
          .filter((k): k is BrandKit => k !== null);
        if (parsed.length > 0) actions.setBrandKits(parsed);
      }
    });

    // Phase 2: Background Python sidecar probes hydrate progressively without blocking initial UI paint
    void studioApi.probeEngines().then((engines) => {
      if (active) actions.setRuntimeSnapshot({ engines });
    }).catch(() => {});
    void studioApi.detectGpuReport().then((gpuReport) => {
      if (active) actions.setRuntimeSnapshot({ gpuReport, gpuEncoders: gpuReport?.encoders ?? [] });
    }).catch(() => {});
    void studioApi.getCookiesStatus().then((cookies) => {
      if (!active) return;
      actions.setRuntimeSnapshot({ cookiesMessage: cookies.message });
      actions.patchCreate({ cookiesValid: cookies.valid });
      actions.patchOnboarding({ cookiesLoaded: cookies.valid });
    }).catch(() => {});
    void studioApi.getStorageStats().then((storageStats) => {
      if (active) actions.setTempSizeMb(storageStats?.tempSizeMb ?? 0);
    }).catch(() => {});
    void studioApi.listYouTubeAccounts().then((ytAccounts) => {
      if (active) actions.setYouTubeAccounts(ytAccounts);
    }).catch(() => {});
    void studioApi.probeYouTubeBrowser().then((ytBrowser) => {
      if (active) actions.setYouTubeBrowser(ytBrowser);
    }).catch(() => {});

    const unlistenPromises = [
      studioApi.onSidecarLog((msg) => actions.appendAnalyzingLog(`[python-core] ${msg}`)),
      studioApi.onRenderProgress((ev) => actions.applyRenderProgressEvent(ev)),
      studioApi.onPipelineProgress((ev) => actions.applyPipelineProgressEvent(ev)),
      studioApi.onDependencyProgress((ev) => actions.applyDependencyProgressEvent(ev)),
      studioApi.onAppUpdateProgress((ev) => actions.applyUpdateProgressEvent(ev)),
      studioApi.onYouTubeProgress((ev) => actions.setYouTubeUploadProgress(ev))
    ];

    return () => {
      active = false;
      if (updateTimer !== null) {
        window.clearTimeout(updateTimer);
      }
      unlistenPromises.forEach((p) => p.then((fn) => fn()).catch(() => {}));
    };
  }, []);

  useEffect(() => {
    const html = document.documentElement;
    const applyAppearance = () => {
      html.setAttribute('data-theme', theme);
      html.setAttribute('data-mode', mode);
    };

    if (!appearanceMountedRef.current) {
      appearanceMountedRef.current = true;
      applyAppearance();
      return;
    }

    const reducedMotion =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const docWithVt = document as Document & {
      startViewTransition?: (cb: () => void) => { finished: Promise<void> };
    };

    if (!reducedMotion && typeof docWithVt.startViewTransition === 'function') {
      try {
        docWithVt.startViewTransition(() => {
          applyAppearance();
        });
        return;
      } catch {
        // Fall through to CSS transition fallback
      }
    }

    if (!reducedMotion) {
      html.classList.add('theme-transitioning');
      if (transitionTimerRef.current !== null) {
        window.clearTimeout(transitionTimerRef.current);
      }
      applyAppearance();
      transitionTimerRef.current = window.setTimeout(() => {
        html.classList.remove('theme-transitioning');
        transitionTimerRef.current = null;
      }, 320);
      return;
    }

    applyAppearance();
  }, [theme, mode]);

  useEffect(() => {
    const html = document.documentElement;
    html.setAttribute('lang', lang);
    if (i18n.language !== lang) {
      i18n.changeLanguage(lang);
    }
  }, [lang]);

  useEffect(() => {
    return () => {
      if (transitionTimerRef.current !== null) {
        window.clearTimeout(transitionTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    const syncHash = () => {
      const raw = window.location.hash.replace(/^#\/?/, '').split('?')[0];
      const parts = raw.split('/').filter(Boolean);
      const r = parts[0] as AppRoute | undefined;
      const rawSub = parts[1];
      const sub = (rawSub === 'repliz' ? 'youtube' : rawSub) as SettingsSection | undefined;
      if (r && VALID_ROUTES.includes(r)) {
        useStudioStore.getState().navigate(r, sub && VALID_SETTINGS.includes(sub) ? sub : undefined);
      }
    };
    window.addEventListener('hashchange', syncHash);
    return () => window.removeEventListener('hashchange', syncHash);
  }, []);

  const renderScreen = () => {
    switch (route) {
      case 'onboarding':
        return <OnboardingScreen />;
      case 'analyzing':
        return <AnalyzingScreen />;
      case 'highlights':
        return <HighlightsScreen />;
      case 'style':
        return <StyleScreen />;
      case 'render':
        return <RenderScreen />;
      case 'projects':
        return <ProjectsScreen />;
      case 'clips':
        return <ClipsScreen />;
      case 'calendar':
        return <CalendarScreen />;
      case 'brand':
        return <BrandKitScreen />;
      case 'settings':
        return <SettingsScreen />;
      case 'create':
      default:
        return <CreateScreen />;
    }
  };

  return (
    <div className="app-shell">
      <FloatingPillNav />
      <main className="app-main">
        <Suspense fallback={<div className="page-scroll" />}>{renderScreen()}</Suspense>
      </main>
      <QueueDrawer />
      <GlobalModal />
      <UpdateModal />
      <ToastStack />
    </div>
  );
}
export default App;
