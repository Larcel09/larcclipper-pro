"""Zero-dependency pure-Python AWS Signature v4 (AWS4-HMAC-SHA256) S3 / R2 uploader.

Supports Cloudflare R2, AWS S3, Backblaze B2, and MinIO using only Python stdlib
(`hashlib`, `hmac`, `datetime`, `urllib.parse`, `uuid`) plus `requests`.
"""

from __future__ import annotations

import hashlib
import hmac
import mimetypes
import re
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import requests

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
CHUNK_SIZE = 1024 * 1024  # 1 MB streaming hash chunk


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _redact_secrets(text: str, *secrets: str) -> str:
    redacted = str(text or "")
    for secret in secrets:
        s = (secret or "").strip()
        if s and len(s) >= 4:
            redacted = redacted.replace(s, "[REDACTED]")
            quoted = urllib.parse.quote(s, safe="")
            if quoted != s:
                redacted = redacted.replace(quoted, "[REDACTED]")
    redacted = re.sub(r"(Signature=)[0-9a-fA-F]{16,}", r"\1[REDACTED]", redacted)
    return redacted


def _encode_uri_path(raw_path: str) -> str:
    if not raw_path or raw_path == "/":
        return "/"
    segments = raw_path.lstrip("/").split("/")
    encoded = [urllib.parse.quote(urllib.parse.unquote(seg), safe="-_.~") for seg in segments]
    return "/" + "/".join(encoded)


def _canonical_query_string(raw_query: str) -> str:
    if not raw_query:
        return ""
    pairs = urllib.parse.parse_qsl(raw_query, keep_blank_values=True)
    encoded = sorted(
        (urllib.parse.quote(k, safe="-_.~"), urllib.parse.quote(v, safe="-_.~"))
        for k, v in pairs
    )
    return "&".join(f"{k}={v}" for k, v in encoded)


def _host_header_value(parsed: urllib.parse.SplitResult) -> str:
    scheme = (parsed.scheme or "https").lower()
    if (scheme == "https" and parsed.port == 443) or (scheme == "http" and parsed.port == 80):
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            return f"[{host}]"
        return host
    return parsed.netloc


def _normalize_endpoint(endpoint_url: str) -> str:
    clean = (endpoint_url or "").strip().rstrip("/")
    if not clean.startswith(("http://", "https://")):
        raise ValueError("S3/R2 endpoint_url must start with https:// or http://.")
    parsed = urllib.parse.urlsplit(clean)
    if not parsed.netloc:
        raise ValueError("S3/R2 endpoint_url is missing a valid hostname.")
    return clean


def compute_file_sha256(file_path: Path | str, *, chunk_size: int = CHUNK_SIZE) -> tuple[str, int]:
    """Stream a file in fixed chunks (default 1 MB) to compute SHA-256 hex digest and size."""
    path = Path(file_path)
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            total += len(chunk)
    return hasher.hexdigest(), total


def build_object_key(file_name: str, key_prefix: str = "larcclipper") -> str:
    """Create a collision-free, URL-safe S3 object key for a rendered clip."""
    raw_path = Path(file_name or "clip.mp4")
    ext = (raw_path.suffix or ".mp4").lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
        ext = ".mp4"
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_path.stem).strip("._-") or "clip"
    safe_stem = safe_stem[:60]
    date_slug = datetime.now(timezone.utc).strftime("%Y%m%d")
    uid = uuid.uuid4().hex[:8]
    clean_prefix = (key_prefix or "").strip().strip("/")
    leaf = f"{date_slug}/{uid}_{safe_stem}{ext}"
    return f"{clean_prefix}/{leaf}" if clean_prefix else leaf


