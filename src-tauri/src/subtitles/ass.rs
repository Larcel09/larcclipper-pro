use crate::models::{StylePayload, WordTiming};

const REF_WIDTH: f64 = 1080.0;
const REF_HEIGHT: f64 = 1920.0;

struct AssPresetStyle {
    /// Active highlighted word color in ASS BGR hex (`&HBBGGRR&`).
    highlight_bgr: &'static str,
    border_style: u8,
    back_colour: &'static str,
    outline_scale: f64,
}

fn preset_style(preset_id: &str) -> AssPresetStyle {
    match preset_id {
        "beast_punch" => AssPresetStyle {
            highlight_bgr: "&H80DE4A&", // #4ADE80
            border_style: 1,
            back_colour: "&H80000000",
            outline_scale: 1.15,
        },
        "cyber_violet" => AssPresetStyle {
            highlight_bgr: "&HFC84C0&", // #C084FC
            border_style: 1,
            back_colour: "&H80130F1F",
            outline_scale: 1.1,
        },
        "fire_crimson" => AssPresetStyle {
            highlight_bgr: "&H7171F8&", // #F87171
            border_style: 1,
            back_colour: "&H80000000",
            outline_scale: 1.15,
        },
        "electric_cyan" => AssPresetStyle {
            highlight_bgr: "&HF8BD38&", // #38BDF8
            border_style: 1,
            back_colour: "&H80000000",
            outline_scale: 1.1,
        },
        "golden_aura" => AssPresetStyle {
            highlight_bgr: "&H24BFFB&", // #FBBF24
            border_style: 1,
            back_colour: "&H80000000",
            outline_scale: 1.05,
        },
        "clean_minimal" => AssPresetStyle {
            highlight_bgr: "&HFFFFFF&",
            border_style: 3, // Soft dark opaque box
            back_colour: "&H99181A20",
            outline_scale: 0.7,
        },
        _ => AssPresetStyle {
            // viral_pop (Hormozi Yellow Glow #FACC15 -> BGR 15CCFA)
            highlight_bgr: "&H15CCFA&",
            border_style: 1,
            back_colour: "&H80000000",
            outline_scale: 1.15,
        },
    }
}

fn local_keyword_emoji(word: &str) -> Option<&'static str> {
    let norm: String = word
        .to_lowercase()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .collect();
    match norm.as_str() {
        "bangkrut" | "broke" => Some("💥"),
        "gagal" | "mistake" => Some("⚠️"),
        "omzet" | "juta" | "money" => Some("💰"),
        "cashflow" | "ribuan" => Some("💸"),
        "profit" => Some("📈"),
        "modal" => Some("💵"),
        "utang" | "bank" => Some("🏦"),
        "rahasia" | "secret" => Some("🤫"),
        "percaya" | "viral" => Some("🔥"),
        "hemat" => Some("✨"),
        "ruko" => Some("🏢"),
        "tim" => Some("👥"),
        "clutch" => Some("⚡"),
        "comeback" | "win" => Some("🏆"),
        _ => None,
    }
}

fn format_word_case(word: &str, mode: &str) -> String {
    match mode {
        "lower" => word.to_lowercase(),
        "title" => {
            let mut chars = word.chars();
            match chars.next() {
                None => String::new(),
                Some(first) => {
                    first.to_uppercase().collect::<String>() + &chars.as_str().to_lowercase()
                }
            }
        }
        _ => word.to_uppercase(),
    }
}

pub fn format_ass_time(seconds: f64) -> String {
    let clamped = seconds.max(0.0);
    let hours = (clamped / 3600.0).floor() as u32;
    let minutes = ((clamped % 3600.0) / 60.0).floor() as u32;
    let secs = (clamped % 60.0).floor() as u32;
    let centis = ((clamped.fract()) * 100.0).floor() as u32;
    format!("{hours}:{minutes:02}:{secs:02}.{centis:02}")
}

