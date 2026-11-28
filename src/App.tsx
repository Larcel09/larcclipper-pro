import { useEffect } from 'react';
import i18n from '@/i18n';
import { FloatingPillNav } from '@/components/layout/FloatingPillNav';
import { GlobalModal } from '@/components/layout/GlobalModal';
import { QueueDrawer } from '@/components/layout/QueueDrawer';
import { ToastStack } from '@/components/layout/ToastStack';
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
import type { AppRoute, BrandKit, ProjectItem, SettingsSection, SourceTab } from '@/types/domain';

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
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const setTempSizeMb = useStudioStore((s) => s.setTempSizeMb);
  const patchCreate = useStudioStore((s) => s.patchCreate);
  const patchRenderConfig = useStudioStore((s) => s.patchRenderConfig);
  const setProjects = useStudioStore((s) => s.setProjects);
  const setBrandKits = useStudioStore((s) => s.setBrandKits);
  const applyRenderProgressEvent = useStudioStore((s) => s.applyRenderProgressEvent);
  const applyPipelineProgressEvent = useStudioStore((s) => s.applyPipelineProgressEvent);
  const applyDependencyProgressEvent = useStudioStore((s) => s.applyDependencyProgressEvent);

  useEffect(() => {
    if (!studioApi.isTauriRuntime()) return;
    let active = true;
    setRuntimeSnapshot({ isNative: true });

    Promise.all([
      studioApi.probeEngines(),
      studioApi.getBinariesDir(),
      studioApi.detectGpuEncoders(),
      studioApi.getCookiesStatus(),
      studioApi.getStorageStats(),
      studioApi.dbListProjects(),
      studioApi.dbListBrandKits()
    ])
      .then(([engines, binariesDir, gpuEncoders, cookies, stats, dbProjects, dbKits]) => {
        if (!active) return;
        setRuntimeSnapshot({
          isNative: true,
          binariesDir,
          engines,
          gpuEncoders,
          cookiesMessage: cookies.message
        });
        patchCreate({ cookiesValid: cookies.valid });
        setTempSizeMb(stats.tempSizeMb);
        if (stats.outputDir) {
          patchRenderConfig({ outputFolder: stats.outputDir });
        }
        if (dbProjects.length > 0) {
          const mapped: ProjectItem[] = dbProjects.map((p) => ({
            id: p.id,
            title: p.title,
            channel: p.channel,
            source: (p.source as SourceTab) || 'youtube',
            duration: p.duration,
            date: p.createdAt,
            clipsCount: p.clipsCount,
            renderedCount: p.renderedCount,
            stepReached: p.renderedCount > 0 ? 'render' : 'highlights',
            thumb: ''
          }));
          setProjects(mapped);
        }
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
      })
      .catch(() => {
        // Non-fatal startup probe fallback
      });

    const unlistenPromises = [
      studioApi.onRenderProgress((ev) => applyRenderProgressEvent(ev)),
      studioApi.onPipelineProgress((ev) => applyPipelineProgressEvent(ev)),
      studioApi.onDependencyProgress((ev) => applyDependencyProgressEvent(ev))
    ];

    return () => {
      active = false;
      unlistenPromises.forEach((p) => p.then((fn) => fn()).catch(() => {}));
    };
  }, [
    setRuntimeSnapshot,
    setTempSizeMb,
    patchCreate,
    patchRenderConfig,
    setProjects,
    setBrandKits,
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
