use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::ffi::OsStr;
use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

#[cfg(not(test))]
use futures_util::StreamExt;
#[cfg(not(test))]
use std::io::Write;
#[cfg(not(test))]
use tauri::{AppHandle, Emitter};

pub const DEFAULT_GITHUB_REPO: &str = "Larcel09/larcclipper-pro";
pub const DEFAULT_LATEST_API_URL: &str =
    "https://api.github.com/repos/Larcel09/larcclipper-pro/releases/latest";
const TRUSTED_RELEASE_URL_PREFIX: &str = "https://github.com/Larcel09/larcclipper-pro/";

static CANCEL_DOWNLOAD: AtomicBool = AtomicBool::new(false);

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateCheckResult {
    pub current_version: String,
    pub latest_version: String,
    pub update_available: bool,
    pub release_name: String,
    pub release_notes: String,
    pub release_url: String,
    pub published_at: String,
    pub asset_name: String,
    pub asset_download_url: String,
    pub sha256_url: String,
    pub asset_size_bytes: u64,
    pub can_self_replace: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateDownloadRequest {
    pub latest_version: String,
    pub asset_name: String,
    pub asset_download_url: String,
    pub sha256_url: String,
    pub release_url: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateProgressEvent {
    pub stage: String,
    pub percent: u8,
    pub downloaded_bytes: u64,
    pub total_bytes: u64,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateApplyResult {
    pub mode: String,
    pub saved_path: Option<String>,
    pub release_url: String,
}

fn deserialize_null_default<'de, D, T>(deserializer: D) -> Result<T, D::Error>
where
    T: Default + Deserialize<'de>,
    D: serde::Deserializer<'de>,
{
    let opt = Option::deserialize(deserializer)?;
    Ok(opt.unwrap_or_default())
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
struct GitHubAsset {
    #[serde(deserialize_with = "deserialize_null_default")]
    name: String,
    #[serde(deserialize_with = "deserialize_null_default")]
    browser_download_url: String,
    #[serde(deserialize_with = "deserialize_null_default")]
    size: u64,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
struct GitHubRelease {
    #[serde(deserialize_with = "deserialize_null_default")]
    tag_name: String,
    #[serde(deserialize_with = "deserialize_null_default")]
    name: String,
    #[serde(deserialize_with = "deserialize_null_default")]
    body: String,
    #[serde(deserialize_with = "deserialize_null_default")]
    html_url: String,
    #[serde(deserialize_with = "deserialize_null_default")]
    published_at: String,
    #[serde(deserialize_with = "deserialize_null_default")]
    draft: bool,
    #[serde(deserialize_with = "deserialize_null_default")]
    prerelease: bool,
    #[serde(deserialize_with = "deserialize_null_default")]
    assets: Vec<GitHubAsset>,
}

fn parse_u64_digits(part: &str) -> Option<u64> {
    if part.is_empty() || !part.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    part.parse::<u64>().ok()
}

/// Parse a stable `major.minor.patch` tag (with optional leading `v`/`V`), rejecting prerelease/build tags.
pub fn parse_semver_tuple(raw: &str) -> Option<(u64, u64, u64)> {
    let trimmed = raw.trim();
    let no_v = trimmed
        .strip_prefix('v')
        .or_else(|| trimmed.strip_prefix('V'))
        .unwrap_or(trimmed);
    if no_v.is_empty() || no_v.contains('-') || no_v.contains('+') {
        return None;
    }
    let mut parts = no_v.split('.');
    let major = parse_u64_digits(parts.next()?)?;
    let minor = parse_u64_digits(parts.next()?)?;
    let patch = parse_u64_digits(parts.next()?)?;
    if parts.next().is_some() {
        return None;
    }
    Some((major, minor, patch))
}

pub fn is_newer_version(current: &str, remote_tag: &str) -> bool {
    match (parse_semver_tuple(current), parse_semver_tuple(remote_tag)) {
        (Some(curr), Some(rem)) => rem > curr,
        _ => false,
    }
}

/// Parse a `SHA256SUMS.txt` body and return the normalized lowercase 64-hex digest for `asset_name`.
pub fn parse_expected_sha256(sums_text: &str, asset_name: &str) -> Result<String, String> {
    let target = asset_name.trim();
    if target.is_empty() {
        return Err("Asset name is required to verify SHA256SUMS.txt.".into());
    }
    for raw_line in sums_text.lines() {
        let line = raw_line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let Some(ws_idx) = line.find(char::is_whitespace) else {
            continue;
        };
        let hash_part = &line[..ws_idx];
        let file_part = line[ws_idx..].trim_start();
        let fname = file_part.strip_prefix('*').unwrap_or(file_part).trim();
        if fname == target {
            if hash_part.len() == 64 && hash_part.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Ok(hash_part.to_ascii_lowercase());
            }
            return Err(format!("Malformed SHA-256 checksum entry for '{target}'."));
        }
    }
    Err(format!(
        "Missing SHA-256 entry for '{target}' in SHA256SUMS.txt."
    ))
}

/// Fail-closed verification of a downloaded SFX update binary:
/// 1) exact streaming SHA-256 match, 2) Windows PE `MZ` header, 3) valid ZIP containing
/// `larcclipper-app.exe` and `sidecar/larcclipper-sidecar.exe`.
pub fn verify_sfx_artifact(file_path: &Path, expected_sha256: &str) -> Result<(), String> {
    let expected_norm = expected_sha256.trim().to_ascii_lowercase();
    if expected_norm.len() != 64 || !expected_norm.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("Invalid expected SHA-256 digest.".into());
    }

    let mut file = File::open(file_path).map_err(|e| {
        format!(
            "Failed opening downloaded update '{}': {e}",
            file_path.display()
        )
    })?;

    let mut hasher = Sha256::new();
    let mut header = [0u8; 2];
    let mut header_len = 0usize;
    let mut buf = [0u8; 64 * 1024];

    loop {
        let n = file
            .read(&mut buf)
            .map_err(|e| format!("Failed reading downloaded update: {e}"))?;
        if n == 0 {
            break;
        }
        if header_len < 2 {
            let take = (2 - header_len).min(n);
            header[header_len..header_len + take].copy_from_slice(&buf[..take]);
            header_len += take;
        }
        hasher.update(&buf[..n]);
    }

    let actual_sha = format!("{:x}", hasher.finalize());
    if actual_sha != expected_norm {
        return Err(format!(
            "SHA-256 mismatch: expected {expected_norm}, got {actual_sha}."
        ));
    }

    if header_len < 2 || &header != b"MZ" {
        return Err(
            "Downloaded file is not a valid Windows PE executable (missing MZ header).".into(),
        );
    }

    file.seek(SeekFrom::Start(0))
        .map_err(|e| format!("Failed rewinding downloaded update for ZIP verification: {e}"))?;
    let mut archive = zip::ZipArchive::new(file)
        .map_err(|e| format!("Downloaded update is not a valid SFX ZIP archive: {e}"))?;

    for required in ["larcclipper-app.exe", "sidecar/larcclipper-sidecar.exe"] {
        archive.by_name(required).map_err(|e| {
            format!("Downloaded SFX archive is missing required runtime file '{required}': {e}")
        })?;
    }

    Ok(())
}

pub fn is_writable_launcher_exe(exe_path: &Path) -> bool {
    if !exe_path.is_file() {
        return false;
    }
    let Some(parent) = exe_path.parent() else {
        return false;
    };
    let probe = parent.join(format!(
        ".larcclipper-write-probe-{}-{}",
        std::process::id(),
        uuid::Uuid::new_v4().simple()
    ));
    match fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&probe)
    {
        Ok(file) => {
            drop(file);
            let _ = fs::remove_file(&probe);
            true
        }
        Err(_) => false,
    }
}

pub fn detect_writable_launcher_exe() -> Option<PathBuf> {
    let raw = std::env::var("LARCCLIPPER_LAUNCHER_EXE").ok()?;
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return None;
    }
    let path = PathBuf::from(trimmed);
    if is_writable_launcher_exe(&path) {
        Some(path)
    } else {
        None
    }
}

fn sibling_with_suffix(path: &Path, suffix: &str) -> Result<PathBuf, String> {
    let fname = path
        .file_name()
        .and_then(|n| n.to_str())
        .ok_or_else(|| format!("Invalid executable path: {}", path.display()))?;
    Ok(path.with_file_name(format!("{fname}{suffix}")))
}

/// Atomically replace `launcher_exe` with `verified_part`, preserving `<launcher>.old` backup
/// and rolling back `<launcher>.old` -> `launcher_exe` if activation fails.
pub fn atomic_replace_launcher(launcher_exe: &Path, verified_part: &Path) -> Result<(), String> {
    if !launcher_exe.is_file() {
        return Err(format!(
            "Launcher executable does not exist: {}",
            launcher_exe.display()
        ));
    }
    if !verified_part.is_file() {
        return Err(format!(
            "Verified update payload does not exist: {}",
            verified_part.display()
        ));
    }

    let new_path = sibling_with_suffix(launcher_exe, ".new")?;
    let old_path = sibling_with_suffix(launcher_exe, ".old")?;

    if new_path.exists() {
        fs::remove_file(&new_path).map_err(|e| {
            format!(
                "Failed removing stale staging binary '{}': {e}",
                new_path.display()
            )
        })?;
    }

    fs::copy(verified_part, &new_path).map_err(|e| {
        let _ = fs::remove_file(&new_path);
        format!(
            "Failed staging verified update to '{}': {e}",
            new_path.display()
        )
    })?;

    if old_path.exists() {
        if let Err(e) = fs::remove_file(&old_path) {
            let _ = fs::remove_file(&new_path);
            return Err(format!(
                "Failed removing previous backup '{}': {e}",
                old_path.display()
            ));
        }
    }

    if let Err(e) = fs::rename(launcher_exe, &old_path) {
        let _ = fs::remove_file(&new_path);
        return Err(format!(
            "Failed backing up active launcher '{}' -> '{}': {e}",
            launcher_exe.display(),
            old_path.display()
        ));
    }

    if let Err(e) = fs::rename(&new_path, launcher_exe) {
        let rollback_note = match fs::rename(&old_path, launcher_exe) {
            Ok(()) => "Rolled back original launcher cleanly.".to_string(),
            Err(rb_err) => format!("CRITICAL: rollback also failed ({rb_err})."),
        };
        let _ = fs::remove_file(&new_path);
        return Err(format!(
            "Failed activating new launcher '{}': {e}. {rollback_note}",
            launcher_exe.display()
        ));
    }

    let _ = fs::remove_file(verified_part);
    Ok(())
}

pub fn validate_release_url(url: &str) -> Result<String, String> {
    let trimmed = url.trim();
    if trimmed.is_empty() || !trimmed.starts_with(TRUSTED_RELEASE_URL_PREFIX) {
        return Err(format!(
            "Refusing to open untrusted URL (must start with {TRUSTED_RELEASE_URL_PREFIX})."
        ));
    }
    if trimmed.contains("..") {
        return Err("Refusing release URL containing path traversal segments.".into());
    }
    const FORBIDDEN_SHELL_CHARS: &[char] = &[
        '&', '|', ';', '<', '>', '(', ')', '^', '%', '!', '"', '\'', '`', '$', '\\', '{', '}',
    ];
    if trimmed
        .chars()
        .any(|c| c.is_whitespace() || c.is_control() || FORBIDDEN_SHELL_CHARS.contains(&c))
    {
        return Err("Release URL contains disallowed whitespace or shell metacharacters.".into());
    }
    Ok(trimmed.to_string())
}

pub fn open_release_url_in_browser(url: &str) -> Result<(), String> {
    let validated = validate_release_url(url)?;

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        let mut cmd = std::process::Command::new("cmd");
        cmd.args(["/C", "start", "", &validated]);
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd.spawn()
            .map_err(|e| format!("Failed opening release URL in browser: {e}"))?;
        return Ok(());
    }

    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("open")
            .arg(&validated)
            .spawn()
            .map_err(|e| format!("Failed opening release URL in browser: {e}"))?;
        return Ok(());
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        std::process::Command::new("xdg-open")
            .arg(&validated)
            .spawn()
            .map_err(|e| format!("Failed opening release URL in browser: {e}"))?;
        return Ok(());
    }
}