/// Pure Rust adaptive-PlayRes ASS subtitle builder supporting all 7 animated caption presets,
/// font customization, 1-line strict mode, sync offset, and local dictionary emoji/keyword highlights.
pub fn build_ass_subtitle(
    words: &[WordTiming],
    style: &StylePayload,
    width: u32,
    height: u32,
) -> String {
    if style.caption_preset == "none" || words.is_empty() {
        return String::new();
    }

    let preset = preset_style(&style.caption_preset);
    let scale_x = (width as f64) / REF_WIDTH;
    let scale_y = (height as f64) / REF_HEIGHT;
    let base_size = if style.caption_size > 0 {
        style.caption_size as f64
    } else {
        64.0
    };
    let font_size = (base_size * scale_y).round().max(12.0) as u32;
    let outline = (4.0 * preset.outline_scale * scale_y).round().max(1.0) as u32;
    let shadow = (2.0 * scale_y).round().max(0.0) as u32;
    let margin_side = (50.0 * scale_x).round().max(12.0) as u32;

    // captionPosY is percentage from top (20..88); ASS Alignment=2 measures MarginV from bottom
    let pct_from_bottom = (100.0 - (style.caption_pos_y as f64).clamp(15.0, 92.0)) / 100.0;
    let margin_v = ((height as f64) * pct_from_bottom).round().max(24.0) as u32;
    let font_name = if style.caption_font.trim().is_empty() {
        "Plus Jakarta Sans"
    } else {
        style.caption_font.trim()
    };

    let mut out = format!(
        "[Script Info]\n\
Title: LarcClipper Pro Captions\n\
ScriptType: v4.00+\n\
WrapStyle: 0\n\
PlayResX: {width}\n\
PlayResY: {height}\n\
ScaledBorderAndShadow: yes\n\n\
[V4+ Styles]\n\
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n\
Style: Default,{font_name},{font_size},&H00FFFFFF,&H000000FF,&H00000000,{}, -1,0,0,0,100,100,0,0,{},{outline},{shadow},2,{margin_side},{margin_side},{margin_v},1\n\n\
[Events]\n\
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n",
        preset.back_colour, preset.border_style
    );

    let chunk_size = if style.one_line_strict { 3 } else { 4 };
    for chunk in words.chunks(chunk_size) {
        let mut chunk_emoji: Option<&'static str> = None;
        if style.auto_emoji {
            for w in chunk {
                if let Some(em) = local_keyword_emoji(&w.word) {
                    chunk_emoji = Some(em);
                    break;
                }
            }
        }

        for (active_idx, curr) in chunk.iter().enumerate() {
            let start = (curr.start + style.sync_offset).max(0.0);
            let end = (curr.end + style.sync_offset).max(start + 0.08);
            let mut rendered_words = Vec::with_capacity(chunk.len());

            for (k, w) in chunk.iter().enumerate() {
                let txt = format_word_case(w.word.trim(), &style.caption_case);
                let is_power_kw = style.highlight_keywords && local_keyword_emoji(&w.word).is_some();
                if k == active_idx || is_power_kw {
                    // Pop scale animation + preset highlight color
                    rendered_words.push(format!(
                        "{{\\c{}\\fscx108\\fscy108}}{txt}{{\\c&HFFFFFF&\\fscx100\\fscy100}}",
                        preset.highlight_bgr
                    ));
                } else {
                    rendered_words.push(txt);
                }
            }

            let mut line = rendered_words.join(" ");
            if let Some(em) = chunk_emoji {
                line.push(' ');
                line.push_str(em);
            }
            out.push_str(&format!(
                "Dialogue: 0,{},{},Default,,0,0,0,,{line}\n",
                format_ass_time(start),
                format_ass_time(end)
            ));
        }
    }

    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_style(preset: &str) -> StylePayload {
        StylePayload {
            ratio: "9:16".into(),
            reframe_mode: "speaker".into(),
            smoothing: 75,
            auto_split_2: true,
            facecam_corner: "bottom-right".into(),
            caption_preset: preset.into(),
            caption_font: "Plus Jakarta Sans".into(),
            caption_size: 64,
            caption_case: "caps".into(),
            one_line_strict: true,
            caption_pos_y: 76,
            sync_offset: 0.1,
            auto_emoji: true,
            highlight_keywords: true,
            hook_prefix: String::new(),
            hook_suffix: String::new(),
            hook_duration: "5s".into(),
            watermark_text: "@ngobrolsantai.id".into(),
            watermark_opacity: 85,
            credit_text: String::new(),
            bgm_path: None,
            bgm_volume: 14,
            bgm_start: 0.0,
            bgm_fade: true,
            sfx_path: None,
            sfx_volume: 65,
            voice_boost: 125,
        }
    }

    #[test]
    fn generates_adaptive_playres_ass_with_local_emoji_and_sync_offset() {
        let words = vec![
            WordTiming { word: "Gue".into(), start: 0.0, end: 0.4 },
            WordTiming { word: "terlalu".into(), start: 0.4, end: 0.8 },
            WordTiming { word: "percaya".into(), start: 0.8, end: 1.3 },
        ];
        let ass = build_ass_subtitle(&words, &sample_style("cyber_violet"), 1080, 1920);
        assert!(ass.contains("PlayResX: 1080"));
        assert!(ass.contains("PlayResY: 1920"));
        assert!(ass.contains("&HFC84C0&")); // cyber_violet BGR highlight
        assert!(ass.contains("🔥")); // local dictionary match for "percaya"
        assert!(ass.contains("0:00:00.10,0:00:00.50")); // +0.10s sync offset applied
    }

    #[test]
    fn returns_empty_when_caption_preset_is_none() {
        let words = vec![WordTiming { word: "Halo".into(), start: 0.0, end: 0.5 }];
        assert!(build_ass_subtitle(&words, &sample_style("none"), 1080, 1920).is_empty());
    }
}
