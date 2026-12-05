"""Direct Repliz Public API client (zero third-party proxy servers)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import requests

from .constants import DEFAULT_REPLIZ_BASE_URL


def _auth(access_key: str, secret_key: str) -> tuple[str, str]:
    ak = (access_key or "").strip()
    sk = (secret_key or "").strip()
    if not ak or not sk:
        raise ValueError("Repliz Access Key and Secret Key are required.")
    return (ak, sk)


def _norm_base(base_url: Optional[str]) -> str:
    return ((base_url or "").strip() or DEFAULT_REPLIZ_BASE_URL).rstrip("/")


def list_accounts(
    access_key: str,
    secret_key: str,
    *,
    base_url: Optional[str] = None,
    page: int = 1,
    limit: int = 50,
) -> Dict[str, Any]:
    """Fetch connected social accounts directly from Repliz ``GET /account``."""
    url = f"{_norm_base(base_url)}/account"
    resp = requests.get(
        url,
        auth=_auth(access_key, secret_key),
        params={"page": page, "limit": limit},
        headers={"Accept": "application/json"},
        timeout=25.0,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Repliz account fetch failed ({resp.status_code}): {resp.text[:240]}")

    try:
        payload = resp.json()
    except ValueError as exc:
        raise RuntimeError(f"Repliz returned non-JSON response ({resp.status_code}): {resp.text[:240]}") from exc
    docs = payload.get("docs") or payload.get("data") or (payload if isinstance(payload, list) else [])
    accounts: List[Dict[str, Any]] = []
    for item in docs:
        if not isinstance(item, dict):
            continue
        accounts.append(
            {
                "id": str(item.get("_id") or item.get("id") or ""),
                "name": str(item.get("name") or item.get("username") or "Unnamed Account"),
                "username": str(item.get("username") or ""),
                "type": str(item.get("type") or item.get("platform") or "social"),
                "picture": str(item.get("picture") or item.get("avatar") or ""),
                "is_connected": bool(item.get("isConnected", True)),
            }
        )
    return {"accounts": accounts, "total": len(accounts)}


def schedule_post(
    access_key: str,
    secret_key: str,
    *,
    account_ids: List[str],
    title: str,
    description: str,
    media_url: str,
    schedule_at: str,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Schedule a video post directly via Repliz ``POST /schedule``."""
    if not account_ids:
        raise ValueError("Select at least one connected Repliz account.")
    clean_media = (media_url or "").strip()
    if not clean_media.startswith(("http://", "https://")):
        raise ValueError(
            "Repliz requires a public HTTPS video URL (upload your clip to your cloud/S3/R2 storage "
            "or paste its public URL before scheduling)."
        )

    url = f"{_norm_base(base_url)}/schedule"
    results: List[Dict[str, Any]] = []
    scheduled_count = 0
    failed_count = 0
    auth_pair = _auth(access_key, secret_key)

    for account_id in account_ids:
        body = {
            "accountId": account_id,
            "title": title.strip(),
            "description": description.strip(),
            "type": "video",
            "medias": [{"type": "video", "url": clean_media}],
            "scheduleAt": schedule_at,
        }
        try:
            resp = requests.post(
                url,
                auth=auth_pair,
                json=body,
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                timeout=30.0,
            )
            if resp.status_code >= 400:
                failed_count += 1
                results.append(
                    {
                        "account_id": account_id,
                        "success": False,
                        "message": f"HTTP {resp.status_code}: {resp.text[:240]}",
                        "data": None,
                    }
                )
                continue
            try:
                data = resp.json() if resp.text.strip() else {}
            except ValueError:
                data = {"raw": resp.text[:240]}
            scheduled_count += 1
            results.append(
                {
                    "account_id": account_id,
                    "success": True,
                    "message": "Scheduled",
                    "data": data,
                }
            )
        except Exception as exc:
            failed_count += 1
            results.append(
                {
                    "account_id": account_id,
                    "success": False,
                    "message": str(exc)[:240],
                    "data": None,
                }
            )

    return {"scheduled": scheduled_count, "failed": failed_count, "results": results}
