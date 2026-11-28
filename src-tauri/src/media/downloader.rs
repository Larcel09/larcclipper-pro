use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

use futures_util::StreamExt;
use reqwest::Client;
use serde_json::Value;

use crate::error::{StudioError, StudioResult};
use crate::media::binaries::{exe_filename, portable_binaries_dir};

const USER_AGENT: &str = "LarcClipperPro/1.0 (https://github.com/larcclipper)";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DownloadKind {
    DirectBinary { target_filename: String },
    ZipExtract { wanted_files: Vec<String>, include_dlls: bool },
}

#[derive(Debug, Clone)]
pub struct DependencySpec {
    pub name: String,
    pub url: String,
    pub kind: DownloadKind,
}

fn build_client() -> StudioResult<Client> {
    Ok(Client::builder()
        .user_agent(USER_AGENT)
        .connect_timeout(Duration::from_secs(20))
        .timeout(Duration::from_secs(600))
        .build()?)
}

/// Resolves the official upstream download URL & extraction rules for each core dependency
/// so the main desktop binary remains a lightweight portable `.exe` with zero bundled binaries.
pub async fn resolve_dependency_spec(name: &str) -> StudioResult<DependencySpec> {
    match name {
        "yt-dlp" => {
            let (url, fname) = if cfg!(windows) {
                (
                    "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe",
                    "yt-dlp.exe",
                )
            } else if cfg!(target_os = "macos") {
                (
                    "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_macos",
                    "yt-dlp",
                )
            } else {
                (
                    "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp",
                    "yt-dlp",
                )
            };
            Ok(DependencySpec {
                name: "yt-dlp".into(),
                url: url.into(),
                kind: DownloadKind::DirectBinary {
                    target_filename: fname.into(),
                },
            })
        }
        "ffmpeg" | "ffprobe" => {
            if cfg!(windows) {
                Ok(DependencySpec {
                    name: "ffmpeg".into(),
                    url: "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip".into(),
                    kind: DownloadKind::ZipExtract {
                        wanted_files: vec!["ffmpeg.exe".into(), "ffprobe.exe".into()],
                        include_dlls: false,
                    },
                })
            } else {
                Err(StudioError::Validation(
                    "Automatic FFmpeg ZIP installer currently targets Windows x64; install ffmpeg via Homebrew or system package manager on macOS/Linux.".into(),
                ))
            }
        }
        "deno" => {
            let url = if cfg!(windows) {
                "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"
            } else if cfg!(target_os = "macos") {
                "https://github.com/denoland/deno/releases/latest/download/deno-aarch64-apple-darwin.zip"
            } else {
                "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-unknown-linux-gnu.zip"
            };
            Ok(DependencySpec {
                name: "deno".into(),
                url: url.into(),
                kind: DownloadKind::ZipExtract {
                    wanted_files: vec![exe_filename("deno")],
                    include_dlls: false,
                },
            })
        }
        "whisper-cli" => {
            if !cfg!(windows) {
                return Err(StudioError::Validation(
                    "Automatic whisper-cli download currently targets Windows x64.".into(),
                ));
            }
            let client = build_client()?;
            let resp = client
                .get("https://api.github.com/repos/ggml-org/whisper.cpp/releases/latest")
                .send()
                .await?;
            if !resp.status().is_success() {
                return Err(StudioError::Process(format!(
                    "Failed to query whisper.cpp releases (HTTP {})",
                    resp.status()
                )));
            }
            let release: Value = resp.json().await?;
            let asset_url = release
                .get("assets")
                .and_then(|a| a.as_array())
                .and_then(|arr| {
                    arr.iter().find_map(|item| {
                        let name = item.get("name")?.as_str()?;
                        if name.to_lowercase().contains("whisper-bin-x64")
                            && name.to_lowercase().ends_with(".zip")
                        {
                            item.get("browser_download_url")?.as_str().map(String::from)
                        } else {
                            None
                        }
                    })
                })
                .ok_or_else(|| {
                    StudioError::Process("Could not find whisper-bin-x64.zip asset in latest whisper.cpp release.".into())
                })?;

            Ok(DependencySpec {
                name: "whisper-cli".into(),
                url: asset_url,
                kind: DownloadKind::ZipExtract {
                    wanted_files: vec!["whisper-cli.exe".into(), "main.exe".into()],
                    include_dlls: true,
                },
            })
        }
        other => Err(StudioError::Validation(format!(
            "Unknown managed dependency: {other}"
        ))),
    }
}

