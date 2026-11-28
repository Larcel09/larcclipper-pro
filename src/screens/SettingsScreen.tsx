import { useState } from 'react';
import {
  Cpu,
  HardDrive,
  Info,
  KeyRound,
  Lock,
  Moon,
  Palette,
  RefreshCw,
  Send,
  Sparkles,
  Sun,
  Trash2,
  Upload
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { BrandMark } from '@/components/brand/BrandMark';
import { AI_PROVIDER_BASE_URLS } from '@/lib/defaults';
import { DEFAULT_HIGHLIGHT_PROMPT } from '@/lib/prompts';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type { ReplizAccount, SettingsSection, ThemeId } from '@/types/domain';

export function SettingsScreen() {
  const { t } = useTranslation();
  const sec = useStudioStore((s) => s.settingsSection);
  const theme = useStudioStore((s) => s.theme);
  const mode = useStudioStore((s) => s.mode);
  const lang = useStudioStore((s) => s.lang);
  const onboarding = useStudioStore((s) => s.onboarding);
  const outputFolder = useStudioStore((s) => s.renderConfig.outputFolder);
  const cookiesValid = useStudioStore((s) => s.create.cookiesValid);
  const replizAccounts = useStudioStore((s) => s.replizAccounts);
  const runtime = useStudioStore((s) => s.runtime);
  const settingsUi = useStudioStore((s) => s.settingsUi);
  const promptOverride = useStudioStore((s) => s.settingsPromptOverride);

  const navigate = useStudioStore((s) => s.navigate);
  const setTheme = useStudioStore((s) => s.setTheme);
  const setMode = useStudioStore((s) => s.setMode);
  const setLang = useStudioStore((s) => s.setLang);
  const patchOnboarding = useStudioStore((s) => s.patchOnboarding);
  const patchCreate = useStudioStore((s) => s.patchCreate);
  const setReplizAccounts = useStudioStore((s) => s.setReplizAccounts);
  const setRuntimeSnapshot = useStudioStore((s) => s.setRuntimeSnapshot);
  const setPromptOverride = useStudioStore((s) => s.setSettingsPromptOverride);
  const openModal = useStudioStore((s) => s.openModal);
  const clearTempCache = useStudioStore((s) => s.clearTempCache);
  const pushToast = useStudioStore((s) => s.pushToast);

  const [aiKeyInput, setAiKeyInput] = useState(onboarding.apiKey);
  const [replizAk, setReplizAk] = useState('');
  const [replizSk, setReplizSk] = useState('');

  const sections: { id: SettingsSection; label: string; icon: typeof Palette }[] = [
    { id: 'general', label: t('settings.sections.general'), icon: Palette },
    { id: 'ai', label: t('settings.sections.ai'), icon: Sparkles },
    { id: 'cookies', label: t('settings.sections.cookies'), icon: KeyRound },
    { id: 'engine', label: t('settings.sections.engine'), icon: Cpu },
    { id: 'repliz', label: t('settings.sections.repliz'), icon: Send },
    { id: 'storage', label: t('settings.sections.storage'), icon: HardDrive },
    { id: 'about', label: t('settings.sections.about'), icon: Info }
  ];

  const themeCards: { id: ThemeId; name: string; desc: string; bg: string; surf: string; acc: string; txt: string }[] = [
    { id: 'graphite', name: t('themes.graphite'), desc: 'Geist · Netral berlapis ala Linear/Arc', bg: '#0E0F12', surf: '#16181D', acc: '#6246EA', txt: '#F2F4F8' },
    { id: 'cuplik', name: t('themes.cuplik'), desc: 'Plus Jakarta Sans · Charcoal & merah hangat', bg: '#161616', surf: '#1F2125', acc: '#C9382C', txt: '#FFFFFF' },
    { id: 'neon', name: t('themes.neon'), desc: 'Sora + Inter · Gradien energik oranye-magenta', bg: '#0A0A0F', surf: '#13131B', acc: 'linear-gradient(135deg,#CF4A0A,#C61763)', txt: '#F7F7FC' },
    { id: 'lightpro', name: t('themes.lightpro'), desc: 'Inter · Bersih ala editor editorial modern', bg: '#F7F8FA', surf: '#FFFFFF', acc: '#1D4ED8', txt: '#0F172A' }
  ];

  return (
    <div className="settings-workspace">
      <aside className="settings-nav" aria-label="Settings navigation">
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
            <div className="card flex flex-col gap-4">
              <h2 className="h3">{t('settings.generalThemeTitle')}</h2>
              <div className="theme-cards-grid">
                {themeCards.map((tc) => (
                  <button
                    key={tc.id}
                    type="button"
                    className={`theme-preview-card${theme === tc.id ? ' is-active' : ''}`}
                    onClick={() => setTheme(tc.id)}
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
                      onClick={() => setMode('dark')}
                    >
                      <Moon size={14} />
                      {t('themes.dark')}
                    </button>
                    <button
                      type="button"
                      className={`segmented-btn${mode === 'light' ? ' is-active' : ''}`}
                      onClick={() => setMode('light')}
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
                      className={`segmented-btn${lang === 'id' ? ' is-active' : ''}`}
                      onClick={() => setLang('id')}
                    >
                      Indonesia (ID)
                    </button>
                    <button
                      type="button"
                      className={`segmented-btn${lang === 'en' ? ' is-active' : ''}`}
                      onClick={() => setLang('en')}
                    >
                      English (EN)
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          {sec === 'ai' && (
            <div className="flex flex-col gap-5">
              <div className="card flex flex-col gap-4">
                <div className="flex items-center justify-between">
                  <h2 className="h3">{t('settings.aiProvidersTitle')}</h2>
                  <span className="badge badge-success">OS Keyring Aman</span>
                </div>
                <div className="options-grid-2">
                  <div className="field">
                    <span className="field-label">Provider Aktif</span>
                    <select
                      className="select"
                      value={onboarding.provider}
                      onChange={(e) => {
                        const prov = e.target.value;
                        const preset = AI_PROVIDER_BASE_URLS[prov];
                        patchOnboarding({
                          provider: prov,
                          baseUrl: preset?.baseUrl ?? onboarding.baseUrl,
                          model: preset?.defaultModel ?? onboarding.model
                        });
                      }}
                    >
                      <option value="gemini">Google Gemini</option>
                      <option value="openai">OpenAI</option>
                      <option value="openrouter">OpenRouter</option>
                      <option value="groq">Groq</option>
                      <option value="ollama">Ollama Lokal</option>
                      <option value="custom">Custom OpenAI Compatible</option>
                    </select>
                  </div>
                  <div className="field">
                    <span className="field-label">API Key</span>
                    <div className="input-group">
                      <input
                        type="password"
                        className="input mono"
                        placeholder="Masukkan API Key..."
                        value={aiKeyInput}
                        onChange={(e) => setAiKeyInput(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill"
                        onClick={async () => {
                          await studioApi.saveSecretKey('ai_api_key', aiKeyInput);
                          patchOnboarding({ apiKey: aiKeyInput });
                          pushToast('API Key tersimpan aman di OS Keyring.', 'success');
                        }}
                      >
                        Simpan
                      </button>
                    </div>
                  </div>
                </div>
                <div className="field">
                  <span className="field-label">Base URL</span>
                  <input
                    className="input mono"
                    placeholder="https://api.openai.com/v1"
                    value={onboarding.baseUrl}
                    onChange={(e) => patchOnboarding({ baseUrl: e.target.value })}
                  />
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
                    onChange={(e) => setPromptOverride(e.target.value)}
                    placeholder="Kosongkan untuk selalu memakai prompt default terkunci di atas..."
                  />
                </div>
              </div>
            </div>
          )}

          {sec === 'cookies' && (
            <div className="card flex flex-col gap-4">
              <div className="flex items-center justify-between">
                <h2 className="h3">{t('settings.cookiesStatusTitle')}</h2>
                <span className={`badge ${cookiesValid ? 'badge-success' : 'badge-warning'}`}>
                  {cookiesValid ? 'Aktif · 1080p Unlocked' : 'Belum Aktif · Maks 480p'}
                </span>
              </div>
              <p className="muted m-0" style={{ fontSize: 13 }}>
                {runtime.cookiesMessage ||
                  'Unggah file cookies.txt Netscape untuk membuka kualitas 1080p dan menghindari pembatasan bot YouTube.'}
              </p>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn btn-primary btn-pill"
                  onClick={async () => {
                    const picked = await studioApi.pickCookiesFile();
                    if (!picked) {
                      pushToast('Pilih file cookies.txt melalui aplikasi desktop Tauri.', 'info');
                      return;
                    }
                    try {
                      const st = await studioApi.saveCookiesFromFile(picked);
                      patchCreate({ cookiesValid: st.valid });
                      setRuntimeSnapshot({ cookiesMessage: st.message });
                      pushToast(st.message, st.valid ? 'success' : 'danger');
                    } catch (err) {
                      pushToast(String(err), 'danger');
                    }
                  }}
                >
                  <Upload size={14} />
                  Unggah cookies.txt Baru
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-pill"
                  onClick={async () => {
                    const st = await studioApi.deleteCookies();
                    patchCreate({ cookiesValid: st.valid });
                    setRuntimeSnapshot({ cookiesMessage: st.message });
                    pushToast('Cookies lokal dihapus.', 'info');
                  }}
                >
                  Hapus Cookies
                </button>
              </div>
            </div>
          )}

          {sec === 'engine' && (
            <div className="card flex flex-col gap-4">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h2 className="h3">{t('settings.engineTitle')}</h2>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  onClick={async () => {
                    const [engines, gpuEncoders] = await Promise.all([
                      studioApi.probeEngines(),
                      studioApi.detectGpuEncoders()
                    ]);
                    setRuntimeSnapshot({ engines, gpuEncoders });
                    const readyCount = engines.filter((e) => e.available).length;
                    pushToast(
                      engines.length
                        ? `Diagnostik selesai: ${readyCount}/${engines.length} binary terdeteksi.`
                        : 'Jalankan melalui aplikasi desktop Tauri untuk memindai binary lokal.',
                      engines.length ? 'success' : 'info'
                    );
                  }}
                >
                  Pindai Ulang Engine & GPU
                </button>
              </div>
              {runtime.engines.length === 0 ? (
                <div className="state-box">
                  <p className="muted text-sm m-0">
                    Jalankan LarcClipper Pro via aplikasi desktop (Tauri) atau klik Pindai Ulang untuk memeriksa yt-dlp, FFmpeg, Deno, dan Whisper lokal.
                  </p>
                </div>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Engine / Binary</th>
                        <th>Versi / Path</th>
                        <th>Status</th>
                        <th>Aksi</th>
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
                          <td>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm btn-pill"
                              onClick={async () => {
                                if (eng.name === 'ffmpeg') {
                                  const gpus = await studioApi.detectGpuEncoders();
                                  setRuntimeSnapshot({ gpuEncoders: gpus });
                                  const active = gpus.filter((g) => g.detected).map((g) => g.name).join(', ');
                                  pushToast(`Encoder aktif: ${active || 'Belum terdeteksi'}`, 'success');
                                } else {
                                  pushToast(`${eng.name}: ${eng.path || 'Belum ditemukan di PATH/binaries.'}`, 'info');
                                }
                              }}
                            >
                              {eng.name === 'ffmpeg' ? 'Uji Encoder' : 'Info'}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {sec === 'repliz' && (
            <div className="card flex flex-col gap-4">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <h2 className="h3">Integrasi Repliz Sosial Media</h2>
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm btn-pill"
                    onClick={async () => {
                      await studioApi.saveSecretKey('repliz_access_key', replizAk);
                      await studioApi.saveSecretKey('repliz_secret_key', replizSk);
                      pushToast('Kredensial Repliz tersimpan aman di OS Keyring.', 'success');
                    }}
                  >
                    Simpan Kredensial
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm btn-pill"
                    onClick={async () => {
                      try {
                        const dtos = await studioApi.listReplizAccounts({
                          accessKey: replizAk || undefined,
                          secretKey: replizSk || undefined
                        });
                        const mapped: ReplizAccount[] = dtos.map((d) => ({
                          id: d.id,
                          name: d.name,
                          handle: d.handle,
                          platform:
                            d.platform === 'instagram' || d.platform === 'youtube' ? d.platform : 'tiktok',
                          color:
                            d.platform === 'instagram'
                              ? '#E1306C'
                              : d.platform === 'youtube'
                              ? '#EF4444'
                              : '#FF3B5C',
                          connected: d.connected
                        }));
                        setReplizAccounts(mapped);
                        pushToast(`${mapped.length} akun Repliz berhasil dimuat.`, 'success');
                      } catch (err) {
                        pushToast(String(err), 'danger');
                      }
                    }}
                  >
                    <RefreshCw size={13} />
                    Muat Akun
                  </button>
                </div>
              </div>
              <div className="options-grid-2">
                <div className="field">
                  <span className="field-label">Repliz Access Key</span>
                  <input
                    className="input mono"
                    placeholder="Masukkan Repliz Access Key..."
                    value={replizAk}
                    onChange={(e) => setReplizAk(e.target.value)}
                  />
                </div>
                <div className="field">
                  <span className="field-label">Repliz Secret Key</span>
                  <input
                    type="password"
                    className="input mono"
                    placeholder="Masukkan Repliz Secret Key..."
                    value={replizSk}
                    onChange={(e) => setReplizSk(e.target.value)}
                  />
                </div>
              </div>
              {replizAccounts.length === 0 ? (
                <div className="card-sub muted" style={{ fontSize: 12.5 }}>
                  Belum ada akun Repliz terhubung. Masukkan Access Key & Secret Key lalu klik Muat Akun.
                </div>
              ) : (
                <div className="flex flex-col gap-2">
                  {replizAccounts.map((a) => (
                    <div key={a.id} className="card-sub flex items-center justify-between">
                      <span>
                        <strong>{a.name}</strong> <span className="muted">({a.handle})</span>
                      </span>
                      <span className="badge badge-success">Terhubung · {a.platform.toUpperCase()}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {sec === 'storage' && (
            <div className="card flex flex-col gap-4">
              <h2 className="h3">Penyimpanan & Cache Sementara</h2>
              <div className="field">
                <span className="field-label">Folder Output Default</span>
                <input
                  className="input mono"
                  placeholder="Videos/LarcClipper Pro"
                  value={outputFolder}
                  readOnly
                />
              </div>
              <div className="card-sub flex items-center justify-between gap-3 flex-wrap">
                <div>
                  <strong>
                    Cache Sementara: <span className="mono">{settingsUi.tempSizeMb} MB</span>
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
                      title: 'Bersihkan Cache Sementara?',
                      body: `Cache video proxy dan potongan temp (${settingsUi.tempSizeMb} MB) akan dihapus. Cookies & hasil render MP4 tetap aman.`,
                      danger: true,
                      confirmLabel: 'Ya, Bersihkan',
                      onConfirm: async () => {
                        await studioApi.clearTempCache();
                        clearTempCache();
                        pushToast('Cache sementara dibersihkan!', 'success');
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
            <div className="card flex flex-col gap-4">
              <div className="flex items-center gap-3">
                <BrandMark size={50} tile />
                <div>
                  <h2 className="h2">LarcClipper Pro</h2>
                  <div className="muted">v1.0.0-alpha · React 19 + Tauri 2 + Rust Core (Tanpa Python Sidecar)</div>
                </div>
              </div>
              <p className="muted m-0" style={{ fontSize: 13, lineHeight: 1.6 }}>
                Produk mandiri tanpa telemetri pihak ketiga dan tanpa sistem kredit tersembunyi. Dibangun di atas
                fondasi open-source berlisensi MIT dari <strong>Cuplik (yt-short-clipper)</strong> oleh Aji Prakoso
                dan inspirasi fitur dari <strong>cheat-clip-pro</strong> oleh galihjuansaputra.
              </p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
