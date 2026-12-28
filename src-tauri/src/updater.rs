use futures_util::StreamExt;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::ffi::OsStr;
use std::fs::{self, File};
use std::io::{BufWriter, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;
use url::Url;

#[cfg(not(test))]
use tauri::{AppHandle, Emitter};

pub const DEFAULT_GITHUB_REPO: &str = "Larcel09/larcclipper-pro";
pub const DEFAULT_LATEST_API_URL: &str =
    "https://api.github.com/repos/Larcel09/larcclipper-pro/releases/latest";
const TRUSTED_RELEASE_URL_PREFIX: &str = "https://github.com/Larcel09/larcclipper-pro/";
const TRUSTED_DOWNLOAD_URL_PREFIX: &str =
    "https://github.com/Larcel09/larcclipper-pro/releases/download/";

static CANCEL_DOWNLOAD: AtomicBool = AtomicBool::new(false);
#[cfg(not(test))]
static UPDATE_IN_PROGRESS: AtomicBool = AtomicBool::new(false);

pub struct UpdateRunGuard<'a> {
    flag: &'a AtomicBool,
    release_on_drop: bool,
}

impl<'a> UpdateRunGuard<'a> {
    pub fn acquire(flag: &'a AtomicBool) -> Result<Self, String> {
        if flag
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_err()
        {
            return Err("An app update is already in progress.".into());
        }
        Ok(Self {
            flag,
            release_on_drop: true,
        })
    }

    pub fn keep_locked_until_exit(&mut self) {
        self.release_on_drop = false;
    }
}

impl Drop for UpdateRunGuard<'_> {
    fn drop(&mut self) {
        if self.release_on_drop {
            self.flag.store(false, Ordering::SeqCst);
        }
    }
}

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
    if trimmed.is_empty() || trimmed.starts_with(r"\\") {
        return None;
    }
    let path = PathBuf::from(trimmed);
    #[cfg(windows)]
    {
        let is_exe = path
            .extension()
            .and_then(|e| e.to_str())
            .is_some_and(|e| e.eq_ignore_ascii_case("exe"));
        if !is_exe {
            return None;
        }
    }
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
/// When `expected_sha256` is provided, re-verifies the staged `.new` file right before rename
/// to eliminate TOCTOU tampering between verification and activation.
fn atomic_replace_launcher_inner(
    launcher_exe: &Path,
    verified_part: &Path,
    expected_sha256: Option<&str>,
) -> Result<(), String> {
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

    if let Some(sha) = expected_sha256 {
        if let Err(err) = verify_sfx_artifact(&new_path, sha) {
            let _ = fs::remove_file(&new_path);
            return Err(format!("Staged update failed final integrity check: {err}"));
        }
    }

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

pub fn atomic_replace_launcher(launcher_exe: &Path, verified_part: &Path) -> Result<(), String> {
    atomic_replace_launcher_inner(launcher_exe, verified_part, None)
}

#[cfg(windows)]
pub(crate) fn open_https_url_in_os_browser(validated_url: &str, label: &str) -> Result<(), String> {
    #[link(name = "shell32")]
    extern "system" {
        fn ShellExecuteW(
            hwnd: *mut std::ffi::c_void,
            lp_operation: *const u16,
            lp_file: *const u16,
            lp_parameters: *const u16,
            lp_directory: *const u16,
            n_show_cmd: i32,
        ) -> isize;
    }

    let op: Vec<u16> = "open\0".encode_utf16().collect();
    let mut url_w: Vec<u16> = validated_url.encode_utf16().collect();
    url_w.push(0);
    let rc = unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            op.as_ptr(),
            url_w.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            1, // SW_SHOWNORMAL
        )
    };
    if rc <= 32 {
        return Err(format!("Failed opening {label} in browser (ShellExecuteW code {rc})."));
    }
    Ok(())
}

#[cfg(not(windows))]
pub(crate) fn open_https_url_in_os_browser(validated_url: &str, label: &str) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    let mut cmd = std::process::Command::new("open");
    #[cfg(not(target_os = "macos"))]
    let mut cmd = std::process::Command::new("xdg-open");
    cmd.arg(validated_url)
        .spawn()
        .map_err(|e| format!("Failed opening {label} in browser: {e}"))?;
    Ok(())
}

