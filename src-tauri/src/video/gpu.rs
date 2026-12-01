use std::fs;
use std::path::Path;
use std::time::Duration;

use regex::Regex;
use tokio::process::Command;

use crate::media::binaries::{configure_hidden_command, resolve_binary};
use crate::models::{GpuDetectionReport, GpuEncoderInfo, GpuHardwareInfo};

/// Strips trademark noise (`(R)`, `(TM)`, `(C)`, `®`, `™`) and collapses whitespace
/// so Windows WMI names like `"AMD Radeon(TM) Vega 8 Graphics"` or `"Intel(R) UHD Graphics 620"`
/// match reliably (inspired by `jipraks/yt-short-clipper`).
pub fn normalize_gpu_name(name: &str) -> String {
    let re = Regex::new(r"(?i)\((?:R|TM|C)\)|[®™]").expect("valid regex");
    let cleaned = re.replace_all(name, " ");
    cleaned.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn is_virtual_display_adapter(normalized_lower: &str) -> bool {
    const VIRTUAL_KEYWORDS: &[&str] = &[
        "microsoft basic display",
        "microsoft remote display",
        "mumuplayer",
        "virtual display",
        "parsec",
        "citrix",
        "vmware",
        "virtualbox",
        "spacedesk",
        "indirect display",
        "mirage driver",
        "luminoncore",
    ];
    VIRTUAL_KEYWORDS
        .iter()
        .any(|kw| normalized_lower.contains(kw))
}

pub fn classify_gpu_controller(raw_name: &str) -> Option<GpuHardwareInfo> {
    let trimmed = raw_name.trim();
    if trimmed.is_empty() {
        return None;
    }
    let norm = normalize_gpu_name(trimmed).to_lowercase();
    if is_virtual_display_adapter(&norm) {
        return None;
    }

    let gpu_type = if ["nvidia", "geforce", "quadro", "rtx", "gtx", "tesla"]
        .iter()
        .any(|k| norm.contains(k))
    {
        "nvidia"
    } else if ["amd", "radeon"].iter().any(|k| norm.contains(k)) {
        "amd"
    } else if [
        "intel hd",
        "intel uhd",
        "intel graphics",
        "intel corporation",
        "iris",
        "intel arc",
        "arc a",
        "arc b",
    ]
    .iter()
    .any(|k| norm.contains(k))
    {
        "intel"
    } else if norm.contains("apple") || norm.starts_with("m1") || norm.starts_with("m2") || norm.starts_with("m3") || norm.starts_with("m4") {
        "apple"
    } else {
        return None;
    };

    Some(GpuHardwareInfo {
        gpu_type: gpu_type.into(),
        name: trimmed.to_string(),
        available: true,
    })
}

async fn run_cmd_with_timeout(program: &str, args: &[&str], timeout_secs: u64) -> Option<(bool, String, String)> {
    let mut cmd = Command::new(program);
    cmd.args(args);
    configure_hidden_command(&mut cmd);

    let fut = cmd.output();
    match tokio::time::timeout(Duration::from_secs(timeout_secs), fut).await {
        Ok(Ok(out)) => Some((
            out.status.success(),
            String::from_utf8_lossy(&out.stdout).into_owned(),
            String::from_utf8_lossy(&out.stderr).into_owned(),
        )),
        _ => None,
    }
}

/// Detects all real physical GPUs on the machine in priority order (NVIDIA → Apple → AMD → Intel),
/// independently of whether FFmpeg is installed yet.
pub async fn detect_gpu_hardware_list() -> Vec<GpuHardwareInfo> {
    let mut raw_names: Vec<String> = Vec::new();

    // 1. Authoritative NVIDIA probe via nvidia-smi (fast, works across Windows & Linux)
    if let Some((true, stdout, _)) = run_cmd_with_timeout(
        "nvidia-smi",
        &["--query-gpu=name", "--format=csv,noheader"],
        5,
    )
    .await
    {
        for line in stdout.lines() {
            let trimmed = line.trim();
            if !trimmed.is_empty() {
                raw_names.push(trimmed.to_string());
            }
        }
    }

    // 2. OS video controller query
    #[cfg(windows)]
    {
        if let Some((true, stdout, _)) = run_cmd_with_timeout(
            "powershell",
            &[
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
            ],
            10,
        )
        .await
        {
            for line in stdout.lines() {
                let trimmed = line.trim();
                if !trimmed.is_empty() {
                    raw_names.push(trimmed.to_string());
                }
            }
        }
    }

    #[cfg(target_os = "macos")]
    {
        if let Some((true, stdout, _)) =
            run_cmd_with_timeout("system_profiler", &["SPDisplaysDataType"], 10).await
        {
            for line in stdout.lines() {
                let l = line.trim();
                if l.contains("Chipset Model") || l.starts_with("Chip:") {
                    if let Some((_, val)) = l.split_once(':') {
                        let name = val.trim();
                        if !name.is_empty() {
                            raw_names.push(name.to_string());
                        }
                    }
                }
            }
        }
    }

    #[cfg(target_os = "linux")]
    {
        if let Some((true, stdout, _)) = run_cmd_with_timeout("lspci", &[], 5).await {
            for line in stdout.lines() {
                if line.contains("VGA") || line.contains("3D controller") {
                    if let Some((_, val)) = line.rsplit_once(':') {
                        let name = val.trim();
                        if !name.is_empty() {
                            raw_names.push(name.to_string());
                        }
                    }
                }
            }
        }
    }

    let mut found: Vec<GpuHardwareInfo> = Vec::new();
    for raw in raw_names {
        if let Some(gpu) = classify_gpu_controller(&raw) {
            if !found.iter().any(|existing| existing.gpu_type == gpu.gpu_type) {
                found.push(gpu);
            }
        }
    }

    // Sort in encoding priority order: NVIDIA -> Apple -> AMD -> Intel
    let rank = |t: &str| match t {
        "nvidia" => 0,
        "apple" => 1,
        "amd" => 2,
        "intel" => 3,
        _ => 4,
    };
    found.sort_by_key(|g| rank(&g.gpu_type));
    found
}

/// Runs a real 1-frame 320×240 `yuv420p` hardware encode into a temporary `.mp4` file
/// (320×240 clears AMD AMF / Intel QSV / NVENC minimum dimension requirements and verifies
/// the driver can genuinely initialize encoding at runtime).
async fn probe_ffmpeg_encoder(ffmpeg_path: &Path, codec: &str) -> (bool, Option<String>) {
    let temp_mp4 = std::env::temp_dir().join(format!(
        "larc_gpu_probe_{}_{}.mp4",
        codec,
        uuid::Uuid::new_v4()
    ));

    let mut cmd = Command::new(ffmpeg_path);
    cmd.args([
        "-y",
        "-hide_banner",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=320x240:d=0.04",
        "-frames:v",
        "1",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        codec,
    ])
    .arg(&temp_mp4);
    configure_hidden_command(&mut cmd);

    let outcome = match tokio::time::timeout(Duration::from_secs(18), cmd.output()).await {
        Ok(Ok(out)) if out.status.success() => (true, None),
        Ok(Ok(out)) => {
            let stderr = String::from_utf8_lossy(&out.stderr);
            let lines: Vec<&str> = stderr
                .lines()
                .map(str::trim)
                .filter(|l| !l.is_empty())
                .collect();
            let snippet = if lines.is_empty() {
                format!("exit code {:?}", out.status.code())
            } else {
                let start = lines.len().saturating_sub(2);
                lines[start..].join(" | ")
            };
            (false, Some(snippet.chars().take(200).collect()))
        }
        Ok(Err(e)) => (false, Some(e.to_string())),
        Err(_) => (false, Some("Encoder probe timed out (18s)".into())),
    };

    let _ = fs::remove_file(&temp_mp4);
    outcome
}

fn gpu_type_for_encoder_id(enc_id: &str) -> &'static str {
    match enc_id {
        "nvenc" => "nvidia",
        "amf" => "amd",
        "qsv" => "intel",
        "videotoolbox" => "apple",
        _ => "none",
    }
}

