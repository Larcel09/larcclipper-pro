import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpCircle,
  Check,
  Copy,
  Cpu,
  Folder,
  FolderOpen,
  HardDrive,
  Info,
  KeyRound,
  Loader2,
  Lock,
  Mic,
  Moon,
  Palette,
  RefreshCw,
  Sparkles,
  Star,
  Sun,
  Trash2,
  Upload,
  Youtube
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { BrandMark } from '@/components/brand/BrandMark';
import { DependenciesManager } from '@/components/settings/DependenciesManager';
import { GpuAccelerationCard } from '@/components/settings/GpuAccelerationCard';
import { AI_PROVIDER_BASE_URLS } from '@/lib/defaults';
import { DEFAULT_HIGHLIGHT_PROMPT } from '@/lib/prompts';
import { isValidAiBaseUrl, studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { SettingsSection, ThemeId, YouTubeBeginLoginResult, YouTubeVisibility } from '@/types/domain';

function YouTubeChannelAvatar({ avatarUrl, channelName }: { avatarUrl: string; channelName: string }) {
  const [imgFailed, setImgFailed] = useState(false);
  const initial = (channelName.trim().charAt(0) || 'Y').toUpperCase();

  if (!avatarUrl || imgFailed) {
    return <span className="youtube-channel-avatar">{initial}</span>;
  }

  return (
    <img
      src={avatarUrl}
      alt={channelName}
      className="youtube-channel-avatar"
      onError={() => setImgFailed(true)}
    />
  );
}

export function SettingsScreen() {
  const { t } = useTranslation();
  const sec = useStudioStore((s) => s.settingsSection);
  const theme = useStudioStore((s) => s.theme);
  const mode = useStudioStore((s) => s.mode);
  const lang = useStudioStore((s) => s.lang);
  const onboarding = useStudioStore((s) => s.onboarding);
  const outputFolder = useStudioStore((s) => s.renderConfig.outputFolder);
  const padBefore = useStudioStore((s) => s.clipPaddingBefore);
  const padAfter = useStudioStore((s) => s.clipPaddingAfter);
  const cookiesValid = useStudioStore((s) => s.create.cookiesValid);
  const youtubeAccounts = useStudioStore((s) => s.youtubeAccounts);
  const youtubeBrowser = useStudioStore((s) => s.youtubeBrowser);
  const youtubeUploadProgress = useStudioStore((s) => s.youtubeUploadProgress);
  const youtubeDefaultPublishTime = useStudioStore((s) => s.youtubeDefaultPublishTime);
  const youtubeDefaultVisibility = useStudioStore((s) => s.youtubeDefaultVisibility);
  const runtime = useStudioStore((s) => s.runtime);
  const settingsUi = useStudioStore((s) => s.settingsUi);
  const promptOverride = useStudioStore((s) => s.settingsPromptOverride);
  const updater = useStudioStore((s) => s.updater);

  const navigate = useStudioStore((s) => s.navigate);
  const setTheme = useStudioStore((s) => s.setTheme);
  const setMode = useStudioStore((s) => s.setMode);
  const setLang = useStudioStore((s) => s.setLang);
  const setClipPadding = useStudioStore((s) => s.setClipPadding);
  const patchOnboarding = useStudioStore((s) => s.patchOnboarding);
  const patchCreate = useStudioStore((s) => s.patchCreate);
  const patchRenderConfig = useStudioStore((s) => s.patchRenderConfig);
  const setYouTubeAccounts = useStudioStore((s) => s.setYouTubeAccounts);
  const setYouTubeBrowser = useStudioStore((s) => s.setYouTubeBrowser);
  const setYouTubePublishDefaults = useStudioStore((s) => s.setYouTubePublishDefaults);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const setPromptOverride = useStudioStore((s) => s.setSettingsPromptOverride);
  const openModal = useStudioStore((s) => s.openModal);
  const clearTempCache = useStudioStore((s) => s.clearTempCache);
  const pushToast = useStudioStore((s) => s.pushToast);
  const setUpdaterState = useStudioStore((s) => s.setUpdaterState);
  const applyUpdateCheckResult = useStudioStore((s) => s.applyUpdateCheckResult);

  const [aiKeyInput, setAiKeyInput] = useState(onboarding.apiKey);
  const [fetchingModels, setFetchingModels] = useState(false);
  const [testingConn, setTestingConn] = useState(false);
  const [elevenKeyInput, setElevenKeyInput] = useState('');
  const [savingElevenKey, setSavingElevenKey] = useState(false);
  const [testingEleven, setTestingEleven] = useState(false);

  const persistElevenLabsKey = async (key: string) => {
    await studioApi.saveSecretKey('elevenlabs_api_key', key);
    const status = await studioApi.getSecretStatus();
    setRuntimeSnapshot({
      hasElevenLabsKey: Boolean(status?.has_elevenlabs_api_key)
    });
    setElevenKeyInput('');
  };
  const [probingBrowser, setProbingBrowser] = useState(false);
  const [startingLogin, setStartingLogin] = useState(false);
  const [confirmingLogin, setConfirmingLogin] = useState(false);
  const [pendingLogin, setPendingLogin] = useState<YouTubeBeginLoginResult | null>(null);
  const [busyAccountId, setBusyAccountId] = useState<string | null>(null);

  useEffect(() => {
    setAiKeyInput(onboarding.apiKey);
  }, [onboarding.apiKey]);

  const handleRefreshYouTube = async () => {
    if (!studioApi.isTauriRuntime()) {
      pushToast(t('common.desktopRequired'), 'info');
      return;
    }
    setProbingBrowser(true);
    try {
      const [browserInfo, accounts] = await Promise.all([
        studioApi.probeYouTubeBrowser(),
        studioApi.listYouTubeAccounts()
      ]);
      setYouTubeBrowser(browserInfo);
      setYouTubeAccounts(accounts);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    } finally {
      setProbingBrowser(false);
    }
  };

  const handleBeginYouTubeLogin = async (accountId?: string) => {
    if (!studioApi.isTauriRuntime()) {
      pushToast(t('common.desktopRequired'), 'info');
      return;
    }
    if (startingLogin || confirmingLogin) return;
    setStartingLogin(true);
    try {
      const res = await studioApi.beginYouTubeLogin(accountId);
      setPendingLogin(res);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    } finally {
      setStartingLogin(false);
    }
  };

  const handleConfirmYouTubeLogin = async () => {
    if (!pendingLogin || confirmingLogin) return;
    setConfirmingLogin(true);
    try {
      const res = await studioApi.confirmYouTubeLogin(
        pendingLogin.profileId,
        pendingLogin.accountId ?? undefined,
        pendingLogin.browserChannel
      );
      setYouTubeAccounts(res.accounts);
      setPendingLogin(null);
      pushToast(
        t('settings.youtubeConnectedToast', { name: res.account.channelName }),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    } finally {
      setConfirmingLogin(false);
    }
  };

  const handleCancelYouTubeLogin = async () => {
    if (!pendingLogin || confirmingLogin) return;
    const profileId = pendingLogin.profileId;
    setPendingLogin(null);
    try {
      const res = await studioApi.cancelYouTubeLogin(profileId);
      if (res.accounts) {
        setYouTubeAccounts(res.accounts);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'danger');
    }
  };

  const persistYouTubeDefaults = (nextTime: string, nextVis: YouTubeVisibility) => {
    setYouTubePublishDefaults(nextTime, nextVis);
    void studioApi
      .patchConfig({
        youtube_default_publish_time: nextTime,
        youtube_default_visibility: nextVis
      })
      .then(() => pushToast(t('settings.youtubeDefaultsSavedToast'), 'success'))
      .catch((err) => pushToast(err instanceof Error ? err.message : String(err), 'danger'));
  };

  const pendingChannelName = pendingLogin?.accountId
    ? youtubeAccounts.find((a) => a.id === pendingLogin.accountId)?.channelName
    : undefined;

  const sections: { id: SettingsSection; label: string; icon: typeof Palette }[] = [
    { id: 'general', label: t('settings.sections.general'), icon: Palette },
    { id: 'ai', label: t('settings.sections.ai'), icon: Sparkles },
    { id: 'cookies', label: t('settings.sections.cookies'), icon: KeyRound },
    { id: 'engine', label: t('settings.sections.engine'), icon: Cpu },
    { id: 'youtube', label: t('settings.sections.youtube'), icon: Youtube },
    { id: 'storage', label: t('settings.sections.storage'), icon: HardDrive },
    { id: 'about', label: t('settings.sections.about'), icon: Info }
  ];

  const themeCards: { id: ThemeId; name: string; desc: string; bg: string; surf: string; acc: string; txt: string }[] = [
    { id: 'graphite', name: t('themes.graphite'), desc: t('themes.graphiteDesc'), bg: '#0E0F12', surf: '#16181D', acc: '#6246EA', txt: '#F2F4F8' },
    { id: 'crimson', name: t('themes.crimson'), desc: t('themes.crimsonDesc'), bg: '#161616', surf: '#1F2125', acc: '#C9382C', txt: '#FFFFFF' },
    { id: 'neon', name: t('themes.neon'), desc: t('themes.neonDesc'), bg: '#0A0A0F', surf: '#13131B', acc: 'linear-gradient(135deg,#CF4A0A,#C61763)', txt: '#F7F7FC' },
    { id: 'lightpro', name: t('themes.lightpro'), desc: t('themes.lightproDesc'), bg: '#F7F8FA', surf: '#FFFFFF', acc: '#1D4ED8', txt: '#0F172A' }
  ];

  return (
    <div className="settings-workspace">
      <aside className="settings-nav" aria-label={t('settings.title')}>
        <div className="px-2.5 pt-1 pb-2.5 font-bold" style={{ fontSize: 15 }}>
          {t('settings.title')}
        </div>
        {sections.map((s) => {
          const Icon = s.icon;
          return (
            <button
              key={s.id}
              type="button"
              className={`settings-nav-item${sec === s.id ? ' is-active' : ''}`}
              onClick={() => navigate('settings', s.id)}
            >
              <Icon size={16} />
              <span>{s.label}</span>
            </button>
          );
        })}
      </aside>

      <section className="settings-content">
        <div className="page-container-narrow">
          {sec === 'general' && (
            <div className="flex flex-col gap-5">
              <div className="card flex flex-col gap-4">
                <h2 className="h3">{t('settings.generalThemeTitle')}</h2>
                <div className="theme-cards-grid">
                  {themeCards.map((tc) => (
                    <button
                      key={tc.id}
                      type="button"
                      className={`theme-preview-card${theme === tc.id ? ' is-active' : ''}`}
                      onClick={() => {
                        setTheme(tc.id);
                        void studioApi.patchConfig({ theme: tc.id });
                      }}
                    >
                      <div className="theme-mini-mock" style={{ background: tc.bg, color: tc.txt }}>
                        <div className="flex justify-between items-center">
                          <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: '-0.02em' }}>
                            Larc<span style={{ fontWeight: 500, opacity: 0.75 }}>Clipper</span>
                          </span>
                          <span style={{ width: 28, height: 10, borderRadius: 99, background: tc.acc }} />
                        </div>
                        <div
                          style={{
                            height: 26,
                            borderRadius: 6,
                            background: tc.surf,
                            border: '1px solid rgba(128,128,128,0.2)'
                          }}
                        />
                      </div>
                      <div>
                        <strong style={{ fontSize: 13.5 }}>{tc.name}</strong>
                        <div className="muted" style={{ fontSize: 11.5 }}>
                          {tc.desc}
                        </div>
                      </div>
                    </button>
                  ))}
                </div>

                <div className="options-grid-2">
                  <div className="field">
                    <span className="field-label">{t('settings.generalModeTitle')}</span>
                    <div className="segmented w-full">
                      <button
                        type="button"
                        className={`segmented-btn${mode === 'dark' ? ' is-active' : ''}`}
                        onClick={() => {
                          setMode('dark');
                          void studioApi.patchConfig({ color_mode: 'dark' });
                        }}
                      >
                        <Moon size={14} />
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
                        <Sun size={14} />
                        {t('themes.light')}
                      </button>
                    </div>
                  </div>
                  <div className="field">
                    <span className="field-label">{t('settings.generalLangTitle')}</span>
                    <div className="segmented w-full">
                      <button
                        type="button"
                        className={`segmented-btn${lang === 'en' ? ' is-active' : ''}`}
                        onClick={() => {
                          setLang('en');
                          void studioApi.patchConfig({ language: 'en' });
                        }}
                      >
                        English (EN)
                      </button>
                      <button
                        type="button"
                        className={`segmented-btn${lang === 'id' ? ' is-active' : ''}`}
                        onClick={() => {
                          setLang('id');
                          void studioApi.patchConfig({ language: 'id' });
                        }}
                      >
                        Indonesia (ID)
                      </button>
                    </div>
                  </div>
                </div>
              </div>

              <div className="card flex flex-col gap-3">
                <h2 className="h3">{t('settings.paddingTitle')}</h2>
                <p className="muted m-0" style={{ fontSize: 12.5 }}>
                  {t('settings.paddingDesc')}
                </p>
                <div className="options-grid-2">
                  <div className="field">
                    <label className="field-label" htmlFor="set-pad-before">
                      {t('settings.paddingBefore')}
                    </label>
                    <input
                      id="set-pad-before"
                      type="number"
                      min={0}
                      max={10}
                      step={0.5}
                      className="input mono"
                      value={padBefore}
                      onChange={(e) => {
                        const v = Math.max(0, Math.min(10, Number(e.target.value) || 0));
                        setClipPadding(v, padAfter);
                        void studioApi.patchConfig({ clip_padding_before: v });
                      }}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="set-pad-after">
                      {t('settings.paddingAfter')}
                    </label>
                    <input
                      id="set-pad-after"
                      type="number"
                      min={0}
                      max={10}
                      step={0.5}
                      className="input mono"
                      value={padAfter}
                      onChange={(e) => {
                        const v = Math.max(0, Math.min(10, Number(e.target.value) || 0));
                        setClipPadding(padBefore, v);
                        void studioApi.patchConfig({ clip_padding_after: v });
                      }}
                    />
                  </div>
                </div>
              </div>
            </div>
          )}

          {sec === 'ai' && (
            <div className="flex flex-col gap-5">
              <div className="card flex flex-col gap-4">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <h2 className="h3">{t('settings.aiProvidersTitle')}</h2>
                  <span className="badge badge-success">
                    {runtime.hasAiKey ? t('settings.keyStoredBadge') : t('settings.keyringBadge')}
                  </span>
                </div>
                <div className="options-grid-2">
                  <div className="field">
                    <span className="field-label">{t('settings.activeProvider')}</span>
                    <select
                      className="select"
                      value={onboarding.provider}
                      onChange={(e) => {
                        const prov = e.target.value;
                        const preset = AI_PROVIDER_BASE_URLS[prov];
                        const nextBase = preset?.baseUrl ?? onboarding.baseUrl;
                        patchOnboarding({
                          provider: prov,
                          baseUrl: nextBase,
                          model: '',
                          availableModels: [],
                          connTested: false
                        });
                        patchCreate({ aiModel: '' });
                        void studioApi.patchConfig({
                          ai_provider: prov,
                          ai_base_url: nextBase,
                          ai_model: ''
                        });
                      }}
                    >
                      <option value="gemini">{t('onboarding.providers.gemini.name')}</option>
                      <option value="openai">{t('onboarding.providers.openai.name')}</option>
                      <option value="openrouter">{t('onboarding.providers.openrouter.name')}</option>
                      <option value="groq">{t('onboarding.providers.groq.name')}</option>
                      <option value="ollama">{t('onboarding.providers.ollama.name')}</option>
                      <option value="custom">{t('onboarding.providers.custom.name')}</option>
                    </select>
                  </div>
                  <div className="field">
                    <span className="field-label">{t('settings.apiKeyLabel')}</span>
                    <div className="input-group">
                      <input
                        type="password"
                        className="input mono"
                        placeholder={
                          runtime.hasAiKey ? t('settings.apiKeySavedPh') : t('settings.apiKeyPlaceholder')
                        }
                        value={aiKeyInput}
                        onChange={(e) => setAiKeyInput(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill"
                        onClick={async () => {
                          const trimmed = aiKeyInput.trim();
                          if (!trimmed && runtime.hasAiKey) {
                            pushToast(t('settings.keyStoredBadge'), 'info');
                            return;
                          }
                          const cleanBase = onboarding.baseUrl.trim();
                          if (!isValidAiBaseUrl(cleanBase)) {
                            pushToast('Base URL must use https:// (or http://localhost for local models).', 'danger');
                            return;
                          }
                          try {
                            if (cleanBase) {
                              await studioApi.patchConfig({
                                ai_provider: onboarding.provider,
                                ai_base_url: cleanBase
                              });
                            }
                            await studioApi.saveSecretKey('ai_api_key', trimmed);
                            setAiKeyInput('');
                            patchOnboarding({ apiKey: '' });
                            setRuntimeSnapshot({ hasAiKey: Boolean(trimmed) });
                            pushToast(t('settings.apiKeySaved'), 'success');
                          } catch (err) {
                            pushToast(String(err), 'danger');
                          }
                        }}
                      >
                        {t('common.save')}
                      </button>
                    </div>
                  </div>
                </div>

                <div className="field">
                  <span className="field-label">{t('settings.baseUrlLabel')}</span>
                  <input
                    className="input mono"
                    placeholder="https://api.openai.com/v1"
                    value={onboarding.baseUrl}
                    onChange={(e) => {
                      patchOnboarding({ baseUrl: e.target.value });
                    }}
                    onBlur={(e) => {
                      const val = e.target.value.trim();
                      if (isValidAiBaseUrl(val)) {
                        void studioApi.dbSetSetting('ai_base_url', val).catch(() => {});
                      }
                    }}
                  />
                </div>

                <div className="flex items-end gap-3 flex-wrap">
                  <div className="field flex-1" style={{ minWidth: 220 }}>
                    <span className="field-label">{t('settings.modelLabel')}</span>
                    <select
                      className="select"
                      value={onboarding.model}
                      onChange={(e) => {
                        patchOnboarding({ model: e.target.value, connTested: false });
                        patchCreate({ aiModel: e.target.value });
                        void studioApi.dbSetSetting('ai_model', e.target.value);
                      }}
                    >
                      <option value="">{t('create.selectModelPh')}</option>
                      {onboarding.availableModels.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-pill"
                    disabled={fetchingModels || testingConn}
                    onClick={async () => {
                      setFetchingModels(true);
                      try {
                        const cleanBase = onboarding.baseUrl.trim();
                        if (!isValidAiBaseUrl(cleanBase)) {
                          throw new Error('Base URL must use https:// (or http://localhost for local models).');
                        }
                        if (cleanBase) {
                          await studioApi.patchConfig({
                            ai_provider: onboarding.provider,
                            ai_base_url: cleanBase
                          });
                        }
                        const explicitKey = (aiKeyInput || onboarding.apiKey).trim();
                        if (explicitKey) {
                          await studioApi.saveSecretKey('ai_api_key', explicitKey);
                          setAiKeyInput('');
                          patchOnboarding({ apiKey: '' });
                          setRuntimeSnapshot({ hasAiKey: true });
                        }
                        const list = await studioApi.fetchAiModels({
                          baseUrl: cleanBase
                        });
                        const chosen = list[0] ?? '';
                        patchOnboarding({
                          availableModels: list,
                          model: chosen
                        });
                        patchCreate({ aiModel: chosen });
                        void studioApi.dbSetSetting('ai_models_list', JSON.stringify(list));
                        void studioApi.dbSetSetting('ai_model', chosen);
                        pushToast(t('create.modelsLoaded', { n: list.length }), 'success');
                      } catch (err) {
                        pushToast(String(err), 'danger');
                      } finally {
                        setFetchingModels(false);
                      }
                    }}
                  >
                    <RefreshCw size={14} className={fetchingModels ? 'animate-spin' : undefined} />
                    {fetchingModels ? t('common.loading') : t('settings.fetchModelsBtn')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-pill"
                    disabled={!onboarding.model.trim() || testingConn || fetchingModels}
                    aria-busy={testingConn || undefined}
                    onClick={async () => {
                      if (testingConn) return;
                      setTestingConn(true);
                      try {
                        const cleanBase = onboarding.baseUrl.trim();
                        if (!isValidAiBaseUrl(cleanBase)) {
                          throw new Error('Base URL must use https:// (or http://localhost for local models).');
                        }
                        if (cleanBase) {
                          await studioApi.patchConfig({
                            ai_provider: onboarding.provider,
                            ai_base_url: cleanBase
                          });
                        }
                        const explicitKey = (aiKeyInput || onboarding.apiKey).trim();
                        if (explicitKey) {
                          await studioApi.saveSecretKey('ai_api_key', explicitKey);
                          setAiKeyInput('');
                          patchOnboarding({ apiKey: '' });
                          setRuntimeSnapshot({ hasAiKey: true });
                        }
                        const res = await studioApi.testAiConnection(onboarding.provider, onboarding.model, {
                          baseUrl: cleanBase
                        });
                        if (res.ok) {
                          patchOnboarding({ connTested: true });
                          void studioApi.patchConfig({
                            ai_provider: onboarding.provider,
                            ai_base_url: cleanBase,
                            ai_model: onboarding.model
                          });
                          pushToast(
                            t('settings.connVerified', { model: onboarding.model, ms: res.latencyMs }),
                            'success'
                          );
                        }
                      } catch (err) {
                        pushToast(String(err), 'danger');
                      } finally {
                        setTestingConn(false);
                      }
                    }}
                  >
                    {testingConn ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                    {testingConn ? t('settings.testingConnBtn') : t('settings.testConnBtn')}
                  </button>
                </div>
              </div>

              <div className="card flex flex-col gap-3">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="flex items-center gap-2">
                    <Mic size={16} style={{ color: 'var(--accent-text)' }} />
                    <h2 className="h3 m-0">{t('settings.elevenLabsTitle')}</h2>
                  </div>
                  <span className={`badge ${runtime.hasElevenLabsKey ? 'badge-success' : ''}`}>
                    {runtime.hasElevenLabsKey ? t('settings.keyStoredBadge') : t('settings.keyringBadge')}
                  </span>
                </div>
                <p className="muted m-0" style={{ fontSize: 12.5 }}>
                  {t('settings.elevenLabsDesc')}
                </p>
                <div className="flex items-end gap-3 flex-wrap">
                  <div className="field flex-1" style={{ minWidth: 220 }}>
                    <span className="field-label">{t('settings.elevenLabsKeyLabel')}</span>
                    <input
                      type="password"
                      className="input mono"
                      placeholder={
                        runtime.hasElevenLabsKey
                          ? t('settings.apiKeySavedPh')
                          : t('settings.elevenLabsKeyPh')
                      }
                      value={elevenKeyInput}
                      onChange={(e) => setElevenKeyInput(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-pill"
                    disabled={savingElevenKey || !elevenKeyInput.trim()}
                    onClick={async () => {
                      const trimmed = elevenKeyInput.trim();
                      if (!trimmed) {
                        if (runtime.hasElevenLabsKey) {
                          pushToast(t('settings.keyStoredBadge'), 'info');
                        }
                        return;
                      }
                      setSavingElevenKey(true);
                      try {
                        await persistElevenLabsKey(trimmed);
                        pushToast(t('settings.elevenLabsKeySaved'), 'success');
                      } catch (err) {
                        pushToast(err instanceof Error ? err.message : String(err), 'danger');
                      } finally {
                        setSavingElevenKey(false);
                      }
                    }}
                  >
                    {t('settings.elevenLabsSaveBtn')}
                  </button>
                  {runtime.hasElevenLabsKey && (
                    <button
                      type="button"
                      className="btn btn-danger btn-sm btn-pill"
                      disabled={savingElevenKey || testingEleven}
                      onClick={async () => {
                        setSavingElevenKey(true);
                        try {
                          await persistElevenLabsKey('');
                          setElevenKeyInput('');
                          setRuntimeSnapshot({ hasElevenLabsKey: false });
                          pushToast(t('settings.elevenLabsKeyRemoved'), 'info');
                        } catch (err) {
                          pushToast(err instanceof Error ? err.message : String(err), 'danger');
                        } finally {
                          setSavingElevenKey(false);
                        }
                      }}
                    >
                      <Trash2 size={13} />
                      {t('settings.elevenLabsRemoveBtn')}
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-primary btn-pill"
                    disabled={testingEleven || savingElevenKey}
                    onClick={async () => {
                      setTestingEleven(true);
                      try {
                        const trimmed = elevenKeyInput.trim();
                        const voices = await studioApi.listTtsVoices(
                          'elevenlabs',
                          trimmed || undefined
                        );
                        if (trimmed) {
                          await persistElevenLabsKey(trimmed);
                        }
                        pushToast(
                          t('settings.elevenLabsVoicesLoaded', { n: voices.length }),
                          'success'
                        );
                      } catch (err) {
                        pushToast(err instanceof Error ? err.message : String(err), 'danger');
                      } finally {
                        setTestingEleven(false);
                      }
                    }}
                  >
                    <RefreshCw size={14} className={testingEleven ? 'animate-spin' : undefined} />
                    {testingEleven ? t('common.loading') : t('settings.elevenLabsTestBtn')}
                  </button>
                </div>
              </div>

              <div className="card flex flex-col gap-3">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <h2 className="h3">{t('settings.lockedPromptTitle')}</h2>
                  <span className="badge badge-warning">
                    <Lock size={12} />
                    {t('settings.lockedBadge')}
                  </span>
                </div>
                <p className="muted m-0" style={{ fontSize: 12.5 }}>
                  {t('settings.lockedPromptDesc')}
                </p>
                <pre className="locked-prompt-box">{DEFAULT_HIGHLIGHT_PROMPT}</pre>
                <div className="field">
                  <div className="field-label">
                    <span>{t('settings.customPromptTitle')}</span>
                    <span className="mono subtle">
                      {'{num_clips}, {output_language}, {user_direction}, {video_context}, {transcript}'}
                    </span>
                  </div>
                  <textarea
                    className="textarea"
                    value={promptOverride}
                    onChange={(e) => {
                      setPromptOverride(e.target.value);
                      void studioApi.dbSetSetting('prompt_override', e.target.value);
                    }}
                    placeholder={t('settings.customPromptPh')}
                  />
                </div>
              </div>
            </div>
          )}

          {sec === 'cookies' && (
            <div className="card flex flex-col gap-4">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h2 className="h3">{t('settings.cookiesStatusTitle')}</h2>
                <span className={`badge ${cookiesValid ? 'badge-success' : 'badge-warning'}`}>
                  {cookiesValid ? t('settings.cookiesActiveBadge') : t('settings.cookiesInactiveBadge')}
                </span>
              </div>
              <p className="muted m-0" style={{ fontSize: 13 }}>
                {runtime.cookiesMessage || t('settings.cookiesDefaultHint')}
              </p>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn btn-primary btn-pill"
                  onClick={async () => {
                    const picked = await studioApi.pickCookiesFile();
                    if (!picked) {
                      if (!studioApi.isTauriRuntime()) pushToast(t('common.desktopRequired'), 'info');
                      return;
                    }
                    try {
                      const st = await studioApi.saveCookiesFromFile(picked);
                      patchCreate({ cookiesValid: st.valid });
                      patchOnboarding({ cookiesLoaded: st.valid });
                      setRuntimeSnapshot({ cookiesMessage: st.message });
                      pushToast(st.message, st.valid ? 'success' : 'danger');
                    } catch (err) {
                      pushToast(String(err), 'danger');
                    }
                  }}
                >
                  <Upload size={14} />
                  {t('settings.uploadCookiesBtn')}
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-pill"
                  onClick={async () => {
                    const st = await studioApi.deleteCookies();
                    patchCreate({ cookiesValid: st.valid });
                    patchOnboarding({ cookiesLoaded: st.valid });
                    setRuntimeSnapshot({ cookiesMessage: st.message });
                    pushToast(t('settings.cookiesRemoved'), 'info');
                  }}
                >
                  {t('settings.deleteCookiesBtn')}
                </button>
              </div>
              <div className="card-sub" style={{ fontSize: 12, lineHeight: 1.6 }}>
                <strong>{t('onboarding.cookiesGuideTitle')}</strong>
                <br />
                {t('onboarding.cookiesGuide1')}
                <br />
                {t('onboarding.cookiesGuide2')}
                <br />
                {t('onboarding.cookiesGuide3')}
                <br />
                {t('onboarding.cookiesGuide4')}
                <br />
                <span className="muted">{t('onboarding.cookiesGuideNote')}</span>
              </div>
            </div>
          )}

          {sec === 'engine' && (
            <div className="flex flex-col gap-5">
              <div className="card flex flex-col gap-4">
                <h2 className="h3">{t('settings.engineTitle')}</h2>
                <DependenciesManager />
              </div>
              <GpuAccelerationCard />
            </div>
          )}

          {sec === 'youtube' && (
            <div className="flex flex-col gap-5">
              <div className="card flex flex-col gap-4">
                <div className="flex items-start justify-between gap-3 flex-wrap">
                  <div className="flex flex-col gap-1 min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <Youtube size={17} style={{ color: '#FF0033' }} />
                      <h2 className="h3 m-0">{t('settings.youtubeTitle')}</h2>
                      {youtubeBrowser?.available ? (
                        <span className="badge badge-success" title={t('settings.youtubeBrowserLabel')}>
                          <Check size={11} />
                          {t('settings.youtubeBrowserChrome')}
                        </span>
                      ) : (
                        <span className="badge badge-warning" title={t('settings.youtubeBrowserLabel')}>
                          <AlertTriangle size={11} />
                          {t('settings.youtubeBrowserMissing')}
                        </span>
                      )}
                    </div>
                    <p className="muted m-0" style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                      {t('settings.youtubeDesc')}
                    </p>
                  </div>

                  <div className="flex items-center gap-2 shrink-0 flex-wrap">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm btn-pill"
                      disabled={probingBrowser}
                      onClick={() => void handleRefreshYouTube()}
                    >
                      <RefreshCw size={13} className={probingBrowser ? 'animate-spin' : undefined} />
                      {t('settings.youtubeRefreshBrowserBtn')}
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm btn-pill"
                      disabled={startingLogin || confirmingLogin || Boolean(pendingLogin)}
                      onClick={() => void handleBeginYouTubeLogin()}
                    >
                      {startingLogin ? (
                        <Loader2 size={13} className="animate-spin" />
                      ) : (
                        <Youtube size={13} />
                      )}
                      {startingLogin
                        ? t('settings.youtubeConnectingBtn')
                        : t('settings.youtubeConnectBtn')}
                    </button>
                  </div>
                </div>

                {pendingLogin && (
                  <div className="youtube-pending-card">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <strong style={{ fontSize: 13.5 }}>{t('settings.youtubePendingTitle')}</strong>
                      <div className="flex items-center gap-1.5 flex-wrap">
                        {pendingChannelName && (
                          <span className="badge">{pendingChannelName}</span>
                        )}
                        <span className="badge badge-accent">
                          Google Chrome
                        </span>
                      </div>
                    </div>
                    <p className="m-0" style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                      {t('settings.youtubePendingDesc')}
                    </p>
                    <div className="flex items-center gap-2 flex-wrap">
                      <button
                        type="button"
                        className="btn btn-primary btn-sm btn-pill"
                        disabled={confirmingLogin}
                        onClick={() => void handleConfirmYouTubeLogin()}
                      >
                        {confirmingLogin ? (
                          <Loader2 size={13} className="animate-spin" />
                        ) : (
                          <Check size={13} />
                        )}
                        {confirmingLogin
                          ? t('settings.youtubeConfirmingBtn')
                          : t('settings.youtubeConfirmBtn')}
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm btn-pill"
                        disabled={confirmingLogin}
                        onClick={() => void handleCancelYouTubeLogin()}
                      >
                        {t('settings.youtubeCancelLoginBtn')}
                      </button>
                    </div>
                  </div>
                )}

                {youtubeAccounts.length === 0 ? (
                  <div className="card-sub muted" style={{ fontSize: 12.5 }}>
                    {t('settings.youtubeEmpty')}
                  </div>
                ) : (
                  <div className="youtube-channel-list">
                    {youtubeAccounts.map((acc) => {
                      const isBusy = busyAccountId === acc.id;
                      const browserLabel = 'Chrome';
                      return (
                        <div
                          key={acc.id}
                          className={`youtube-channel-card${acc.isDefault ? ' is-default' : ''}`}
                        >
                          <div className="flex items-center gap-3 min-w-0 flex-1">
                            <YouTubeChannelAvatar
                              key={acc.avatarUrl || acc.id}
                              avatarUrl={acc.avatarUrl}
                              channelName={acc.channelName}
                            />
                            <div className="flex flex-col gap-0.5 min-w-0">
                              <div className="flex items-center gap-2 flex-wrap">
                                <strong className="truncate" style={{ fontSize: 13.5 }}>
                                  {acc.channelName}
                                </strong>
                                {acc.isDefault && (
                                  <span className="badge badge-accent">
                                    <Star size={10} />
                                    {t('settings.youtubeDefaultBadge')}
                                  </span>
                                )}
                                {browserLabel && <span className="badge">{browserLabel}</span>}
                              </div>
                              <div className="subtle truncate" style={{ fontSize: 11.5 }}>
                                {acc.handle ? `${acc.handle} · ` : ''}
                                <span className="mono">{acc.channelId}</span>
                              </div>
                            </div>
                          </div>

                          <div className="flex items-center gap-2 shrink-0 flex-wrap">
                            {!acc.isDefault && (
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm btn-pill"
                                disabled={isBusy || startingLogin || confirmingLogin}
                                onClick={async () => {
                                  setBusyAccountId(acc.id);
                                  try {
                                    const updated = await studioApi.setDefaultYouTubeAccount(acc.id);
                                    setYouTubeAccounts(updated);
                                    pushToast(t('settings.youtubeSetDefaultToast'), 'success');
                                  } catch (err) {
                                    pushToast(
                                      err instanceof Error ? err.message : String(err),
                                      'danger'
                                    );
                                  } finally {
                                    setBusyAccountId(null);
                                  }
                                }}
                              >
                                <Star size={12} />
                                {t('settings.youtubeSetDefaultBtn')}
                              </button>
                            )}
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm btn-pill"
                              disabled={isBusy || startingLogin || confirmingLogin || Boolean(pendingLogin)}
                              onClick={() => void handleBeginYouTubeLogin(acc.id)}
                            >
                              <RefreshCw size={12} />
                              {t('settings.youtubeVerifyBtn')}
                            </button>
                            <button
                              type="button"
                              className="btn btn-danger btn-sm btn-pill"
                              disabled={
                                isBusy ||
                                startingLogin ||
                                confirmingLogin ||
                                Boolean(pendingLogin) ||
                                Boolean(youtubeUploadProgress)
                              }
                              onClick={() =>
                                openModal({
                                  title: t('settings.youtubeDisconnectTitle'),
                                  body: t('settings.youtubeDisconnectBody', {
                                    name: acc.channelName
                                  }),
                                  danger: true,
                                  confirmLabel: t('settings.youtubeDisconnectConfirm'),
                                  onConfirm: async () => {
                                    setBusyAccountId(acc.id);
                                    try {
                                      const res = await studioApi.disconnectYouTubeAccount(acc.id);
                                      setYouTubeAccounts(res.accounts);
                                      setPendingLogin((prev) =>
                                        prev &&
                                        (prev.accountId === acc.id ||
                                          prev.profileId === acc.id ||
                                          (Boolean(acc.profileDir) &&
                                            prev.profileDir === acc.profileDir))
                                          ? null
                                          : prev
                                      );
                                      pushToast(
                                        t('settings.youtubeDisconnectedToast', {
                                          name: acc.channelName
                                        }),
                                        'info'
                                      );
                                    } catch (err) {
                                      pushToast(
                                        err instanceof Error ? err.message : String(err),
                                        'danger'
                                      );
                                    } finally {
                                      setBusyAccountId(null);
                                    }
                                  }
                                })
                              }
                            >
                              <Trash2 size={12} />
                              {t('settings.youtubeDisconnectBtn')}
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="card flex flex-col gap-4">
                <h2 className="h3 m-0">{t('settings.youtubeDefaultsTitle')}</h2>
                <div className="options-grid-2">
                  <div className="field">
                    <label className="field-label" htmlFor="yt-default-vis">
                      {t('settings.youtubeDefaultVisibilityLabel')}
                    </label>
                    <select
                      id="yt-default-vis"
                      className="select"
                      value={youtubeDefaultVisibility}
                      onChange={(e) =>
                        persistYouTubeDefaults(
                          youtubeDefaultPublishTime,
                          e.target.value as YouTubeVisibility
                        )
                      }
                    >
                      <option value="public">{t('clips.youtubeVisibilityPublic')}</option>
                      <option value="unlisted">{t('clips.youtubeVisibilityUnlisted')}</option>
                      <option value="private">{t('clips.youtubeVisibilityPrivate')}</option>
                    </select>
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="yt-default-time">
                      {t('settings.youtubeDefaultTimeLabel')}
                    </label>
                    <input
                      id="yt-default-time"
                      type="time"
                      className="input mono"
                      value={youtubeDefaultPublishTime}
                      onChange={(e) => {
                        const nextTime = e.target.value;
                        if (!/^\d{2}:\d{2}$/.test(nextTime)) return;
                        persistYouTubeDefaults(nextTime, youtubeDefaultVisibility);
                      }}
                    />
                  </div>
                </div>
              </div>
            </div>
          )}

          {sec === 'storage' && (
            <div className="card flex flex-col gap-4">
              <h2 className="h3">{t('settings.storageTitle')}</h2>
              <div className="field">
                <span className="field-label">{t('settings.defaultOutputFolder')}</span>
                <div className="input-group">
                  <input
                    className="input mono"
                    placeholder={t('render.outputFolderPh')}
                    value={outputFolder}
                    readOnly
                  />
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm btn-pill"
                    onClick={async () => {
                      const picked = await studioApi.pickOutputFolder();
                      if (!picked) return;
                      patchRenderConfig({ outputFolder: picked });
                      void studioApi.dbSetSetting('output_folder', picked);
                      pushToast(t('render.outputFolderToast', { path: picked }), 'success');
                    }}
                  >
                    <FolderOpen size={13} />
                    {t('render.browse')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm btn-pill"
                    disabled={!outputFolder}
                    onClick={() => void studioApi.openFolder(outputFolder)}
                  >
                    <Folder size={13} />
                    {t('common.openFolder')}
                  </button>
                </div>
              </div>
              <div className="card-sub flex items-center justify-between gap-3 flex-wrap">
                <div>
                  <strong>
                    {t('settings.tempCacheLabel')}: <span className="mono">{settingsUi.tempSizeMb} MB</span>
                  </strong>
                  <div className="muted" style={{ fontSize: 12 }}>
                    {t('settings.clearTempSafe')}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-danger btn-pill"
                  onClick={() =>
                    openModal({
                      title: t('settings.clearTempModalTitle'),
                      body: t('settings.clearTempModalBody', { mb: settingsUi.tempSizeMb }),
                      danger: true,
                      confirmLabel: t('settings.clearTempConfirm'),
                      onConfirm: async () => {
                        await studioApi.clearTempCache();
                        clearTempCache();
                        pushToast(t('settings.clearTempSuccess'), 'success');
                      }
                    })
                  }
                >
                  <Trash2 size={14} />
                  {t('settings.clearTempBtn')}
                </button>
              </div>
            </div>
          )}

          {sec === 'about' && (
            <div className="flex flex-col gap-5">
              <div className="card flex flex-col gap-5">
                <div className="flex items-center gap-3.5">
                  <BrandMark size={52} tile />
                  <div className="flex flex-col gap-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h2 className="h2 m-0">LarcClipper Pro</h2>
                      <span className="badge badge-accent mono">v{runtime.version || '0.5.6'}</span>
                    </div>
                    <div className="muted" style={{ fontSize: 13 }}>
                      {t('settings.aboutTagline')}
                    </div>
                  </div>
                </div>

                <p className="muted m-0" style={{ fontSize: 13, lineHeight: 1.6 }}>
                  {t('settings.aboutDesc')}
                </p>

                <div
                  className="flex flex-col"
                  style={{
                    borderTop: '1px solid var(--border-subtle)',
                    borderBottom: '1px solid var(--border-subtle)',
                    fontSize: 12.5
                  }}
                >
                  <div className="flex items-center justify-between gap-4 py-2.5">
                    <span className="muted">{t('settings.about.versionLabel')}</span>
                    <span className="mono font-medium">v{runtime.version || '0.5.6'}</span>
                  </div>
                  <div
                    className="flex items-center justify-between gap-4 py-2.5"
                    style={{ borderTop: '1px solid var(--border-subtle)' }}
                  >
                    <span className="muted">{t('settings.about.licenseLabel')}</span>
                    <span className="font-medium">{t('settings.about.licenseValue')}</span>
                  </div>
                  <div
                    className="flex items-center justify-between gap-4 py-2.5"
                    style={{ borderTop: '1px solid var(--border-subtle)' }}
                  >
                    <span className="muted">{t('settings.about.engineLabel')}</span>
                    <span className="font-medium text-right">
                      Tauri 2 · React · Python · MediaPipe · FFmpeg
                    </span>
                  </div>
                  {runtime.binariesDir && (
                    <div
                      className="flex items-center justify-between gap-4 py-2.5"
                      style={{ borderTop: '1px solid var(--border-subtle)' }}
                    >
                      <span className="muted shrink-0">{t('settings.binariesFolderLabel')}</span>
                      <span className="mono truncate" title={runtime.binariesDir}>
                        {runtime.binariesDir}
                      </span>
                    </div>
                  )}
                </div>

                <div className="flex items-center justify-between gap-3 flex-wrap">
                  <div className="flex items-center gap-2 flex-wrap">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm btn-pill"
                      onClick={async () => {
                        const diag = [
                          `LarcClipper Pro v${runtime.version || '0.5.6'}`,
                          `Runtime: ${runtime.sidecarMode || (runtime.isNative ? 'Tauri Desktop' : 'Web Preview')}`,
                          `Encoder: ${runtime.gpuReport?.recommendedCodec || 'Not detected'} (${runtime.gpuReport?.primaryGpu?.name || 'CPU'})`,
                          `Bin Dir: ${runtime.binariesDir || 'N/A'}`,
                          `App Data: ${runtime.appDataDir || 'N/A'}`
                        ].join('\n');
                        try {
                          await navigator.clipboard.writeText(diag);
                          pushToast(t('settings.about.copiedToast'), 'success');
                        } catch {
                          pushToast(diag, 'info');
                        }
                      }}
                    >
                      <Copy size={13} />
                      {t('settings.about.copyDiagBtn')}
                    </button>
                    {runtime.binariesDir && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill"
                        onClick={() => void studioApi.openFolder(runtime.binariesDir)}
                      >
                        <Folder size={13} />
                        {t('common.openFolder')}
                      </button>
                    )}
                  </div>
                  <span className="subtle" style={{ fontSize: 11.5 }}>
                    {t('settings.about.copyright')}
                  </span>
                </div>
              </div>

              <div className="card flex flex-col gap-3">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="flex items-center gap-2 flex-wrap">
                    <ArrowUpCircle size={16} style={{ color: 'var(--accent-text)' }} />
                    <h2 className="h3 m-0">{t('settings.about.updatesTitle')}</h2>
                    {updater.checking ? (
                      <span className="badge badge-accent">{t('settings.about.checkingBadge')}</span>
                    ) : updater.info?.updateAvailable ? (
                      <span className="badge badge-accent mono">
                        {t('settings.about.updateAvailableBadge', {
                          version: updater.info.latestVersion
                        })}
                      </span>
                    ) : updater.info ? (
                      <span className="badge badge-success">{t('settings.about.upToDateBadge')}</span>
                    ) : (
                      <span className="badge">{t('settings.about.notCheckedBadge')}</span>
                    )}
                  </div>

                  <div className="flex items-center gap-2 flex-wrap">
                    {updater.info?.updateAvailable && (
                      <button
                        type="button"
                        className="btn btn-primary btn-sm btn-pill"
                        onClick={() => setUpdaterState({ modalOpen: true })}
                      >
                        <ArrowUpCircle size={13} />
                        {t('settings.about.viewUpdateBtn')}
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm btn-pill"
                      disabled={updater.checking || updater.applying}
                      onClick={async () => {
                        if (!studioApi.isTauriRuntime()) {
                          pushToast(t('common.desktopRequired'), 'info');
                          return;
                        }
                        setUpdaterState({ checking: true, lastError: null });
                        try {
                          const res = await studioApi.checkAppUpdate();
                          applyUpdateCheckResult(res, { manual: true });
                          if (res.updateAvailable) {
                            setUpdaterState({ modalOpen: true });
                          } else {
                            pushToast(
                              t('settings.about.upToDateToast', { version: res.currentVersion }),
                              'success'
                            );
                          }
                        } catch (err) {
                          const msg = err instanceof Error ? err.message : String(err);
                          setUpdaterState({ checking: false, lastError: msg });
                          pushToast(msg, 'danger');
                        }
                      }}
                    >
                      <RefreshCw size={12} className={updater.checking ? 'animate-spin' : undefined} />
                      {updater.checking
                        ? t('settings.about.checkingBadge')
                        : t('settings.about.checkUpdatesBtn')}
                    </button>
                  </div>
                </div>

                <label className="switch-row card-sub">
                  <div className="flex flex-col gap-0.5 pr-3 min-w-0">
                    <strong style={{ fontSize: 13 }}>{t('settings.about.autoCheckTitle')}</strong>
                    <span className="muted truncate" style={{ fontSize: 12, lineHeight: 1.4 }}>
                      {updater.lastCheckedAt
                        ? t('settings.about.lastChecked', {
                            time: new Date(updater.lastCheckedAt).toLocaleString()
                          })
                        : t('settings.about.autoCheckDesc')}
                    </span>
                  </div>
                  <input
                    type="checkbox"
                    className="switch-input"
                    checked={updater.autoCheckUpdates}
                    onChange={(e) => {
                      const next = e.target.checked;
                      setUpdaterState({ autoCheckUpdates: next });
                      void studioApi
                        .patchConfig({ auto_check_updates: next })
                        .catch((err) =>
                          pushToast(err instanceof Error ? err.message : String(err), 'danger')
                        );
                    }}
                  />
                  <span className="switch-track" />
                </label>
              </div>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
