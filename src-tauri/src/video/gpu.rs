use tokio::process::Command;

use crate::media::binaries::{configure_hidden_command, resolve_binary};
use crate::models::GpuEncoderInfo;

/// Probes FFmpeg + hardware GPU encoders (`h264_nvenc`, `h264_amf`, `h264_qsv`, `h264_videotoolbox`)
/// using a tiny synthetic 0.1s `lavfi` test encode so driver readiness is genuinely verified.
/// Always gracefully falls back to `libx264` CPU without panicking even if FFmpeg is missing.
pub async fn detect_gpu_encoders() -> Vec<GpuEncoderInfo> {
    let Some(ffmpeg_path) = resolve_binary("ffmpeg") else {
        return vec![
            GpuEncoderInfo {
                id: "nvenc".into(),
                ffmpeg_codec: "h264_nvenc".into(),
                name: "NVIDIA NVENC".into(),
                detected: false,
                detail: "FFmpeg not installed yet. Download it in Settings → Dependencies.".into(),
            },
            GpuEncoderInfo {
                id: "amf".into(),
                ffmpeg_codec: "h264_amf".into(),
                name: "AMD AMF".into(),
                detected: false,
                detail: "FFmpeg not installed yet.".into(),
            },
            GpuEncoderInfo {
                id: "qsv".into(),
                ffmpeg_codec: "h264_qsv".into(),
                name: "Intel QuickSync".into(),
                detected: false,
                detail: "FFmpeg not installed yet.".into(),
            },
            GpuEncoderInfo {
                id: "cpu".into(),
                ffmpeg_codec: "libx264".into(),
                name: "CPU (libx264)".into(),
                detected: false,
                detail: "Install FFmpeg to enable local rendering.".into(),
            },
        ];
    };

    let mut enc_cmd = Command::new(&ffmpeg_path);
    enc_cmd.args(["-hide_banner", "-encoders"]);
    configure_hidden_command(&mut enc_cmd);
    let encoders_stdout = enc_cmd
        .output()
        .await
        .ok()
        .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
        .unwrap_or_default();

    let candidates: Vec<(&str, &str, &str)> = if cfg!(target_os = "macos") {
        vec![("videotoolbox", "h264_videotoolbox", "Apple VideoToolbox")]
    } else {
        vec![
            ("nvenc", "h264_nvenc", "NVIDIA NVENC"),
            ("amf", "h264_amf", "AMD AMF"),
            ("qsv", "h264_qsv", "Intel QuickSync"),
        ]
    };

    let mut results = Vec::with_capacity(candidates.len() + 1);
    for (id, codec, label) in candidates {
        if !encoders_stdout.contains(codec) {
            results.push(GpuEncoderInfo {
                id: id.into(),
                ffmpeg_codec: codec.into(),
                name: label.into(),
                detected: false,
                detail: format!("{codec} is not available in this FFmpeg build."),
            });
            continue;
        }

        let mut test_cmd = Command::new(&ffmpeg_path);
        test_cmd.args([
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=256x256:d=0.1",
            "-frames:v",
            "2",
            "-c:v",
            codec,
            "-f",
            "null",
            "-",
        ]);
        configure_hidden_command(&mut test_cmd);
        let ok = matches!(test_cmd.output().await, Ok(o) if o.status.success());

        results.push(GpuEncoderInfo {
            id: id.into(),
            ffmpeg_codec: codec.into(),
            name: label.into(),
            detected: ok,
            detail: if ok {
                format!("{label} hardware encoder verified & ready.")
            } else {
                format!("{label} hardware not detected or driver unsupported.")
            },
        });
    }

    results.push(GpuEncoderInfo {
        id: "cpu".into(),
        ffmpeg_codec: "libx264".into(),
        name: "CPU (libx264)".into(),
        detected: true,
        detail: "Universal software fallback — always ready.".into(),
    });

    results
}