/// Full GPU hardware + FFmpeg hardware encoder detection report (matches & extends `jipraks/yt-short-clipper`).
pub async fn detect_gpu_report() -> GpuDetectionReport {
    let all_gpus = detect_gpu_hardware_list().await;
    let primary_gpu = all_gpus.first().cloned().unwrap_or(GpuHardwareInfo {
        gpu_type: "none".into(),
        name: "No GPU detected".into(),
        available: false,
    });

    let candidates: Vec<(&str, &str, &str)> = if cfg!(target_os = "macos") {
        vec![("videotoolbox", "h264_videotoolbox", "Apple VideoToolbox")]
    } else {
        vec![
            ("nvenc", "h264_nvenc", "NVIDIA NVENC"),
            ("amf", "h264_amf", "AMD AMF"),
            ("qsv", "h264_qsv", "Intel QuickSync"),
        ]
    };

    let Some(ffmpeg_path) = resolve_binary("ffmpeg") else {
        let mut encoders: Vec<GpuEncoderInfo> = candidates
            .iter()
            .map(|(id, codec, label)| {
                let hw_name = all_gpus
                    .iter()
                    .find(|g| g.gpu_type == gpu_type_for_encoder_id(id))
                    .map(|g| g.name.as_str());
                let detail = match hw_name {
                    Some(hw) => format!("{hw} detected — download FFmpeg in Dependencies to enable."),
                    None => "FFmpeg not installed yet.".into(),
                };
                GpuEncoderInfo {
                    id: (*id).into(),
                    ffmpeg_codec: (*codec).into(),
                    name: (*label).into(),
                    detected: false,
                    detail,
                }
            })
            .collect();
        encoders.push(GpuEncoderInfo {
            id: "cpu".into(),
            ffmpeg_codec: "libx264".into(),
            name: "CPU (libx264)".into(),
            detected: false,
            detail: "Download FFmpeg in Dependencies to enable rendering.".into(),
        });

        let reason = if primary_gpu.available {
            format!(
                "GPU detected ({}) — download FFmpeg in Dependencies to verify hardware encoding.",
                primary_gpu.name
            )
        } else {
            "FFmpeg is not installed yet. Download FFmpeg in Dependencies.".into()
        };

        return GpuDetectionReport {
            primary_gpu,
            all_gpus,
            recommended_encoder_id: "cpu".into(),
            recommended_codec: "libx264".into(),
            recommended_label: "CPU (libx264)".into(),
            hardware_ready: false,
            ffmpeg_installed: false,
            reason,
            encoders,
        };
    };

    let mut enc_cmd = Command::new(&ffmpeg_path);
    enc_cmd.args(["-hide_banner", "-encoders"]);
    configure_hidden_command(&mut enc_cmd);
    let encoders_stdout = tokio::time::timeout(Duration::from_secs(10), enc_cmd.output())
        .await
        .ok()
        .and_then(|r| r.ok())
        .map(|o| {
            format!(
                "{}\n{}",
                String::from_utf8_lossy(&o.stdout),
                String::from_utf8_lossy(&o.stderr)
            )
        })
        .unwrap_or_default();

    let mut encoders = Vec::with_capacity(candidates.len() + 1);
    let mut best_hw: Option<(&str, &str, &str, String)> = None;
    let mut first_probe_failure: Option<String> = None;

    for (id, codec, label) in candidates {
        let hw_match = all_gpus
            .iter()
            .find(|g| g.gpu_type == gpu_type_for_encoder_id(id));

        if !encoders_stdout.contains(codec) {
            encoders.push(GpuEncoderInfo {
                id: id.into(),
                ffmpeg_codec: codec.into(),
                name: label.into(),
                detected: false,
                detail: format!("{codec} is not compiled into this FFmpeg build."),
            });
            continue;
        }

        // Skip probing encoders whose hardware vendor isn't present when hardware detection found GPUs
        if !all_gpus.is_empty() && hw_match.is_none() {
            encoders.push(GpuEncoderInfo {
                id: id.into(),
                ffmpeg_codec: codec.into(),
                name: label.into(),
                detected: false,
                detail: format!("No matching {label} GPU detected on this PC."),
            });
            continue;
        }

        let (ok, err_snippet) = probe_ffmpeg_encoder(&ffmpeg_path, codec).await;
        let hw_label = hw_match
            .map(|g| g.name.clone())
            .unwrap_or_else(|| label.to_string());

        if ok {
            if best_hw.is_none() {
                best_hw = Some((id, codec, label, hw_label.clone()));
            }
            encoders.push(GpuEncoderInfo {
                id: id.into(),
                ffmpeg_codec: codec.into(),
                name: label.into(),
                detected: true,
                detail: format!("Using {hw_label} ({codec}) — verified ready."),
            });
        } else {
            let err_msg = err_snippet.unwrap_or_else(|| "Driver probe failed".into());
            if hw_match.is_some() && first_probe_failure.is_none() {
                first_probe_failure = Some(format!(
                    "GPU detected ({hw_label}) but {codec} runtime probe failed: {err_msg}"
                ));
            }
            encoders.push(GpuEncoderInfo {
                id: id.into(),
                ffmpeg_codec: codec.into(),
                name: label.into(),
                detected: false,
                detail: format!("Probe failed: {err_msg}"),
            });
        }
    }

    encoders.push(GpuEncoderInfo {
        id: "cpu".into(),
        ffmpeg_codec: "libx264".into(),
        name: "CPU (libx264)".into(),
        detected: true,
        detail: "Universal software encoder — always ready.".into(),
    });

    if let Some((enc_id, codec, label, hw_name)) = best_hw {
        GpuDetectionReport {
            primary_gpu,
            all_gpus,
            recommended_encoder_id: enc_id.into(),
            recommended_codec: codec.into(),
            recommended_label: label.into(),
            hardware_ready: true,
            ffmpeg_installed: true,
            reason: format!("Using {hw_name} ({codec})"),
            encoders,
        }
    } else {
        let reason = first_probe_failure.unwrap_or_else(|| {
            if primary_gpu.available {
                format!(
                    "GPU detected ({}) but no compatible hardware encoder passed probe — using CPU (libx264).",
                    primary_gpu.name
                )
            } else {
                "No supported GPU detected — using CPU (libx264).".into()
            }
        });
        GpuDetectionReport {
            primary_gpu,
            all_gpus,
            recommended_encoder_id: "cpu".into(),
            recommended_codec: "libx264".into(),
            recommended_label: "CPU (libx264)".into(),
            hardware_ready: false,
            ffmpeg_installed: true,
            reason,
            encoders,
        }
    }
}