pub fn request_cancel_app_update() -> bool {
    CANCEL_DOWNLOAD.store(true, Ordering::SeqCst);
    true
}

fn updater_user_agent() -> String {
    format!("LarcClipperPro/{}", env!("CARGO_PKG_VERSION"))
}

pub fn validate_safe_asset_name(name: &str) -> Result<String, String> {
    let trimmed = name.trim();
    if trimmed.is_empty()
        || trimmed.contains('/')
        || trimmed.contains('\\')
        || trimmed.contains("..")
        || trimmed.contains('\0')
        || Path::new(trimmed).file_name() != Some(OsStr::new(trimmed))
    {
        return Err("Invalid update asset filename.".into());
    }
    Ok(trimmed.to_string())
}

pub fn validate_download_url(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    if trimmed.starts_with("https://")
        || trimmed.starts_with("http://127.0.0.1:")
        || trimmed.starts_with("http://localhost:")
    {
        Ok(trimmed.to_string())
    } else {
        Err("Update download URL must use HTTPS.".into())
    }
}

pub async fn check_app_update_from_url(api_url: &str) -> Result<UpdateCheckResult, String> {
    let client = reqwest::Client::builder()
        .user_agent(updater_user_agent())
        .timeout(Duration::from_secs(20))
        .build()
        .map_err(|e| format!("Failed creating HTTP client: {e}"))?;

    let resp = client
        .get(api_url)
        .header("Accept", "application/vnd.github+json")
        .send()
        .await
        .map_err(|e| format!("Update check request failed: {e}"))?;

    let status = resp.status();
    if !status.is_success() {
        return Err(format!("GitHub Releases API returned HTTP {status}."));
    }

    let release: GitHubRelease = resp
        .json()
        .await
        .map_err(|e| format!("Invalid GitHub Releases JSON response: {e}"))?;

    let current_version = env!("CARGO_PKG_VERSION").to_string();
    let can_self_replace = detect_writable_launcher_exe().is_some();
    let latest_version = release
        .tag_name
        .trim()
        .trim_start_matches(['v', 'V'])
        .to_string();
    let release_url = if release.html_url.trim().is_empty() {
        format!(
            "{TRUSTED_RELEASE_URL_PREFIX}releases/tag/{}",
            release.tag_name.trim()
        )
    } else {
        release.html_url.trim().to_string()
    };

    if release.draft || release.prerelease {
        return Ok(UpdateCheckResult {
            current_version,
            latest_version,
            update_available: false,
            release_name: release.name,
            release_notes: release.body,
            release_url,
            published_at: release.published_at,
            asset_name: String::new(),
            asset_download_url: String::new(),
            sha256_url: String::new(),
            asset_size_bytes: 0,
            can_self_replace,
        });
    }

    let expected_asset_name = format!("LarcClipper-Pro-v{latest_version}-windows-x64.exe");
    let exe_asset = release
        .assets
        .iter()
        .find(|a| a.name == expected_asset_name);
    let sha_asset = release.assets.iter().find(|a| a.name == "SHA256SUMS.txt");

    let semver_newer = is_newer_version(&current_version, &release.tag_name);
    let update_available = semver_newer
        && exe_asset
            .map(|a| !a.browser_download_url.trim().is_empty())
            .unwrap_or(false)
        && sha_asset
            .map(|a| !a.browser_download_url.trim().is_empty())
            .unwrap_or(false);

    Ok(UpdateCheckResult {
        current_version,
        latest_version,
        update_available,
        release_name: release.name,
        release_notes: release.body,
        release_url,
        published_at: release.published_at,
        asset_name: exe_asset.map(|a| a.name.clone()).unwrap_or_default(),
        asset_download_url: exe_asset
            .map(|a| a.browser_download_url.clone())
            .unwrap_or_default(),
        sha256_url: sha_asset
            .map(|a| a.browser_download_url.clone())
            .unwrap_or_default(),
        asset_size_bytes: exe_asset.map(|a| a.size).unwrap_or(0),
        can_self_replace,
    })
}

