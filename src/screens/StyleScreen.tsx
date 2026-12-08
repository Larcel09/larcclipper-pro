import {
  ArrowRight,
  Check,
  Crop,
  Film,
  FolderOpen,
  Layers,
  Maximize2,
  Monitor,
  Music,
  Smartphone,
  Type,
  User
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { WizardHeader } from '@/components/layout/WizardHeader';
import { buildCaptionLine } from '@/lib/captionEngine';
import { CAPTION_PRESETS } from '@/lib/defaults';
import { shortWords } from '@/lib/format';
import { studioApi } from '@/services/api';
import { useStudioStore, type StudioState } from '@/store/useStudioStore';
import type { AspectRatio, CaptionCase, HookDuration, ReframeMode } from '@/types/domain';

export function StyleScreen() {
  const { t } = useTranslation();
  const highlights = useStudioStore((s) => s.highlights);
  const metadata = useStudioStore((s) => s.create.metadata);
  const styleScope = useStudioStore((s) => s.styleScope);
  const styleTab = useStudioStore((s) => s.styleTab);
  const activeStyleClipId = useStudioStore((s) => s.activeStyleClipId);
  const styleGlobal = useStudioStore((s) => s.styleGlobal);
  const styleOverrides = useStudioStore((s) => s.styleOverrides);
  const brandKits = useStudioStore((s) => s.brandKits);
  const activeBrandKitId = useStudioStore((s) => s.activeBrandKitId);
  const showFaceBoxes = useStudioStore((s) => s.showFaceBoxes);

  const setStyleScope = useStudioStore((s) => s.setStyleScope);
  const setStyleTab = useStudioStore((s) => s.setStyleTab);
  const setActiveStyleClipId = useStudioStore((s) => s.setActiveStyleClipId);
  const setShowFaceBoxes = useStudioStore((s) => s.setShowFaceBoxes);
  const patchActiveStyle = useStudioStore((s) => s.patchActiveStyle);
  const applyBrandKit = useStudioStore((s) => s.applyBrandKit);
  const createBrandKit = useStudioStore((s) => s.createBrandKit);
  const updateBrandKit = useStudioStore((s) => s.updateBrandKit);
  const updateHighlightField = useStudioStore((s) => s.updateHighlightField);
  const navigate = useStudioStore((s) => s.navigate);
  const pushToast = useStudioStore((s) => s.pushToast);

  const selectedClips = highlights.filter((h) => h.selected);
  const activeClip =
    selectedClips.find((h) => h.id === activeStyleClipId) ?? selectedClips[0] ?? highlights[0] ?? null;
  const hasOverride = Boolean(activeClip && styleOverrides[activeClip.id]);
  const st =
    styleScope === 'one' && activeClip ? styleOverrides[activeClip.id] ?? styleGlobal : styleGlobal;

  const srcImg = metadata?.thumbnail || '';
  const presetObj = CAPTION_PRESETS.find((p) => p.id === st.captionPreset) ?? CAPTION_PRESETS[0];

  const reframeModes: { id: ReframeMode; icon: typeof User; title: string; speed: string; desc: string }[] = [
    {
      id: 'speaker',
      icon: User,
      title: t('style.modeSpeaker'),
      speed: t('style.modeSpeakerSpeed'),
      desc: t('style.modeSpeakerDesc')
    },
    {
      id: 'center_blur',
      icon: Smartphone,
      title: t('style.modeCenterBlur'),
      speed: t('style.modeFast'),
      desc: t('style.modeCenterBlurDesc')
    },
    {
      id: 'center_black',
      icon: Smartphone,
      title: t('style.modeCenterBlack'),
      speed: t('style.modeFast'),
      desc: t('style.modeCenterBlackDesc')
    },
    {
      id: 'split',
      icon: Layers,
      title: t('style.modeSplit'),
      speed: t('style.modeSplitSpeed'),
      desc: t('style.modeSplitDesc')
    },
    {
      id: 'pip',
      icon: Monitor,
      title: t('style.modePip'),
      speed: t('style.modePipSpeed'),
      desc: t('style.modePipDesc')
    },
    {
      id: 'original',
      icon: Maximize2,
      title: t('style.modeOriginal'),
      speed: t('style.modeOriginalSpeed'),
      desc: t('style.modeOriginalDesc')
    }
  ];

  const captionWords =
    activeClip && activeClip.words.length >= 2
      ? activeClip.words.slice(0, 3)
      : [presetObj.sample || 'PREVIEW'];

  const captionData = buildCaptionLine(captionWords, {
    captionCase: st.captionCase,
    highlightKeywords: st.highlightKeywords,
    autoEmoji: st.autoEmoji
  });

  const effectiveRatio = st.reframeMode === 'original' ? '16:9' : st.ratio;
  const frameCls =
    effectiveRatio === '1:1'
      ? ' ratio-1-1'
      : effectiveRatio === '4:3'
      ? ' ratio-4-3'
      : effectiveRatio === '16:9'
      ? ' ratio-16-9'
      : '';
  const effectiveMode: ReframeMode =
    st.reframeMode === 'original'
      ? 'original'
      : st.ratio === '16:9-lb'
      ? 'center_black'
      : st.reframeMode;
  const isLetterbox = effectiveMode === 'center_black' || effectiveMode === 'center_blur';
  const showAutoTrackingReticle =
    showFaceBoxes && (effectiveMode === 'speaker' || effectiveMode === 'split');

  const rightSlot = (
    <>
      <select
        className="select select-sm"
        aria-label="Brand Kit"
        style={{ width: 'clamp(185px,21vw,232px)', borderRadius: 999, lineHeight: 1 }}
        value={activeBrandKitId}
        onChange={(e) => {
          const kit = brandKits.find((k) => k.id === e.target.value);
          applyBrandKit(e.target.value);
          if (kit) pushToast(t('style.kitApplied', { name: kit.name }), 'success');
        }}
      >
        {brandKits.map((bk) => (
          <option key={bk.id} value={bk.id}>
            {bk.name}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="btn btn-primary btn-sm btn-pill"
        onClick={() => navigate('render')}
      >
        <span>{t('stepper.toRender')}</span>
        <ArrowRight size={14} />
      </button>
    </>
  );

  const styleTabs: { id: StudioState['styleTab']; label: string; icon: typeof Crop }[] = [
    { id: 'reframe', label: t('style.tabs.reframe'), icon: Crop },
    { id: 'caption', label: t('style.tabs.caption'), icon: Type },
    { id: 'overlay', label: t('style.tabs.overlay'), icon: Layers },
    { id: 'audio', label: t('style.tabs.audio'), icon: Music }
  ];

  return (
    <>
      <WizardHeader
        activeStep="style"
        backRoute="highlights"
        backLabel={t('stepper.step2')}
        rightSlot={rightSlot}
      />

      <div className="style-studio-shell">
        {/* Left Controls Card */}
        <section className="style-controls-pane" aria-label="Style controls">
          <div className="style-controls-head">
            <div className="flex items-center justify-between gap-3">
              <div className="segmented" style={{ flex: 1, maxWidth: 340 }}>
                <button
                  type="button"
                  className={`segmented-btn${styleScope === 'all' ? ' is-active' : ''}`}
                  onClick={() => setStyleScope('all')}
                >
                  {t('style.scopeAll')}
                </button>
                <button
                  type="button"
                  className={`segmented-btn${styleScope === 'one' ? ' is-active' : ''}`}
                  disabled={!activeClip}
                  onClick={() => setStyleScope('one')}
                >
                  {t('style.scopeOne')}
                </button>
              </div>
              <div className="flex items-center gap-2">
                {hasOverride && styleScope === 'one' && (
                  <span className="badge badge-warning">{t('style.overrideBadge')}</span>
                )}
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-pill"
                  onClick={async () => {
                    const kit = createBrandKit();
                    const patch = {
                      ratio: st.ratio,
                      reframeMode: st.reframeMode,
                      captionPreset: st.captionPreset,
                      font: st.captionFont,
                      captionSize: st.captionSize,
                      watermark: st.watermarkText,
                      credit: st.creditText,
                      bgm: st.bgmName,
                      sfx: st.sfxName
                    };
                    updateBrandKit(kit.id, patch);
                    const saved = { ...kit, ...patch };
                    await studioApi.dbSaveBrandKit({
                      id: saved.id,
                      name: saved.name,
                      isDefault: saved.isDefault,
                      payloadJson: JSON.stringify(saved)
                    });
                    pushToast(t('brand.savedToast', { name: saved.name }), 'success');
                    navigate('brand');
                  }}
                >
                  {t('style.saveKitBtn')}
                </button>
              </div>
            </div>

            <div className="tabs">
              {styleTabs.map((tb) => {
                const Icon = tb.icon;
                return (
                  <button
                    key={tb.id}
                    type="button"
                    className={`tab-btn${styleTab === tb.id ? ' is-active' : ''}`}
                    onClick={() => setStyleTab(tb.id)}
                  >
                    <Icon size={14} />
                    <span>{tb.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="style-controls-scroll">
            {styleTab === 'reframe' && (
              <>
                <div className="field">
                  <span className="field-label">{t('style.aspectTitle')}</span>
                  <div className="chip-row">
                    {(['9:16', '1:1', '4:3', '16:9-lb', '16:9'] as AspectRatio[]).map((r) => (
                      <button
                        key={r}
                        type="button"
                        className={`chip${st.ratio === r ? ' is-active' : ''}`}
                        onClick={() => patchActiveStyle({ ratio: r })}
                      >
                        {r.replace('-lb', ' Letterbox')}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="field">
                  <span className="field-label">{t('style.reframeModeTitle')}</span>
                  <div className="flex flex-col gap-2">
                    {reframeModes.map((m) => {
                      const on = st.reframeMode === m.id;
                      const Icon = m.icon;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          className={`choice-card${on ? ' is-active' : ''}`}
                          onClick={() => patchActiveStyle({ reframeMode: m.id })}
                        >
                          <span className="choice-glyph">
                            <Icon size={16} />
                          </span>
                          <span className="flex-1 min-w-0">
                            <span className="flex items-center gap-2">
                              <strong style={{ fontSize: 13 }}>{m.title}</strong>
                              <span className="subtle" style={{ fontSize: 11 }}>
                                {m.speed}
                              </span>
                            </span>
                            <span className="muted block mt-0.5" style={{ fontSize: 11.5 }}>
                              {m.desc}
                            </span>
                          </span>
                          <span className="choice-radio">{on && <Check size={11} />}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="options-grid-2">
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.smoothingLabel')}</span>
                      <span className="mono">{st.smoothing}%</span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={0}
                      max={100}
                      value={st.smoothing}
                      onChange={(e) => patchActiveStyle({ smoothing: Number(e.target.value) })}
                    />
                  </div>
                  <label className="switch-row card-sub">
                    <span className="font-semibold" style={{ fontSize: 12 }}>
                      {t('style.autoSplit2')}
                    </span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.autoSplit2}
                      onChange={(e) => patchActiveStyle({ autoSplit2: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                </div>

                {st.reframeMode === 'pip' && (
                  <div className="card-sub flex flex-col gap-2">
                    <span className="field-label">{t('style.facecamCornerLabel')}</span>
                    <div className="chip-row">
                      {(
                        [
                          { id: 'top-left', label: t('style.cornerTopLeft') },
                          { id: 'top-right', label: t('style.cornerTopRight') },
                          { id: 'bottom-left', label: t('style.cornerBottomLeft') },
                          { id: 'bottom-right', label: t('style.cornerBottomRight') }
                        ] as const
                      ).map((corner) => (
                        <button
                          key={corner.id}
                          type="button"
                          className={`chip${st.facecamCorner === corner.id ? ' is-active' : ''}`}
                          onClick={() => patchActiveStyle({ facecamCorner: corner.id })}
                        >
                          {corner.label}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}

            {styleTab === 'caption' && (
              <>
                <div className="field">
                  <span className="field-label">{t('style.captionPresetTitle')}</span>
                  <div className="caption-preset-grid">
                    {CAPTION_PRESETS.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        className={`caption-preset-card${st.captionPreset === p.id ? ' is-active' : ''}`}
                        onClick={() => patchActiveStyle({ captionPreset: p.id })}
                      >
                        <div
                          className="caption-sample-stage"
                          style={{ background: p.bg, color: p.color, textShadow: p.shadow }}
                        >
                          {p.sample}
                        </div>
                        <div style={{ fontSize: 11, fontWeight: 700 }}>{p.name}</div>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="options-grid-2">
                  <div className="field">
                    <label className="field-label" htmlFor="st-font">
                      {t('style.captionFont')}
                    </label>
                    <select
                      id="st-font"
                      className="select select-sm"
                      value={st.captionFont}
                      onChange={(e) => patchActiveStyle({ captionFont: e.target.value })}
                    >
                      <option>Plus Jakarta Sans</option>
                      <option>Montserrat</option>
                      <option>Anton</option>
                      <option>Bebas Neue</option>
                      <option>Inter</option>
                    </select>
                  </div>
                  <div className="field">
                    <span className="field-label">{t('style.captionCase')}</span>
                    <div className="segmented w-full">
                      {(
                        [
                          { id: 'caps', label: 'ABC' },
                          { id: 'title', label: 'Abc' },
                          { id: 'lower', label: 'abc' }
                        ] as { id: CaptionCase; label: string }[]
                      ).map((cc) => (
                        <button
                          key={cc.id}
                          type="button"
                          className={`segmented-btn${st.captionCase === cc.id ? ' is-active' : ''}`}
                          onClick={() => patchActiveStyle({ captionCase: cc.id })}
                        >
                          {cc.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="options-grid-2">
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.captionPosY')}</span>
                      <span className="mono">{st.captionPosY}%</span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={20}
                      max={88}
                      value={st.captionPosY}
                      onChange={(e) => patchActiveStyle({ captionPosY: Number(e.target.value) })}
                    />
                  </div>
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.syncOffset')}</span>
                      <span className="mono">
                        {st.syncOffset >= 0 ? '+' : ''}
                        {st.syncOffset.toFixed(2)}s
                      </span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={-1}
                      max={1}
                      step={0.05}
                      value={st.syncOffset}
                      onChange={(e) => patchActiveStyle({ syncOffset: Number(e.target.value) })}
                    />
                  </div>
                </div>

                <div className="card-sub flex flex-col gap-3">
                  <label className="switch-row">
                    <span style={{ fontSize: 12.5 }}>{t('style.oneLineStrict')}</span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.oneLineStrict}
                      onChange={(e) => patchActiveStyle({ oneLineStrict: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                  <label className="switch-row">
                    <span style={{ fontSize: 12.5 }}>{t('style.autoEmoji')}</span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.autoEmoji}
                      onChange={(e) => patchActiveStyle({ autoEmoji: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                  <label className="switch-row">
                    <span style={{ fontSize: 12.5 }}>{t('style.highlightKeywords')}</span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.highlightKeywords}
                      onChange={(e) => patchActiveStyle({ highlightKeywords: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                </div>

                <div className="field">
                  <label className="field-label" htmlFor="st-trans">
                    {t('style.translateCaption')}
                  </label>
                  <select
                    id="st-trans"
                    className="select select-sm"
                    value={st.translateLang}
                    onChange={(e) =>
                      patchActiveStyle({ translateLang: e.target.value as 'none' | 'en' | 'id' })
                    }
                  >
                    <option value="none">{t('style.origVideoLang')}</option>
                    <option value="en">{t('create.langEn')}</option>
                    <option value="id">{t('create.langId')}</option>
                  </select>
                </div>
              </>
            )}

            {styleTab === 'overlay' && (
              <>
                {activeClip && (
                  <div className="field">
                    <label className="field-label" htmlFor="st-hook-txt">
                      {t('style.hookTextClip')}
                    </label>
                    <textarea
                      id="st-hook-txt"
                      className="textarea"
                      value={activeClip.hook_text}
                      onChange={(e) => updateHighlightField(activeClip.id, 'hook_text', e.target.value)}
                    />
                  </div>
                )}
                <div className="options-grid-2">
                  <div className="field">
                    <label className="field-label" htmlFor="st-hprefix">
                      {t('style.hookPrefix')}
                    </label>
                    <input
                      id="st-hprefix"
                      className="input input-sm"
                      value={st.hookPrefix}
                      placeholder="PART 1: "
                      onChange={(e) => patchActiveStyle({ hookPrefix: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="st-hsuffix">
                      {t('style.hookSuffix')}
                    </label>
                    <input
                      id="st-hsuffix"
                      className="input input-sm"
                      value={st.hookSuffix}
                      placeholder=" | Clip"
                      onChange={(e) => patchActiveStyle({ hookSuffix: e.target.value })}
                    />
                  </div>
                </div>
                <div className="field">
                  <span className="field-label">{t('style.hookDuration')}</span>
                  <div className="segmented w-full">
                    {(
                      [
                        { id: 'entire', label: t('style.durEntire') },
                        { id: '5s', label: t('style.dur5s') },
                        { id: '10s', label: t('style.dur10s') }
                      ] as { id: HookDuration; label: string }[]
                    ).map((hd) => (
                      <button
                        key={hd.id}
                        type="button"
                        className={`segmented-btn${st.hookDuration === hd.id ? ' is-active' : ''}`}
                        onClick={() => patchActiveStyle({ hookDuration: hd.id })}
                      >
                        {hd.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="options-grid-2">
                  <div className="field">
                    <label className="field-label" htmlFor="st-wm-txt">
                      {t('style.watermarkTitle')}
                    </label>
                    <input
                      id="st-wm-txt"
                      className="input input-sm"
                      placeholder="@yourhandle"
                      value={st.watermarkText}
                      onChange={(e) => patchActiveStyle({ watermarkText: e.target.value })}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="st-credit">
                      {t('style.creditLabel')}
                    </label>
                    <input
                      id="st-credit"
                      className="input input-sm"
                      placeholder="Source: Channel"
                      value={st.creditText}
                      onChange={(e) => patchActiveStyle({ creditText: e.target.value })}
                    />
                  </div>
                </div>
                <div className="field">
                  <label className="field-label" htmlFor="st-wm-logo">
                    <span>{t('style.watermarkTitle')} (PNG / WebP)</span>
                  </label>
                  <div className="input-group">
                    <input
                      id="st-wm-logo"
                      className="input input-sm mono"
                      placeholder="logo.png"
                      value={st.watermarkLogoPath || ''}
                      readOnly
                    />
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm btn-pill"
                      onClick={async () => {
                        const picked = await studioApi.pickLogoImage();
                        if (picked) patchActiveStyle({ watermarkLogoPath: picked, watermarkType: 'image' });
                      }}
                    >
                      <FolderOpen size={13} />
                      {t('render.browse')}
                    </button>
                    {st.watermarkLogoPath && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm btn-pill"
                        onClick={() => patchActiveStyle({ watermarkLogoPath: '', watermarkType: 'text' })}
                      >
                        ×
                      </button>
                    )}
                  </div>
                </div>
                <div className="field">
                  <div className="field-label">
                    <span>{t('style.watermarkOpacity')}</span>
                    <span className="mono">{st.watermarkOpacity}%</span>
                  </div>
                  <input
                    type="range"
                    className="slider"
                    min={10}
                    max={100}
                    value={st.watermarkOpacity}
                    onChange={(e) => patchActiveStyle({ watermarkOpacity: Number(e.target.value) })}
                  />
                </div>
              </>
            )}

            {styleTab === 'audio' && (
              <>
                <div className="card-sub flex flex-col gap-3">
                  <div className="field">
                    <label className="field-label" htmlFor="st-bgm">
                      {t('style.bgmTitle')}
                    </label>
                    <div className="input-group">
                      <input
                        id="st-bgm"
                        className="input input-sm mono"
                        placeholder={t('style.bgmPlaceholder')}
                        value={st.bgmName}
                        onChange={(e) => patchActiveStyle({ bgmName: e.target.value })}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill"
                        onClick={async () => {
                          const picked = await studioApi.pickAudioFile();
                          if (picked) patchActiveStyle({ bgmName: picked });
                        }}
                      >
                        <FolderOpen size={13} />
                        {t('render.browse')}
                      </button>
                    </div>
                  </div>
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.bgmVol')}</span>
                      <span className="mono">{st.bgmVolume}%</span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={0}
                      max={60}
                      value={st.bgmVolume}
                      onChange={(e) => patchActiveStyle({ bgmVolume: Number(e.target.value) })}
                    />
                  </div>
                  <label className="switch-row">
                    <span style={{ fontSize: 12.5 }}>{t('style.bgmFade')}</span>
                    <input
                      type="checkbox"
                      className="switch-input"
                      checked={st.bgmFade}
                      onChange={(e) => patchActiveStyle({ bgmFade: e.target.checked })}
                    />
                    <span className="switch-track" />
                  </label>
                </div>

                <div className="card-sub flex flex-col gap-2">
                  <div className="field">
                    <label className="field-label" htmlFor="st-sfx">
                      {t('style.sfxTitle')}
                    </label>
                    <div className="input-group">
                      <input
                        id="st-sfx"
                        className="input input-sm mono"
                        placeholder={t('style.sfxPlaceholder')}
                        value={st.sfxName}
                        onChange={(e) => patchActiveStyle({ sfxName: e.target.value })}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm btn-pill"
                        onClick={async () => {
                          const picked = await studioApi.pickAudioFile();
                          if (picked) patchActiveStyle({ sfxName: picked });
                        }}
                      >
                        <FolderOpen size={13} />
                        {t('render.browse')}
                      </button>
                    </div>
                  </div>
                  <div className="field">
                    <div className="field-label">
                      <span>{t('style.sfxVol')}</span>
                      <span className="mono">{st.sfxVolume}%</span>
                    </div>
                    <input
                      type="range"
                      className="slider"
                      min={0}
                      max={100}
                      value={st.sfxVolume}
                      onChange={(e) => patchActiveStyle({ sfxVolume: Number(e.target.value) })}
                    />
                  </div>
                </div>

                <div className="field">
                  <div className="field-label">
                    <span>{t('style.voiceBoost')}</span>
                    <span className="mono">{st.voiceBoost}%</span>
                  </div>
                  <input
                    type="range"
                    className="slider"
                    min={80}
                    max={200}
                    step={5}
                    value={st.voiceBoost}
                    onChange={(e) => patchActiveStyle({ voiceBoost: Number(e.target.value) })}
                  />
                </div>
              </>
            )}
          </div>
        </section>

        {/* Right Live Preview Pane */}
        <aside className="style-preview-pane" aria-label="Live result preview">
          <div className="flex items-center justify-between w-full">
            <span className="font-bold" style={{ fontSize: 12.5 }}>
              {t('style.previewTitle')} <span className="mono subtle">· {effectiveRatio}</span>
            </span>
            <label className="flex items-center gap-2 cursor-pointer muted" style={{ fontSize: 11.5 }}>
              <input
                type="checkbox"
                className="checkbox"
                checked={showFaceBoxes}
                onChange={(e) => setShowFaceBoxes(e.target.checked)}
              />
              <span>{t('style.faceBox')}</span>
            </label>
          </div>

          <div className={`preview-device-frame${frameCls}`}>
            {srcImg ? (
              <>
                {effectiveMode === 'center_blur' && (
                  <img className="preview-video-bg" src={srcImg} alt="" />
                )}
                {effectiveMode === 'split' ? (
                  <div className="preview-split-stack">
                    <img className="preview-split-top" src={srcImg} style={{ objectPosition: '78% 72%' }} alt="" />
                    <img className="preview-split-bottom" src={srcImg} style={{ objectPosition: '50% 50%' }} alt="" />
                  </div>
                ) : (
                  <img
                    className={`preview-video-main${isLetterbox ? ' is-letterbox' : ''}`}
                    src={srcImg}
                    style={{ objectPosition: effectiveMode === 'speaker' ? '50% 38%' : '50% 50%' }}
                    alt=""
                  />
                )}
              </>
            ) : (
              <div
                className="flex flex-col items-center justify-end w-full h-full gap-1.5 muted pb-4"
                style={{
                  background: 'radial-gradient(circle at 50% 35%, rgba(120,130,180,0.14), #0c0d11 75%)'
                }}
              >
                <Film size={22} style={{ opacity: 0.45 }} />
                <span className="mono" style={{ fontSize: 10.5, opacity: 0.65 }}>
                  {effectiveRatio} · {effectiveMode}
                </span>
              </div>
            )}

            {effectiveMode === 'pip' && (
              <div className={`preview-pip-box corner-${st.facecamCorner}${showFaceBoxes ? ' is-tracked' : ''}`}>
                {srcImg ? (
                  <img src={srcImg} alt="" />
                ) : (
                  <div className="flex items-center justify-center w-full h-full muted" style={{ fontSize: 9.5 }}>
                    CAM
                  </div>
                )}
                {showFaceBoxes && (
                  <span className="asd-pill" style={{ bottom: 4 }}>
                    {t('style.autoTrackingBadge')}
                  </span>
                )}
              </div>
            )}

            {st.watermarkText && (
              <div className="preview-watermark-pill" style={{ opacity: st.watermarkOpacity / 100 }}>
                {st.watermarkText}
              </div>
            )}

            {activeClip && (
              <div className="preview-hook-banner">
                <span>
                  {`${st.hookPrefix}${shortWords(activeClip.hook_text || activeClip.title, 34)}${st.hookSuffix}`}
                </span>
              </div>
            )}

            {showAutoTrackingReticle && (
              <div
                className="asd-reticle"
                style={
                  effectiveMode === 'split'
                    ? { top: '8%', left: '33%' }
                    : { top: '31%', left: '32%' }
                }
              >
                <span className="asd-pill">{t('style.autoTrackingBadge')}</span>
              </div>
            )}

            {st.captionPreset !== 'none' && (
              <div className="preview-caption-box" style={{ top: `${st.captionPosY}%` }}>
                {captionData.tokens.map((tk, i) => (
                  <span
                    key={i}
                    style={{
                      color: tk.isKeyword ? presetObj.color : '#FFFFFF',
                      textShadow: tk.isKeyword ? presetObj.shadow : undefined,
                      marginRight: 5
                    }}
                  >
                    {tk.text}
                  </span>
                ))}
                {captionData.emoji && <span>{captionData.emoji}</span>}
              </div>
            )}
          </div>

          {selectedClips.length > 0 && (
            <div className="clip-strip">
              {selectedClips.map((cl, idx) => (
                <button
                  key={cl.id}
                  type="button"
                  className={`clip-strip-item${activeClip && cl.id === activeClip.id ? ' is-active' : ''}`}
                  onClick={() => setActiveStyleClipId(cl.id)}
                >
                  <span className="mono">#{idx + 1}</span>
                  <span className="truncate" style={{ maxWidth: 110 }}>
                    {cl.title}
                  </span>
                </button>
              ))}
            </div>
          )}
        </aside>
      </div>
    </>
  );
}