/// Returns the per-encoder list (backed by full hardware + 320×240 FFmpeg probe).
pub async fn detect_gpu_encoders() -> Vec<GpuEncoderInfo> {
    detect_gpu_report().await.encoders
}

/// Maps UI encoder ID (`auto`, `nvenc`, `amf`, `qsv`, `videotoolbox`, `cpu`) into
/// concrete FFmpeg codec + tuned quality arguments.
pub fn resolve_ffmpeg_codec(encoder_id: &str, quality: &str) -> (&'static str, Vec<String>) {
    let is_fast = quality == "fast" || quality == "720p";
    let is_high = quality == "high" || quality == "ultra" || quality == "4k";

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
                    if is_fast { "veryfast" } else { "faster" }.into(),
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
    fn normalizes_trademark_gpu_names_and_filters_virtual_adapters() {
        assert_eq!(
            normalize_gpu_name("AMD Radeon(TM) Vega 8 Graphics"),
            "AMD Radeon Vega 8 Graphics"
        );
        assert_eq!(
            normalize_gpu_name("Intel(R) UHD Graphics 620"),
            "Intel UHD Graphics 620"
        );

        assert!(classify_gpu_controller("MuMuPlayer Virtual Display Adapter").is_none());
        assert!(classify_gpu_controller("Microsoft Basic Display Adapter").is_none());

        let nv = classify_gpu_controller("NVIDIA GeForce GTX 1050").unwrap();
        assert_eq!(nv.gpu_type, "nvidia");

        let amd = classify_gpu_controller("AMD Radeon(TM) Vega 8 Graphics").unwrap();
        assert_eq!(amd.gpu_type, "amd");

        let intel = classify_gpu_controller("Intel(R) HD Graphics 520").unwrap();
        assert_eq!(intel.gpu_type, "intel");
    }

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
