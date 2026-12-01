import { useEffect } from 'react';
import i18n from '@/i18n';
import { FloatingPillNav } from '@/components/layout/FloatingPillNav';
import { GlobalModal } from '@/components/layout/GlobalModal';
import { QueueDrawer } from '@/components/layout/QueueDrawer';
import { ToastStack } from '@/components/layout/ToastStack';
import { AI_PROVIDER_BASE_URLS } from '@/lib/defaults';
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
  'repliz',
  'storage',
  'about'
];

export function App() {
  const theme = useStudioStore((s) => s.theme);
  const mode = useStudioStore((s) => s.mode);
  const lang = useStudioStore((s) => s.lang);
  const route = useStudioStore((s) => s.route);
  const navigate = useStudioStore((s) => s.navigate);
  const setSetupCompleted = useStudioStore((s) => s.setSetupCompleted);
  const setGpuAccelerationEnabled = useStudioStore((s) => s.setGpuAccelerationEnabled);
  const setClipPadding = useStudioStore((s) => s.setClipPadding);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const setTempSizeMb = useStudioStore((s) => s.setTempSizeMb);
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

  useEffect(() => {
    if (!studioApi.isTauriRuntime()) return;
    let active = true;
    setRuntimeSnapshot({ isNative: true });

    Promise.all([
      studioApi.getConfig(),
      studioApi.getRuntimeInfo(),
      studioApi.getSecretStatus(),
      studioApi.probeEngines(),
      studioApi.detectGpuReport(),
      studioApi.getCookiesStatus(),
      studioApi.listSessions(),
      studioApi.listClips(),
      studioApi.dbListBrandKits(),
      studioApi.dbGetSetting('ai_models_list')
    ])
      .then(
        ([
          cfg,
          runtimeInfo,
          secrets,
          engines,
          gpuReport,
          cookies,
          sessions,
          clips,
          dbKits,
          savedModelsJson
        ]) => {
          if (!active) return;

          setRuntimeSnapshot({
            isNative: true,
            binariesDir: runtimeInfo?.binaries_dir ?? '',
            sidecarMode: runtimeInfo?.sidecar_mode ?? '',
            engines,
            gpuReport,
            gpuEncoders: gpuReport?.encoders ?? [],
            cookiesMessage: cookies.message,
            hasAiKey: secrets.has_ai_api_key,
            hasReplizKeys: Boolean(secrets.has_repliz_access_key && secrets.has_repliz_secret_key)
          });
          patchCreate({ cookiesValid: cookies.valid });
          patchOnboarding({ cookiesLoaded: cookies.valid });
          setTempSizeMb(0);

          if (cfg) {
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
            setClipPadding(cfg.clip_padding_before ?? 1.0, cfg.clip_padding_after ?? 1.0);

            const outFolder = cfg.sessions_dir?.trim() || runtimeInfo?.sessions_dir || '';
            if (outFolder) {
              patchRenderConfig({ outputFolder: outFolder });
            }
          }

          if (sessions.length > 0) setProjects(sessions);
          if (clips.length > 0) setClips(clips);

          if (dbKits.length > 0) {
            const parsed: BrandKit[] = dbKits
              .map((k) => {
                try {
                  return { ...JSON.parse(k.payloadJson), id: k.id, name: k.name, isDefault: k.isDefault } as BrandKit;
                } catch {
                  return null;
                }
              })
              .filter((k): k is BrandKit => k !== null);
            if (parsed.length > 0) setBrandKits(parsed);
          }
        }
      )
      .catch(() => {
        // Non-fatal startup probe fallback
      });

    const unlistenPromises = [
      studioApi.onSidecarLog((msg) => appendAnalyzingLog(`[python-core] ${msg}`)),
      studioApi.onRenderProgress((ev) => applyRenderProgressEvent(ev)),
      studioApi.onPipelineProgress((ev) => applyPipelineProgressEvent(ev)),
      studioApi.onDependencyProgress((ev) => applyDependencyProgressEvent(ev))
    ];

    return () => {
      active = false;
      unlistenPromises.forEach((p) => p.then((fn) => fn()).catch(() => {}));
    };
  }, [
    navigate,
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
    applyDependencyProgressEvent
  ]);

  useEffect(() => {
    const html = document.documentElement;
    html.setAttribute('data-theme', theme);
    html.setAttribute('data-mode', mode);
    html.setAttribute('lang', lang);
    if (i18n.language !== lang) {
      i18n.changeLanguage(lang);
    }
  }, [theme, mode, lang]);

  useEffect(() => {
    const syncHash = () => {
      const raw = window.location.hash.replace(/^#\/?/, '').split('?')[0];
      const parts = raw.split('/').filter(Boolean);
      const r = parts[0] as AppRoute | undefined;
      const sub = parts[1] as SettingsSection | undefined;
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
      <ToastStack />
    </div>
  );
}
export default App;
