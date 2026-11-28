use std::path::{Path, PathBuf};

use tokio::process::Command;

use crate::error::{StudioError, StudioResult};
use crate::media::binaries::{configure_hidden_command, resolve_binary};

/// Runs standalone `whisper-cli` (whisper.cpp GGML binary — zero Python!) to transcribe
/// a local audio/video track into `.srt` + word-level `.json`.
pub async fn transcribe_with_whisper_cli(
    audio_wav_path: &Path,
    model_path: &Path,
    language: &str,
    output_prefix: &Path,
) -> StudioResult<PathBuf> {
    let bin = resolve_binary("whisper-cli").ok_or_else(|| {
        StudioError::Process(
            "whisper-cli not found. Download it in Settings → Dependencies for offline transcription."
                .into(),
        )
    })?;
    if !model_path.is_file() {
        return Err(StudioError::Validation(format!(
            "Whisper GGML model not found at {}",
            model_path.display()
        )));
    }

    let mut cmd = Command::new(bin);
    cmd.arg("-m")
        .arg(model_path)
        .arg("-f")
        .arg(audio_wav_path)
        .arg("-l")
        .arg(if language == "auto" { "auto" } else { language })
        .arg("-osrt")
        .arg("-ojf")
        .arg("-of")
        .arg(output_prefix);
    configure_hidden_command(&mut cmd);

    let out = cmd.output().await?;
    if !out.status.success() {
        let err = String::from_utf8_lossy(&out.stderr);
        return Err(StudioError::Process(format!(
            "Local Whisper failed: {}",
            err.lines().last().unwrap_or("unknown")
        )));
    }

    Ok(PathBuf::from(format!("{}.srt", output_prefix.to_string_lossy())))
}
