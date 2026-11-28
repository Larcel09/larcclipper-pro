use std::time::Duration;

use reqwest::Client;
use serde_json::{json, Value};

use crate::error::{StudioError, StudioResult};
use crate::models::{ReplizAccountDto, ReplizScheduleResult};

const REPLIZ_API_BASE: &str = "https://api.repliz.com/public";

fn build_client() -> StudioResult<Client> {
    Ok(Client::builder().timeout(Duration::from_secs(30)).build()?)
}

/// Parses Repliz `/public/account` JSON response into clean UI DTOs.
pub fn parse_repliz_accounts(payload: &Value) -> Vec<ReplizAccountDto> {
    let items = payload
        .get("docs")
        .or_else(|| payload.get("data"))
        .and_then(|v| v.as_array())
        .or_else(|| payload.as_array());

    let Some(arr) = items else {
        return Vec::new();
    };

    arr.iter()
        .filter_map(|item| {
            let id = item
                .get("_id")
                .or_else(|| item.get("id"))
                .and_then(|v| v.as_str())?
                .to_string();
            let name = item
                .get("name")
                .or_else(|| item.get("displayName"))
                .and_then(|v| v.as_str())
                .unwrap_or("Account")
                .to_string();
            let handle = item
                .get("username")
                .or_else(|| item.get("handle"))
                .and_then(|v| v.as_str())
                .map(|s| if s.starts_with('@') { s.to_string() } else { format!("@{s}") })
                .unwrap_or_else(|| format!("@{name}"));
            let platform = item
                .get("type")
                .or_else(|| item.get("platform"))
                .and_then(|v| v.as_str())
                .unwrap_or("tiktok")
                .to_lowercase();
            let connected = item
                .get("isConnected")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);

            Some(ReplizAccountDto {
                id,
                name,
                handle,
                platform,
                connected,
            })
        })
        .collect()
}

/// Fetches connected social media accounts directly from Repliz Public API using HTTP Basic Auth.
/// Zero third-party intermediary (`ytclip.org` is never used).
pub async fn list_accounts(access_key: &str, secret_key: &str) -> StudioResult<Vec<ReplizAccountDto>> {
    if access_key.trim().is_empty() || secret_key.trim().is_empty() {
        return Err(StudioError::Validation(
            "Repliz Access Key & Secret Key are required.".into(),
        ));
    }

    let client = build_client()?;
    let resp = client
        .get(format!("{REPLIZ_API_BASE}/account"))
        .basic_auth(access_key.trim(), Some(secret_key.trim()))
        .send()
        .await?;

    if !resp.status().is_success() {
        return Err(StudioError::Process(format!(
            "Repliz API rejected connection (HTTP {}). Check your Access Key & Secret Key.",
            resp.status()
        )));
    }

    let payload: Value = resp.json().await?;
    Ok(parse_repliz_accounts(&payload))
}

/// Builds the exact Repliz `/public/schedule` JSON body for one social media account.
pub fn build_schedule_payload(
    account_id: &str,
    title: &str,
    description: &str,
    video_url: &str,
    schedule_iso: &str,
) -> Value {
    json!({
        "title": title,
        "description": description,
        "type": "video",
        "medias": [
            {
                "type": "video",
                "url": video_url
            }
        ],
        "scheduleAt": schedule_iso,
        "accountId": account_id
    })
}

/// Schedules a clip across one or more Repliz social media accounts.
/// Requires a user-supplied public video URL (or custom S3/R2 upload URL configured by the user).
pub async fn schedule_post(
    access_key: &str,
    secret_key: &str,
    account_ids: &[String],
    title: &str,
    description: &str,
    video_url: &str,
    schedule_iso: &str,
) -> StudioResult<Vec<ReplizScheduleResult>> {
    if access_key.trim().is_empty() || secret_key.trim().is_empty() {
        return Err(StudioError::Validation("Repliz credentials are not configured.".into()));
    }
    if video_url.trim().is_empty() || !video_url.starts_with("http") {
        return Err(StudioError::Validation(
            "A public video URL (e.g., S3 / Cloudflare R2 / direct HTTPS URL) is required for Repliz scheduling."
                .into(),
        ));
    }

    let client = build_client()?;
    let mut results = Vec::with_capacity(account_ids.len());

    for acc_id in account_ids {
        let body = build_schedule_payload(acc_id, title, description, video_url, schedule_iso);
        let resp = client
            .post(format!("{REPLIZ_API_BASE}/schedule"))
            .basic_auth(access_key.trim(), Some(secret_key.trim()))
            .json(&body)
            .send()
            .await;

        match resp {
            Ok(r) if r.status().is_success() => {
                results.push(ReplizScheduleResult {
                    account_id: acc_id.clone(),
                    success: true,
                    message: "Scheduled on Repliz.".into(),
                });
            }
            Ok(r) => {
                let status = r.status();
                let txt = r.text().await.unwrap_or_default();
                results.push(ReplizScheduleResult {
                    account_id: acc_id.clone(),
                    success: false,
                    message: format!("HTTP {status}: {}", &txt[..txt.len().min(160)]),
                });
            }
            Err(e) => {
                results.push(ReplizScheduleResult {
                    account_id: acc_id.clone(),
                    success: false,
                    message: format!("Network error: {e}"),
                });
            }
        }
    }

    Ok(results)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_repliz_accounts_and_builds_schedule_payload() {
        let raw = json!({
            "docs": [
                { "_id": "acc_1", "name": "Ngobrol Santai", "username": "ngobrolsantai.id", "type": "tiktok", "isConnected": true },
                { "_id": "acc_2", "name": "Shorts Utama", "username": "@shortsutama", "type": "youtube", "isConnected": true }
            ]
        });
        let accounts = parse_repliz_accounts(&raw);
        assert_eq!(accounts.len(), 2);
        assert_eq!(accounts[0].handle, "@ngobrolsantai.id");
        assert_eq!(accounts[1].handle, "@shortsutama");

        let payload = build_schedule_payload(
            "acc_1",
            "Bangkrut 3 Kali",
            "Jangan ulangi kesalahan ini #podcast",
            "https://cdn.example.com/clip1.mp4",
            "2026-11-30T19:00:00Z",
        );
        assert_eq!(payload["accountId"], "acc_1");
        assert_eq!(payload["medias"][0]["url"], "https://cdn.example.com/clip1.mp4");
    }
}
