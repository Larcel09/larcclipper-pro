use std::time::{Duration, Instant};

use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::ai::prompts::{
    build_highlight_prompt, duration_bounds, matches_requested_range, parse_requested_ranges,
    PromptBuildParams, DEFAULT_TEMPERATURE, DIRECTED_TEMPERATURE,
};
use crate::error::{StudioError, StudioResult};
use crate::models::{DurationPreset, HighlightDto, RawAiHighlight};
use crate::subtitles::srt::parse_srt_timestamp;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AiRequestConfig {
    pub api_key: String,
    pub base_url: String,
    pub model: String,
    pub fallback_models: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ConnectionTestResult {
    pub ok: bool,
    pub latency_ms: u64,
    pub model_used: String,
    pub message: String,
}

fn build_http_client(timeout_secs: u64) -> StudioResult<Client> {
    Ok(Client::builder()
        .timeout(Duration::from_secs(timeout_secs))
        .build()?)
}

fn normalize_base(base_url: &str) -> String {
    base_url.trim_end_matches('/').to_string()
}

pub async fn list_models(api_key: &str, base_url: &str) -> StudioResult<Vec<String>> {
    let client = build_http_client(20)?;
    let url = format!("{}/models", normalize_base(base_url));
    let mut req = client.get(&url);
    if !api_key.trim().is_empty() {
        req = req.bearer_auth(api_key.trim());
    }
    let resp = req.send().await?;
    if !resp.status().is_success() {
        return Err(StudioError::Ai(format!(
            "Failed to fetch models: HTTP {}",
            resp.status()
        )));
    }
    let payload: Value = resp.json().await?;
    let mut models: Vec<String> = payload
        .get("data")
        .and_then(|d| d.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|m| m.get("id").and_then(|id| id.as_str()))
                .map(|id| id.strip_prefix("models/").unwrap_or(id).to_string())
                .collect()
        })
        .unwrap_or_default();
    models.sort();
    models.dedup();
    Ok(models)
}

pub async fn test_connection(
    api_key: &str,
    base_url: &str,
    model: &str,
) -> StudioResult<ConnectionTestResult> {
    let started = Instant::now();
    let client = build_http_client(25)?;
    let url = format!("{}/chat/completions", normalize_base(base_url));
    let body = json!({
        "model": model,
        "messages": [{"role": "user", "content": "Reply with OK"}],
        "max_tokens": 8
    });
    let mut req = client.post(&url).json(&body);
    if !api_key.trim().is_empty() {
        req = req.bearer_auth(api_key.trim());
    }
    let resp = req.send().await?;
    let latency = started.elapsed().as_millis() as u64;
    if !resp.status().is_success() {
        let code = resp.status();
        let text = resp.text().await.unwrap_or_default();
        return Err(StudioError::Ai(format!("HTTP {code}: {}", &text[..text.len().min(200)])));
    }
    Ok(ConnectionTestResult {
        ok: true,
        latency_ms: latency,
        model_used: model.to_string(),
        message: format!("Connected to {model} ({latency} ms)"),
    })
}

