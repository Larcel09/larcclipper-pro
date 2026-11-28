import { Check, ChevronLeft, ChevronRight, RefreshCw, Sparkles, Upload } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { BrandMark } from '@/components/brand/BrandMark';
import { AI_PROVIDER_BASE_URLS } from '@/lib/defaults';
import { studioApi } from '@/services/api';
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
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const providers = [
    { id: 'gemini', name: 'Google Gemini', desc: 'Gratis tier via AI Studio' },
    { id: 'openai', name: 'OpenAI', desc: 'GPT-4o / GPT-4.1' },
    { id: 'openrouter', name: 'OpenRouter', desc: 'Multi-model + Fallback' },
    { id: 'groq', name: 'Groq', desc: 'Inferensi super cepat' },
    { id: 'ollama', name: 'Ollama Lokal', desc: '100% offline di PC' },
    { id: 'custom', name: 'Custom Compatible', desc: 'Endpoint OpenAI lain' }
  ];

  return (
    <div className="page-scroll">
      <div className="onboarding-wrap">
        <div className="onboarding-card">
          <div className="onboarding-head">
            <div className="flex items-center gap-2">
              <span className="badge badge-accent">Langkah {ob.step} / 5</span>
              <span className="muted" style={{ fontSize: 12 }}>
                Setup Awal LarcClipper Pro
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
                <div>
                  <h1 className="h1">{t('onboarding.step1Title')}</h1>
                  <p className="muted mt-1.5 mb-0">{t('onboarding.step1Desc')}</p>
                </div>
                <div className="options-grid-2">
                  <button
                    type="button"
                    className={`provider-card${lang === 'id' ? ' is-active' : ''}`}
                    onClick={() => setLang('id')}
                  >
                    <strong>Bahasa Indonesia</strong>
                    <span className="muted" style={{ fontSize: 12 }}>
                      Antarmuka standar Indonesia
                    </span>
                  </button>
                  <button
                    type="button"
                    className={`provider-card${lang === 'en' ? ' is-active' : ''}`}
                    onClick={() => setLang('en')}
                  >
                    <strong>English</strong>
                    <span className="muted" style={{ fontSize: 12 }}>
                      International studio interface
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
                  <span style={{ fontSize: 13 }}>
                    Saya memahami bahwa alat ini memproses media secara lokal menggunakan API key & cookies milik
                    saya sendiri.
                  </span>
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
                        patchOnboarding({
                          provider: p.id,
                          baseUrl: preset?.baseUrl ?? ob.baseUrl,
                          model: preset?.defaultModel ?? ob.model,
                          connTested: false
                        });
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
                    <span className="field-label">API Key</span>
                    <input
                      className="input mono"
                      type="password"
                      placeholder="Masukkan API Key..."
                      value={ob.apiKey}
                      onChange={(e) => patchOnboarding({ apiKey: e.target.value, connTested: false })}
                    />
                  </div>
                  <div className="field">
                    <span className="field-label">Base URL</span>
                    <input
                      className="input mono"
                      type="text"
                      value={ob.baseUrl}
                      onChange={(e) => patchOnboarding({ baseUrl: e.target.value, connTested: false })}
                    />
                  </div>
                </div>
                <div className="flex items-end gap-3">
                  <div className="field flex-1">
                    <span className="field-label">Model AI</span>
                    <select
                      className="select"
                      value={ob.model}
                      onChange={(e) => {
                        patchOnboarding({ model: e.target.value });
                        patchCreate({ aiModel: e.target.value });
                      }}
                    >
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
                    onClick={async () => {
                      try {
                        const list = await studioApi.fetchAiModels({
                          apiKey: ob.apiKey,
                          baseUrl: ob.baseUrl
                        });
                        if (list.length > 0) {
                          patchOnboarding({ availableModels: list, model: list[0] });
                          patchCreate({ aiModel: list[0] });
                        }
                        pushToast(`${list.length} model AI berhasil dimuat.`, 'success');
                      } catch (err) {
                        pushToast(String(err), 'danger');
                      }
                    }}
                  >
                    <RefreshCw size={14} />
                    {t('onboarding.fetchModels')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-pill"
                    onClick={async () => {
                      try {
                        await studioApi.saveSecretKey('ai_api_key', ob.apiKey);
                        const res = await studioApi.testAiConnection(ob.provider, ob.model, {
                          apiKey: ob.apiKey,
                          baseUrl: ob.baseUrl
                        });
                        if (res.ok) {
                          patchOnboarding({ connTested: true });
                          pushToast(`Koneksi AI berhasil diverifikasi (${res.latencyMs} ms)!`, 'success');
                        }
                      } catch (err) {
                        pushToast(String(err), 'danger');
                      }
                    }}
                  >
                    <Check size={14} />
                    {t('onboarding.testConn')}
                  </button>
                </div>
                {ob.connTested && (
                  <div className="badge badge-success self-start">
                    <Check size={12} />
                    Terhubung ke {ob.model}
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
                      pushToast('Pilih cookies.txt melalui aplikasi desktop Tauri.', 'info');
                      return;
                    }
                    try {
                      const st = await studioApi.saveCookiesFromFile(picked);
                      patchOnboarding({ cookiesLoaded: st.valid });
                      patchCreate({ cookiesValid: st.valid });
                      pushToast(st.message, st.valid ? 'success' : 'danger');
                    } catch (err) {
                      pushToast(String(err), 'danger');
                    }
                  }}
                >
                  <Upload size={26} style={{ color: 'var(--accent-text)' }} />
                  <strong>Klik untuk memilih file cookies.txt</strong>
                  <span className="muted" style={{ fontSize: 12 }}>
                    Disimpan aman di AppData lokal dan hanya diteruskan ke yt-dlp.
                  </span>
                  {ob.cookiesLoaded && (
                    <span className="badge badge-success mt-1.5">
                      <Check size={12} />
                      cookies.txt tervalidasi (1080p siap)
                    </span>
                  )}
                </div>
                <div className="card-sub" style={{ fontSize: 12, lineHeight: 1.6 }}>
                  <strong>Panduan Cepat 4 Langkah:</strong>
                  <br />
                  1. Login YouTube di browser Chrome/Edge.
                  <br />
                  2. Pasang ekstensi <em>Get cookies.txt LOCALLY</em>.
                  <br />
                  3. Ekspor saat berada di halaman youtube.com.
                  <br />
                  4. Unggah file ke sini tanpa logout dari akun YouTube tersebut.
                </div>
              </>
            )}

            {ob.step === 4 && (
              <>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h1 className="h2">{t('onboarding.step4Title')}</h1>
                    <p className="muted mt-1.5 mb-0">{t('onboarding.step4Desc')}</p>
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm btn-pill"
                    onClick={async () => {
                      const [engines, gpuEncoders] = await Promise.all([
                        studioApi.probeEngines(),
                        studioApi.detectGpuEncoders()
                      ]);
                      setRuntimeSnapshot({ engines, gpuEncoders });
                    }}
                  >
                    <RefreshCw size={13} />
                    Pindai
                  </button>
                </div>
                {runtime.engines.length === 0 ? (
                  <div className="state-box">
                    <p className="muted text-sm m-0">
                      Klik Pindai di dalam aplikasi desktop Tauri untuk memeriksa ketersediaan yt-dlp, FFmpeg, Deno, dan Whisper lokal.
                    </p>
                  </div>
                ) : (
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Komponen Standalone</th>
                          <th>Versi / Path</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {runtime.engines.map((eng) => (
                          <tr key={eng.name}>
                            <td><strong>{eng.name}</strong></td>
                            <td className="mono">{eng.version || eng.path || '—'}</td>
                            <td>
                              <span className={`badge ${eng.available ? 'badge-success' : 'badge-warning'}`}>
                                {eng.available ? 'Siap' : 'Belum Terpasang'}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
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
                  <span className="badge badge-success">Tanpa Python Sidecar</span>
                  {ob.model && <span className="badge badge-accent">{ob.model}</span>}
                  {runtime.gpuEncoders.some((g) => g.detected) && (
                    <span className="badge badge-info">
                      {runtime.gpuEncoders.find((g) => g.detected)?.name}
                    </span>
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
              <button type="button" className="btn btn-ghost btn-pill" onClick={() => navigate('create')}>
                Lewati Setup
              </button>
              {ob.step < 5 ? (
                <button
                  type="button"
                  className="btn btn-primary btn-pill"
                  onClick={() => patchOnboarding({ step: Math.min(5, ob.step + 1) })}
                >
                  Lanjut
                  <ChevronRight size={14} />
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-primary btn-pill"
                  onClick={() => navigate('create')}
                >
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