pub fn validate_release_url(url: &str) -> Result<String, String> {
    let trimmed = url.trim();
    let lower = trimmed.to_ascii_lowercase();
    if trimmed.is_empty()
        || !trimmed.starts_with(TRUSTED_RELEASE_URL_PREFIX)
        || trimmed.contains("..")
        || trimmed.contains('\\')
        || lower.contains("%2e")
        || lower.contains("%2f")
        || lower.contains("%5c")
    {
        return Err(format!(
            "Refusing to open untrusted URL (must start with {TRUSTED_RELEASE_URL_PREFIX})."
        ));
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
    let parsed = Url::parse(trimmed).map_err(|_| "Invalid release URL.".to_string())?;
    if parsed.scheme() != "https"
        || parsed.host_str() != Some("github.com")
        || !parsed.username().is_empty()
        || parsed.password().is_some()
        || parsed.port().is_some()
        || !parsed.path().starts_with("/Larcel09/larcclipper-pro/")
    {
        return Err("Refusing untrusted release URL after normalization.".into());
    }
    Ok(parsed.to_string())
}

pub fn open_release_url_in_browser(url: &str) -> Result<(), String> {
    let validated = validate_release_url(url)?;
    open_https_url_in_os_browser(&validated, "release URL")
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

fn env_update_api_override() -> Option<String> {
    #[cfg(any(test, debug_assertions))]
    {
        std::env::var("LARCCLIPPER_UPDATE_API_URL")
            .ok()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
    }
    #[cfg(not(any(test, debug_assertions)))]
    {
        None
    }
}

fn is_allowed_redirect_url(url: &Url, allowed_override_origin: Option<&url::Origin>) -> bool {
    if let Some(ov) = allowed_override_origin {
        if &url.origin() == ov {
            return true;
        }
    }
    if url.scheme() != "https" || !url.username().is_empty() || url.password().is_some() {
        return false;
    }
    matches!(
        url.host_str().map(|h| h.to_ascii_lowercase()).as_deref(),
        Some(
            "github.com"
                | "api.github.com"
                | "objects.githubusercontent.com"
                | "release-assets.githubusercontent.com"
                | "codeload.github.com"
        )
    )
}

fn build_updater_http_client(
    api_override: Option<&str>,
    total_timeout: Option<Duration>,
    read_timeout: Option<Duration>,
) -> Result<reqwest::Client, String> {
    let override_origin = api_override
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .and_then(|u| Url::parse(u).ok())
        .map(|u| u.origin());

    let policy = reqwest::redirect::Policy::custom(move |attempt| {
        if attempt.previous().len() >= 6 {
            return attempt.error("Too many HTTP redirects while fetching update.");
        }
        if !is_allowed_redirect_url(attempt.url(), override_origin.as_ref()) {
            let host = attempt.url().host_str().unwrap_or("unknown").to_string();
            return attempt.error(format!("Refusing untrusted update redirect target '{host}'."));
        }
        attempt.follow()
    });

    let mut builder = reqwest::Client::builder()
        .user_agent(updater_user_agent())
        .connect_timeout(Duration::from_secs(20))
        .redirect(policy);
    if api_override.is_none() {
        builder = builder.https_only(true);
    }
    if let Some(t) = total_timeout {
        builder = builder.timeout(t);
    }
    if let Some(rt) = read_timeout {
        builder = builder.read_timeout(rt);
    }
    builder
        .build()
        .map_err(|e| format!("Failed creating HTTP client: {e}"))
}

pub fn validate_download_url_with_override(
    raw: &str,
    api_override: Option<&str>,
) -> Result<String, String> {
    let trimmed = raw.trim();
    let lower = trimmed.to_ascii_lowercase();
    if trimmed.is_empty()
        || trimmed.contains("..")
        || trimmed.contains('\\')
        || lower.contains("%2e")
        || lower.contains("%2f")
        || lower.contains("%5c")
        || trimmed.chars().any(|c| c.is_whitespace() || c.is_control())
    {
        return Err("Update download URL is invalid.".into());
    }

    let parsed = Url::parse(trimmed).map_err(|_| "Update download URL is invalid.".to_string())?;
    if !parsed.username().is_empty() || parsed.password().is_some() {
        return Err("Update download URL must not contain credentials.".into());
    }

    if parsed.scheme() == "https"
        && parsed.host_str() == Some("github.com")
        && parsed.port().is_none()
        && parsed.query().is_none()
        && parsed.fragment().is_none()
    {
        if let Some(rest) = parsed
            .path()
            .strip_prefix("/Larcel09/larcclipper-pro/releases/download/")
        {
            let segments: Vec<&str> = rest.split('/').collect();
            if segments.len() == 2
                && !segments[0].is_empty()
                && segments[0] != "."
                && segments[0] != ".."
                && validate_safe_asset_name(segments[1]).is_ok()
            {
                return Ok(parsed.to_string());
            }
        }
    }

    if let Some(override_url) = api_override.map(str::trim).filter(|s| !s.is_empty()) {
        if let Ok(ov_parsed) = Url::parse(override_url) {
            if parsed.origin() == ov_parsed.origin()
                && matches!(parsed.scheme(), "http" | "https")
            {
                return Ok(parsed.to_string());
            }
        }
    }

    Err(format!(
        "Refusing untrusted update download URL (must start with {TRUSTED_DOWNLOAD_URL_PREFIX})."
    ))
}

pub fn validate_download_url(raw: &str) -> Result<String, String> {
    let api_override = env_update_api_override();
    validate_download_url_with_override(raw, api_override.as_deref())
}

pub async fn check_app_update_from_url(api_url: &str) -> Result<UpdateCheckResult, String> {
    let api_override = if api_url == DEFAULT_LATEST_API_URL {
        None
    } else {
        Some(api_url)
    };
    let client = build_updater_http_client(api_override, Some(Duration::from_secs(20)), None)?;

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
    let can_self_replace = tokio::task::spawn_blocking(detect_writable_launcher_exe)
        .await
        .ok()
        .flatten()
        .is_some();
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
    let api_url = env_update_api_override().unwrap_or_else(|| DEFAULT_LATEST_API_URL.to_string());
    check_app_update_from_url(&api_url).await
}

fn make_progress(
    stage: &str,
    percent: u8,
    downloaded_bytes: u64,
    total_bytes: u64,
    message: impl Into<String>,
) -> UpdateProgressEvent {
    UpdateProgressEvent {
        stage: stage.to_string(),
        percent,
        downloaded_bytes,
        total_bytes,
        message: message.into(),
    }
}

pub fn move_verified_to_downloads(part_path: &Path, dest_path: &Path) -> Result<(), String> {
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

async fn fetch_expected_sha256(
    sha_url: &str,
    asset_name: &str,
    api_override: Option<&str>,
) -> Result<String, String> {
    let meta_client =
        build_updater_http_client(api_override, Some(Duration::from_secs(20)), None)?;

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

async fn stream_asset_to_part(
    asset_url: &str,
    asset_name: &str,
    part_path: &Path,
    api_override: Option<&str>,
    cancel_flag: &AtomicBool,
    on_progress: &mut impl FnMut(UpdateProgressEvent),
) -> Result<(u64, u64), String> {
    let dl_client =
        build_updater_http_client(api_override, None, Some(Duration::from_secs(60)))?;

    let dl_resp = dl_client
        .get(asset_url)
        .send()
        .await
        .map_err(|e| format!("Update download failed: {e}"))?;
    if !dl_resp.status().is_success() {
        return Err(format!("Update download returned HTTP {}.", dl_resp.status()));
    }

    if cancel_flag.load(Ordering::SeqCst) {
        on_progress(make_progress(
            "cancelled",
            0,
            0,
            0,
            "Update download cancelled.",
        ));
        return Err("Update download cancelled.".into());
    }

    let total_bytes = dl_resp.content_length().unwrap_or(0);
    on_progress(make_progress(
        "downloading",
        0,
        0,
        total_bytes,
        format!("Downloading {asset_name}..."),
    ));

    let raw_file = File::create(part_path)
        .map_err(|e| format!("Failed creating partial update file: {e}"))?;
    let mut out_file = BufWriter::with_capacity(256 * 1024, raw_file);
    let mut stream = dl_resp.bytes_stream();
    let mut downloaded_bytes: u64 = 0;
    let mut last_percent: i16 = -1;

    while let Some(chunk_res) = stream.next().await {
        if cancel_flag.load(Ordering::SeqCst) {
            drop(out_file);
            let _ = fs::remove_file(part_path);
            on_progress(make_progress(
                "cancelled",
                0,
                downloaded_bytes,
                total_bytes,
                "Update download cancelled.",
            ));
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
            on_progress(make_progress(
                "downloading",
                percent,
                downloaded_bytes,
                total_bytes,
                format!("Downloading {asset_name}..."),
            ));
        }
    }

    let inner_file = match out_file.into_inner() {
        Ok(f) => f,
        Err(e) => {
            let _ = fs::remove_file(part_path);
            return Err(format!("Failed flushing downloaded update: {e}"));
        }
    };
    if let Err(e) = inner_file.sync_all() {
        drop(inner_file);
        let _ = fs::remove_file(part_path);
        return Err(format!("Failed syncing downloaded update: {e}"));
    }
    drop(inner_file);

    if cancel_flag.load(Ordering::SeqCst) {
        let _ = fs::remove_file(part_path);
        on_progress(make_progress(
            "cancelled",
            0,
            downloaded_bytes,
            total_bytes,
            "Update download cancelled.",
        ));
        return Err("Update download cancelled.".into());
    }

    let effective_total = total_bytes.max(downloaded_bytes);
    if last_percent < 100 {
        on_progress(make_progress(
            "downloading",
            100,
            downloaded_bytes,
            effective_total,
            format!("Downloaded {asset_name}."),
        ));
    }

    Ok((downloaded_bytes, effective_total))
}

#[allow(clippy::too_many_arguments)]
pub async fn download_and_apply_core(
    req: &UpdateDownloadRequest,
    updates_dir: &Path,
    launcher_override: Option<PathBuf>,
    fallback_download_dir: Option<PathBuf>,
    api_override: Option<&str>,
    in_progress_flag: &AtomicBool,
    cancel_flag: &AtomicBool,
    mut on_progress: impl FnMut(UpdateProgressEvent),
    on_relaunch: impl FnOnce(&Path) -> Result<(), String>,
) -> Result<UpdateApplyResult, String> {
    let mut run_guard = UpdateRunGuard::acquire(in_progress_flag)?;

    if !is_newer_version(env!("CARGO_PKG_VERSION"), &req.latest_version) {
        return Err(format!(
            "Refusing update to '{}' (not newer than current v{}).",
            req.latest_version.trim(),
            env!("CARGO_PKG_VERSION")
        ));
    }

    let asset_name = validate_safe_asset_name(&req.asset_name)?;
    let sha_url = validate_download_url_with_override(&req.sha256_url, api_override)?;
    let asset_url = validate_download_url_with_override(&req.asset_download_url, api_override)?;

    cancel_flag.store(false, Ordering::SeqCst);

    on_progress(make_progress(
        "downloading",
        0,
        0,
        0,
        "Fetching SHA-256 checksum...",
    ));

    let expected_sha256 = match fetch_expected_sha256(&sha_url, &asset_name, api_override).await {
        Ok(sha) => sha,
        Err(err) => {
            on_progress(make_progress("error", 0, 0, 0, &err));
            return Err(err);
        }
    };

    if cancel_flag.load(Ordering::SeqCst) {
        on_progress(make_progress(
            "cancelled",
            0,
            0,
            0,
            "Update download cancelled.",
        ));
        return Err("Update download cancelled.".into());
    }

    fs::create_dir_all(updates_dir)
        .map_err(|e| format!("Failed preparing updates folder: {e}"))?;
    let part_path = updates_dir.join(format!("{asset_name}.part"));
    let _ = fs::remove_file(&part_path);

    let (downloaded_bytes, effective_total) = match stream_asset_to_part(
        &asset_url,
        &asset_name,
        &part_path,
        api_override,
        cancel_flag,
        &mut on_progress,
    )
    .await
    {
        Ok(counts) => counts,
        Err(err) => {
            let _ = fs::remove_file(&part_path);
            if !cancel_flag.load(Ordering::SeqCst) {
                on_progress(make_progress("error", 0, 0, 0, &err));
            }
            return Err(err);
        }
    };

    on_progress(make_progress(
        "verifying",
        100,
        downloaded_bytes,
        effective_total,
        "Verifying SHA-256 checksum and SFX integrity...",
    ));

    let verify_path = part_path.clone();
    let expected_clone = expected_sha256.clone();
    let verify_res =
        tokio::task::spawn_blocking(move || verify_sfx_artifact(&verify_path, &expected_clone))
            .await
            .map_err(|e| format!("Verification task failed: {e}"))?;

    if let Err(err) = verify_res {
        let _ = fs::remove_file(&part_path);
        on_progress(make_progress(
            "error",
            100,
            downloaded_bytes,
            effective_total,
            &err,
        ));
        return Err(err);
    }

    if let Some(launcher) = launcher_override {
        on_progress(make_progress(
            "applying",
            100,
            downloaded_bytes,
            effective_total,
            "Replacing launcher executable...",
        ));

        let launcher_clone = launcher.clone();
        let part_clone = part_path.clone();
        let sha_for_swap = expected_sha256.clone();
        let replace_res = tokio::task::spawn_blocking(move || {
            atomic_replace_launcher_inner(&launcher_clone, &part_clone, Some(&sha_for_swap))
        })
        .await
        .map_err(|e| format!("Replace task failed: {e}"))?;

        if let Err(err) = replace_res {
            let _ = fs::remove_file(&part_path);
            on_progress(make_progress(
                "error",
                100,
                downloaded_bytes,
                effective_total,
                &err,
            ));
            return Err(err);
        }

        if let Err(err) = on_relaunch(&launcher) {
            on_progress(make_progress(
                "error",
                100,
                downloaded_bytes,
                effective_total,
                &err,
            ));
            return Err(err);
        }

        on_progress(make_progress(
            "relaunching",
            100,
            downloaded_bytes,
            effective_total,
            "Relaunching LarcClipper Pro...",
        ));

        run_guard.keep_locked_until_exit();

        Ok(UpdateApplyResult {
            mode: "relaunching".to_string(),
            saved_path: None,
            release_url: req.release_url.clone(),
        })
    } else {
        let dest_dir = fallback_download_dir.unwrap_or_else(|| updates_dir.to_path_buf());
        let dest_path = dest_dir.join(&asset_name);
        let move_part = part_path.clone();
        let move_dest = dest_path.clone();
        let move_res =
            tokio::task::spawn_blocking(move || move_verified_to_downloads(&move_part, &move_dest))
                .await
                .map_err(|e| format!("Save installer task failed: {e}"))?;
        if let Err(err) = move_res {
            let _ = fs::remove_file(&part_path);
            on_progress(make_progress(
                "error",
                100,
                downloaded_bytes,
                effective_total,
                &err,
            ));
            return Err(err);
        }

        let saved_str = dest_path.to_string_lossy().into_owned();
        on_progress(make_progress(
            "fallback_saved",
            100,
            downloaded_bytes,
            effective_total,
            format!("Saved verified installer to {saved_str}"),
        ));

        Ok(UpdateApplyResult {
            mode: "downloaded".to_string(),
            saved_path: Some(saved_str),
            release_url: req.release_url.clone(),
        })
    }
}

#[cfg(not(test))]
pub async fn download_and_apply_update_async(
    app: AppHandle,
    req: UpdateDownloadRequest,
) -> Result<UpdateApplyResult, String> {
    let updates_dir = crate::config_store::app_data_dir().join("updates");
    let api_override = env_update_api_override();
    let launcher_override = tokio::task::spawn_blocking(detect_writable_launcher_exe)
        .await
        .ok()
        .flatten();

    download_and_apply_core(
        &req,
        &updates_dir,
        launcher_override,
        dirs::download_dir(),
        api_override.as_deref(),
        &UPDATE_IN_PROGRESS,
        &CANCEL_DOWNLOAD,
        |ev| {
            let _ = app.emit("app-update-progress", ev);
        },
        |launcher| {
            crate::sidecar::cancel_sidecar_jobs(None);

            let mut cmd = std::process::Command::new(launcher);
            if let Some(parent) = launcher.parent() {
                cmd.current_dir(parent);
            }
            cmd.spawn().map_err(|e| {
                format!(
                    "Update installed, but failed relaunching '{}': {e}",
                    launcher.display()
                )
            })?;

            let app_exit = app.clone();
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(150));
                app_exit.exit(0);
            });
            Ok(())
        },
    )
    .await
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
        assert!(validate_download_url("http://127.0.0.1:8080/SHA256SUMS.txt").is_err());
        assert!(validate_download_url("http://localhost:8080/SHA256SUMS.txt").is_err());
        assert!(validate_download_url("file:///C:/Windows/win.ini").is_err());
        assert!(validate_download_url("https://evil.com/payload.exe").is_err());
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

    #[test]
    fn validate_download_url_blocks_untrusted_https_and_loopback_without_override() {
        assert!(validate_download_url_with_override(
            "https://github.com/Larcel09/larcclipper-pro/releases/download/v0.5.1/LarcClipper-Pro-v0.5.1-windows-x64.exe",
            None
        )
        .is_ok());
        assert!(validate_download_url_with_override(
            "https://github.com/Larcel09/larcclipper-pro/releases/download/v0.5.1/SHA256SUMS.txt",
            None
        )
        .is_ok());

        // Without override, arbitrary HTTPS, foreign GitHub repo, loopback HTTP, file://, and traversal are rejected
        assert!(validate_download_url_with_override("https://evil.com/SHA256SUMS.txt", None).is_err());
        assert!(validate_download_url_with_override(
            "https://github.com/attacker/larcclipper-pro/releases/download/v0.5.1/SHA256SUMS.txt",
            None
        )
        .is_err());
        assert!(validate_download_url_with_override(
            "https://github.com/Larcel09/larcclipper-pro/releases/download/../../attacker/repo/x.exe",
            None
        )
        .is_err());
        // WHATWG URL normalization bypass payloads (.%2e, %2e., %2f, backslash) must be rejected
        for traversal in [
            "https://github.com/Larcel09/larcclipper-pro/releases/download/.%2e/.%2e/.%2e/.%2e/attacker/repo/releases/download/v1/evil.exe",
            "https://github.com/Larcel09/larcclipper-pro/releases/download/%2e./%2e./attacker/repo/x.exe",
            "https://github.com/Larcel09/larcclipper-pro/releases/download/v1/evil.exe?next=1#x",
            "https://github.com/Larcel09/larcclipper-pro/releases/download/v1\\evil.exe",
            "https://github.com/Larcel09/larcclipper-pro/releases/download/v1/sub/evil.exe",
            "https://user@github.com/Larcel09/larcclipper-pro/releases/download/v1/evil.exe",
        ] {
            assert!(
                validate_download_url_with_override(traversal, None).is_err(),
                "Expected traversal/spoofed URL to be rejected: {traversal}"
            );
        }
        assert!(validate_download_url_with_override("http://127.0.0.1:8080/SHA256SUMS.txt", None).is_err());
        assert!(validate_download_url_with_override("http://localhost:8080/SHA256SUMS.txt", None).is_err());
        assert!(validate_download_url_with_override("file:///C:/Windows/win.ini", None).is_err());

        // With explicit LARCCLIPPER_UPDATE_API_URL override, only the matching override origin (plus official repo) is allowed
        let override_url = Some("http://127.0.0.1:9000/releases/latest");
        assert!(validate_download_url_with_override(
            "http://127.0.0.1:9000/SHA256SUMS.txt",
            override_url
        )
        .is_ok());
        assert!(validate_download_url_with_override(
            "http://127.0.0.1:9001/SHA256SUMS.txt",
            override_url
        )
        .is_err());
        assert!(validate_download_url_with_override(
            "https://evil.com/SHA256SUMS.txt",
            override_url
        )
        .is_err());
    }

    fn serve_mock_routes(
        routes: Vec<(&'static str, Vec<u8>, usize)>,
    ) -> (String, std::thread::JoinHandle<()>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let owned_routes: Vec<(String, Vec<u8>, usize)> = routes
            .into_iter()
            .map(|(p, b, chunk)| (p.to_string(), b, chunk))
            .collect();
        let handle = std::thread::spawn(move || {
            for _ in 0..owned_routes.len() {
                let Ok((mut stream, _)) = listener.accept() else {
                    break;
                };
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let mut req_line = String::new();
                let _ = reader.read_line(&mut req_line);
                loop {
                    let mut line = String::new();
                    let n = reader.read_line(&mut line).unwrap_or(0);
                    if n == 0 || line == "\r\n" || line == "\n" {
                        break;
                    }
                }
                let path = req_line
                    .split_whitespace()
                    .nth(1)
                    .unwrap_or("/")
                    .to_string();
                if let Some((_, body, chunk_delay_ms)) =
                    owned_routes.iter().find(|(p, _, _)| p == &path)
                {
                    let header = format!(
                        "HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                        body.len()
                    );
                    let _ = stream.write_all(header.as_bytes());
                    if *chunk_delay_ms > 0 {
                        let mid = body.len() / 2;
                        let _ = stream.write_all(&body[..mid]);
                        let _ = stream.flush();
                        std::thread::sleep(Duration::from_millis(*chunk_delay_ms as u64));
                        let _ = stream.write_all(&body[mid..]);
                    } else {
                        let _ = stream.write_all(body);
                    }
                    let _ = stream.flush();
                } else {
                    let _ = stream.write_all(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                    let _ = stream.flush();
                }
            }
        });
        (format!("http://{addr}"), handle)
    }

    #[test]
    fn end_to_end_pipeline_cleans_part_on_failures_and_supports_self_replace_and_fallback() {
        let tmp = make_temp_dir("larc_upd_e2e");
        let updates_dir = tmp.join("updates");
        let launcher_dir = tmp.join("install");
        let downloads_dir = tmp.join("downloads");
        fs::create_dir_all(&updates_dir).unwrap();
        fs::create_dir_all(&launcher_dir).unwrap();
        fs::create_dir_all(&downloads_dir).unwrap();

        let launcher = launcher_dir.join("LarcClipper Pro.exe");
        fs::write(&launcher, b"OLD_LAUNCHER_BYTES").unwrap();

        let asset_name = "LarcClipper-Pro-v99.0.0-windows-x64.exe";
        let valid_sfx = build_fake_sfx(
            &[
                ("larcclipper-app.exe", b"NEW_APP"),
                ("sidecar/larcclipper-sidecar.exe", b"NEW_SIDECAR"),
            ],
            true,
        );
        let valid_sha = sha256_hex(&valid_sfx);

        let rt = tokio::runtime::Runtime::new().unwrap();

        // 1. Missing asset entry in SHA256SUMS.txt -> fails fast, no .part left, launcher intact
        let (base1, h1) = serve_mock_routes(vec![(
            "/SHA256SUMS.txt",
            format!("{valid_sha}  Other.exe\n").into_bytes(),
            0,
        )]);
        let req1 = UpdateDownloadRequest {
            latest_version: "99.0.0".into(),
            asset_name: asset_name.into(),
            asset_download_url: format!("{base1}/{asset_name}"),
            sha256_url: format!("{base1}/SHA256SUMS.txt"),
            release_url: "https://github.com/Larcel09/larcclipper-pro/releases/tag/v99.0.0".into(),
        };
        let mut ev1 = Vec::new();
        let guard1 = AtomicBool::new(false);
        let cancel1 = AtomicBool::new(false);
        let res1 = rt.block_on(download_and_apply_core(
            &req1,
            &updates_dir,
            Some(launcher.clone()),
            Some(downloads_dir.clone()),
            Some(&format!("{base1}/releases/latest")),
            &guard1,
            &cancel1,
            |e| ev1.push(e),
            |_| Ok(()),
        ));
        let _ = h1.join();
        assert!(res1.is_err());
        assert!(!updates_dir.join(format!("{asset_name}.part")).exists());
        assert_eq!(fs::read(&launcher).unwrap(), b"OLD_LAUNCHER_BYTES");
        assert!(ev1.iter().any(|e| e.stage == "error"));

        // 2. SHA-256 mismatch -> downloads .part, fails verify, deletes .part, launcher intact
        let mut tampered_sfx = valid_sfx.clone();
        let last = tampered_sfx.len() - 1;
        tampered_sfx[last] ^= 0x55;
        let (base2, h2) = serve_mock_routes(vec![
            (
                "/SHA256SUMS.txt",
                format!("{valid_sha}  {asset_name}\n").into_bytes(),
                0,
            ),
            ("/LarcClipper-Pro-v99.0.0-windows-x64.exe", tampered_sfx, 0),
        ]);
        let req2 = UpdateDownloadRequest {
            asset_download_url: format!("{base2}/{asset_name}"),
            sha256_url: format!("{base2}/SHA256SUMS.txt"),
            ..req1.clone()
        };
        let mut ev2 = Vec::new();
        let guard2 = AtomicBool::new(false);
        let cancel2 = AtomicBool::new(false);
        let res2 = rt.block_on(download_and_apply_core(
            &req2,
            &updates_dir,
            Some(launcher.clone()),
            Some(downloads_dir.clone()),
            Some(&format!("{base2}/releases/latest")),
            &guard2,
            &cancel2,
            |e| ev2.push(e),
            |_| Ok(()),
        ));
        let _ = h2.join();
        assert!(res2.is_err());
        assert!(!updates_dir.join(format!("{asset_name}.part")).exists());
        assert_eq!(fs::read(&launcher).unwrap(), b"OLD_LAUNCHER_BYTES");
        assert!(ev2.iter().any(|e| e.stage == "error"));

        // 3. Non-SFX payload with matching SHA-256 -> fails ZIP/SFX verify, deletes .part, launcher intact
        let non_sfx = b"MZ_TRUNCATED_NOT_A_ZIP_SFX".to_vec();
        let non_sfx_sha = sha256_hex(&non_sfx);
        let (base3, h3) = serve_mock_routes(vec![
            (
                "/SHA256SUMS.txt",
                format!("{non_sfx_sha}  {asset_name}\n").into_bytes(),
                0,
            ),
            ("/LarcClipper-Pro-v99.0.0-windows-x64.exe", non_sfx, 0),
        ]);
        let req3 = UpdateDownloadRequest {
            asset_download_url: format!("{base3}/{asset_name}"),
            sha256_url: format!("{base3}/SHA256SUMS.txt"),
            ..req1.clone()
        };
        let mut ev3 = Vec::new();
        let guard3 = AtomicBool::new(false);
        let cancel3 = AtomicBool::new(false);
        let res3 = rt.block_on(download_and_apply_core(
            &req3,
            &updates_dir,
            Some(launcher.clone()),
            Some(downloads_dir.clone()),
            Some(&format!("{base3}/releases/latest")),
            &guard3,
            &cancel3,
            |e| ev3.push(e),
            |_| Ok(()),
        ));
        let _ = h3.join();
        assert!(res3.is_err());
        assert!(!updates_dir.join(format!("{asset_name}.part")).exists());
        assert_eq!(fs::read(&launcher).unwrap(), b"OLD_LAUNCHER_BYTES");
        assert!(ev3.iter().any(|e| e.stage == "error"));

        // 4. Valid SFX with writable launcher -> swaps exe + creates .old + deletes .part + triggers relaunch
        let (base4, h4) = serve_mock_routes(vec![
            (
                "/SHA256SUMS.txt",
                format!("{valid_sha}  {asset_name}\n").into_bytes(),
                0,
            ),
            ("/LarcClipper-Pro-v99.0.0-windows-x64.exe", valid_sfx.clone(), 0),
        ]);
        let req4 = UpdateDownloadRequest {
            asset_download_url: format!("{base4}/{asset_name}"),
            sha256_url: format!("{base4}/SHA256SUMS.txt"),
            ..req1.clone()
        };
        let mut ev4 = Vec::new();
        let mut relaunched = false;
        let guard4 = AtomicBool::new(false);
        let cancel4 = AtomicBool::new(false);
        let res4 = rt
            .block_on(download_and_apply_core(
                &req4,
                &updates_dir,
                Some(launcher.clone()),
                Some(downloads_dir.clone()),
                Some(&format!("{base4}/releases/latest")),
                &guard4,
                &cancel4,
                |e| ev4.push(e),
                |p| {
                    assert_eq!(p, launcher.as_path());
                    relaunched = true;
                    Ok(())
                },
            ))
            .unwrap();
        let _ = h4.join();
        assert_eq!(res4.mode, "relaunching");
        assert!(res4.saved_path.is_none());
        assert!(relaunched);
        assert_eq!(fs::read(&launcher).unwrap(), valid_sfx);
        assert_eq!(
            fs::read(launcher_dir.join("LarcClipper Pro.exe.old")).unwrap(),
            b"OLD_LAUNCHER_BYTES"
        );
        assert!(!updates_dir.join(format!("{asset_name}.part")).exists());
        assert!(ev4.iter().any(|e| e.stage == "relaunching"));

        // 5. Fallback mode (launcher = None) -> saves verified installer to downloads_dir
        let (base5, h5) = serve_mock_routes(vec![
            (
                "/SHA256SUMS.txt",
                format!("{valid_sha}  {asset_name}\n").into_bytes(),
                0,
            ),
            ("/LarcClipper-Pro-v99.0.0-windows-x64.exe", valid_sfx.clone(), 0),
        ]);
        let req5 = UpdateDownloadRequest {
            asset_download_url: format!("{base5}/{asset_name}"),
            sha256_url: format!("{base5}/SHA256SUMS.txt"),
            ..req1
        };
        let mut ev5 = Vec::new();
        let guard5 = AtomicBool::new(false);
        let cancel5 = AtomicBool::new(false);
        let res5 = rt
            .block_on(download_and_apply_core(
                &req5,
                &updates_dir,
                None,
                Some(downloads_dir.clone()),
                Some(&format!("{base5}/releases/latest")),
                &guard5,
                &cancel5,
                |e| ev5.push(e),
                |_| panic!("relaunch should not run in fallback mode"),
            ))
            .unwrap();
        let _ = h5.join();
        assert_eq!(res5.mode, "downloaded");
        let saved = PathBuf::from(res5.saved_path.unwrap());
        assert_eq!(saved, downloads_dir.join(asset_name));
        assert_eq!(fs::read(&saved).unwrap(), valid_sfx);
        assert!(!updates_dir.join(format!("{asset_name}.part")).exists());
        assert!(ev5.iter().any(|e| e.stage == "fallback_saved"));
        assert!(!guard5.load(Ordering::SeqCst));

        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn mid_stream_cancellation_and_concurrency_guard_preserve_part_and_launcher() {
        let tmp = make_temp_dir("larc_upd_cancel_conc");
        let updates_dir = tmp.join("updates");
        let launcher_dir = tmp.join("install");
        fs::create_dir_all(&updates_dir).unwrap();
        fs::create_dir_all(&launcher_dir).unwrap();

        let launcher = launcher_dir.join("LarcClipper Pro.exe");
        fs::write(&launcher, b"EXISTING_LAUNCHER").unwrap();

        let asset_name = "LarcClipper-Pro-v99.0.0-windows-x64.exe";
        let payload = build_fake_sfx(
            &[
                ("larcclipper-app.exe", &vec![b'A'; 128 * 1024]),
                ("sidecar/larcclipper-sidecar.exe", b"SIDECAR"),
            ],
            true,
        );
        let sha = sha256_hex(&payload);
        let (base, h) = serve_mock_routes(vec![
            (
                "/SHA256SUMS.txt",
                format!("{sha}  {asset_name}\n").into_bytes(),
                0,
            ),
            ("/LarcClipper-Pro-v99.0.0-windows-x64.exe", payload, 200),
        ]);

        let req = UpdateDownloadRequest {
            latest_version: "99.0.0".into(),
            asset_name: asset_name.into(),
            asset_download_url: format!("{base}/{asset_name}"),
            sha256_url: format!("{base}/SHA256SUMS.txt"),
            release_url: "https://github.com/Larcel09/larcclipper-pro/releases/tag/v99.0.0".into(),
        };

        let rt = tokio::runtime::Runtime::new().unwrap();
        let guard = std::sync::Arc::new(AtomicBool::new(false));
        let cancel = std::sync::Arc::new(AtomicBool::new(false));
        let events = std::sync::Arc::new(std::sync::Mutex::new(Vec::new()));
        let saw_concurrent_rejection = std::sync::Arc::new(AtomicBool::new(false));

        let part_file = updates_dir.join(format!("{asset_name}.part"));
        let res = rt.block_on(async {
            let (tx_active, rx_active) = tokio::sync::oneshot::channel::<()>();
            let tx_cell = std::sync::Mutex::new(Some(tx_active));

            let req_primary = req.clone();
            let updates_primary = updates_dir.clone();
            let launcher_primary = launcher.clone();
            let api_override = format!("{base}/releases/latest");
            let guard_primary = guard.clone();
            let cancel_primary = cancel.clone();
            let events_primary = events.clone();

            let primary_fut = tokio::spawn(async move {
                download_and_apply_core(
                    &req_primary,
                    &updates_primary,
                    Some(launcher_primary),
                    None,
                    Some(&api_override),
                    &guard_primary,
                    &cancel_primary,
                    |ev| {
                        if ev.stage == "downloading" && ev.downloaded_bytes > 0 {
                            if let Some(tx) = tx_cell.lock().unwrap().take() {
                                let _ = tx.send(());
                            }
                        }
                        events_primary.lock().unwrap().push(ev);
                    },
                    |_| Ok(()),
                )
                .await
            });

            // Wait until the first update is actively streaming chunks to `.part`
            rx_active.await.unwrap();
            assert!(part_file.is_file(), "Active update should have created .part");

            // A concurrent call to `download_and_apply_core` must be rejected immediately
            // without resetting `cancel` or deleting the active `.part`.
            let mut duplicate_events = Vec::new();
            let dup_res = download_and_apply_core(
                &req,
                &updates_dir,
                Some(launcher.clone()),
                None,
                Some(&format!("{base}/releases/latest")),
                &guard,
                &cancel,
                |ev| duplicate_events.push(ev),
                |_| Ok(()),
            )
            .await;
            assert!(dup_res.is_err());
            assert!(dup_res.unwrap_err().contains("already in progress"));
            assert!(duplicate_events.is_empty(), "Duplicate caller must not emit progress events");
            assert!(part_file.is_file(), "Rejected duplicate call must not delete active .part");
            saw_concurrent_rejection.store(true, Ordering::SeqCst);

            // Now cancel the active first download mid-stream
            cancel.store(true, Ordering::SeqCst);
            primary_fut.await.unwrap()
        });
        let _ = h.join();

        assert!(saw_concurrent_rejection.load(Ordering::SeqCst));
        assert!(res.is_err());
        assert!(!guard.load(Ordering::SeqCst), "Guard must reset on cancel");
        assert!(
            !part_file.exists(),
            ".part file must be deleted on mid-stream cancellation"
        );
        assert_eq!(fs::read(&launcher).unwrap(), b"EXISTING_LAUNCHER");
        assert!(events.lock().unwrap().iter().any(|e| e.stage == "cancelled"));

        let _ = fs::remove_dir_all(&tmp);
    }
}
