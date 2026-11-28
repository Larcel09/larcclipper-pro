use crate::error::{StudioError, StudioResult};

const SERVICE_NAME: &str = "com.larcclipper.pro";

pub fn set_secret(key: &str, value: &str) -> StudioResult<()> {
    let entry = keyring::Entry::new(SERVICE_NAME, key)
        .map_err(|e| StudioError::Keyring(e.to_string()))?;
    if value.trim().is_empty() {
        let _ = entry.delete_credential();
        return Ok(());
    }
    entry
        .set_password(value)
        .map_err(|e| StudioError::Keyring(e.to_string()))
}

pub fn get_secret(key: &str) -> StudioResult<Option<String>> {
    let entry = keyring::Entry::new(SERVICE_NAME, key)
        .map_err(|e| StudioError::Keyring(e.to_string()))?;
    match entry.get_password() {
        Ok(secret) => Ok(Some(secret)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(e) => Err(StudioError::Keyring(e.to_string())),
    }
}

pub fn has_secret(key: &str) -> bool {
    matches!(get_secret(key), Ok(Some(v)) if !v.trim().is_empty())
}