pub async fn check_app_update_async() -> Result<UpdateCheckResult, String> {
    let api_url = std::env::var("LARCCLIPPER_UPDATE_API_URL")
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| DEFAULT_LATEST_API_URL.to_string());
    check_app_update_from_url(&api_url).await
}

#[cfg(not(test))]
fn emit_progress(
    app: &AppHandle,
    stage: &str,
    percent: u8,
    downloaded_bytes: u64,
    total_bytes: u64,
    message: impl Into<String>,
) {
    let _ = app.emit(
        "app-update-progress",
        UpdateProgressEvent {
            stage: stage.to_string(),
            percent,
            downloaded_bytes,
            total_bytes,
            message: message.into(),
        },
    );
}

#[cfg(not(test))]
fn move_verified_to_downloads(part_path: &Path, dest_path: &Path) -> Result<(), String> {
    if let Some(parent) = dest_path.parent() {
        fs::create_dir_all(parent)
            .map_err(|e| format!("Failed creating download folder '{}': {e}", parent.display()))?;
    }
    if dest_path.exists() {
        let _ = fs::remove_file(dest_path);
    }
    if fs::rename(part_path, dest_path).is_err() {
        fs::copy(part_path, dest_path).map_err(|e| {
            format!(
                "Failed saving verified installer to '{}': {e}",
                dest_path.display()
            )
        })?;
        let _ = fs::remove_file(part_path);
    }
    Ok(())
}