/// Calls OpenAI-compatible chat completions with automatic multi-model fallback
/// (on HTTP 429 / 500 / 502 / 503 / 504 or connection failures).
pub async fn find_highlights_with_fallback(
    cfg: &AiRequestConfig,
    transcript: &str,
    video_context: &str,
    num_clips: usize,
    output_language: &str,
    duration_preset: DurationPreset,
    user_direction: Option<&str>,
    custom_template: Option<&str>,
) -> StudioResult<(Vec<HighlightDto>, String)> {
    // Request a few extra clips so invalid-duration ones can be dropped cleanly (matches Cuplik)
    let request_clips = num_clips + 3;
    let prompt = build_highlight_prompt(PromptBuildParams {
        num_clips: request_clips,
        output_language,
        video_context,
        transcript,
        duration_preset: duration_preset.clone(),
        user_direction,
        custom_template,
    });

    let temperature = if user_direction.map(str::trim).filter(|s| !s.is_empty()).is_some() {
        DIRECTED_TEMPERATURE
    } else {
        DEFAULT_TEMPERATURE
    };

    let mut candidates = Vec::with_capacity(1 + cfg.fallback_models.len());
    candidates.push(cfg.model.clone());
    for fb in &cfg.fallback_models {
        if !fb.trim().is_empty() && !candidates.contains(fb) {
            candidates.push(fb.clone());
        }
    }

    let client = build_http_client(180)?;
    let url = format!("{}/chat/completions", normalize_base(&cfg.base_url));
    let mut last_err = String::new();

    for model_name in candidates {
        let body = json!({
            "model": model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature
        });
        let mut req = client.post(&url).json(&body);
        if !cfg.api_key.trim().is_empty() {
            req = req.bearer_auth(cfg.api_key.trim());
        }
        let resp = match req.send().await {
            Ok(r) => r,
            Err(e) => {
                last_err = format!("Model {model_name} connection error: {e}");
                continue;
            }
        };
        let status = resp.status();
        if !status.is_success() {
            let err_text = resp.text().await.unwrap_or_default();
            last_err = format!(
                "Model {model_name} HTTP {status}: {}",
                &err_text[..err_text.len().min(220)]
            );
            // Retry next fallback model on rate limits or transient server errors
            if matches!(status.as_u16(), 429 | 500 | 502 | 503 | 504) {
                continue;
            }
            return Err(StudioError::Ai(last_err));
        }

        let payload: Value = resp.json().await?;
        let content = payload
            .pointer("/choices/0/message/content")
            .and_then(|v| v.as_str())
            .ok_or_else(|| StudioError::Ai("API response missing choices[0].message.content".into()))?;

        let raw_list = parse_highlights_json_salvage(content)?;
        let requested_ranges = parse_requested_ranges(user_direction);
        let validated = validate_highlights(raw_list, num_clips, &duration_preset, &requested_ranges);
        return Ok((validated, model_name));
    }

    Err(StudioError::Ai(format!(
        "All AI models failed ({last_err})"
    )))
}

pub async fn generate_social_copy(
    cfg: &AiRequestConfig,
    title: &str,
    description: &str,
    lang: &str,
) -> StudioResult<String> {
    let client = build_http_client(40)?;
    let url = format!("{}/chat/completions", normalize_base(&cfg.base_url));
    let prompt = format!(
        "Write a punchy short-form social media caption (max 180 chars + 3 relevant hashtags) in {} for a clip titled '{}' ({}). Return plain text only.",
        if lang == "en" { "English" } else { "casual Indonesian" },
        title,
        description
    );
    let body = json!({
        "model": cfg.model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7
    });
    let mut req = client.post(&url).json(&body);
    if !cfg.api_key.trim().is_empty() {
        req = req.bearer_auth(cfg.api_key.trim());
    }
    let resp = req.send().await?;
    if !resp.status().is_success() {
        return Err(StudioError::Ai(format!("Social copy HTTP {}", resp.status())));
    }
    let payload: Value = resp.json().await?;
    let text = payload
        .pointer("/choices/0/message/content")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .trim()
        .to_string();
    Ok(text)
}

/// Parse LLM JSON array, salvaging individual valid objects if one entry has
/// an unescaped quote (exact Rust port of Cuplik's `parse_highlights_json`).
pub fn parse_highlights_json_salvage(raw: &str) -> StudioResult<Vec<RawAiHighlight>> {
    let mut clean = raw.trim().to_string();
    if clean.starts_with("```") {
        if let Some(nl) = clean.find('\n') {
            clean = clean[nl + 1..].to_string();
        }
        if let Some(end_fence) = clean.rfind("```") {
            clean = clean[..end_fence].trim().to_string();
        }
    }

    if let Ok(list) = serde_json::from_str::<Vec<RawAiHighlight>>(&clean) {
        return Ok(list);
    }
    if let Ok(single) = serde_json::from_str::<RawAiHighlight>(&clean) {
        return Ok(vec![single]);
    }

    // Object-by-object salvage scan (flat highlight objects)
    let mut recovered = Vec::new();
    let bytes = clean.as_bytes();
    let mut idx = 0;
    while idx < bytes.len() {
        if bytes[idx] == b'{' {
            let mut end = idx + 1;
            let mut matched = false;
            while end < bytes.len() {
                if bytes[end] == b'}' {
                    if let Ok(item) = serde_json::from_str::<RawAiHighlight>(&clean[idx..=end]) {
                        recovered.push(item);
                        idx = end + 1;
                        matched = true;
                        break;
                    }
                }
                end += 1;
            }
            if !matched {
                idx += 1;
            }
        } else {
            idx += 1;
        }
    }

    if !recovered.is_empty() {
        return Ok(recovered);
    }

    Err(StudioError::Ai(format!(
        "Failed to parse AI JSON response (length {} chars)",
        clean.len()
    )))
}

