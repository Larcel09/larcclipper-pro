"""OpenAI-compatible AI client for live model listing, highlight detection & social copy."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Optional

from openai import OpenAI

from .helpers import format_srt_timestamp, parse_timestamp_to_seconds
from .prompts import build_highlight_prompt, build_social_copy_prompt

LogFn = Callable[[str], None]


def _normalize_base_url(base_url: Optional[str]) -> Optional[str]:
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        return None
    if raw.endswith("/chat/completions"):
        raw = raw[: -len("/chat/completions")]
    elif raw.endswith("/models"):
        raw = raw[: -len("/models")]
    return raw


def _make_client(base_url: Optional[str], api_key: Optional[str], timeout: float = 120.0) -> OpenAI:
    norm_url = _normalize_base_url(base_url)
    # Local Ollama / LM Studio endpoints allow dummy keys when empty
    key = (api_key or "").strip() or "sk-local-no-key"
    kwargs: Dict[str, Any] = {"api_key": key, "timeout": timeout}
    if norm_url:
        kwargs["base_url"] = norm_url
    return OpenAI(**kwargs)


def list_ai_models(
    base_url: Optional[str],
    api_key: Optional[str],
) -> List[Dict[str, str]]:
    """Fetch live model list from an OpenAI-compatible ``/models`` endpoint."""
    client = _make_client(base_url, api_key, timeout=25.0)
    resp = client.models.list()
    models: List[Dict[str, str]] = []
    seen: set[str] = set()
    for m in resp.data:
        mid = str(getattr(m, "id", "") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        owner = str(getattr(m, "owned_by", "") or "")
        models.append({"id": mid, "name": mid, "owned_by": owner})
    models.sort(key=lambda item: item["id"].lower())
    return models


def test_ai_connection(
    base_url: Optional[str],
    api_key: Optional[str],
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify API credentials and optional model reachability."""
    models = list_ai_models(base_url, api_key)
    model_id = (model or "").strip()
    if model_id:
        client = _make_client(base_url, api_key, timeout=30.0)
        resp = client.chat.completions.create(
            model=model_id,
            messages=[{"role": "user", "content": "Reply with OK"}],
            max_tokens=8,
            temperature=0,
        )
        reply = (resp.choices[0].message.content or "").strip() if resp.choices else ""
        return {"ok": True, "model_count": len(models), "model": model_id, "reply": reply}
    return {"ok": True, "model_count": len(models), "model": None, "reply": ""}


def _strip_code_fences(raw: str) -> str:
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _salvage_objects(text: str) -> List[Dict[str, Any]]:
    """Salvage individual JSON objects when an outer array was truncated or had stray quotes."""
    results: List[Dict[str, Any]] = []
    decoder = json.JSONDecoder()
    idx = 0
    length = len(text)
    while idx < length:
        brace = text.find("{", idx)
        if brace == -1:
            break
        try:
            obj, end = decoder.raw_decode(text, brace)
            if isinstance(obj, dict) and ("start_time" in obj or "title" in obj):
                results.append(obj)
            idx = end
        except json.JSONDecodeError:
            idx = brace + 1
    return results


def extract_json_array(raw_text: str) -> List[Dict[str, Any]]:
    """Parse an LLM response into a list of highlight dictionaries with multi-stage salvage."""
    cleaned = _strip_code_fences(raw_text)
    if not cleaned:
        raise ValueError("AI returned an empty response.")

    # Stage 1: Direct parse
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)]
        if isinstance(parsed, dict):
            for key in ("clips", "highlights", "segments", "items", "data"):
                val = parsed.get(key)
                if isinstance(val, list):
                    return [x for x in val if isinstance(x, dict)]
    except json.JSONDecodeError:
        pass

    # Stage 2: Extract outermost [...] substring
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end > start:
        sub = cleaned[start : end + 1]
        # Clean common trailing comma before ] or }
        sub_fixed = re.sub(r",\s*([\]}])", r"\1", sub)
        try:
            parsed = json.loads(sub_fixed)
            if isinstance(parsed, list):
                return [x for x in parsed if isinstance(x, dict)]
        except json.JSONDecodeError:
            pass

    # Stage 3: Salvage individual JSON objects
    salvaged = _salvage_objects(cleaned)
    if salvaged:
        return salvaged

    raise ValueError(f"Could not parse JSON highlight array from AI response: {cleaned[:280]}")


def _normalize_highlight(item: Dict[str, Any], idx: int, video_duration: float = 0.0) -> Optional[Dict[str, Any]]:
    start_raw = item.get("start_time") or item.get("start") or "00:00:00,000"
    end_raw = item.get("end_time") or item.get("end") or "00:01:00,000"
    start_s = parse_timestamp_to_seconds(start_raw)
    end_s = parse_timestamp_to_seconds(end_raw)

    if video_duration > 0:
        start_s = min(start_s, max(0.0, video_duration - 5.0))
        end_s = min(end_s, video_duration)

    if end_s <= start_s:
        end_s = start_s + 60.0
        if video_duration > 0:
            end_s = min(end_s, video_duration)
    if end_s - start_s < 3.0:
        return None

    raw_score = item.get("virality_score", item.get("score", 7))
    try:
        score = int(round(float(str(raw_score).strip())))
    except ValueError:
        score = 7
    score = max(1, min(10, score))

    title = str(item.get("title") or f"Clip {idx + 1}").strip()[:120]
    description = str(item.get("description") or "").strip()[:300]
    hook_text = str(item.get("hook_text") or title).strip()[:200]

    return {
        "id": f"hl_{idx + 1}",
        "index": idx + 1,
        "start_time": format_srt_timestamp(start_s),
        "end_time": format_srt_timestamp(end_s),
        "start_seconds": round(start_s, 3),
        "end_seconds": round(end_s, 3),
        "duration_seconds": round(end_s - start_s, 2),
        "title": title,
        "description": description,
        "virality_score": score,
        "hook_text": hook_text,
        "selected": True,
    }