/// Extracts only the target executables (and optional runtime `.dll`s) from a downloaded archive
/// flat into `dest_dir`, ignoring nested folder prefixes inside the ZIP.
pub fn extract_binaries_from_zip(
    zip_path: &Path,
    dest_dir: &Path,
    wanted_files: &[String],
    include_dlls: bool,
) -> StudioResult<Vec<PathBuf>> {
    fs::create_dir_all(dest_dir)?;
    let reader = File::open(zip_path)?;
    let mut archive = zip::ZipArchive::new(reader)
        .map_err(|e| StudioError::Process(format!("Failed to open downloaded ZIP: {e}")))?;

    let wanted_lower: Vec<String> = wanted_files.iter().map(|s| s.to_lowercase()).collect();
    let mut extracted = Vec::new();

    for i in 0..archive.len() {
        let mut entry = archive
            .by_index(i)
            .map_err(|e| StudioError::Process(format!("ZIP entry error: {e}")))?;
        if entry.is_dir() {
            continue;
        }
        let Some(base_name) = Path::new(entry.name()).file_name().and_then(|s| s.to_str()) else {
            continue;
        };
        let lower = base_name.to_lowercase();
        let is_wanted = wanted_lower.iter().any(|w| w == &lower);
        let is_dll = include_dlls && lower.ends_with(".dll");
        if !is_wanted && !is_dll {
            continue;
        }

        // Normalize legacy whisper.cpp `main.exe` to `whisper-cli.exe` if needed
        let final_name = if lower == "main.exe" && wanted_lower.contains(&"whisper-cli.exe".into())
        {
            "whisper-cli.exe"
        } else {
            base_name
        };

        let target = dest_dir.join(final_name);
        let temp_part = dest_dir.join(format!("{final_name}.part"));
        {
            let mut out = File::create(&temp_part)?;
            io::copy(&mut entry, &mut out)?;
            out.flush()?;
        }
        if target.exists() {
            let _ = fs::remove_file(&target);
        }
        fs::rename(&temp_part, &target)?;

        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if let Ok(meta) = fs::metadata(&target) {
                let mut perms = meta.permissions();
                perms.set_mode(0o755);
                let _ = fs::set_permissions(&target, perms);
            }
        }

        extracted.push(target);
    }

    if extracted.is_empty() {
        return Err(StudioError::Process(format!(
            "Downloaded archive did not contain expected files ({})",
            wanted_files.join(", ")
        )));
    }
    Ok(extracted)
}

