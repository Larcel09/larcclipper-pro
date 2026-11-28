use serde_json::{Map, Value};

use crate::error::StudioResult;
use crate::models::WordTiming;

const MAX_WORD_DURATION: f64 = 1.2;
const LAST_WORD_DURATION: f64 = 0.5;

/// Find original-language auto-caption track (`*-orig`), which carries genuine per-word timing.
pub fn find_orig_caption_code(automatic_captions: &Map<String, Value>) -> Option<String> {
    automatic_captions
        .keys()
        .find(|code| code.ends_with("-orig"))
        .cloned()
}

/// Pure Rust port of Cuplik's `parse_json3_words`: parses YouTube JSON3 caption JSON
/// into a sorted, gap-clamped word-level timestamp list.
pub fn parse_json3_words(json_str: &str) -> StudioResult<Vec<WordTiming>> {
    let data: Value = serde_json::from_str(json_str)?;
    let mut raw: Vec<(String, i64)> = Vec::new();

    if let Some(events) = data.get("events").and_then(|e| e.as_array()) {
        for event in events {
            let Some(segs) = event.get("segs").and_then(|s| s.as_array()) else {
                continue;
            };
            let event_start_ms = event.get("tStartMs").and_then(|v| v.as_i64()).unwrap_or(0);
            for seg in segs {
                let text = seg.get("utf8").and_then(|v| v.as_str()).unwrap_or("");
                let trimmed = text.trim();
                if trimmed.is_empty() {
                    continue;
                }
                let offset_ms = seg.get("tOffsetMs").and_then(|v| v.as_i64()).unwrap_or(0);
                raw.push((trimmed.to_string(), event_start_ms + offset_ms));
            }
        }
    }

    if raw.is_empty() {
        return Ok(Vec::new());
    }

    raw.sort_by_key(|(_, ms)| *ms);

    let mut words = Vec::with_capacity(raw.len());
    for i in 0..raw.len() {
        let start = (raw[i].1 as f64) / 1000.0;
        let mut end = if i + 1 < raw.len() {
            (raw[i + 1].1 as f64) / 1000.0
        } else {
            start + LAST_WORD_DURATION
        };
        if end <= start {
            end = start + LAST_WORD_DURATION;
        }
        if end - start > MAX_WORD_DURATION {
            end = start + MAX_WORD_DURATION;
        }
        words.push(WordTiming {
            word: raw[i].0.clone(),
            start,
            end,
        });
    }
    Ok(words)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_json3_words_and_clamps_long_silence_gaps() {
        let sample = r#"{
          "events": [
            { "tStartMs": 6000, "segs": [
              {"utf8": "Gue ", "tOffsetMs": 0},
              {"utf8": "\n", "tOffsetMs": 100},
              {"utf8": "percaya", "tOffsetMs": 400}
            ]},
            { "tStartMs": 12000, "segs": [
              {"utf8": "diri", "tOffsetMs": 0}
            ]}
          ]
        }"#;
        let words = parse_json3_words(sample).unwrap();
        assert_eq!(words.len(), 3);
        assert_eq!(words[0].word, "Gue");
        assert!((words[0].start - 6.0).abs() < 0.001);
        assert!((words[0].end - 6.4).abs() < 0.001);
        // Gap 6.4 -> 12.0 is clamped to 1.2s
        assert!((words[1].end - 7.6).abs() < 0.001);
        // Last word gets 0.5s fallback
        assert!((words[2].end - 12.5).abs() < 0.001);
    }
}