def find_highlights(
    *,
    transcript: str,
    base_url: Optional[str],
    api_key: Optional[str],
    model: str,
    fallback_models: Optional[List[str]] = None,
    num_clips: int = 5,
    output_language: str = "Indonesian",
    video_context: str = "",
    user_direction: str = "",
    duration_preset: str = "medium",
    custom_prompt: Optional[str] = None,
    video_duration: float = 0.0,
    temperature: float = 0.4,
    on_log: Optional[LogFn] = None,
) -> Dict[str, Any]:
    """Call OpenAI-compatible LLM (with fallback models) to extract viral highlights."""
    if not (model or "").strip():
        raise ValueError("AI model is empty. Select a model via Fetch Models in Settings first.")
    if not (transcript or "").strip():
        raise ValueError("Transcript is empty — cannot analyze highlights.")

    prompt = build_highlight_prompt(
        transcript=transcript,
        num_clips=num_clips,
        output_language=output_language,
        video_context=video_context,
        user_direction=user_direction,
        duration_preset=duration_preset,
        custom_template=custom_prompt,
    )

    candidates = [model.strip()]
    for fb in fallback_models or []:
        fb_clean = (fb or "").strip()
        if fb_clean and fb_clean not in candidates:
            candidates.append(fb_clean)

    client = _make_client(base_url, api_key, timeout=180.0)
    last_error: Optional[Exception] = None
    used_model = candidates[0]
    raw_content = ""

    for cand in candidates:
        try:
            if on_log:
                on_log(f"Sending transcript ({len(transcript):,} chars) to AI model '{cand}'...")
            resp = client.chat.completions.create(
                model=cand,
                messages=[{"role": "user", "content": prompt}],
                temperature=temperature,
            )
            raw_content = (resp.choices[0].message.content or "").strip() if resp.choices else ""
            raw_items = extract_json_array(raw_content)
            normalized: List[Dict[str, Any]] = []
            for idx, item in enumerate(raw_items):
                hl = _normalize_highlight(item, idx, video_duration=video_duration)
                if hl is not None:
                    normalized.append(hl)
            if not normalized:
                raise ValueError("AI returned zero valid highlights after normalization.")

            # Preserve exact AI array order when user gave an explicit direction
            if not (user_direction or "").strip():
                normalized.sort(key=lambda h: (-h["virality_score"], h["start_seconds"]))
                for i, h in enumerate(normalized):
                    h["index"] = i + 1
                    h["id"] = f"hl_{i + 1}"

            used_model = cand
            if on_log:
                on_log(f"Found {len(normalized)} viral highlights using '{used_model}'.")
            return {
                "model": used_model,
                "highlights": normalized,
                "raw_count": len(raw_items),
            }
        except Exception as exc:
            last_error = exc
            if on_log:
                on_log(f"Model '{cand}' failed: {exc}. Trying fallback if configured...")

    raise RuntimeError(f"AI highlight detection failed across all models: {last_error}")


def generate_social_title(
    *,
    title: str,
    hook_text: str,
    transcript_excerpt: str,
    base_url: Optional[str],
    api_key: Optional[str],
    model: str,
    output_language: str = "Indonesian",
    platform: str = "TikTok / Reels / Shorts",
) -> Dict[str, Any]:
    """Generate social title, description caption, and hashtags for a clip."""
    if not (model or "").strip():
        raise ValueError("AI model is empty. Configure an AI model in Settings.")

    prompt = build_social_copy_prompt(
        title=title,
        hook_text=hook_text,
        transcript_excerpt=transcript_excerpt,
        output_language=output_language,
        platform=platform,
    )
    client = _make_client(base_url, api_key, timeout=60.0)
    resp = client.chat.completions.create(
        model=model.strip(),
        messages=[{"role": "user", "content": prompt}],
        temperature=0.6,
    )
    raw = _strip_code_fences((resp.choices[0].message.content or "").strip() if resp.choices else "")
    start = raw.find("{")
    end = raw.rfind("}")
    parsed: Dict[str, Any] = {}
    if start != -1 and end > start:
        try:
            candidate = json.loads(raw[start : end + 1])
            if isinstance(candidate, dict):
                parsed = candidate
        except (ValueError, TypeError):
            parsed = {}

    hashtags = parsed.get("hashtags") or []
    if isinstance(hashtags, str):
        hashtags = [t.strip() for t in hashtags.split() if t.strip()]
    clean_tags = [t if t.startswith("#") else f"#{t}" for t in hashtags if str(t).strip()]

    return {
        "social_title": str(parsed.get("social_title") or title).strip(),
        "social_caption": str(parsed.get("social_caption") or hook_text).strip(),
        "hashtags": clean_tags[:10],
    }