#[cfg(not(test))]
async fn fetch_expected_sha256(sha_url: &str, asset_name: &str) -> Result<String, String> {
    let meta_client = reqwest::Client::builder()
        .user_agent(updater_user_agent())
        .timeout(Duration::from_secs(20))
        .build()
        .map_err(|e| format!("Failed creating HTTP client: {e}"))?;

    let sums_resp = meta_client
        .get(sha_url)
        .send()
        .await
        .map_err(|e| format!("Failed fetching SHA256SUMS.txt: {e}"))?;
    if !sums_resp.status().is_success() {
        return Err(format!(
            "Failed fetching SHA256SUMS.txt (HTTP {}).",
            sums_resp.status()
        ));
    }
    let sums_text = sums_resp
        .text()
        .await
        .map_err(|e| format!("Failed reading SHA256SUMS.txt: {e}"))?;
    parse_expected_sha256(&sums_text, asset_name)
}

#[cfg(not(test))]
async fn stream_asset_to_part(
    app: &AppHandle,
    asset_url: &str,
    asset_name: &str,
    part_path: &Path,
) -> Result<(u64, u64), String> {
    let dl_client = reqwest::Client::builder()
        .user_agent(updater_user_agent())
        .connect_timeout(Duration::from_secs(20))
        .read_timeout(Duration::from_secs(60))
        .build()
        .map_err(|e| format!("Failed creating download client: {e}"))?;

    let dl_resp = dl_client
        .get(asset_url)
        .send()
        .await
        .map_err(|e| format!("Update download failed: {e}"))?;
    if !dl_resp.status().is_success() {
        return Err(format!("Update download returned HTTP {}.", dl_resp.status()));
    }

    let total_bytes = dl_resp.content_length().unwrap_or(0);
    emit_progress(
        app,
        "downloading",
        0,
        0,
        total_bytes,
        format!("Downloading {asset_name}..."),
    );

    let mut out_file = File::create(part_path)
        .map_err(|e| format!("Failed creating partial update file: {e}"))?;
    let mut stream = dl_resp.bytes_stream();
    let mut downloaded_bytes: u64 = 0;
    let mut last_percent: i16 = -1;

    while let Some(chunk_res) = stream.next().await {
        if CANCEL_DOWNLOAD.load(Ordering::SeqCst) {
            drop(out_file);
            let _ = fs::remove_file(part_path);
            emit_progress(
                app,
                "cancelled",
                0,
                downloaded_bytes,
                total_bytes,
                "Update download cancelled.",
            );
            return Err("Update download cancelled.".into());
        }

        let chunk = match chunk_res {
            Ok(c) => c,
            Err(e) => {
                drop(out_file);
                let _ = fs::remove_file(part_path);
                return Err(format!("Download interrupted: {e}"));
            }
        };

        if let Err(e) = out_file.write_all(&chunk) {
            drop(out_file);
            let _ = fs::remove_file(part_path);
            return Err(format!("Failed writing update payload: {e}"));
        }

        downloaded_bytes = downloaded_bytes.saturating_add(chunk.len() as u64);
        let percent: u8 = if total_bytes > 0 {
            ((downloaded_bytes.saturating_mul(100)) / total_bytes).min(100) as u8
        } else {
            0
        };
        let is_complete = total_bytes > 0 && downloaded_bytes >= total_bytes;
        if last_percent < 0 || (percent as i16 - last_percent) >= 2 || is_complete {
            last_percent = percent as i16;
            emit_progress(
                app,
                "downloading",
                percent,
                downloaded_bytes,
                total_bytes,
                format!("Downloading {asset_name}..."),
            );
        }
    }

    if let Err(e) = out_file.flush().and_then(|_| out_file.sync_all()) {
        drop(out_file);
        let _ = fs::remove_file(part_path);
        return Err(format!("Failed flushing downloaded update: {e}"));
    }
    drop(out_file);

    if CANCEL_DOWNLOAD.load(Ordering::SeqCst) {
        let _ = fs::remove_file(part_path);
        emit_progress(
            app,
            "cancelled",
            0,
            downloaded_bytes,
            total_bytes,
            "Update download cancelled.",
        );
        return Err("Update download cancelled.".into());
    }

    let effective_total = total_bytes.max(downloaded_bytes);
    if last_percent < 100 {
        emit_progress(
            app,
            "downloading",
            100,
            downloaded_bytes,
            effective_total,
            format!("Downloaded {asset_name}."),
        );
    }

    Ok((downloaded_bytes, effective_total))
}

