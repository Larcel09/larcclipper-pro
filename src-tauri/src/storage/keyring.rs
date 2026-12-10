const SERVICE_NAME: &str = "com.larcclipper.pro";
const ALLOWED_SECRET_KEYS: &[&str] = &[
    "ai_api_key",
    "elevenlabs_api_key",
];

pub fn is_allowed_secret_key(key: &str) -> bool {
    ALLOWED_SECRET_KEYS.contains(&key)
}

pub fn set_secret(key: &str, value: &str) -> Result<(), String> {
    if !is_allowed_secret_key(key) {
        return Err(format!("Unknown secret key '{key}'."));
    }
    let entry = keyring::Entry::new(SERVICE_NAME, key).map_err(|e| e.to_string())?;
    if value.trim().is_empty() {
        match entry.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => return Ok(()),
            Err(e) => return Err(e.to_string()),
        }
    }
    entry.set_password(value).map_err(|e| e.to_string())
}

pub fn get_secret(key: &str) -> Result<Option<String>, String> {
    if !is_allowed_secret_key(key) {
        return Err(format!("Unknown secret key '{key}'."));
    }
    let entry = keyring::Entry::new(SERVICE_NAME, key).map_err(|e| e.to_string())?;
    match entry.get_password() {
        Ok(secret) => Ok(Some(secret)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(e) => Err(e.to_string()),
    }
}

pub fn has_secret(key: &str) -> bool {
    matches!(get_secret(key), Ok(Some(v)) if !v.trim().is_empty())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn secret_key_allowlist_blocks_arbitrary_keys() {
        assert!(is_allowed_secret_key("ai_api_key"));
        assert!(is_allowed_secret_key("elevenlabs_api_key"));
        assert!(!is_allowed_secret_key("repliz_access_key"));
        assert!(!is_allowed_secret_key("repliz_secret_key"));
        assert!(!is_allowed_secret_key("s3_access_key_id"));
        assert!(!is_allowed_secret_key("s3_secret_access_key"));
        assert!(!is_allowed_secret_key("arbitrary_key"));
        assert!(set_secret("repliz_access_key", "val").is_err());
        assert!(set_secret("s3_access_key_id", "val").is_err());
        assert!(get_secret("repliz_access_key").is_err());
        assert!(get_secret("s3_access_key_id").is_err());
        assert!(set_secret("arbitrary_key", "val").is_err());
        assert!(get_secret("arbitrary_key").is_err());
    }
}
