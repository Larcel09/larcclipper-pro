use thiserror::Error;

#[derive(Debug, Error)]
pub enum StudioError {
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),

    #[error("Database error: {0}")]
    Db(#[from] rusqlite::Error),

    #[error("HTTP error: {0}")]
    Http(#[from] reqwest::Error),

    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),

    #[error("Keyring error: {0}")]
    Keyring(String),

    #[error("External tool error: {0}")]
    Process(String),

    #[error("Validation error: {0}")]
    Validation(String),

    #[error("AI provider error: {0}")]
    Ai(String),

    #[error("Cancelled by user")]
    Cancelled,
}

pub type StudioResult<T> = Result<T, StudioError>;

impl From<StudioError> for String {
    fn from(err: StudioError) -> Self {
        err.to_string()
    }
}
