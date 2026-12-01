use std::path::Path;

use crate::models::StylePayload;
use crate::video::camera::{crop_x_expr_for_focus, CameraSmoother};
use crate::video::gpu::resolve_ffmpeg_codec;

/// Output resolution `(width, height)` for each supported aspect ratio.
pub fn aspect_dimensions(ratio: &str) -> (u32, u32) {
    match ratio {
        "1:1" => (1080, 1080),
        "4:3" => (1440, 1080),
        "16:9" => (1920, 1080),
        "16:9-lb" => (1080, 1920),
        _ => (1080, 1920), // default 9:16 portrait
    }
}

/// Escapes a filesystem path for FFmpeg filter arguments like `ass='...'`,
/// especially handling Windows backslashes and drive-letter colons (`C:\foo` -> `C\:/foo`).
pub fn escape_ffmpeg_filter_path(path: &Path) -> String {
    let forward = path.to_string_lossy().replace('\\', "/");
    let mut escaped = String::with_capacity(forward.len() + 8);
    for ch in forward.chars() {
        match ch {
            ':' => escaped.push_str("\\:"),
            '\'' => escaped.push_str("\\'"),
            '[' => escaped.push_str("\\["),
            ']' => escaped.push_str("\\]"),
            _ => escaped.push(ch),
        }
    }
    escaped
}

/// Escapes plain text for FFmpeg `drawtext=text='...'`.
pub fn escape_drawtext(text: &str) -> String {
    text.replace('\\', "\\\\")
        .replace(':', "\\:")
        .replace('\'', "\\'")
        .replace('%', "\\%")
}

pub struct ClipRenderSpec<'a> {
    pub input_video: &'a Path,
    pub output_video: &'a Path,
    pub start_sec: Option<f64>,
    pub duration_sec: f64,
    pub style: &'a StylePayload,
    pub speaker_preset: &'a str,
    pub hook_text: &'a str,
    pub ass_subtitle_path: Option<&'a Path>,
    pub encoder_id: &'a str,
    pub quality: &'a str,
    pub has_audio: bool,
}

fn hook_duration_secs(raw: &str, clip_dur: f64) -> Option<f64> {
    match raw {
        "off" | "none" | "" => None,
        "3s" => Some(3.0_f64.min(clip_dur)),
        "5s" => Some(5.0_f64.min(clip_dur)),
        "full" | "entire" => Some(clip_dur),
        other => other
            .trim_end_matches('s')
            .parse::<f64>()
            .ok()
            .map(|v| v.min(clip_dur)),
    }
}

