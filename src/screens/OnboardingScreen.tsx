import { useState } from 'react';
import { Check, ChevronLeft, ChevronRight, Loader2, RefreshCw, Sparkles, Upload } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { BrandMark } from '@/components/brand/BrandMark';
import { DependenciesManager } from '@/components/settings/DependenciesManager';
import { AI_PROVIDER_BASE_URLS } from '@/lib/defaults';
import { isValidAiBaseUrl, studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';

export function OnboardingScreen() {
  const { t } = useTranslation();
  const ob = useStudioStore((s) => s.onboarding);
  const runtime = useStudioStore((s) => s.runtime);
  const lang = useStudioStore((s) => s.lang);
  const setLang = useStudioStore((s) => s.setLang);
  const patchOnboarding = useStudioStore((s) => s.patchOnboarding);
  const patchCreate = useStudioStore((s) => s.patchCreate);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const completeSetup = useStudioStore((s) => s.completeSetup);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [fetchingModels, setFetchingModels] = useState(false);
  const [testingConn, setTestingConn] = useState(false);

  const providers = [
    { id: 'gemini', name: t('onboarding.providers.gemini.name'), desc: t('onboarding.providers.gemini.desc') },
    { id: 'openai', name: t('onboarding.providers.openai.name'), desc: t('onboarding.providers.openai.desc') },
    { id: 'openrouter', name: t('onboarding.providers.openrouter.name'), desc: t('onboarding.providers.openrouter.desc') },
    { id: 'groq', name: t('onboarding.providers.groq.name'), desc: t('onboarding.providers.groq.desc') },
    { id: 'ollama', name: t('onboarding.providers.ollama.name'), desc: t('onboarding.providers.ollama.desc') },
    { id: 'custom', name: t('onboarding.providers.custom.name'), desc: t('onboarding.providers.custom.desc') }
  ];

  const finishWizard = () => {
    void studioApi.dbSetSetting('setup_completed', 'true');
    completeSetup();
  };

  const canProceed = ob.step !== 1 || ob.termsAccepted;

  return (
    <div className="page-scroll">
      <div className="onboarding-wrap">
        <div className="onboarding-card">
          <div className="onboarding-head">
            <div className="flex items-center gap-2">
              <span className="badge badge-accent">{t('onboarding.stepCounter', { n: ob.step })}</span>
              <span className="muted" style={{ fontSize: 12 }}>
                {t('onboarding.setupSubtitle')}
              </span>
            </div>
            <div className="onboarding-dots">
              {[1, 2, 3, 4, 5].map((n) => (
                <span
                  key={n}
                  className={`ob-dot${n === ob.step ? ' is-active' : n < ob.step ? ' is-done' : ''}`}
                />
              ))}
            </div>
          </div>

          <div className="onboarding-body">
            {ob.step === 1 && (
              <>
                <div className="flex items-center gap-3">
                  <BrandMark size={44} tile />
                  <div>
                    <h1 className="h1">{t('onboarding.step1Title')}</h1>
                    <p className="muted mt-1 mb-0">{t('onboarding.step1Desc')}</p>
                  </div>
                </div>
                <div className="options-grid-2">
                  <button
                    type="button"
                    className={`provider-card${lang === 'en' ? ' is-active' : ''}`}
                    onClick={() => setLang('en')}
                  >
                    <strong>English</strong>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {t('onboarding.enOptionDesc')}
                    </span>
                  </button>
                  <button
                    type="button"
                    className={`provider-card${lang === 'id' ? ' is-active' : ''}`}
                    onClick={() => setLang('id')}
                  >
                    <strong>Bahasa Indonesia</strong>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {t('onboarding.idOptionDesc')}
                    </span>
                  </button>
                </div>
                <label className="card-sub flex items-center gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    className="checkbox"
                    checked={ob.termsAccepted}
                    onChange={(e) => patchOnboarding({ termsAccepted: e.target.checked })}
                  />
                  <span style={{ fontSize: 13 }}>{t('onboarding.termsCheckbox')}</span>
                </label>
              </>
            )}

            {ob.step === 2 && (
              <>
                <div>
                  <h1 className="h2">{t('onboarding.step2Title')}</h1>
                  <p className="muted mt-1.5 mb-0">{t('onboarding.step2Desc')}</p>
                </div>
                <div className="provider-grid">
                  {providers.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      className={`provider-card${ob.provider === p.id ? ' is-active' : ''}`}
                      onClick={() => {
                        const preset = AI_PROVIDER_BASE_URLS[p.id];
                        const nextBase = preset?.baseUrl ?? ob.baseUrl;
                        patchOnboarding({
                          provider: p.id,
                          baseUrl: nextBase,
                          model: '',
                          availableModels: [],
                          connTested: false
                        });
                        patchCreate({ aiModel: '' });
                        void studioApi.dbSetSetting('ai_provider', p.id);
                        void studioApi.dbSetSetting('ai_base_url', nextBase);
                        void studioApi.dbSetSetting('ai_model', '');
                      }}
                    >
                      <strong style={{ fontSize: 13 }}>{p.name}</strong>
                      <span className="muted" style={{ fontSize: 11 }}>
                        {p.desc}
                      </span>
                    </button>
                  ))}
                </div>
                <div className="options-grid-2">
                  <div className="field">
                    <span className="field-label">{t('settings.apiKeyLabel')}</span>
                    <input
                      className="input mono"
                      type="password"
                      placeholder={
                        runtime.hasAiKey ? t('settings.apiKeySavedPh') : t('settings.apiKeyPlaceholder')
                      }
                      value={ob.apiKey}
                      onChange={(e) => patchOnboarding({ apiKey: e.target.value, connTested: false })}
                    />
                  </div>
                  <div className="field">
                    <span className="field-label">{t('settings.baseUrlLabel')}</span>
                    <input
                      className="input mono"
                      type="text"
                      placeholder="https://api.openai.com/v1"
                      value={ob.baseUrl}
                      onChange={(e) => {
                        patchOnboarding({ baseUrl: e.target.value, connTested: false });
                      }}
                      onBlur={(e) => {
                        const val = e.target.value.trim();
                        if (isValidAiBaseUrl(val)) {
                          void studioApi.dbSetSetting('ai_base_url', val).catch(() => {});
                        }
                      }}
                    />
                  </div>
                </div>
                <div className="flex items-end gap-3 flex-wrap">
                  <div className="field flex-1" style={{ minWidth: 200 }}>
                    <span className="field-label">{t('settings.modelLabel')}</span>
                    <select
                      className="select"
                      value={ob.model}
                      onChange={(e) => {
                        patchOnboarding({ model: e.target.value, connTested: false });
                        patchCreate({ aiModel: e.target.value });
                        void studioApi.dbSetSetting('ai_model', e.target.value);
                      }}
                    >
                      <option value="">{t('create.selectModelPh')}</option>
                      {ob.availableModels.map((m) => (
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
                        const cleanBase = ob.baseUrl.trim();
                        if (!isValidAiBaseUrl(cleanBase)) {
                          throw new Error('Base URL must use https:// (or http://localhost for local models).');
                        }
                        if (cleanBase) {
                          await studioApi.patchConfig({ ai_provider: ob.provider, ai_base_url: cleanBase });
                        }
                        const explicitKey = ob.apiKey.trim();
                        if (explicitKey) {
                          await studioApi.saveSecretKey('ai_api_key', explicitKey);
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
                    {fetchingModels ? t('common.loading') : t('onboarding.fetchModels')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-pill"
                    disabled={!ob.model.trim() || testingConn || fetchingModels}
                    aria-busy={testingConn || undefined}
                    onClick={async () => {
                      if (testingConn) return;
                      setTestingConn(true);
                      try {
                        const cleanBase = ob.baseUrl.trim();
                        if (!isValidAiBaseUrl(cleanBase)) {
                          throw new Error('Base URL must use https:// (or http://localhost for local models).');
                        }
                        if (cleanBase) {
                          await studioApi.patchConfig({ ai_provider: ob.provider, ai_base_url: cleanBase });
                        }
                        const explicitKey = ob.apiKey.trim();
                        if (explicitKey) {
                          await studioApi.saveSecretKey('ai_api_key', explicitKey);
                          patchOnboarding({ apiKey: '' });
                          setRuntimeSnapshot({ hasAiKey: true });
                        }
                        const res = await studioApi.testAiConnection(ob.provider, ob.model, {
                          baseUrl: cleanBase
                        });
                        if (res.ok) {
                          patchOnboarding({ connTested: true });
                          void studioApi.dbSetSetting('ai_provider', ob.provider);
                          void studioApi.dbSetSetting('ai_base_url', cleanBase);
                          void studioApi.dbSetSetting('ai_model', ob.model);
                          pushToast(
                            t('settings.connVerified', { model: ob.model, ms: res.latencyMs }),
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
                    {testingConn ? t('onboarding.testingConn') : t('onboarding.testConn')}
                  </button>
                </div>
                {ob.connTested && ob.model && (
                  <div className="badge badge-success self-start">
                    <Check size={12} />
                    {ob.model}
                  </div>
                )}
              </>
            )}

            {ob.step === 3 && (
              <>
                <div>
                  <h1 className="h2">{t('onboarding.step3Title')}</h1>
                  <p className="muted mt-1.5 mb-0">{t('onboarding.step3Desc')}</p>
                </div>
                <div
                  className="dropzone"
                  role="button"
                  tabIndex={0}
                  onClick={async () => {
                    const picked = await studioApi.pickCookiesFile();
                    if (!picked) {
                      if (!studioApi.isTauriRuntime()) pushToast(t('common.desktopRequired'), 'info');
                      return;
                    }
                    try {
                      const st = await studioApi.saveCookiesFromFile(picked);
                      patchOnboarding({ cookiesLoaded: st.valid });
                      patchCreate({ cookiesValid: st.valid });
                      setRuntimeSnapshot({ cookiesMessage: st.message });
                      pushToast(st.message, st.valid ? 'success' : 'danger');
                    } catch (err) {
                      pushToast(String(err), 'danger');
                    }
                  }}
                >
                  <Upload size={26} style={{ color: 'var(--accent-text)' }} />
                  <strong>{t('onboarding.dropCookiesTitle')}</strong>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {t('onboarding.dropCookiesSub')}
                  </span>
                  {ob.cookiesLoaded && (
                    <span className="badge badge-success mt-1.5">
                      <Check size={12} />
                      {t('onboarding.cookiesValidatedBadge')}
                    </span>
                  )}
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
              </>
            )}

            {ob.step === 4 && (
              <>
                <div>
                  <h1 className="h2">{t('onboarding.step4Title')}</h1>
                  <p className="muted mt-1.5 mb-0">{t('onboarding.step4Desc')}</p>
                </div>
                <DependenciesManager compact />
              </>
            )}

            {ob.step === 5 && (
              <div className="flex flex-col items-center text-center py-4 gap-3.5">
                <BrandMark size={72} tile />
                <h1 className="h1">{t('onboarding.step5Title')}</h1>
                <p className="muted m-0" style={{ maxWidth: 460 }}>
                  {t('onboarding.step5Desc')}
                </p>
                <div className="chip-row justify-center">
                  <span className="badge badge-accent">{t('onboarding.badgeReady')}</span>
                  {ob.model && <span className="badge badge-info">{ob.model}</span>}
                  {runtime.gpuReport?.primaryGpu.available && (
                    <span className="badge badge-success">{runtime.gpuReport.primaryGpu.name}</span>
                  )}
                </div>
              </div>
            )}
          </div>

          <div className="onboarding-foot">
            <button
              type="button"
              className="btn btn-secondary btn-pill"
              disabled={ob.step === 1}
              onClick={() => patchOnboarding({ step: Math.max(1, ob.step - 1) })}
            >
              <ChevronLeft size={14} />
              {t('stepper.back')}
            </button>
            <div className="flex items-center gap-2">
              <button type="button" className="btn btn-ghost btn-pill" onClick={finishWizard}>
                {t('onboarding.skipSetup')}
              </button>
              {ob.step < 5 ? (
                <button
                  type="button"
                  className="btn btn-primary btn-pill"
                  disabled={!canProceed}
                  onClick={() => patchOnboarding({ step: Math.min(5, ob.step + 1) })}
                >
                  {t('onboarding.nextBtn')}
                  <ChevronRight size={14} />
                </button>
              ) : (
                <button type="button" className="btn btn-primary btn-pill" onClick={finishWizard}>
                  <Sparkles size={14} />
                  {t('onboarding.finishBtn')}
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