/// Streams a dependency from its official upstream release into the portable `binaries/` directory
/// with real-time progress callbacks (`0..=100%`). Safe for both initial install and in-place updates.
pub async fn download_or_update_dependency<F>(
    name: &str,
    mut on_progress: F,
) -> StudioResult<PathBuf>
where
    F: FnMut(&str, u8, &str),
{
    on_progress("downloading", 2, &format!("Resolving latest release for {name}..."));
    let spec = resolve_dependency_spec(name).await?;
    let bin_dir = portable_binaries_dir();
    fs::create_dir_all(&bin_dir)?;

    let client = build_client()?;
    let resp = client.get(&spec.url).send().await?;
    if !resp.status().is_success() {
        return Err(StudioError::Process(format!(
            "Download failed for {name}: HTTP {}",
            resp.status()
        )));
    }

    let total_bytes = resp.content_length();
    let download_tmp = bin_dir.join(format!(".{}_{}.download", spec.name, uuid::Uuid::new_v4()));

    {
        let mut file = File::create(&download_tmp)?;
        let mut stream = resp.bytes_stream();
        let mut downloaded: u64 = 0;
        let mut last_pct: u8 = 0;

        while let Some(chunk) = stream.next().await {
            let bytes = chunk?;
            file.write_all(&bytes)?;
            downloaded += bytes.len() as u64;

            let pct = match total_bytes {
                Some(total) if total > 0 => {
                    let max_dl = match spec.kind {
                        DownloadKind::DirectBinary { .. } => 96.0,
                        DownloadKind::ZipExtract { .. } => 82.0,
                    };
                    ((downloaded as f64 / total as f64) * max_dl)
                        .clamp(3.0, max_dl)
                        .round() as u8
                }
                _ => ((downloaded / (512 * 1024)).min(75) as u8).max(5),
            };
            if pct > last_pct {
                last_pct = pct;
                let mb = downloaded as f64 / (1024.0 * 1024.0);
                let msg = match total_bytes {
                    Some(t) if t > 0 => format!(
                        "Downloading {name}... {:.1} / {:.1} MB",
                        mb,
                        t as f64 / (1024.0 * 1024.0)
                    ),
                    _ => format!("Downloading {name}... {:.1} MB", mb),
                };
                on_progress("downloading", pct, &msg);
            }
        }
        file.flush()?;
    }

    let result_path = match spec.kind {
        DownloadKind::DirectBinary { target_filename } => {
            let final_path = bin_dir.join(&target_filename);
            if final_path.exists() {
                let _ = fs::remove_file(&final_path);
            }
            fs::rename(&download_tmp, &final_path)?;

            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                if let Ok(meta) = fs::metadata(&final_path) {
                    let mut perms = meta.permissions();
                    perms.set_mode(0o755);
                    let _ = fs::set_permissions(&final_path, perms);
                }
            }
            final_path
        }
        DownloadKind::ZipExtract {
            wanted_files,
            include_dlls,
        } => {
            on_progress("extracting", 88, &format!("Extracting {name} binaries..."));
            let extracted =
                extract_binaries_from_zip(&download_tmp, &bin_dir, &wanted_files, include_dlls);
            let _ = fs::remove_file(&download_tmp);
            let files = extracted?;
            files
                .into_iter()
                .next()
                .ok_or_else(|| StudioError::Process(format!("No binary extracted for {name}")))?
        }
    };

    on_progress("done", 100, &format!("{name} installed in portable binaries/."));
    Ok(result_path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use zip::write::SimpleFileOptions;
    use zip::ZipWriter;

    #[test]
    fn extracts_nested_ffmpeg_and_ffprobe_flat_into_portable_dir() {
        let root = std::env::temp_dir().join(format!("larc_dl_test_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&root).unwrap();
        let archive_path = root.join("ffmpeg.zip");
        let dest_dir = root.join("binaries");

        {
            let f = File::create(&archive_path).unwrap();
            let mut zw = ZipWriter::new(f);
            let opt = SimpleFileOptions::default();
            zw.start_file("ffmpeg-master-win64/bin/ffmpeg.exe", opt).unwrap();
            zw.write_all(b"MZ-ffmpeg").unwrap();
            zw.start_file("ffmpeg-master-win64/bin/ffprobe.exe", opt).unwrap();
            zw.write_all(b"MZ-ffprobe").unwrap();
            zw.start_file("ffmpeg-master-win64/bin/ffplay.exe", opt).unwrap();
            zw.write_all(b"MZ-skip-me").unwrap();
            zw.finish().unwrap();
        }

        let extracted = extract_binaries_from_zip(
            &archive_path,
            &dest_dir,
            &["ffmpeg.exe".into(), "ffprobe.exe".into()],
            false,
        )
        .unwrap();

        assert_eq!(extracted.len(), 2);
        assert!(dest_dir.join("ffmpeg.exe").is_file());
        assert!(dest_dir.join("ffprobe.exe").is_file());
        assert!(!dest_dir.join("ffplay.exe").exists(), "unwanted binaries must be skipped");

        let _ = fs::remove_dir_all(&root);
    }

    #[tokio::test]
    async fn resolves_official_specs_for_ytdlp_ffmpeg_and_deno() {
        let ytdlp = resolve_dependency_spec("yt-dlp").await.unwrap();
        assert!(ytdlp.url.contains("github.com/yt-dlp/yt-dlp"));

        let deno = resolve_dependency_spec("deno").await.unwrap();
        assert!(deno.url.contains("github.com/denoland/deno"));

        #[cfg(windows)]
        {
            let ff = resolve_dependency_spec("ffmpeg").await.unwrap();
            assert!(ff.url.contains("FFmpeg-Builds"));
        }
    }
}
