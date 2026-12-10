import { useEffect, useRef } from 'react';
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
  normalizeHookStyleId
} from '@/lib/defaults';
import { AnalyzingScreen } from '@/screens/AnalyzingScreen';
import { BrandKitScreen } from '@/screens/BrandKitScreen';
import { CalendarScreen } from '@/screens/CalendarScreen';
import { ClipsScreen } from '@/screens/ClipsScreen';
import { CreateScreen } from '@/screens/CreateScreen';
import { HighlightsScreen } from '@/screens/HighlightsScreen';
import { OnboardingScreen } from '@/screens/OnboardingScreen';
import { ProjectsScreen } from '@/screens/ProjectsScreen';
import { RenderScreen } from '@/screens/RenderScreen';
import { SettingsScreen } from '@/screens/SettingsScreen';
import { StyleScreen } from '@/screens/StyleScreen';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { AppRoute, BrandKit, SettingsSection } from '@/types/domain';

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
  const navigate = useStudioStore((s) => s.navigate);
  const setTheme = useStudioStore((s) => s.setTheme);
  const setMode = useStudioStore((s) => s.setMode);
  const setLang = useStudioStore((s) => s.setLang);
  const setSetupCompleted = useStudioStore((s) => s.setSetupCompleted);
  const setGpuAccelerationEnabled = useStudioStore((s) => s.setGpuAccelerationEnabled);
  const setClipPadding = useStudioStore((s) => s.setClipPadding);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const setTempSizeMb = useStudioStore((s) => s.setTempSizeMb);
  const appearanceMountedRef = useRef(false);
  const transitionTimerRef = useRef<number | null>(null);
  const startupUpdateCheckedRef = useRef(false);
  const patchOnboarding = useStudioStore((s) => s.patchOnboarding);
  const patchCreate = useStudioStore((s) => s.patchCreate);
  const patchRenderConfig = useStudioStore((s) => s.patchRenderConfig);
  const setSettingsPromptOverride = useStudioStore((s) => s.setSettingsPromptOverride);
  const setProjects = useStudioStore((s) => s.setProjects);
  const setClips = useStudioStore((s) => s.setClips);
  const setBrandKits = useStudioStore((s) => s.setBrandKits);
  const appendAnalyzingLog = useStudioStore((s) => s.appendAnalyzingLog);
  const applyRenderProgressEvent = useStudioStore((s) => s.applyRenderProgressEvent);
  const applyPipelineProgressEvent = useStudioStore((s) => s.applyPipelineProgressEvent);
  const applyDependencyProgressEvent = useStudioStore((s) => s.applyDependencyProgressEvent);
  const setUpdaterState = useStudioStore((s) => s.setUpdaterState);
  const applyUpdateCheckResult = useStudioStore((s) => s.applyUpdateCheckResult);
  const applyUpdateProgressEvent = useStudioStore((s) => s.applyUpdateProgressEvent);
  const setYouTubeAccounts = useStudioStore((s) => s.setYouTubeAccounts);
  const setYouTubeBrowser = useStudioStore((s) => s.setYouTubeBrowser);
  const setYouTubeUploadProgress = useStudioStore((s) => s.setYouTubeUploadProgress);
  const setYouTubePublishDefaults = useStudioStore((s) => s.setYouTubePublishDefaults);

  useEffect(() => {
    if (!studioApi.isTauriRuntime()) return;
    let active = true;
    let updateTimer: number | null = null;
    setRuntimeSnapshot({ isNative: true });

    Promise.allSettled([
      studioApi.getConfig(),
      studioApi.getRuntimeInfo(),
      studioApi.getSecretStatus(),
      studioApi.probeEngines(),
      studioApi.detectGpuReport(),
      studioApi.getCookiesStatus(),
      studioApi.listSessions(),
      studioApi.listClips(),
      studioApi.dbListBrandKits(),
      studioApi.dbGetSetting('ai_models_list'),
      studioApi.getStorageStats(),
      studioApi.listYouTubeAccounts(),
      studioApi.probeYouTubeBrowser()
    ])
      .then(
        ([
          rCfg,
          rRuntimeInfo,
          rSecrets,
          rEngines,
          rGpuReport,
          rCookies,
          rSessions,
          rClips,
          rDbKits,
          rSavedModels,
          rStorageStats,
          rYtAccounts,
          rYtBrowser
        ]) => {
          if (!active) return;

          const cfg = rCfg.status === 'fulfilled' ? rCfg.value : null;
          const runtimeInfo = rRuntimeInfo.status === 'fulfilled' ? rRuntimeInfo.value : null;
          const secrets =
            rSecrets.status === 'fulfilled'
              ? rSecrets.value
              : {
                  has_ai_api_key: false,
                  has_elevenlabs_api_key: false
                };
          const engines = rEngines.status === 'fulfilled' ? rEngines.value : [];
          const gpuReport = rGpuReport.status === 'fulfilled' ? rGpuReport.value : null;
          const cookies =
            rCookies.status === 'fulfilled'
              ? rCookies.value
              : { valid: false, path: '', foundKeys: [], message: '' };
          const sessions = rSessions.status === 'fulfilled' ? rSessions.value : [];
          const clips = rClips.status === 'fulfilled' ? rClips.value : [];
          const dbKits = rDbKits.status === 'fulfilled' ? rDbKits.value : [];
          const savedModelsJson = rSavedModels.status === 'fulfilled' ? rSavedModels.value : null;
          const storageStats = rStorageStats.status === 'fulfilled' ? rStorageStats.value : null;
          const ytAccounts = rYtAccounts.status === 'fulfilled' ? rYtAccounts.value : [];
          const ytBrowser = rYtBrowser.status === 'fulfilled' ? rYtBrowser.value : null;

        setRuntimeSnapshot({
          isNative: true,
          version: runtimeInfo?.version ?? '0.5.5',
          exeDir: runtimeInfo?.exe_dir ?? '',
          appDataDir: runtimeInfo?.app_data_dir ?? '',
          sessionsDir: runtimeInfo?.sessions_dir ?? '',
          configPath: runtimeInfo?.config_path ?? '',
          binariesDir: runtimeInfo?.binaries_dir ?? '',
          sidecarMode: runtimeInfo?.sidecar_mode ?? '',
          engines,
          gpuReport,
          gpuEncoders: gpuReport?.encoders ?? [],
          cookiesMessage: cookies.message,
          hasAiKey: secrets.has_ai_api_key,
          hasElevenLabsKey: Boolean(secrets.has_elevenlabs_api_key)
        });
        setYouTubeAccounts(ytAccounts);
        setYouTubeBrowser(ytBrowser);
        patchCreate({ cookiesValid: cookies.valid });
        patchOnboarding({ cookiesLoaded: cookies.valid });
        setTempSizeMb(storageStats?.tempSizeMb ?? 0);

        if (cfg) {
          const validThemes = ['graphite', 'crimson', 'neon', 'lightpro'] as const;
          if (validThemes.includes(cfg.theme as any)) {
            setTheme(cfg.theme as (typeof validThemes)[number]);
          }
          if (cfg.color_mode === 'dark' || cfg.color_mode === 'light') {
            setMode(cfg.color_mode);
          }
          if (cfg.language === 'en' || cfg.language === 'id') {
            setLang(cfg.language);
          }

          if (cfg.onboarding_completed) {
            setSetupCompleted(true);
            if (!window.location.hash && useStudioStore.getState().route === 'onboarding') {
              navigate('create');
            }
          } else {
            setSetupCompleted(false);
            if (!window.location.hash) {
              navigate('onboarding');
            }
          }

          const provider = cfg.ai_provider || 'gemini';
          const baseUrl =
            cfg.ai_base_url || AI_PROVIDER_BASE_URLS[provider]?.baseUrl || AI_PROVIDER_BASE_URLS.gemini.baseUrl;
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
          patchOnboarding({ provider, baseUrl, model, availableModels });
          if (model) patchCreate({ aiModel: model });

          if (cfg.custom_highlight_prompt) {
            setSettingsPromptOverride(cfg.custom_highlight_prompt);
          }
          setGpuAccelerationEnabled(cfg.use_gpu !== false);
          setClipPadding(cfg.clip_padding_before ?? 1.5, cfg.clip_padding_after ?? 2.5);

          const outFolder = cfg.sessions_dir?.trim() || runtimeInfo?.sessions_dir || '';
          if (outFolder) {
            patchRenderConfig({ outputFolder: outFolder });
          }

          setUpdaterState({
            autoCheckUpdates: cfg.auto_check_updates !== false,
            skippedVersion: cfg.skipped_update_version ?? ''
          });

          const ytTime = cfg.youtube_default_publish_time || '19:00';
          const ytVis =
            cfg.youtube_default_visibility === 'unlisted' || cfg.youtube_default_visibility === 'private'
              ? cfg.youtube_default_visibility
              : 'public';
          setYouTubePublishDefaults(ytTime, ytVis);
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
            setUpdaterState({ checking: true });
            void studioApi
              .checkAppUpdate()
              .then((res) => {
                if (!active) return;
                applyUpdateCheckResult(res, { manual: false });
              })
              .catch(() => {
                if (!active) return;
                setUpdaterState({ checking: false });
              });
          }, 3000);
        }

        if (sessions.length > 0) setProjects(sessions);
        if (clips.length > 0) setClips(clips);

        if (dbKits.length > 0) {
          const parsed: BrandKit[] = dbKits
            .map((k) => {
              try {
                const raw = JSON.parse(k.payloadJson);
                return {
                  ...DEFAULT_BRAND_KIT,
                  ...raw,
                  id: k.id,
                  name: k.name,
                  isDefault: k.isDefault,
                  captionPreset: normalizeCaptionPresetId(raw?.captionPreset),
                  hookStyle: normalizeHookStyleId(raw?.hookStyle)
                } as BrandKit;
              } catch {
                return null;
              }
            })
            .filter((k): k is BrandKit => k !== null);
          if (parsed.length > 0) setBrandKits(parsed);
        }
      });

    const unlistenPromises = [
      studioApi.onSidecarLog((msg) => appendAnalyzingLog(`[python-core] ${msg}`)),
      studioApi.onRenderProgress((ev) => applyRenderProgressEvent(ev)),
      studioApi.onPipelineProgress((ev) => applyPipelineProgressEvent(ev)),
      studioApi.onDependencyProgress((ev) => applyDependencyProgressEvent(ev)),
      studioApi.onAppUpdateProgress((ev) => applyUpdateProgressEvent(ev)),
      studioApi.onYouTubeProgress((ev) => setYouTubeUploadProgress(ev))
    ];

    return () => {
      active = false;
      if (updateTimer !== null) {
        window.clearTimeout(updateTimer);
      }
      unlistenPromises.forEach((p) => p.then((fn) => fn()).catch(() => {}));
    };
  }, [
    navigate,
    setTheme,
    setMode,
    setLang,
    setSetupCompleted,
    setGpuAccelerationEnabled,
    setClipPadding,
    setRuntimeSnapshot,
    setTempSizeMb,
    patchOnboarding,
    patchCreate,
    patchRenderConfig,
    setSettingsPromptOverride,
    setProjects,
    setClips,
    setBrandKits,
    appendAnalyzingLog,
    applyRenderProgressEvent,
    applyPipelineProgressEvent,
    applyDependencyProgressEvent,
    setUpdaterState,
    applyUpdateCheckResult,
    applyUpdateProgressEvent,
    setYouTubeAccounts,
    setYouTubeBrowser,
    setYouTubeUploadProgress,
    setYouTubePublishDefaults
  ]);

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
        navigate(r, sub && VALID_SETTINGS.includes(sub) ? sub : undefined);
      }
    };
    window.addEventListener('hashchange', syncHash);
    return () => window.removeEventListener('hashchange', syncHash);
  }, [navigate]);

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
      <main className="app-main">{renderScreen()}</main>
      <QueueDrawer />
      <GlobalModal />
      <UpdateModal />
      <ToastStack />
    </div>
  );
}
export default App;
