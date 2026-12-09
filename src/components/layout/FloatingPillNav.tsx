import * as Popover from '@radix-ui/react-popover';
import { ArrowUpCircle, Minus, Moon, Palette, Settings, Square, Sun, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { BrandMark } from '@/components/brand/BrandMark';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { AppRoute, ThemeId } from '@/types/domain';

const THEME_OPTIONS: { id: ThemeId; dot: string; desc: string }[] = [
  { id: 'graphite', dot: '#6346EB', desc: 'Graphite · Electric Violet' },
  { id: 'crimson', dot: '#D34033', desc: 'Charcoal · Crimson Accent' },
  { id: 'neon', dot: 'linear-gradient(135deg,#CF4A0A,#C61763)', desc: 'Obsidian · Sunset Gradient' },
  { id: 'lightpro', dot: '#2563EB', desc: 'Editorial Slate · Royal Blue' }
];

export function FloatingPillNav() {
  const { t } = useTranslation();
  const route = useStudioStore((s) => s.route);
  const theme = useStudioStore((s) => s.theme);
  const mode = useStudioStore((s) => s.mode);
  const lang = useStudioStore((s) => s.lang);
  const queue = useStudioStore((s) => s.queue);
  const queueDrawerOpen = useStudioStore((s) => s.queueDrawerOpen);
  const updater = useStudioStore((s) => s.updater);
  const navigate = useStudioStore((s) => s.navigate);
  const setTheme = useStudioStore((s) => s.setTheme);
  const setMode = useStudioStore((s) => s.setMode);
  const toggleMode = useStudioStore((s) => s.toggleMode);
  const toggleLang = useStudioStore((s) => s.toggleLang);
  const setQueueDrawerOpen = useStudioStore((s) => s.setQueueDrawerOpen);
  const setUpdaterState = useStudioStore((s) => s.setUpdaterState);

  const navItems: { id: AppRoute; label: string; match: AppRoute[] }[] = [
    { id: 'create', label: t('nav.create'), match: ['create', 'analyzing', 'highlights', 'style', 'render'] },
    { id: 'clips', label: t('nav.clips'), match: ['clips'] },
    { id: 'projects', label: t('nav.projects'), match: ['projects'] },
    { id: 'calendar', label: t('nav.calendar'), match: ['calendar'] },
    { id: 'brand', label: t('nav.brand'), match: ['brand'] }
  ];

  const activeJobs = queue.filter((j) => j.status === 'rendering' || j.status === 'captions' || j.status === 'waiting');
  const avgPct = activeJobs.length
    ? Math.round(activeJobs.reduce((sum, j) => sum + j.progress, 0) / activeJobs.length)
    : 100;
  const circ = 37.7;
  const offset = circ - (circ * avgPct) / 100;

  const isOnboarding = route === 'onboarding';

  return (
    <header className="pill-header" data-tauri-drag-region>
      {!isOnboarding && (
      <nav className="pill-nav" aria-label="Main Navigation">
        <button
          type="button"
          className="wordmark"
          title="LarcClipper Pro"
          onClick={() => navigate('create')}
        >
          <BrandMark size={26} tile />
          <span className="wordmark-text">
            <strong>Larc</strong>
            <span className="wordmark-clipper">Clipper</span>
          </span>
          <span className="wordmark-pro">Pro</span>
        </button>

        <span className="pill-divider" aria-hidden="true" />

        <div className="pill-routes">
          {navItems.map((n) => (
            <button
              key={n.id}
              type="button"
              className={`pill-link${n.match.includes(route) ? ' is-active' : ''}`}
              onClick={() => navigate(n.id)}
            >
              {n.label}
            </button>
          ))}
        </div>

        <span className="pill-divider" aria-hidden="true" />

        <div className="pill-utils">
          <button
            type="button"
            className="queue-pill"
            aria-label={t('nav.queueActive')}
            onClick={() => setQueueDrawerOpen(!queueDrawerOpen)}
          >
            <svg className="queue-ring" viewBox="0 0 16 16" aria-hidden="true">
              <circle className="queue-ring-bg" cx="8" cy="8" r="6" />
              <circle
                className="queue-ring-fg"
                cx="8"
                cy="8"
                r="6"
                strokeDasharray={circ}
                strokeDashoffset={offset.toFixed(1)}
              />
            </svg>
            <span>
              {activeJobs.length}/{queue.length}
            </span>
          </button>

          <Popover.Root>
            <Popover.Trigger asChild>
              <button
                type="button"
                className="pill-icon-btn"
                title={`${t('nav.themeLabel')}: ${t(`themes.${theme}`)}`}
                aria-label={t('nav.themeLabel')}
              >
                <Palette className="lc-icon" />
              </button>
            </Popover.Trigger>
            <Popover.Portal>
              <Popover.Content sideOffset={10} align="end" className="popover-panel" style={{ width: 340 }}>
                <div
                  className="flex items-center justify-between"
                  style={{
                    padding: '4px 8px 8px',
                    borderBottom: '1px solid var(--border)',
                    marginBottom: 6
                  }}
                >
                  <span style={{ fontSize: 12, fontWeight: 700 }}>{t('nav.themeLabel')}</span>
                  <div className="segmented" style={{ width: 146 }}>
                    <button
                      type="button"
                      className={`segmented-btn${mode === 'dark' ? ' is-active' : ''}`}
                      onClick={() => {
                        setMode('dark');
                        void studioApi.patchConfig({ color_mode: 'dark' });
                      }}
                    >
                      {t('themes.dark')}
                    </button>
                    <button
                      type="button"
                      className={`segmented-btn${mode === 'light' ? ' is-active' : ''}`}
                      onClick={() => {
                        setMode('light');
                        void studioApi.patchConfig({ color_mode: 'light' });
                      }}
                    >
                      {t('themes.light')}
                    </button>
                  </div>
                </div>
                <div className="theme-swatches">
                  {THEME_OPTIONS.map((th) => (
                    <button
                      key={th.id}
                      type="button"
                      className={`swatch-btn${theme === th.id ? ' is-active' : ''}`}
                      onClick={() => {
                        setTheme(th.id);
                        void studioApi.patchConfig({ theme: th.id });
                      }}
                    >
                      <span className="swatch-dot" style={{ background: th.dot }} />
                      <span className="flex flex-col min-w-0">
                        <span>{t(`themes.${th.id}`)}</span>
                        <span className="muted" style={{ fontSize: 11, fontWeight: 400 }}>
                          {th.desc}
                        </span>
                      </span>
                    </button>
                  ))}
                </div>
              </Popover.Content>
            </Popover.Portal>
          </Popover.Root>

          <button
            type="button"
            className="pill-icon-btn"
            title={mode === 'dark' ? t('nav.modeDarkActive') : t('nav.modeLightActive')}
            aria-label={mode === 'dark' ? t('nav.modeDarkActive') : t('nav.modeLightActive')}
            onClick={() => {
              const nextMode = mode === 'dark' ? 'light' : 'dark';
              toggleMode();
              void studioApi.patchConfig({ color_mode: nextMode });
            }}
          >
            {mode === 'dark' ? <Moon className="lc-icon" /> : <Sun className="lc-icon" />}
          </button>

          <button
            type="button"
            className="pill-lang-btn"
            title={t('nav.langToggle')}
            onClick={() => {
              const nextLang = lang === 'id' ? 'en' : 'id';
              toggleLang();
              void studioApi.patchConfig({ language: nextLang });
            }}
          >
            {lang.toUpperCase()}
          </button>

          {updater.info?.updateAvailable && (
            <button
              type="button"
              className="pill-update-badge"
              title={t('updater.navBadgeTitle', { version: updater.info.latestVersion })}
              aria-label={t('updater.navBadgeTitle', { version: updater.info.latestVersion })}
              onClick={() => setUpdaterState({ modalOpen: true })}
            >
              <ArrowUpCircle size={13} />
              <span className="mono">v{updater.info.latestVersion}</span>
            </button>
          )}

          <button
            type="button"
            className={`pill-icon-btn${route === 'settings' ? ' is-active' : ''}`}
            title={t('nav.settings')}
            aria-label={t('nav.settings')}
            onClick={() => navigate('settings', 'general')}
          >
            <Settings className="lc-icon" />
          </button>
        </div>
      </nav>
      )}

      <div className="corner-window-controls">
        <button
          type="button"
          className="win-btn"
          aria-label="Minimize"
          onClick={() => void studioApi.windowMinimize()}
        >
          <Minus size={13} />
        </button>
        <button
          type="button"
          className="win-btn"
          aria-label="Maximize"
          onClick={() => void studioApi.windowToggleMaximize()}
        >
          <Square size={12} />
        </button>
        <button
          type="button"
          className="win-btn is-close"
          aria-label="Close"
          onClick={() => void studioApi.windowClose()}
        >
          <X size={13} />
        </button>
      </div>
    </header>
  );
}