/// Builds the complete, deterministic FFmpeg CLI argument vector for a clip:
/// - Aspect ratio + all 5 reframe modes (`speaker`, `center_blur`, `center_black`, `split`, `pip`)
/// - Optional Hook banner, Watermark & Credit text overlays
/// - Optional ASS animated subtitle burn-in with Windows-safe path escaping
/// - Voice Boost + BGM offset/volume/smooth fade-out + Hook SFX audio mix
/// - GPU or CPU H.264 encoder settings + `-progress pipe:1`
pub fn build_render_command_args(spec: &ClipRenderSpec<'_>) -> Vec<String> {
    let (out_w, out_h) = aspect_dimensions(&spec.style.ratio);
    let mut args: Vec<String> = vec![
        "-y".into(),
        "-hide_banner".into(),
        "-loglevel".into(),
        "error".into(),
        "-progress".into(),
        "pipe:1".into(),
    ];

    if let Some(start) = spec.start_sec {
        if start > 0.0 {
            args.push("-ss".into());
            args.push(format!("{start:.3}"));
        }
    }
    args.push("-i".into());
    args.push(spec.input_video.to_string_lossy().into_owned());

    if spec.duration_sec > 0.0 {
        args.push("-t".into());
        args.push(format!("{:.3}", spec.duration_sec));
    }

    // Track additional audio inputs (BGM = input 1, SFX = input 1 or 2)
    let mut next_input_idx: usize = 1;
    let bgm_input_idx = if let Some(ref bgm) = spec.style.bgm_path {
        if !bgm.trim().is_empty() {
            if spec.style.bgm_start > 0.0 {
                args.push("-ss".into());
                args.push(format!("{:.2}", spec.style.bgm_start));
            }
            args.push("-stream_loop".into());
            args.push("-1".into());
            args.push("-i".into());
            args.push(bgm.clone());
            let idx = next_input_idx;
            next_input_idx += 1;
            Some(idx)
        } else {
            None
        }
    } else {
        None
    };

    let sfx_input_idx = if let Some(ref sfx) = spec.style.sfx_path {
        if !sfx.trim().is_empty() {
            args.push("-i".into());
            args.push(sfx.clone());
            let idx = next_input_idx;
            Some(idx)
        } else {
            None
        }
    } else {
        None
    };

    // --- 1. Video Filtergraph ---
    let mut fc_parts: Vec<String> = Vec::new();
    let effective_mode = if spec.speaker_preset == "dual"
        || (spec.style.reframe_mode == "speaker" && spec.speaker_preset == "split")
    {
        "split"
    } else if spec.style.ratio == "16:9-lb" {
        "center_black"
    } else {
        spec.style.reframe_mode.as_str()
    };

    let base_video = match effective_mode {
        "center_blur" => format!(
            "[0:v]split=2[bg][fg];\
             [bg]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},boxblur=24:6[bgb];\
             [fg]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease[fgs];\
             [bgb][fgs]overlay=(W-w)/2:(H-h)/2[vbase]"
        ),
        "center_black" => format!(
            "[0:v]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,\
             pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:black[vbase]"
        ),
        "split" => {
            let half_h = out_h / 2;
            format!(
                "[0:v]split=2[top_src][bot_src];\
                 [top_src]crop=iw*0.5:ih:0:0,scale={out_w}:{half_h}:force_original_aspect_ratio=increase,crop={out_w}:{half_h}[vtop];\
                 [bot_src]crop=iw*0.5:ih:iw*0.5:0,scale={out_w}:{half_h}:force_original_aspect_ratio=increase,crop={out_w}:{half_h}[vbot];\
                 [vtop][vbot]vstack=inputs=2[vbase]"
            )
        }
        "pip" => {
            let (cam_x, cam_y) = match spec.style.facecam_corner.as_str() {
                "top-left" => ("0", "0"),
                "top-right" => ("iw*0.72", "0"),
                "bottom-left" => ("0", "ih*0.70"),
                _ => ("iw*0.72", "ih*0.70"), // bottom-right
            };
            let cam_h = (out_h as f64 * 0.28).round() as u32;
            let main_h = out_h - cam_h;
            format!(
                "[0:v]split=2[game][cam];\
                 [game]scale={out_w}:{main_h}:force_original_aspect_ratio=increase,crop={out_w}:{main_h}[vgame];\
                 [cam]crop=iw*0.28:ih*0.30:{cam_x}:{cam_y},scale={out_w}:{cam_h}:force_original_aspect_ratio=increase,crop={out_w}:{cam_h}[vcam];\
                 [vcam][vgame]vstack=inputs=2[vbase]"
            )
        }
        _ => {
            // Active Speaker crop centered around speaker preset focus X
            let focus_x = CameraSmoother::preset_focus_x(spec.speaker_preset);
            let crop_x = crop_x_expr_for_focus(focus_x);
            format!(
                "[0:v]crop='min(iw,ih*{out_w}/{out_h})':'min(ih,iw*{out_h}/{out_w})':'{crop_x}':(ih-oh)/2,\
                 scale={out_w}:{out_h}:flags=lanczos[vbase]"
            )
        }
    };
    fc_parts.push(base_video);

    let mut cur_v = "vbase".to_string();
    let mut stage_idx = 0usize;
    let mut push_video_filter = |filter: String| {
        stage_idx += 1;
        let next_v = format!("v{stage_idx}");
        fc_parts.push(format!("[{cur_v}]{filter}[{next_v}]"));
        cur_v = next_v;
    };

    // Hook Banner (if configured)
    let full_hook = format!(
        "{}{}{}",
        spec.style.hook_prefix.trim(),
        if spec.style.hook_prefix.trim().is_empty() { "" } else { " " },
        spec.hook_text.trim()
    );
    let full_hook = if spec.style.hook_suffix.trim().is_empty() {
        full_hook
    } else {
        format!("{full_hook} {}", spec.style.hook_suffix.trim())
    };
    if !full_hook.trim().is_empty() {
        if let Some(dur) = hook_duration_secs(&spec.style.hook_duration, spec.duration_sec.max(3.0)) {
            let escaped = escape_drawtext(full_hook.trim());
            let font_sz = (out_h as f64 * 0.025).round() as u32;
            let y_pos = (out_h as f64 * 0.10).round() as u32;
            push_video_filter(format!(
                "drawtext=text='{escaped}':fontcolor=white:fontsize={font_sz}:\
                 box=1:boxcolor=black@0.68:boxborderw=18:x=(w-text_w)/2:y={y_pos}:\
                 enable='between(t,0,{dur:.2})'"
            ));
        }
    }

    // Watermark overlay
    if !spec.style.watermark_text.trim().is_empty() {
        let wm = escape_drawtext(spec.style.watermark_text.trim());
        let alpha = (spec.style.watermark_opacity.min(100) as f64) / 100.0;
        let font_sz = (out_h as f64 * 0.017).round() as u32;
        push_video_filter(format!(
            "drawtext=text='{wm}':fontcolor=white@{alpha:.2}:fontsize={font_sz}:x=w-tw-36:y=36"
        ));
    }

    // Credit overlay
    if !spec.style.credit_text.trim().is_empty() {
        let cr = escape_drawtext(spec.style.credit_text.trim());
        let font_sz = (out_h as f64 * 0.015).round() as u32;
        push_video_filter(format!(
            "drawtext=text='{cr}':fontcolor=white@0.75:fontsize={font_sz}:x=36:y=h-th-36"
        ));
    }

    // ASS Animated Caption Burn-in
    if spec.style.caption_preset != "none" {
        if let Some(ass_path) = spec.ass_subtitle_path {
            let escaped_ass = escape_ffmpeg_filter_path(ass_path);
            push_video_filter(format!("ass='{escaped_ass}'"));
        }
    }

    // --- 2. Audio Filtergraph (Voice Boost + BGM + Hook SFX, safe for silent videos) ---
    let mut mix_inputs: Vec<String> = Vec::new();
    if spec.has_audio {
        let voice_gain = (spec.style.voice_boost.max(50).min(200) as f64) / 100.0;
        fc_parts.push(format!("[0:a]volume={voice_gain:.2}[a_voice]"));
        mix_inputs.push("[a_voice]".into());
    }

    if let Some(bgm_idx) = bgm_input_idx {
        let bgm_gain = (spec.style.bgm_volume.min(100) as f64) / 100.0;
        let fade_clause = if spec.style.bgm_fade && spec.duration_sec > 3.0 {
            let st = (spec.duration_sec - 2.5).max(0.0);
            format!(",afade=t=out:st={st:.2}:d=2.5")
        } else {
            String::new()
        };
        fc_parts.push(format!(
            "[{bgm_idx}:a]volume={bgm_gain:.2}{fade_clause}[a_bgm]"
        ));
        mix_inputs.push("[a_bgm]".into());
    }

    if let Some(sfx_idx) = sfx_input_idx {
        let sfx_gain = (spec.style.sfx_volume.min(100) as f64) / 100.0;
        fc_parts.push(format!("[{sfx_idx}:a]volume={sfx_gain:.2}[a_sfx]"));
        mix_inputs.push("[a_sfx]".into());
    }

    let final_audio_label: Option<&str> = if mix_inputs.len() > 1 {
        fc_parts.push(format!(
            "{}amix=inputs={}:duration=first:dropout_transition=2[a_out]",
            mix_inputs.join(""),
            mix_inputs.len()
        ));
        Some("a_out")
    } else if mix_inputs.len() == 1 {
        Some(mix_inputs[0].trim_matches(|c| c == '[' || c == ']'))
    } else {
        None
    };

    args.push("-filter_complex".into());
    args.push(fc_parts.join(";"));
    args.push("-map".into());
    args.push(format!("[{cur_v}]"));
    if let Some(a_lbl) = final_audio_label {
        args.push("-map".into());
        args.push(format!("[{a_lbl}]"));
    }

    let (_, codec_args) = resolve_ffmpeg_codec(spec.encoder_id, spec.quality);
    args.extend(codec_args);
    if final_audio_label.is_some() {
        args.extend(["-c:a".into(), "aac".into(), "-b:a".into(), "192k".into()]);
    } else {
        args.push("-an".into());
    }
    args.extend([
        "-movflags".into(),
        "+faststart".into(),
        spec.output_video.to_string_lossy().into_owned(),
    ]);

    args
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn sample_style() -> StylePayload {
        StylePayload {
            ratio: "9:16".into(),
            reframe_mode: "speaker".into(),
            smoothing: 75,
            auto_split_2: true,
            facecam_corner: "bottom-right".into(),
            caption_preset: "viral_pop".into(),
            caption_font: "Plus Jakarta Sans".into(),
            caption_size: 64,
            caption_case: "caps".into(),
            one_line_strict: true,
            caption_pos_y: 76,
            sync_offset: 0.0,
            auto_emoji: true,
            highlight_keywords: true,
            hook_prefix: "🔥".into(),
            hook_suffix: String::new(),
            hook_duration: "5s".into(),
            watermark_text: "@ngobrolsantai.id".into(),
            watermark_opacity: 85,
            credit_text: "Source: Podcast Sore".into(),
            bgm_path: Some("C:\\audio\\lofi.mp3".into()),
            bgm_volume: 14,
            bgm_start: 12.0,
            bgm_fade: true,
            sfx_path: Some("C:\\audio\\whoosh.wav".into()),
            sfx_volume: 65,
            voice_boost: 125,
        }
    }

    #[test]
    fn escapes_windows_paths_cleanly_for_ffmpeg_ass_filter() {
        let p = Path::new(r"C:\Users\demo\AppData\Local\LarcClipperPro\temp\clip_1.ass");
        assert_eq!(
            escape_ffmpeg_filter_path(p),
            "C\\:/Users/demo/AppData/Local/LarcClipperPro/temp/clip_1.ass"
        );
    }

    #[test]
    fn builds_complete_filtergraph_with_ass_hook_watermark_bgm_sfx_and_nvenc() {
        let style = sample_style();
        let in_vid = PathBuf::from("C:\\temp\\input.mp4");
        let out_vid = PathBuf::from("C:\\out\\clip1.mp4");
        let ass = PathBuf::from("C:\\temp\\clip1.ass");

        let args = build_render_command_args(&ClipRenderSpec {
            input_video: &in_vid,
            output_video: &out_vid,
            start_sec: Some(12.5),
            duration_sec: 45.0,
            style: &style,
            speaker_preset: "a",
            hook_text: "Jangan pernah salah pilih partner!",
            ass_subtitle_path: Some(&ass),
            encoder_id: "nvenc",
            quality: "balanced",
            has_audio: true,
        });

        let fc_idx = args.iter().position(|a| a == "-filter_complex").unwrap();
        let fc = &args[fc_idx + 1];

        assert!(fc.contains("scale=1080:1920:flags=lanczos"));
        assert!(fc.contains("drawtext=text='🔥 Jangan pernah salah pilih partner!'"));
        assert!(fc.contains("@ngobrolsantai.id"));
        assert!(fc.contains("ass='C\\:/temp/clip1.ass'"));
        assert!(fc.contains("volume=1.25"));
        assert!(fc.contains("afade=t=out:st=42.50:d=2.5"));
        assert!(fc.contains("amix=inputs=3"));
        assert!(args.iter().any(|a| a == "h264_nvenc"));
    }

    #[test]
    fn supports_all_reframe_modes_and_aspect_ratios() {
        let in_vid = PathBuf::from("in.mp4");
        let out_vid = PathBuf::from("out.mp4");
        for mode in ["speaker", "center_blur", "center_black", "split", "pip"] {
            let mut st = sample_style();
            st.reframe_mode = mode.into();
            st.bgm_path = None;
            st.sfx_path = None;
            let args = build_render_command_args(&ClipRenderSpec {
                input_video: &in_vid,
                output_video: &out_vid,
                start_sec: None,
                duration_sec: 30.0,
                style: &st,
                speaker_preset: "a",
                hook_text: "",
                ass_subtitle_path: None,
                encoder_id: "cpu",
                quality: "fast",
                has_audio: true,
            });
            let fc_idx = args.iter().position(|a| a == "-filter_complex").unwrap();
            let fc = &args[fc_idx + 1];
            match mode {
                "center_blur" => assert!(fc.contains("boxblur=24:6")),
                "center_black" => assert!(fc.contains("pad=1080:1920")),
                "split" => assert!(fc.contains("vstack=inputs=2")),
                "pip" => assert!(fc.contains("[vcam][vgame]vstack=inputs=2")),
                _ => assert!(fc.contains("crop=")),
            }
        }
        assert_eq!(aspect_dimensions("1:1"), (1080, 1080));
        assert_eq!(aspect_dimensions("4:3"), (1440, 1080));
        assert_eq!(aspect_dimensions("16:9"), (1920, 1080));
    }

    #[test]
    fn handles_silent_video_without_referencing_missing_audio_stream() {
        let mut st = sample_style();
        st.bgm_path = None;
        st.sfx_path = None;
        let in_vid = PathBuf::from("silent.mp4");
        let out_vid = PathBuf::from("silent_out.mp4");
        let args = build_render_command_args(&ClipRenderSpec {
            input_video: &in_vid,
            output_video: &out_vid,
            start_sec: None,
            duration_sec: 15.0,
            style: &st,
            speaker_preset: "a",
            hook_text: "",
            ass_subtitle_path: None,
            encoder_id: "cpu",
            quality: "fast",
            has_audio: false,
        });
        let fc_idx = args.iter().position(|a| a == "-filter_complex").unwrap();
        let fc = &args[fc_idx + 1];
        assert!(!fc.contains("[0:a]"), "silent video must not map [0:a]");
        assert!(args.iter().any(|a| a == "-an"));
    }
}
