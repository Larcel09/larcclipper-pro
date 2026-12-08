"""Unit & integration tests for Task 11: pure-Python AWS SigV4 S3/R2 uploader + 1-click Repliz."""

from __future__ import annotations

import hashlib
import traceback
from pathlib import Path
from unittest import mock

import pytest
import requests

from larcclipper_core import repliz, s3_uploader, sidecar


def test_sigv4_matches_aws_official_get_and_put_reference_vectors() -> None:
    """Pin AWS4-HMAC-SHA256 canonical request & signing key against AWS official S3 reference vectors."""
    # Vector 1: AWS S3 Docs — Example: GET Object
    get_headers = s3_uploader.sign_s3_request(
        "GET",
        "https://examplebucket.s3.amazonaws.com/test.txt",
        access_key_id="AKIAIOSFODNN7EXAMPLE",
        secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        region="us-east-1",
        service="s3",
        payload_hash=s3_uploader.EMPTY_SHA256,
        headers={"Range": "bytes=0-9"},
        amz_date="20130524T000000Z",
    )
    assert (
        get_headers["Authorization"]
        == "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, "
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )
    assert get_headers["x-amz-date"] == "20130524T000000Z"
    assert get_headers["x-amz-content-sha256"] == s3_uploader.EMPTY_SHA256

    # Vector 2: AWS S3 Docs — Example: PUT Object (includes '$' in path -> '%24' encoding)
    put_payload_hash = hashlib.sha256(b"Welcome to Amazon S3.").hexdigest()
    assert put_payload_hash == "44ce7dd67c959e0d3524ffac1771dfbba87d2b6b4b4e99e42034a8b803f8b072"
    put_headers = s3_uploader.sign_s3_request(
        "PUT",
        "https://examplebucket.s3.amazonaws.com/test$file.text",
        access_key_id="AKIAIOSFODNN7EXAMPLE",
        secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        region="us-east-1",
        service="s3",
        payload_hash=put_payload_hash,
        headers={
            "Date": "Fri, 24 May 2013 00:00:00 GMT",
            "x-amz-storage-class": "REDUCED_REDUNDANCY",
        },
        amz_date="20130524T000000Z",
    )
    assert (
        put_headers["Authorization"]
        == "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=date;host;x-amz-content-sha256;x-amz-date;x-amz-storage-class, "
        "Signature=98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd"
    )


