use crate::error::{StudioError, StudioResult};

#[derive(Debug, Clone, PartialEq)]
pub struct SrtCue {
    pub index: usize,
    pub start_sec: f64,
    pub end_sec: f64,
    pub text: String,
}

/// Parses `HH:MM:SS,mmm`, `HH:MM:SS.mmm`, or `MM:SS` into seconds.
pub fn parse_srt_timestamp(raw: &str) -> StudioResult<f64> {
    let trimmed = raw.trim().replace(',', ".");
    let parts: Vec<&str> = trimmed.split(':').collect();
    match parts.len() {
        3 => {
            let h: f64 = parts[0]
                .parse()
                .map_err(|_| StudioError::Validation(format!("Invalid hours: {raw}")))?;
            let m: f64 = parts[1]
                .parse()
                .map_err(|_| StudioError::Validation(format!("Invalid minutes: {raw}")))?;
            let s: f64 = parts[2]
                .parse()
                .map_err(|_| StudioError::Validation(format!("Invalid seconds: {raw}")))?;
            Ok(h * 3600.0 + m * 60.0 + s)
        }
        2 => {
            let m: f64 = parts[0]
                .parse()
                .map_err(|_| StudioError::Validation(format!("Invalid minutes: {raw}")))?;
            let s: f64 = parts[1]
                .parse()
                .map_err(|_| StudioError::Validation(format!("Invalid seconds: {raw}")))?;
            Ok(m * 60.0 + s)
        }
        _ => Err(StudioError::Validation(format!(
            "Unsupported timestamp format: {raw}"
        ))),
    }
}

pub fn format_srt_timestamp(sec: f64) -> String {
    let total_ms = (sec.max(0.0) * 1000.0).round() as u64;
    let h = total_ms / 3_600_000;
    let m = (total_ms % 3_600_000) / 60_000;
    let s = (total_ms % 60_000) / 1000;
    let ms = total_ms % 1000;
    format!("{h:02}:{m:02}:{s:02},{ms:03}")
}

pub fn parse_srt(content: &str) -> Vec<SrtCue> {
    let normalized = content.replace("\r\n", "\n");
    let mut cues = Vec::new();
    for block in normalized.split("\n\n") {
        let lines: Vec<&str> = block.lines().map(str::trim).filter(|l| !l.is_empty()).collect();
        if lines.len() < 2 {
            continue;
        }
        let arrow_idx = lines.iter().position(|l| l.contains("-->"));
        let Some(t_idx) = arrow_idx else { continue };
        let times: Vec<&str> = lines[t_idx].split("-->").collect();
        if times.len() != 2 {
            continue;
        }
        let (Ok(start), Ok(end)) = (parse_srt_timestamp(times[0]), parse_srt_timestamp(times[1]))
        else {
            continue;
        };
        let text = lines[t_idx + 1..].join(" ");
        cues.push(SrtCue {
            index: cues.len() + 1,
            start_sec: start,
            end_sec: end,
            text,
        });
    }
    cues
}

pub fn format_transcript_for_ai(cues: &[SrtCue], range: Option<(f64, f64)>) -> String {
    cues.iter()
        .filter(|c| match range {
            Some((min_s, max_s)) => c.end_sec >= min_s && c.start_sec <= max_s,
            None => true,
        })
        .map(|c| {
            format!(
                "[{} -> {}] {}",
                format_srt_timestamp(c.start_sec),
                format_srt_timestamp(c.end_sec),
                c.text
            )
        })
        .collect::<Vec<_>>()
        .join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_and_formats_srt_cues_with_range_filter() {
        let raw = "1\n00:12:15,000 --> 00:12:25,500\nGue terlalu percaya diri\n\n2\n00:36:20,000 --> 00:36:35,000\nKerja buat bank!\n";
        let cues = parse_srt(raw);
        assert_eq!(cues.len(), 2);
        assert!((cues[0].start_sec - 735.0).abs() < 0.01);
        assert_eq!(format_srt_timestamp(735.0), "00:12:15,000");

        let only_first = format_transcript_for_ai(&cues, Some((700.0, 800.0)));
        assert!(only_first.contains("Gue terlalu percaya diri"));
        assert!(!only_first.contains("Kerja buat bank!"));
    }
}