def sign_s3_request(
    method: str,
    url: str,
    *,
    access_key_id: str,
    secret_access_key: str,
    region: str = "auto",
    service: str = "s3",
    payload_hash: str = EMPTY_SHA256,
    headers: Optional[Dict[str, str]] = None,
    amz_date: Optional[str] = None,
) -> Dict[str, str]:
    """Generate AWS Signature Version 4 (`AWS4-HMAC-SHA256`) signed HTTP headers."""
    ak = (access_key_id or "").strip()
    sk = (secret_access_key or "").strip()
    if not ak or not sk:
        raise ValueError("S3/R2 Access Key ID and Secret Access Key are required.")

    parsed = urllib.parse.urlsplit((url or "").strip())
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("A full S3/R2 request URL with scheme and host is required.")

    eff_region = (region or "").strip() or "auto"
    eff_service = (service or "").strip() or "s3"
    eff_method = (method or "GET").strip().upper()
    eff_payload_hash = (payload_hash or EMPTY_SHA256).strip()

    if amz_date:
        ts = amz_date.strip()
    else:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    date_stamp = ts[:8]

    host_val = _host_header_value(parsed)
    canonical_uri = _encode_uri_path(parsed.path)
    canonical_query = _canonical_query_string(parsed.query)

    # Assemble outgoing headers and canonicalize lowercase names/values.
    out_headers: Dict[str, str] = {}
    lower_map: Dict[str, str] = {}
    for k, v in (headers or {}).items():
        lk = str(k).strip().lower()
        if not lk or lk == "authorization":
            continue
        clean_v = re.sub(r" +", " ", str(v).strip())
        out_headers[str(k).strip()] = clean_v
        lower_map[lk] = clean_v

    if "host" not in lower_map:
        out_headers["Host"] = host_val
        lower_map["host"] = host_val
    if "x-amz-content-sha256" not in lower_map:
        out_headers["x-amz-content-sha256"] = eff_payload_hash
        lower_map["x-amz-content-sha256"] = eff_payload_hash
    if "x-amz-date" not in lower_map:
        out_headers["x-amz-date"] = ts
        lower_map["x-amz-date"] = ts

    sorted_items = sorted(lower_map.items(), key=lambda kv: kv[0])
    canonical_headers = "".join(f"{k}:{v}\n" for k, v in sorted_items)
    signed_headers = ";".join(k for k, _ in sorted_items)

    canonical_request = "\n".join(
        [
            eff_method,
            canonical_uri,
            canonical_query,
            canonical_headers,
            signed_headers,
            eff_payload_hash,
        ]
    )

    credential_scope = f"{date_stamp}/{eff_region}/{eff_service}/aws4_request"
    hashed_canonical = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            ts,
            credential_scope,
            hashed_canonical,
        ]
    )

    k_date = _hmac_sha256(("AWS4" + sk).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, eff_region)
    k_service = _hmac_sha256(k_region, eff_service)
    k_signing = _hmac_sha256(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out_headers["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={ak}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return out_headers


def upload_file_s3(
    file_path: Path | str,
    *,
    endpoint_url: str,
    bucket: str,
    access_key_id: str,
    secret_access_key: str,
    region: str = "auto",
    public_base_url: str = "",
    key_prefix: str = "larcclipper",
    object_key: Optional[str] = None,
    content_type: Optional[str] = None,
    timeout: float = 300.0,
    on_log: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Stream-upload a local file via SigV4 HTTP PUT and return its public HTTPS URL."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Clip file not found for S3/R2 upload: {path}")

    norm_endpoint = _normalize_endpoint(endpoint_url)
    clean_bucket = (bucket or "").strip().strip("/")
    if not clean_bucket:
        raise ValueError("S3/R2 bucket name is required.")

    ak = (access_key_id or "").strip()
    sk = (secret_access_key or "").strip()
    if not ak or not sk:
        raise ValueError("S3/R2 Access Key ID and Secret Access Key are required.")

    clean_pub = (public_base_url or "").strip().rstrip("/")
    if clean_pub and not clean_pub.startswith(("http://", "https://")):
        raise ValueError("S3/R2 public_base_url must start with https:// or http://.")

    eff_region = (region or "").strip() or "auto"
    final_key = (object_key or "").strip().lstrip("/") or build_object_key(path.name, key_prefix=key_prefix)

    encoded_bucket = urllib.parse.quote(clean_bucket, safe="-_.~")
    encoded_key = "/".join(urllib.parse.quote(seg, safe="-_.~") for seg in final_key.split("/"))
    upload_url = f"{norm_endpoint}/{encoded_bucket}/{encoded_key}"
    public_url = f"{clean_pub}/{encoded_key}" if clean_pub else upload_url

    if on_log:
        on_log(f"Computing SHA-256 checksum for {path.name}...")
    payload_hash, file_size = compute_file_sha256(path)

    guessed_type, _ = mimetypes.guess_type(path.name)
    eff_content_type = (content_type or "").strip() or guessed_type or "video/mp4"

    signed_headers = sign_s3_request(
        "PUT",
        upload_url,
        access_key_id=ak,
        secret_access_key=sk,
        region=eff_region,
        service="s3",
        payload_hash=payload_hash,
        headers={
            "Content-Type": eff_content_type,
            "Content-Length": str(file_size),
        },
    )

    if on_log:
        on_log(f"Uploading {path.name} ({file_size / (1024 * 1024):.1f} MB) to {clean_bucket}/{final_key}...")

    try:
        with path.open("rb") as fh:
            resp = requests.put(
                upload_url,
                data=fh,
                headers=signed_headers,
                timeout=timeout,
                allow_redirects=False,
            )
    except requests.RequestException as exc:
        safe_err = _redact_secrets(str(exc), sk)
        raise RuntimeError(f"S3/R2 upload request failed: {safe_err[:280]}") from None

    if not (200 <= resp.status_code < 300):
        if 300 <= resp.status_code < 400:
            loc = _redact_secrets(str((getattr(resp, "headers", None) or {}).get("Location") or ""), sk)[:200]
            hint = f" -> {loc}" if loc else ""
            raise RuntimeError(
                f"S3/R2 upload received unexpected redirect (HTTP {resp.status_code}){hint}; "
                "verify your bucket region and endpoint URL."
            )
        safe_body = _redact_secrets(resp.text or "", sk)[:300]
        raise RuntimeError(f"S3/R2 upload failed (HTTP {resp.status_code}): {safe_body}")

    etag = str(resp.headers.get("ETag") or "").strip().strip('"')
    if on_log:
        on_log(f"Uploaded to S3/R2 successfully: {public_url}")

    return {
        "ok": True,
        "object_key": final_key,
        "upload_url": upload_url,
        "public_url": public_url,
        "size_bytes": file_size,
        "sha256": payload_hash,
        "etag": etag,
        "status_code": resp.status_code,
    }


def test_s3_connection(
    *,
    endpoint_url: str,
    bucket: str,
    access_key_id: str,
    secret_access_key: str,
    region: str = "auto",
    public_base_url: str = "",
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """Verify BYO S3/R2 credentials and bucket reachability with a signed HeadBucket request."""
    norm_endpoint = _normalize_endpoint(endpoint_url)
    clean_bucket = (bucket or "").strip().strip("/")
    if not clean_bucket:
        raise ValueError("S3/R2 bucket name is required.")

    ak = (access_key_id or "").strip()
    sk = (secret_access_key or "").strip()
    if not ak or not sk:
        raise ValueError("S3/R2 Access Key ID and Secret Access Key are required.")

    clean_pub = (public_base_url or "").strip().rstrip("/")
    if clean_pub and not clean_pub.startswith(("http://", "https://")):
        raise ValueError("S3/R2 public_base_url must start with https:// or http://.")

    eff_region = (region or "").strip() or "auto"
    encoded_bucket = urllib.parse.quote(clean_bucket, safe="-_.~")
    head_url = f"{norm_endpoint}/{encoded_bucket}"

    t0 = time.monotonic()
    signed_headers = sign_s3_request(
        "HEAD",
        head_url,
        access_key_id=ak,
        secret_access_key=sk,
        region=eff_region,
        service="s3",
        payload_hash=EMPTY_SHA256,
    )

    try:
        resp = requests.head(
            head_url,
            headers=signed_headers,
            timeout=timeout,
            allow_redirects=False,
        )
        if resp.status_code == 405:
            list_url = f"{head_url}?list-type=2&max-keys=1"
            list_headers = sign_s3_request(
                "GET",
                list_url,
                access_key_id=ak,
                secret_access_key=sk,
                region=eff_region,
                service="s3",
                payload_hash=EMPTY_SHA256,
            )
            resp = requests.get(
                list_url,
                headers=list_headers,
                timeout=timeout,
                allow_redirects=False,
            )
    except requests.RequestException as exc:
        safe_err = _redact_secrets(str(exc), sk)
        raise RuntimeError(f"S3/R2 connection test failed: {safe_err[:280]}") from None

    elapsed_ms = int(round((time.monotonic() - t0) * 1000))
    if not (200 <= resp.status_code < 300):
        if 300 <= resp.status_code < 400:
            loc = _redact_secrets(str((getattr(resp, "headers", None) or {}).get("Location") or ""), sk)[:200]
            hint = f" -> {loc}" if loc else ""
            raise RuntimeError(
                f"S3/R2 connection test received unexpected redirect (HTTP {resp.status_code}){hint}; "
                "verify your bucket region and endpoint URL."
            )
        safe_body = _redact_secrets(resp.text or "", sk)[:240]
        detail = f": {safe_body}" if safe_body else ""
        raise RuntimeError(f"S3/R2 connection test failed (HTTP {resp.status_code}){detail}")

    return {
        "ok": True,
        "status_code": resp.status_code,
        "bucket": clean_bucket,
        "endpoint_url": norm_endpoint,
        "region": eff_region,
        "latency_ms": elapsed_ms,
        "message": f"Connected to bucket '{clean_bucket}' ({elapsed_ms} ms)",
    }
