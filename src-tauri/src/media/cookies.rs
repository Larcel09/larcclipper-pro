use std::fs;
use std::path::Path;

use crate::error::StudioResult;
use crate::models::CookiesStatus;

const REQUIRED_COOKIES: &[&str] = &["SID", "HSID", "SSID", "APISID", "SAPISID", "LOGIN_INFO"];
const SECURE_PREFIXES: &[&str] = &["__Secure-1P", "__Secure-3P", "__Secure-"];

pub fn validate_cookies_content(content: &str) -> (bool, Vec<String>, String) {
    let mut found = Vec::new();
    for key in REQUIRED_COOKIES {
        let plain_tab = format!("\t{key}\t");
        let plain_end = format!("\t{key}");
        if content.contains(&plain_tab) || content.ends_with(&plain_end) {
            found.push((*key).to_string());
            continue;
        }
        for prefix in SECURE_PREFIXES {
            let secure = format!("{prefix}{key}");
            let sec_tab = format!("\t{secure}\t");
            let sec_end = format!("\t{secure}");
            if content.contains(&sec_tab) || content.ends_with(&sec_end) {
                found.push(secure);
                break;
            }
        }
    }

    if found.is_empty() {
        (
            false,
            found,
            "Invalid cookies.txt — tidak ditemukan cookie autentikasi YouTube (SID, HSID, SSID, APISID, SAPISID, LOGIN_INFO).".into(),
        )
    } else {
        (true, found, "Cookies YouTube aktif & tervalidasi (1080p siap).".into())
    }
}

pub fn inspect_cookies_file(path: &Path) -> CookiesStatus {
    let path_str = path.to_string_lossy().into_owned();
    if !path.is_file() {
        return CookiesStatus {
            valid: false,
            path: path_str,
            found_keys: Vec::new(),
            message: "cookies.txt belum diunggah (maks 480p tanpa cookies).".into(),
        };
    }
    match fs::read_to_string(path) {
        Ok(content) => {
            let (valid, found_keys, message) = validate_cookies_content(&content);
            CookiesStatus {
                valid,
                path: path_str,
                found_keys,
                message,
            }
        }
        Err(e) => CookiesStatus {
            valid: false,
            path: path_str,
            found_keys: Vec::new(),
            message: format!("Gagal membaca cookies.txt: {e}"),
        },
    }
}

pub fn save_and_validate_cookies(dest: &Path, raw_content: &str) -> StudioResult<CookiesStatus> {
    let (valid, found_keys, message) = validate_cookies_content(raw_content);
    if valid {
        if let Some(parent) = dest.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::write(dest, raw_content)?;
    }
    Ok(CookiesStatus {
        valid,
        path: dest.to_string_lossy().into_owned(),
        found_keys,
        message,
    })
}

pub fn delete_cookies(dest: &Path) -> StudioResult<()> {
    if dest.exists() {
        fs::remove_file(dest)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_plain_and_secure_youtube_cookies() {
        let valid_netscape = ".youtube.com\tTRUE\t/\tTRUE\t1999999999\t__Secure-3PSID\tabc123\n.youtube.com\tTRUE\t/\tTRUE\t1999999999\tLOGIN_INFO\txyz\n";
        let (ok, keys, _) = validate_cookies_content(valid_netscape);
        assert!(ok);
        assert!(keys.iter().any(|k| k == "__Secure-3PSID"));
        assert!(keys.iter().any(|k| k == "LOGIN_INFO"));

        let (bad_ok, _, _) = validate_cookies_content(".example.com\tTRUE\t/\tFALSE\t0\tFOO\tbar\n");
        assert!(!bad_ok);
    }
}