/// Maps UI encoder ID (`auto`, `nvenc`, `amf`, `qsv`, `videotoolbox`, `cpu`) into
/// concrete FFmpeg codec + tuned quality arguments.
pub fn resolve_ffmpeg_codec(encoder_id: &str, quality: &str) -> (&'static str, Vec<String>) {
    let is_fast = quality == "fast" || quality == "720p";
    let is_high = quality == "high" || quality == "ultra";

    match encoder_id {
        "nvenc" => {
            let cq = if is_high { "19" } else if is_fast { "25" } else { "22" };
            let preset = if is_high { "p5" } else if is_fast { "p2" } else { "p4" };
            (
                "h264_nvenc",
                vec![
                    "-c:v".into(),
                    "h264_nvenc".into(),
                    "-preset".into(),
                    preset.into(),
                    "-rc".into(),
                    "vbr".into(),
                    "-cq".into(),
                    cq.into(),
                    "-pix_fmt".into(),
                    "yuv420p".into(),
                ],
            )
        }
        "amf" => {
            let qp = if is_high { "19" } else if is_fast { "25" } else { "22" };
            (
                "h264_amf",
                vec![
                    "-c:v".into(),
                    "h264_amf".into(),
                    "-quality".into(),
                    if is_fast { "speed" } else { "balanced" }.into(),
                    "-rc".into(),
                    "cqp".into(),
                    "-qp_i".into(),
                    qp.into(),
                    "-qp_p".into(),
                    qp.into(),
                    "-pix_fmt".into(),
                    "yuv420p".into(),
                ],
            )
        }
        "qsv" => {
            let gq = if is_high { "20" } else if is_fast { "26" } else { "23" };
            (
                "h264_qsv",
                vec![
                    "-c:v".into(),
                    "h264_qsv".into(),
                    "-preset".into(),
                    if is_fast { "veryfast" } else { "medium" }.into(),
                    "-global_quality".into(),
                    gq.into(),
                    "-pix_fmt".into(),
                    "yuv420p".into(),
                ],
            )
        }
        "videotoolbox" => (
            "h264_videotoolbox",
            vec![
                "-c:v".into(),
                "h264_videotoolbox".into(),
                "-q:v".into(),
                if is_high { "72" } else { "62" }.into(),
                "-pix_fmt".into(),
                "yuv420p".into(),
            ],
        ),
        _ => {
            let crf = if is_high { "18" } else if is_fast { "24" } else { "21" };
            let preset = if is_high { "slow" } else if is_fast { "veryfast" } else { "medium" };
            (
                "libx264",
                vec![
                    "-c:v".into(),
                    "libx264".into(),
                    "-preset".into(),
                    preset.into(),
                    "-crf".into(),
                    crf.into(),
                    "-pix_fmt".into(),
                    "yuv420p".into(),
                ],
            )
        }
    }
}

/// Picks the best available encoder when the user selected `"auto"`.
pub fn pick_best_encoder(requested: &str, detected: &[GpuEncoderInfo]) -> String {
    if requested != "auto" {
        if detected.iter().any(|e| e.id == requested && e.detected) {
            return requested.to_string();
        }
        return "cpu".to_string();
    }
    for pref in ["nvenc", "videotoolbox", "amf", "qsv", "cpu"] {
        if detected.iter().any(|e| e.id == pref && e.detected) {
            return pref.to_string();
        }
    }
    "cpu".to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resolves_codecs_and_falls_back_to_cpu_when_gpu_unavailable() {
        let (codec, args) = resolve_ffmpeg_codec("nvenc", "balanced");
        assert_eq!(codec, "h264_nvenc");
        assert!(args.iter().any(|a| a == "-cq"));

        let (cpu_codec, cpu_args) = resolve_ffmpeg_codec("cpu", "high");
        assert_eq!(cpu_codec, "libx264");
        assert!(cpu_args.iter().any(|a| a == "18"));

        let mock_list = vec![
            GpuEncoderInfo {
                id: "nvenc".into(),
                ffmpeg_codec: "h264_nvenc".into(),
                name: "NVENC".into(),
                detected: false,
                detail: String::new(),
            },
            GpuEncoderInfo {
                id: "cpu".into(),
                ffmpeg_codec: "libx264".into(),
                name: "CPU".into(),
                detected: true,
                detail: String::new(),
            },
        ];
        assert_eq!(pick_best_encoder("auto", &mock_list), "cpu");
        assert_eq!(pick_best_encoder("nvenc", &mock_list), "cpu");
    }
}