def test_upload_file_s3_streams_with_chunked_sha256_and_builds_public_url(tmp_path: Path) -> None:
    clip = tmp_path / "my viral clip.mp4"
    # > 1 MB to exercise multi-chunk SHA-256 loop
    payload = b"\x00\x00\x00\x18ftypmp42" + (b"A" * (1024 * 1024 + 321))
    clip.write_bytes(payload)
    expected_sha = hashlib.sha256(payload).hexdigest()

    captured: dict = {}

    def fake_put(url, data=None, headers=None, timeout=None, allow_redirects=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["timeout"] = timeout
        captured["allow_redirects"] = allow_redirects
        # Verify streaming file object was supplied (not raw bytes loaded into RAM)
        assert hasattr(data, "read")
        captured["body_len"] = len(data.read())
        resp = mock.MagicMock()
        resp.status_code = 200
        resp.headers = {"ETag": '"etag-123"'}
        resp.text = ""
        return resp

    with mock.patch.object(s3_uploader.requests, "put", side_effect=fake_put):
        res = s3_uploader.upload_file_s3(
            clip,
            endpoint_url="https://acct123.r2.cloudflarestorage.com/",
            bucket="studio-clips",
            region="auto",
            access_key_id="R2AKID123",
            secret_access_key="R2SECRET999",
            public_base_url="https://pub-demo.r2.dev/",
            key_prefix="larcclipper/reels",
        )

    assert res["ok"] is True
    assert res["sha256"] == expected_sha
    assert res["size_bytes"] == len(payload)
    assert res["etag"] == "etag-123"
    assert res["object_key"].startswith("larcclipper/reels/")
    assert res["object_key"].endswith(".mp4")
    assert res["public_url"].startswith("https://pub-demo.r2.dev/larcclipper/reels/")
    assert captured["url"].startswith("https://acct123.r2.cloudflarestorage.com/studio-clips/larcclipper/reels/")
    assert captured["body_len"] == len(payload)
    assert captured["headers"]["x-amz-content-sha256"] == expected_sha
    assert captured["headers"]["Content-Length"] == str(len(payload))
    assert captured["headers"]["Content-Type"] == "video/mp4"
    assert captured["allow_redirects"] is False
    assert "AWS4-HMAC-SHA256 Credential=R2AKID123/" in captured["headers"]["Authorization"]
    assert "/auto/s3/aws4_request" in captured["headers"]["Authorization"]


def test_upload_and_schedule_post_happy_path(tmp_path: Path) -> None:
    """Review Focus #6 happy path: uploads local MP4 via SigV4 PUT then calls Repliz /schedule."""
    clip = tmp_path / "clip_01.mp4"
    clip.write_bytes(b"fake-mp4-stream-bytes")

    put_resp = mock.MagicMock()
    put_resp.status_code = 200
    put_resp.headers = {"ETag": '"ok-etag"'}
    put_resp.text = ""

    post_resp = mock.MagicMock()
    post_resp.status_code = 200
    post_resp.text = '{"id":"sched_99","status":"scheduled"}'
    post_resp.json.return_value = {"id": "sched_99", "status": "scheduled"}

    with mock.patch.object(s3_uploader.requests, "put", return_value=put_resp) as m_put:
        with mock.patch.object(repliz.requests, "post", return_value=post_resp) as m_post:
            res = repliz.upload_and_schedule_post(
                access_key="rep_ak",
                secret_key="rep_sk",
                account_ids=["acc_tt_1"],
                title="Viral Hook Clip",
                description="Watch until the end #shorts",
                schedule_at="2026-12-09T12:00:00Z",
                local_file_path=str(clip),
                s3_config={
                    "endpoint_url": "https://acct.r2.cloudflarestorage.com",
                    "bucket": "my-bucket",
                    "region": "auto",
                    "public_base_url": "https://cdn.example.com",
                    "key_prefix": "clips",
                    "access_key_id": "AK_TEST",
                    "secret_access_key": "SK_TEST",
                },
            )

    assert m_put.call_count == 1
    assert m_post.call_count == 1
    assert res["uploaded"] is True
    assert res["scheduled"] == 1
    assert res["failed"] == 0
    assert res["media_url"].startswith("https://cdn.example.com/clips/")
    sent_json = m_post.call_args.kwargs["json"]
    assert sent_json["accountId"] == "acc_tt_1"
    assert sent_json["medias"] == [{"type": "video", "url": res["media_url"]}]
    assert sent_json["scheduleAt"] == "2026-12-09T12:00:00Z"


def test_http_403_s3_upload_aborts_before_repliz_schedule_and_redacts_secret(tmp_path: Path) -> None:
    """Review Focus #6: failed S3 PUT must raise RuntimeError immediately, NEVER call Repliz /schedule, and redact secret."""
    clip = tmp_path / "clip_fail.mp4"
    clip.write_bytes(b"mp4-content")

    secret_val = "SUPER_SECRET_R2_KEY_DO_NOT_LEAK_9876"
    put_403 = mock.MagicMock()
    put_403.status_code = 403
    put_403.text = f"<Error><Code>AccessDenied</Code><Detail>bad {secret_val}</Detail></Error>"
    put_403.headers = {}

    with mock.patch.object(s3_uploader.requests, "put", return_value=put_403) as m_put:
        with mock.patch.object(repliz.requests, "post") as m_post:
            with pytest.raises(RuntimeError) as exc_info:
                repliz.upload_and_schedule_post(
                    access_key="rep_ak",
                    secret_key="rep_sk",
                    account_ids=["acc_1"],
                    title="Should Not Schedule",
                    description="Desc",
                    schedule_at="2026-12-09T12:00:00Z",
                    local_file_path=str(clip),
                    s3_config={
                        "endpoint_url": "https://acct.r2.cloudflarestorage.com",
                        "bucket": "my-bucket",
                        "region": "auto",
                        "access_key_id": "AK_BAD",
                        "secret_access_key": secret_val,
                    },
                )

    assert m_put.call_count == 1
    assert m_post.call_count == 0, "Repliz /schedule MUST NOT be called after failed S3 PUT!"
    err_msg = str(exc_info.value)
    assert "403" in err_msg
    assert secret_val not in err_msg


def test_sidecar_s3_test_connection_and_lazy_import_and_zero_boto3() -> None:
    """Verify sidecar s3_test_connection command, lazy imports in sidecar.py, and zero boto3 in requirements."""
    head_ok = mock.MagicMock()
    head_ok.status_code = 200
    head_ok.text = ""
    head_ok.headers = {}

    with mock.patch.object(s3_uploader.requests, "head", return_value=head_ok) as m_head:
        res = sidecar.dispatch_command(
            "s3_test_connection",
            {
                "endpoint_url": "https://acct.r2.cloudflarestorage.com",
                "bucket": "clips-bucket",
                "region": "auto",
                "access_key_id": "AK_1",
                "secret_access_key": "SK_1",
                "public_base_url": "https://pub-123.r2.dev",
            },
        )
    assert m_head.call_count == 1
    assert res["ok"] is True
    assert res["bucket"] == "clips-bucket"
    assert res["status_code"] == 200

    # Lazy import hygiene: sidecar.py top-level imports must not eagerly import s3_uploader or repliz
    repo_root = Path(__file__).resolve().parents[1]
    sidecar_head = "\n".join((repo_root / "larcclipper_core" / "sidecar.py").read_text(encoding="utf-8").splitlines()[:35])
    assert "s3_uploader" not in sidecar_head
    assert "repliz" not in sidecar_head

    # Zero heavy Python dependencies constraint
    reqs = (repo_root / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "boto3" not in reqs
    assert "botocore" not in reqs


def test_s3_disables_redirects_and_redacts_before_slicing_and_suppresses_cause(tmp_path: Path) -> None:
    """Hardening: allow_redirects=False on PUT/HEAD/GET, redact before slicing at boundary, and raise ... from None."""
    clip = tmp_path / "clip_hardening.mp4"
    clip.write_bytes(b"mp4-hardening-bytes")
    secret_val = "SECRET_BOUNDARY_TOKEN_XYZ_987654"

    # 1. PUT HTTP error with secret straddling the 300-char truncation boundary
    put_500 = mock.MagicMock()
    put_500.status_code = 500
    put_500.text = ("X" * 290) + secret_val + ("Y" * 50)
    put_500.headers = {}

    with mock.patch.object(s3_uploader.requests, "put", return_value=put_500) as m_put:
        with pytest.raises(RuntimeError) as exc_put:
            s3_uploader.upload_file_s3(
                clip,
                endpoint_url="https://acct.r2.cloudflarestorage.com",
                bucket="b",
                access_key_id="AK_1",
                secret_access_key=secret_val,
            )
    assert m_put.call_args.kwargs.get("allow_redirects") is False
    assert secret_val[:12] not in str(exc_put.value)
    assert "[REDACTED]" in str(exc_put.value)

    # 2. HEAD 405 -> GET fallback passes allow_redirects=False on both, and redacts across 240-char boundary
    head_405 = mock.MagicMock()
    head_405.status_code = 405
    head_405.text = ""
    head_405.headers = {}

    get_403 = mock.MagicMock()
    get_403.status_code = 403
    get_403.text = ("Z" * 230) + secret_val + ("W" * 40)
    get_403.headers = {}

    with mock.patch.object(s3_uploader.requests, "head", return_value=head_405) as m_head:
        with mock.patch.object(s3_uploader.requests, "get", return_value=get_403) as m_get:
            with pytest.raises(RuntimeError) as exc_conn:
                s3_uploader.test_s3_connection(
                    endpoint_url="https://acct.r2.cloudflarestorage.com",
                    bucket="b",
                    access_key_id="AK_1",
                    secret_access_key=secret_val,
                )
    assert m_head.call_args.kwargs.get("allow_redirects") is False
    assert m_get.call_args.kwargs.get("allow_redirects") is False
    assert secret_val[:12] not in str(exc_conn.value)
    assert "[REDACTED]" in str(exc_conn.value)

    # 3. RequestException chains are suppressed (from None) so raw secret isn't in __cause__ or traceback
    with mock.patch.object(
        s3_uploader.requests,
        "put",
        side_effect=requests.RequestException(f"Put failure with {secret_val}"),
    ):
        try:
            s3_uploader.upload_file_s3(
                clip,
                endpoint_url="https://acct.r2.cloudflarestorage.com",
                bucket="b",
                access_key_id="AK_1",
                secret_access_key=secret_val,
            )
            pytest.fail("Expected RuntimeError")
        except RuntimeError as exc:
            tb = traceback.format_exc(limit=4)
            assert exc.__cause__ is None
            assert exc.__suppress_context__ is True
            assert secret_val not in str(exc)
            assert secret_val not in tb

    with mock.patch.object(
        s3_uploader.requests,
        "head",
        side_effect=requests.RequestException(f"Head failure with {secret_val}"),
    ):
        try:
            s3_uploader.test_s3_connection(
                endpoint_url="https://acct.r2.cloudflarestorage.com",
                bucket="b",
                access_key_id="AK_1",
                secret_access_key=secret_val,
            )
            pytest.fail("Expected RuntimeError")
        except RuntimeError as exc:
            tb = traceback.format_exc(limit=4)
            assert exc.__cause__ is None
            assert exc.__suppress_context__ is True
            assert secret_val not in str(exc)
            assert secret_val not in tb


def test_s3_redirect_3xx_responses_fail_instead_of_reporting_success(tmp_path: Path):
    """With allow_redirects=False, 301/307 wrong-region redirects must raise, never return ok=True."""
    clip = tmp_path / "redir.mp4"
    clip.write_bytes(b"mp4")

    resp_307 = mock.MagicMock(
        status_code=307,
        text="<Error><Code>TemporaryRedirect</Code></Error>",
        headers={"Location": "https://s3.ap-southeast-1.amazonaws.com/b/key.mp4"},
    )
    with mock.patch.object(s3_uploader.requests, "put", return_value=resp_307):
        with pytest.raises(RuntimeError, match="redirect.*HTTP 307"):
            s3_uploader.upload_file_s3(
                clip,
                endpoint_url="https://s3.amazonaws.com",
                bucket="b",
                access_key_id="AK_1",
                secret_access_key="SK_1",
            )

    resp_301 = mock.MagicMock(
        status_code=301,
        text="",
        headers={"Location": "https://s3.ap-southeast-1.amazonaws.com/b"},
    )
    with mock.patch.object(s3_uploader.requests, "head", return_value=resp_301):
        with pytest.raises(RuntimeError, match="redirect.*HTTP 301"):
            s3_uploader.test_s3_connection(
                endpoint_url="https://s3.amazonaws.com",
                bucket="b",
                access_key_id="AK_1",
                secret_access_key="SK_1",
            )