pub fn validate_highlights(
    raw: Vec<RawAiHighlight>,
    num_clips: usize,
    preset: &DurationPreset,
    requested_ranges: &[(f64, f64)],
) -> Vec<HighlightDto> {
    let (min_dur, max_dur, _) = duration_bounds(preset);
    let mut valid = Vec::new();

    for (idx, mut h) in raw.into_iter().enumerate() {
        if h.description.trim().is_empty() {
            if let Some(r) = h.reason.take() {
                h.description = r;
            } else {
                h.description = h.title.clone();
            }
        }
        let (Ok(start), Ok(end)) = (
            parse_srt_timestamp(&h.start_time),
            parse_srt_timestamp(&h.end_time),
        ) else {
            continue;
        };
        let dur = end - start;
        if dur <= 0.0 {
            continue;
        }
        let exact = matches_requested_range(start, end, requested_ranges);
        if (dur >= min_dur && dur <= max_dur) || exact {
            let words: Vec<String> = h
                .hook_text
                .split_whitespace()
                .map(|w| w.to_string())
                .collect();
            valid.push(HighlightDto {
                id: format!("h{}", idx + 1),
                start_sec: start,
                end_sec: end,
                start_time: h.start_time,
                end_time: h.end_time,
                ai_start_sec: start,
                ai_end_sec: end,
                title: h.title,
                description: h.description,
                virality_score: h.virality_score.clamp(1, 10),
                hook_text: h.hook_text,
                selected: valid.len() < 5,
                speaker_preset: "a".to_string(),
                words,
            });
            if valid.len() >= num_clips {
                break;
            }
        }
    }

    valid
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn salvages_valid_objects_when_one_llm_item_has_broken_quotes() {
        let broken = r#"```json
[
  {"start_time":"00:12:15,000","end_time":"00:13:43,000","title":"Bangkrut 3 Kali","description":"Cerita Raka","virality_score":9,"hook_text":"Raka bilang 'Gue bangkrut'"},
  {"start_time":"00:20:00,000","end_time":"00:21:10,000","title":"Broken "Quote" Field","description":"Oops","virality_score":8,"hook_text":"Bad"},
  {"start_time":"00:36:20,000","end_time":"00:37:54,000","title":"Debat Utang","description":"Nadia memotong","virality_score":9,"hook_text":"Nadia: 'Kerja buat bank'"}
]
```"#;
        let items = parse_highlights_json_salvage(broken).unwrap();
        assert_eq!(items.len(), 2);
        assert_eq!(items[0].title, "Bangkrut 3 Kali");
        assert_eq!(items[1].title, "Debat Utang");

        let validated = validate_highlights(items, 5, &DurationPreset::Standard, &[]);
        assert_eq!(validated.len(), 2);
        assert_eq!(validated[0].start_sec, 735.0);
    }

    #[test]
    fn honors_exact_user_direction_range_outside_standard_60_120s() {
        let raw = vec![RawAiHighlight {
            start_time: "00:21:30,000".into(),
            end_time: "00:22:15,000".into(), // 45s (< 58s!)
            title: "Rentang Eksplisit".into(),
            description: "Diminta user".into(),
            reason: None,
            virality_score: 10,
            hook_text: "Raka: 'Tepat 45 detik'".into(),
        }];
        let ranges = parse_requested_ranges(Some("Ambil 21:30 - 22:15"));
        let valid = validate_highlights(raw, 5, &DurationPreset::Standard, &ranges);
        assert_eq!(valid.len(), 1);
    }
}