#[cfg(not(test))]
pub async fn download_and_apply_update_async(
    app: AppHandle,
    req: UpdateDownloadRequest,
) -> Result<UpdateApplyResult, String> {
    CANCEL_DOWNLOAD.store(false, Ordering::SeqCst);

    let asset_name = validate_safe_asset_name(&req.asset_name)?;
    let sha_url = validate_download_url(&req.sha256_url)?;
    let asset_url = validate_download_url(&req.asset_download_url)?;

    emit_progress(&app, "downloading", 0, 0, 0, "Fetching SHA-256 checksum...");

    let expected_sha256 = match fetch_expected_sha256(&sha_url, &asset_name).await {
        Ok(sha) => sha,
        Err(err) => {
            emit_progress(&app, "error", 0, 0, 0, &err);
            return Err(err);
        }
    };

    if CANCEL_DOWNLOAD.load(Ordering::SeqCst) {
        emit_progress(&app, "cancelled", 0, 0, 0, "Update download cancelled.");
        return Err("Update download cancelled.".into());
    }

    let updates_dir = crate::config_store::app_data_dir().join("updates");
    fs::create_dir_all(&updates_dir)
        .map_err(|e| format!("Failed preparing updates folder: {e}"))?;
    let part_path = updates_dir.join(format!("{asset_name}.part"));
    let _ = fs::remove_file(&part_path);

    let (downloaded_bytes, effective_total) =
        match stream_asset_to_part(&app, &asset_url, &asset_name, &part_path).await {
            Ok(counts) => counts,
            Err(err) => {
                let _ = fs::remove_file(&part_path);
                if !CANCEL_DOWNLOAD.load(Ordering::SeqCst) {
                    emit_progress(&app, "error", 0, 0, 0, &err);
                }
                return Err(err);
            }
        };

    emit_progress(
        &app,
        "verifying",
        100,
        downloaded_bytes,
        effective_total,
        "Verifying SHA-256 checksum and SFX integrity...",
    );

    let verify_path = part_path.clone();
    let expected_clone = expected_sha256.clone();
    let verify_res =
        tokio::task::spawn_blocking(move || verify_sfx_artifact(&verify_path, &expected_clone))
            .await
            .map_err(|e| format!("Verification task failed: {e}"))?;

    if let Err(err) = verify_res {
        let _ = fs::remove_file(&part_path);
        emit_progress(&app, "error", 100, downloaded_bytes, effective_total, &err);
        return Err(err);
    }

    if let Some(launcher) = detect_writable_launcher_exe() {
        emit_progress(
            &app,
            "applying",
            100,
            downloaded_bytes,
            effective_total,
            "Replacing launcher executable...",
        );

        let launcher_clone = launcher.clone();
        let part_clone = part_path.clone();
        let replace_res = tokio::task::spawn_blocking(move || {
            atomic_replace_launcher(&launcher_clone, &part_clone)
        })
        .await
        .map_err(|e| format!("Replace task failed: {e}"))?;

        if let Err(err) = replace_res {
            let _ = fs::remove_file(&part_path);
            emit_progress(&app, "error", 100, downloaded_bytes, effective_total, &err);
            return Err(err);
        }

        crate::sidecar::cancel_sidecar_jobs(None);

        let mut cmd = std::process::Command::new(&launcher);
        if let Some(parent) = launcher.parent() {
            cmd.current_dir(parent);
        }
        if let Err(e) = cmd.spawn() {
            let msg = format!(
                "Update installed, but failed relaunching '{}': {e}",
                launcher.display()
            );
            emit_progress(&app, "error", 100, downloaded_bytes, effective_total, &msg);
            return Err(msg);
        }

        emit_progress(
            &app,
            "relaunching",
            100,
            downloaded_bytes,
            effective_total,
            "Relaunching LarcClipper Pro...",
        );

        let app_exit = app.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(150));
            app_exit.exit(0);
        });

        Ok(UpdateApplyResult {
            mode: "relaunching".to_string(),
            saved_path: None,
            release_url: req.release_url,
        })
    } else {
        let dest_dir = dirs::download_dir().unwrap_or(updates_dir);
        let dest_path = dest_dir.join(&asset_name);
        if let Err(err) = move_verified_to_downloads(&part_path, &dest_path) {
            let _ = fs::remove_file(&part_path);
            emit_progress(&app, "error", 100, downloaded_bytes, effective_total, &err);
            return Err(err);
        }

        let saved_str = dest_path.to_string_lossy().into_owned();
        emit_progress(
            &app,
            "fallback_saved",
            100,
            downloaded_bytes,
            effective_total,
            format!("Saved verified installer to {saved_str}"),
        );

        Ok(UpdateApplyResult {
            mode: "downloaded".to_string(),
            saved_path: Some(saved_str),
            release_url: req.release_url,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufRead, BufReader, Cursor, Write};
    use std::net::TcpListener;
    use zip::write::SimpleFileOptions;
    use zip::{CompressionMethod, ZipWriter};

    fn make_temp_dir(prefix: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("{prefix}_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn sha256_hex(bytes: &[u8]) -> String {
        let mut hasher = Sha256::new();
        hasher.update(bytes);
        format!("{:x}", hasher.finalize())
    }

    fn build_fake_sfx(entries: &[(&str, &[u8])], include_mz: bool) -> Vec<u8> {
        let mut buf = Vec::new();
        if include_mz {
            buf.extend_from_slice(b"MZ_FAKE_PE_HEADER_STUB_BYTES_0123456789");
        }
        let mut cursor = Cursor::new(Vec::new());
        {
            let mut zw = ZipWriter::new(&mut cursor);
            let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
            for (name, data) in entries {
                zw.start_file(*name, opts).unwrap();
                zw.write_all(data).unwrap();
            }
            zw.finish().unwrap();
        }
        buf.extend_from_slice(&cursor.into_inner());
        buf
    }

    fn serve_single_json_response(body: &str) -> (String, std::thread::JoinHandle<String>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let body_owned = body.to_string();
        let handle = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream.try_clone().unwrap());
            let mut req_headers = String::new();
            loop {
                let mut line = String::new();
                let n = reader.read_line(&mut line).unwrap();
                if n == 0 || line == "\r\n" || line == "\n" {
                    break;
                }
                req_headers.push_str(&line);
            }
            let resp = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body_owned.len(),
                body_owned
            );
            stream.write_all(resp.as_bytes()).unwrap();
            stream.flush().unwrap();
            req_headers
        });
        (format!("http://{addr}/releases/latest"), handle)
    }

    #[test]
    fn semver_comparison_handles_v_prefix_and_ordering() {
        assert!(is_newer_version("0.4.1", "v0.5.0"));
        assert!(is_newer_version("0.4.1", "V0.5.0"));
        assert!(is_newer_version("0.5.0", "0.5.1"));
        assert!(is_newer_version("0.5.0", "v1.0.0"));
        assert!(!is_newer_version("0.5.0", "v0.5.0"));
        assert!(!is_newer_version("0.5.1", "v0.5.0"));
        assert!(!is_newer_version("0.5.0", "v0.5.1-beta.1"));
        assert!(!is_newer_version("0.5.0", "not-semver"));
    }

    #[test]
    fn parse_sha256sums_matches_exact_asset_and_rejects_missing_or_malformed() {
        let valid_hex = "a".repeat(64);
        let upper_hex = "B".repeat(64);
        let body = format!(
            "{valid_hex}  LarcClipper-Pro-v0.5.1-windows-x64.exe\n\
             {upper_hex} *LarcClipper Pro.exe\r\n"
        );
        assert_eq!(
            parse_expected_sha256(&body, "LarcClipper-Pro-v0.5.1-windows-x64.exe").unwrap(),
            valid_hex
        );
        assert_eq!(
            parse_expected_sha256(&body, "LarcClipper Pro.exe").unwrap(),
            "b".repeat(64)
        );
        assert!(parse_expected_sha256(&body, "Other.exe").is_err());
        assert!(parse_expected_sha256(&body, "LarcClipper").is_err());
        assert!(parse_expected_sha256(
            "not-a-hash  LarcClipper-Pro-v0.5.1-windows-x64.exe",
            "LarcClipper-Pro-v0.5.1-windows-x64.exe"
        )
        .is_err());
    }

    #[test]
    fn verify_downloaded_sfx_rejects_bad_hash_and_non_sfx_zip_fail_closed() {
        let tmp = make_temp_dir("larc_upd_verify");

        // 1. Valid fake MZ+ZIP SFX containing both required runtime binaries -> Ok
        let valid_bytes = build_fake_sfx(
            &[
                ("larcclipper-app.exe", b"APP_BIN"),
                ("sidecar/larcclipper-sidecar.exe", b"SIDECAR_BIN"),
            ],
            true,
        );
        let valid_sha = sha256_hex(&valid_bytes);
        let valid_path = tmp.join("valid.exe.part");
        fs::write(&valid_path, &valid_bytes).unwrap();
        assert!(verify_sfx_artifact(&valid_path, &valid_sha).is_ok());

        // 2. Mutate 1 byte -> hash mismatch -> Err
        let mut tampered = valid_bytes.clone();
        let last_idx = tampered.len() - 1;
        tampered[last_idx] ^= 0xFF;
        let tampered_path = tmp.join("tampered.exe.part");
        fs::write(&tampered_path, &tampered).unwrap();
        assert!(verify_sfx_artifact(&tampered_path, &valid_sha).is_err());

        // 3. Non-ZIP file with matching SHA256 -> Err
        let non_zip_bytes = b"MZ_NOT_A_ZIP_PAYLOAD_JUST_GARBAGE".to_vec();
        let non_zip_sha = sha256_hex(&non_zip_bytes);
        let non_zip_path = tmp.join("non_zip.exe.part");
        fs::write(&non_zip_path, &non_zip_bytes).unwrap();
        assert!(verify_sfx_artifact(&non_zip_path, &non_zip_sha).is_err());

        // 4. Valid ZIP missing MZ header with matching SHA256 -> Err
        let no_mz_bytes = build_fake_sfx(
            &[
                ("larcclipper-app.exe", b"APP_BIN"),
                ("sidecar/larcclipper-sidecar.exe", b"SIDECAR_BIN"),
            ],
            false,
        );
        let no_mz_sha = sha256_hex(&no_mz_bytes);
        let no_mz_path = tmp.join("no_mz.exe.part");
        fs::write(&no_mz_path, &no_mz_bytes).unwrap();
        assert!(verify_sfx_artifact(&no_mz_path, &no_mz_sha).is_err());

        // 5. Valid MZ+ZIP missing sidecar binary with matching SHA256 -> Err
        let incomplete_bytes = build_fake_sfx(&[("larcclipper-app.exe", b"APP_BIN")], true);
        let incomplete_sha = sha256_hex(&incomplete_bytes);
        let incomplete_path = tmp.join("incomplete.exe.part");
        fs::write(&incomplete_path, &incomplete_bytes).unwrap();
        assert!(verify_sfx_artifact(&incomplete_path, &incomplete_sha).is_err());

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn atomic_replace_launcher_swaps_exe_and_creates_old_backup() {
        let tmp = make_temp_dir("larc_upd_swap");
        let launcher = tmp.join("launcher.exe");
        let stale_old = tmp.join("launcher.exe.old");
        let verified_part = tmp.join("verified.part");

        fs::write(&launcher, b"OLD").unwrap();
        fs::write(&stale_old, b"STALE_OLD").unwrap();
        fs::write(&verified_part, b"NEW").unwrap();

        atomic_replace_launcher(&launcher, &verified_part).unwrap();

        assert_eq!(fs::read(&launcher).unwrap(), b"NEW");
        assert_eq!(fs::read(&stale_old).unwrap(), b"OLD");
        assert!(!verified_part.exists());
        assert!(!tmp.join("launcher.exe.new").exists());

        // Missing verified.part fails closed and preserves existing launcher.exe
        let missing_part = tmp.join("missing.part");
        assert!(atomic_replace_launcher(&launcher, &missing_part).is_err());
        assert_eq!(fs::read(&launcher).unwrap(), b"NEW");

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn open_release_url_validation_rejects_untrusted_and_accepts_repo_urls() {
        assert!(validate_release_url(
            "https://github.com/Larcel09/larcclipper-pro/releases/tag/v0.5.1"
        )
        .is_ok());
        assert!(
            validate_release_url("https://github.com/Larcel09/larcclipper-pro/releases").is_ok()
        );

        assert!(validate_release_url(
            "https://evil.com/Larcel09/larcclipper-pro/releases/tag/v0.5.1"
        )
        .is_err());
        assert!(validate_release_url("file:///C:/Windows/System32/calc.exe").is_err());
        assert!(
            validate_release_url("https://github.com/Larcel09/larcclipper-pro.evil.com/releases")
                .is_err()
        );
        assert!(validate_release_url(
            "https://github.com/Larcel09/larcclipper-pro/releases & calc.exe"
        )
        .is_err());
        assert!(
            validate_release_url("https://github.com/Larcel09/larcclipper-pro/releases|whoami")
                .is_err()
        );
        assert!(validate_release_url(
            "https://github.com/Larcel09/larcclipper-pro/../../evil/repo"
        )
        .is_err());
        assert!(validate_release_url("").is_err());
    }

    #[test]
    fn asset_name_and_download_url_validation_blocks_traversal_and_unsafe_schemes() {
        assert_eq!(
            validate_safe_asset_name("LarcClipper-Pro-v0.5.1-windows-x64.exe").unwrap(),
            "LarcClipper-Pro-v0.5.1-windows-x64.exe"
        );
        assert!(validate_safe_asset_name("").is_err());
        assert!(validate_safe_asset_name("../evil.exe").is_err());
        assert!(validate_safe_asset_name("dir/evil.exe").is_err());
        assert!(validate_safe_asset_name("dir\\evil.exe").is_err());

        assert!(validate_download_url("https://github.com/Larcel09/larcclipper-pro/releases/download/v0.5.1/SHA256SUMS.txt").is_ok());
        assert!(validate_download_url("http://127.0.0.1:8080/SHA256SUMS.txt").is_ok());
        assert!(validate_download_url("file:///C:/Windows/win.ini").is_err());
        assert!(validate_download_url("http://evil.com/payload.exe").is_err());
    }

    #[test]
    fn writable_launcher_detection_and_mock_release_check() {
        let tmp = make_temp_dir("larc_upd_check");
        let fake_launcher = tmp.join("LarcClipper Pro.exe");
        assert!(!is_writable_launcher_exe(&fake_launcher));
        fs::write(&fake_launcher, b"MZ").unwrap();
        assert!(is_writable_launcher_exe(&fake_launcher));

        let release_json = serde_json::json!({
            "tag_name": "v99.0.0",
            "name": "LarcClipper Pro v99.0.0",
            "body": null,
            "html_url": "https://github.com/Larcel09/larcclipper-pro/releases/tag/v99.0.0",
            "published_at": "2026-12-09T00:00:00Z",
            "draft": false,
            "prerelease": false,
            "assets": [
                {
                    "name": "LarcClipper-Pro-v99.0.0-windows-x64.exe",
                    "browser_download_url": "https://github.com/Larcel09/larcclipper-pro/releases/download/v99.0.0/LarcClipper-Pro-v99.0.0-windows-x64.exe",
                    "size": 12345
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://github.com/Larcel09/larcclipper-pro/releases/download/v99.0.0/SHA256SUMS.txt",
                    "size": 100
                }
            ]
        })
        .to_string();

        let (url, server_handle) = serve_single_json_response(&release_json);
        let rt = tokio::runtime::Runtime::new().unwrap();
        let res = rt.block_on(check_app_update_from_url(&url)).unwrap();
        let headers = server_handle.join().unwrap();

        assert!(headers.contains("LarcClipperPro/"));
        assert!(res.update_available);
        assert_eq!(res.latest_version, "99.0.0");
        assert_eq!(res.asset_name, "LarcClipper-Pro-v99.0.0-windows-x64.exe");
        assert_eq!(res.asset_size_bytes, 12345);

        let draft_json = serde_json::json!({
            "tag_name": "v99.1.0",
            "draft": true,
            "prerelease": false,
            "assets": [
                {
                    "name": "LarcClipper-Pro-v99.1.0-windows-x64.exe",
                    "browser_download_url": "https://github.com/Larcel09/larcclipper-pro/releases/download/v99.1.0/LarcClipper-Pro-v99.1.0-windows-x64.exe",
                    "size": 12345
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://github.com/Larcel09/larcclipper-pro/releases/download/v99.1.0/SHA256SUMS.txt",
                    "size": 100
                }
            ]
        })
        .to_string();
        let (draft_url, draft_handle) = serve_single_json_response(&draft_json);
        let draft_res = rt.block_on(check_app_update_from_url(&draft_url)).unwrap();
        let _ = draft_handle.join().unwrap();
        assert!(!draft_res.update_available);

        let _ = fs::remove_dir_all(&tmp);
    }
}
