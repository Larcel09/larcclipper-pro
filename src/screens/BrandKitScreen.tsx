import { Check, Plus, Save, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import {
  CAPTION_PRESETS,
  HOOK_SFX_PRESETS,
  HOOK_STYLE_PRESETS,
  normalizeCaptionPresetId,
  normalizeHookStyleId
} from '@/lib/defaults';
import { studioApi } from '@/services/api';
import { useStudioStore } from '@/store/useStudioStore';
import type {
  AspectRatio,
  BrandKit,
  CaptionPresetId,
  HookSfxPresetId,
  HookStyleId,
  ReframeMode
} from '@/types/domain';

export function BrandKitScreen() {
  const { t } = useTranslation();
  const brandKits = useStudioStore((s) => s.brandKits);
  const activeId = useStudioStore((s) => s.activeBrandKitId);
  const applyBrandKit = useStudioStore((s) => s.applyBrandKit);
  const createBrandKit = useStudioStore((s) => s.createBrandKit);
  const updateBrandKit = useStudioStore((s) => s.updateBrandKit);
  const deleteBrandKit = useStudioStore((s) => s.deleteBrandKit);
  const setDefaultBrandKit = useStudioStore((s) => s.setDefaultBrandKit);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const active = brandKits.find((k) => k.id === activeId) ?? brandKits[0];
  const normalizedCaptionId = normalizeCaptionPresetId(active.captionPreset);
  const normalizedHookId = normalizeHookStyleId(active.hookStyle);
  const preset = CAPTION_PRESETS.find((p) => p.id === normalizedCaptionId) ?? CAPTION_PRESETS[0];

  const persistKit = (kit: BrandKit) => {
    void studioApi.dbSaveBrandKit({
      id: kit.id,
      name: kit.name,
      isDefault: kit.isDefault,
      payloadJson: JSON.stringify(kit)
    });
  };

  return (
    <div className="page-scroll">
      <div className="page-container flex flex-col gap-5">
        <div className="flex items-center justify-between gap-4 flex-wrap">
          <div>
            <h1 className="h1">{t('brand.title')}</h1>
            <p className="muted mt-1 mb-0" style={{ fontSize: 13 }}>
              {t('brand.subtitle')}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-pill"
            onClick={() => {
              const created = createBrandKit();
              persistKit(created);
            }}
          >
            <Plus size={15} />
            {t('brand.newKit')}
          </button>
        </div>

        <div className="brand-workspace">
          <div className="flex flex-col gap-3">
            {brandKits.map((bk) => {
              const bkPresetId = normalizeCaptionPresetId(bk.captionPreset);
              const pObj = CAPTION_PRESETS.find((p) => p.id === bkPresetId) ?? CAPTION_PRESETS[0];
              const isAct = bk.id === active.id;
              return (
                <button
                  key={bk.id}
                  type="button"
                  className="card-sub flex items-center gap-3 text-left"
                  style={{ borderColor: isAct ? 'var(--accent-text)' : 'var(--border)' }}
                  onClick={() => useStudioStore.setState({ activeBrandKitId: bk.id })}
                >
                  <div
                    className="flex items-center justify-center"
                    style={{
                      width: 52,
                      aspectRatio: '9 / 15',
                      borderRadius: 8,
                      overflow: 'hidden',
                      position: 'relative',
                      flexShrink: 0,
                      background: pObj.bg,
                      border: '1px solid var(--border)'
                    }}
                  >
                    <span
                      style={{
                        textAlign: 'center',
                        fontSize: 8.5,
                        fontWeight: 800,
                        padding: '0 4px',
                        color: pObj.color,
                        textShadow: pObj.shadow
                      }}
                    >
                      {pObj.sample}
                    </span>
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <strong className="truncate" style={{ fontSize: 13.5 }}>
                        {bk.name}
                      </strong>
                      {bk.isDefault && (
                        <span className="badge badge-accent">{t('brand.defaultBadge')}</span>
                      )}
                    </div>
                    <div className="muted mt-1" style={{ fontSize: 11.5 }}>
                      {bk.ratio} · {pObj.name} ({bk.captionSize ?? 76}px) · {bk.font}
                    </div>
                    {((bk.hookSfxPreset && bk.hookSfxPreset !== 'none') || bk.hookTtsEnabled) && (
                      <div className="flex items-center gap-1.5 flex-wrap mt-1">
                        {bk.hookSfxPreset && bk.hookSfxPreset !== 'none' && (
                          <span className="badge" style={{ fontSize: 10, height: 18 }}>
                            SFX: {bk.hookSfxPreset}
                          </span>
                        )}
                        {bk.hookTtsEnabled && (
                          <span className="badge badge-accent" style={{ fontSize: 10, height: 18 }}>
                            TTS: {bk.hookTtsProvider === 'elevenlabs' ? 'ElevenLabs' : 'Edge'}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          <div className="card flex flex-col gap-4 min-w-0">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <h2 className="h2">{active.name}</h2>
              <div className="flex gap-2 flex-wrap">
                {brandKits.length > 1 && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm btn-pill"
                    onClick={() => {
                      void studioApi.dbDeleteBrandKit(active.id);
                      deleteBrandKit(active.id);
                      pushToast(t('brand.deletedToast'), 'info');
                    }}
                  >
                    <Trash2 size={13} />
                    {t('brand.deleteKit')}
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  onClick={() => {
                    persistKit(active);
                    pushToast(t('brand.savedToast'), 'success');
                  }}
                >
                  <Save size={13} />
                  {t('brand.saveKit')}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  onClick={() => {
                    setDefaultBrandKit(active.id);
                    persistKit({ ...active, isDefault: true });
                    pushToast(t('brand.defaultSavedToast'), 'success');
                  }}
                >
                  {t('brand.setDefault')}
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm btn-pill"
                  onClick={() => {
                    persistKit(active);
                    applyBrandKit(active.id);
                    pushToast(t('brand.appliedToast'), 'success');
                    navigate('style');
                  }}
                >
                  <Check size={14} />
                  {t('brand.applyToCurrent')}
                </button>
              </div>
            </div>

            <div className="options-grid-2">
              <div className="field">
                <span className="field-label">{t('brand.fieldName')}</span>
                <input
                  className="input"
                  value={active.name}
                  onChange={(e) => updateBrandKit(active.id, { name: e.target.value })}
                />
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldPreset')}</span>
                <select
                  className="select"
                  value={normalizedCaptionId}
                  onChange={(e) =>
                    updateBrandKit(active.id, { captionPreset: e.target.value as CaptionPresetId })
                  }
                >
                  {CAPTION_PRESETS.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldHookStyle')}</span>
                <select
                  className="select"
                  value={normalizedHookId}
                  onChange={(e) =>
                    updateBrandKit(active.id, { hookStyle: e.target.value as HookStyleId })
                  }
                >
                  {HOOK_STYLE_PRESETS.map((hs) => (
                    <option key={hs.id} value={hs.id}>
                      {hs.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldFont')}</span>
                <input
                  className="input"
                  value={active.font}
                  onChange={(e) => updateBrandKit(active.id, { font: e.target.value })}
                />
              </div>
              <div className="field">
                <div className="field-label">
                  <span>{t('brand.fieldCaptionSize')}</span>
                  <span className="mono">{active.captionSize ?? 76}px</span>
                </div>
                <input
                  type="range"
                  className="slider"
                  min={40}
                  max={110}
                  step={2}
                  value={active.captionSize ?? 76}
                  onChange={(e) => updateBrandKit(active.id, { captionSize: Number(e.target.value) })}
                />
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldRatio')}</span>
                <select
                  className="select"
                  value={active.ratio}
                  onChange={(e) => updateBrandKit(active.id, { ratio: e.target.value as AspectRatio })}
                >
                  <option value="9:16">9:16</option>
                  <option value="1:1">1:1</option>
                  <option value="4:3">4:3</option>
                  <option value="16:9-lb">16:9 Letterbox</option>
                  <option value="16:9">16:9</option>
                </select>
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldReframe')}</span>
                <select
                  className="select"
                  value={active.reframeMode}
                  onChange={(e) => updateBrandKit(active.id, { reframeMode: e.target.value as ReframeMode })}
                >
                  <option value="speaker">{t('style.modeSpeaker')}</option>
                  <option value="center_blur">{t('style.modeCenterBlur')}</option>
                  <option value="center_black">{t('style.modeCenterBlack')}</option>
                  <option value="split">{t('style.modeSplit')}</option>
                  <option value="pip">{t('style.modePip')}</option>
                  <option value="original">{t('style.modeOriginal')}</option>
                </select>
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldWatermark')}</span>
                <input
                  className="input"
                  placeholder="@yourhandle"
                  value={active.watermark}
                  onChange={(e) => updateBrandKit(active.id, { watermark: e.target.value })}
                />
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldCredit')}</span>
                <input
                  className="input"
                  placeholder="Source: Channel"
                  value={active.credit}
                  onChange={(e) => updateBrandKit(active.id, { credit: e.target.value })}
                />
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldBgm')}</span>
                <input
                  className="input"
                  placeholder={t('style.bgmPlaceholder')}
                  value={active.bgm}
                  onChange={(e) => updateBrandKit(active.id, { bgm: e.target.value })}
                />
              </div>
              <div className="field">
                <span className="field-label">{t('brand.fieldHookSfxPreset')}</span>
                <select
                  className="select"
                  value={active.hookSfxPreset ?? (active.sfx?.trim() ? 'custom' : 'none')}
                  onChange={(e) =>
                    updateBrandKit(active.id, {
                      hookSfxPreset: e.target.value as HookSfxPresetId
                    })
                  }
                >
                  {HOOK_SFX_PRESETS.map((s) => (
                    <option key={s.id} value={s.id}>
                      {t(`style.hookSfxPresets.${s.id}`)}
                    </option>
                  ))}
                </select>
              </div>
              {(active.hookSfxPreset === 'custom' ||
                (!active.hookSfxPreset && Boolean(active.sfx?.trim()))) && (
                <div className="field">
                  <span className="field-label">{t('brand.fieldSfx')}</span>
                  <input
                    className="input"
                    placeholder={t('style.sfxPlaceholder')}
                    value={active.sfx}
                    onChange={(e) =>
                      updateBrandKit(active.id, {
                        sfx: e.target.value,
                        hookSfxPreset: e.target.value.trim() ? 'custom' : 'none'
                      })
                    }
                  />
                </div>
              )}
            </div>

            <div className="card-sub options-grid-2" style={{ fontSize: 12 }}>
              <div className="flex items-center justify-between gap-2">
                <span className="muted">{t('brand.fieldHookTransform')}</span>
                <span className="mono font-semibold">
                  {active.hookScale ?? 100}% · X {active.hookPosX ?? 50}% · Y {active.hookPosY ?? 8}%
                </span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="muted">{t('brand.fieldHookTts')}</span>
                <span className="font-semibold">
                  {active.hookTtsEnabled
                    ? `${active.hookTtsProvider === 'elevenlabs' ? 'ElevenLabs' : 'Edge'} · ${
                        active.hookTtsVoice || 'Default'
                      } (${((active.hookTtsRate ?? 105) / 100).toFixed(2)}x)`
                    : t('brand.hookTtsOff')}
                </span>
              </div>
            </div>

            <div className="card-sub flex items-center justify-between">
              <span className="muted" style={{ fontSize: 12 }}>
                {t('brand.previewLabel')}
              </span>
              <span
                style={{
                  padding: '6px 12px',
                  borderRadius: 6,
                  background: preset.bg,
                  color: preset.color,
                  fontWeight: 800,
                  textShadow: preset.shadow
                }}
              >
                {preset.sample}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
