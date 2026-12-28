"""OpenAI-compatible AI client for live model listing, highlight detection & social copy."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from openai import OpenAI

from .helpers import format_srt_timestamp, parse_timestamp_to_seconds
from .prompts import (
    DURATION_PRESETS,
    build_highlight_prompt,
    build_social_copy_prompt,
    is_auto_clip_count,
    resolve_output_language_name,
)

LogFn = Callable[[str], None]

_PLACEHOLDER_RE = re.compile(
    r"\{+\s*(?:transcript|num_clips|output_language|video_context|user_direction|direction)\s*\}+",
    re.IGNORECASE,
)
_DIRECTION_SENTINEL_RE = re.compile(
    r"-*\s*USER\s+DIRECTION\s+(?:START|END)\s*-*",
    re.IGNORECASE,
)
_CODE_FENCE_RE = re.compile(r"`{3,}[a-zA-Z0-9_-]*")
_DIVIDER_BAR_RE = re.compile(r"(?:={3,}|-{3,})")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MAX_DIRECTION_CHARS = 2000

_CLOCK_TOKEN = r"(?:\d{1,2}:[0-5]\d:[0-5]\d|\d{1,3}:[0-5]\d)(?:[.,]\d{1,3})?"
_RANGE_SEP = (
    r"(?:"
    r"\s*(?:-->|->|[-–—~])\s*"
    r"|"
    r"\s+(?:sampai\s+dengan|sampai|hingga|s/d|sd|ke|to|until|through|thru)\s+"
    r")"
)
_REQUESTED_RANGE_RE = re.compile(
    rf"(?<!\d)(?<!:)({_CLOCK_TOKEN})(?!:\d)(?!\d){_RANGE_SEP}(?<!\d)(?<!:)({_CLOCK_TOKEN})(?!:\d)(?!\d)",
    re.IGNORECASE,
)

_EXPLICIT_RANGE_TOLERANCE_SEC = 5.0
_DURATION_BOUND_EPSILON_SEC = 0.5
_SENTENCE_END_RE = re.compile(r"[.!?。！？…][\"'”’)\]]*$")
_TRANSLATE_PHRASE_GAP_SEC = 0.55
_TRANSLATE_PHRASE_MAX_WORDS = 12
_TRANSLATE_BATCH_SIZE = 40
_SKIP_TRANSLATE_LANGS = {"", "none", "off", "original", "same", "auto"}


def _redact_secret(message: str, secret: Optional[str]) -> str:
    key = (secret or "").strip()
    if key and len(key) >= 4 and key in message:
        return message.replace(key, "***")
    return message


def sanitize_direction(user_direction: Optional[str]) -> str:
    """Strip template placeholders, prompt-delimiter sentinels, and markdown fences."""
    if not user_direction:
        return ""
    text = str(user_direction).replace("\r\n", "\n").replace("\r", "\n")
    text = _CTRL_CHARS_RE.sub("", text)
    text = _DIRECTION_SENTINEL_RE.sub(" ", text)
    text = _PLACEHOLDER_RE.sub(" ", text)
    text = _CODE_FENCE_RE.sub(" ", text)
    text = _DIVIDER_BAR_RE.sub(" ", text)
    lines: List[str] = []
    for raw_line in text.split("\n"):
        compact = re.sub(r"[ \t]+", " ", raw_line).strip()
        if compact:
            lines.append(compact)
    cleaned = "\n".join(lines).strip()
    if len(cleaned) > _MAX_DIRECTION_CHARS:
        cleaned = cleaned[:_MAX_DIRECTION_CHARS].rstrip()
    return cleaned


def parse_requested_ranges(user_direction: Optional[str]) -> List[Tuple[float, float]]:
    """Extract explicit clock spans ``(start_sec, end_sec)`` requested in user direction."""
    if not user_direction:
        return []
    text = str(user_direction)
    ranges: List[Tuple[float, float]] = []
    seen: set[Tuple[float, float]] = set()
    for match in _REQUESTED_RANGE_RE.finditer(text):
        start_s = round(parse_timestamp_to_seconds(match.group(1)), 3)
        end_s = round(parse_timestamp_to_seconds(match.group(2)), 3)
        if end_s <= start_s:
            continue
        pair = (start_s, end_s)
        if pair not in seen:
            seen.add(pair)
            ranges.append(pair)
    return ranges


def _highlight_bounds(item: Dict[str, Any]) -> Tuple[float, float, float]:
    start_raw = item.get("start_seconds")
    end_raw = item.get("end_seconds")
    start_s = (
        float(start_raw)
        if start_raw is not None
        else parse_timestamp_to_seconds(item.get("start_time", 0.0))
    )
    end_s = (
        float(end_raw)
        if end_raw is not None
        else parse_timestamp_to_seconds(item.get("end_time", 0.0))
    )
    if end_s > start_s:
        dur = end_s - start_s
    else:
        dur = max(0.0, float(item.get("duration_seconds") or 0.0))
    return start_s, end_s, dur


def _matches_requested_range(
    start_s: float,
    end_s: float,
    requested_ranges: List[Tuple[float, float]],
    tolerance: float = _EXPLICIT_RANGE_TOLERANCE_SEC,
) -> bool:
    for req_start, req_end in requested_ranges:
        if abs(start_s - req_start) <= tolerance and abs(end_s - req_end) <= tolerance:
            return True
    return False


def filter_highlights_by_duration(
    highlights: List[Dict[str, Any]],
    *,
    num_clips: Optional[int],
    duration_preset: str,
    requested_ranges: List[Tuple[float, float]],
) -> List[Dict[str, Any]]:
    """Filter highlights against preset duration bounds, exempting explicit clock ranges."""
    limit = 20 if num_clips is None else max(1, int(num_clips))
    if not highlights:
        return []

    preset_key = (duration_preset or "medium").strip().lower()
    min_s, max_s, _, _ = DURATION_PRESETS.get(preset_key, DURATION_PRESETS["medium"])
    req_ranges = list(requested_ranges or [])

    passed: List[Dict[str, Any]] = []
    rejected: List[Tuple[float, int, Dict[str, Any]]] = []

    for idx, hl in enumerate(highlights):
        start_s, end_s, dur = _highlight_bounds(hl)
        if _matches_requested_range(start_s, end_s, req_ranges):
            passed.append(hl)
            continue
        if (min_s - _DURATION_BOUND_EPSILON_SEC) <= dur <= (max_s + _DURATION_BOUND_EPSILON_SEC):
            passed.append(hl)
            continue
        distance = (min_s - dur) if dur < min_s else (dur - max_s)
        rejected.append((distance, idx, hl))

    if passed:
        return passed[:limit]

    # All candidates fell outside preset bounds (e.g. short source video):
    # keep the closest-to-range candidates rather than failing with zero clips.
    rejected.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in rejected[:limit]]


def _normalize_base_url(base_url: Optional[str]) -> Optional[str]:
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        return None
    if raw.endswith("/chat/completions"):
        raw = raw[: -len("/chat/completions")]
    elif raw.endswith("/models"):
        raw = raw[: -len("/models")]
    return raw


def _make_client(
    base_url: Optional[str],
    api_key: Optional[str],
    timeout: float = 120.0,
    max_retries: int = 3,
) -> OpenAI:
    norm_url = _normalize_base_url(base_url)
    # Local Ollama / LM Studio endpoints allow dummy keys when empty
    key = (api_key or "").strip() or "sk-local-no-key"
    kwargs: Dict[str, Any] = {
        "api_key": key,
        "timeout": timeout,
        "max_retries": max(0, int(max_retries)),
    }
    if norm_url:
        kwargs["base_url"] = norm_url
    return OpenAI(**kwargs)


def list_ai_models(
    base_url: Optional[str],
    api_key: Optional[str],
) -> List[Dict[str, str]]:
    """Fetch live model list from an OpenAI-compatible ``/models`` endpoint."""
    try:
        client = _make_client(base_url, api_key, timeout=25.0)
        resp = client.models.list()
    except Exception as exc:
        raise RuntimeError(_redact_secret(str(exc), api_key)) from None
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
        try:
            client = _make_client(base_url, api_key, timeout=30.0)
            resp = client.chat.completions.create(
                model=model_id,
                messages=[{"role": "user", "content": "Reply with OK"}],
                max_tokens=8,
                temperature=0,
            )
        except Exception as exc:
            raise RuntimeError(_redact_secret(str(exc), api_key)) from None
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
    num_clips: Optional[int | str] = 5,
    output_language: str = "Indonesian",
    video_context: str = "",
    user_direction: str = "",
    duration_preset: str = "medium",
    custom_prompt: Optional[str] = None,
    video_duration: float = 0.0,
    temperature: Optional[float] = None,
    on_log: Optional[LogFn] = None,
) -> Dict[str, Any]:
    """Call OpenAI-compatible LLM (with fallback models) to extract viral highlights."""
    if not (model or "").strip():
        raise ValueError("AI model is empty. Select a model via Fetch Models in Settings first.")
    if not (transcript or "").strip():
        raise ValueError("Transcript is empty — cannot analyze highlights.")

    auto_count = is_auto_clip_count(num_clips)
    target_clips: Optional[int] = None if auto_count else max(1, int(num_clips))  # type: ignore[arg-type]
    request_clips: Optional[int] = None if auto_count else min(25, target_clips + 2)  # type: ignore[operator]
    clean_direction = sanitize_direction(user_direction)
    has_direction = bool(clean_direction)
    requested_ranges = parse_requested_ranges(clean_direction) if has_direction else []
    effective_temperature = (
        float(temperature)
        if temperature is not None
        else (0.3 if has_direction else 0.7)
    )

    prompt = build_highlight_prompt(
        transcript=transcript,
        num_clips=request_clips,
        output_language=output_language,
        video_context=video_context,
        user_direction=clean_direction,
        duration_preset=duration_preset,
        custom_template=custom_prompt,
    )

    candidates = [model.strip()]
    for fb in fallback_models or []:
        fb_clean = (fb or "").strip()
        if fb_clean and fb_clean not in candidates:
            candidates.append(fb_clean)

    client = _make_client(base_url, api_key, timeout=180.0, max_retries=3)
    last_error: Optional[Exception] = None
    used_model = candidates[0]
    raw_content = ""

    for cand in candidates:
        try:
            if on_log:
                count_desc = (
                    "auto clip count: AI decides 1-20"
                    if auto_count
                    else f"requesting {request_clips} candidates for {target_clips} clips"
                )
                on_log(
                    f"Sending transcript ({len(transcript):,} chars) to AI model '{cand}' "
                    f"({count_desc}, temp={effective_temperature:.1f})..."
                )
            resp = client.chat.completions.create(
                model=cand,
                messages=[{"role": "user", "content": prompt}],
                temperature=effective_temperature,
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
            if not has_direction:
                normalized.sort(key=lambda h: (-h["virality_score"], h["start_seconds"]))

            filtered = filter_highlights_by_duration(
                normalized,
                num_clips=target_clips,
                duration_preset=duration_preset,
                requested_ranges=requested_ranges,
            )
            for i, h in enumerate(filtered):
                h["index"] = i + 1
                h["id"] = f"hl_{i + 1}"

            used_model = cand
            if on_log:
                on_log(
                    f"Found {len(filtered)} viral highlights (from {len(normalized)} candidates) using '{used_model}'."
                )
            return {
                "model": used_model,
                "highlights": filtered,
                "raw_count": len(raw_items),
            }
        except Exception as exc:
            last_error = exc
            if on_log:
                safe_err = _redact_secret(str(exc), api_key)
                on_log(f"Model '{cand}' failed: {safe_err}. Trying fallback if configured...")

    safe_last = _redact_secret(str(last_error), api_key)
    raise RuntimeError(f"AI highlight detection failed across all models: {safe_last}")


def _group_words_into_phrases(words: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group timed word tokens into short natural phrases for accurate LLM translation."""
    phrases: List[Dict[str, Any]] = []
    buf: List[Dict[str, Any]] = []

    def _flush() -> None:
        if not buf:
            return
        p_start = float(buf[0].get("start", 0.0))
        p_end = max(p_start + 0.05, float(buf[-1].get("end", p_start + 0.05)))
        text = " ".join(
            str(w.get("word") or "").strip()
            for w in buf
            if str(w.get("word") or "").strip()
        )
        phrases.append(
            {
                "id": len(phrases),
                "start": p_start,
                "end": p_end,
                "text": text,
                "words": list(buf),
            }
        )
        buf.clear()

    for raw_w in words:
        token = str(raw_w.get("word") or "").strip()
        if not token:
            continue
        w_start = float(raw_w.get("start", 0.0))
        if buf:
            prev_end = float(buf[-1].get("end", w_start))
            prev_tok = str(buf[-1].get("word") or "").strip()
            gap = w_start - prev_end
            if (
                gap >= _TRANSLATE_PHRASE_GAP_SEC
                or _SENTENCE_END_RE.search(prev_tok)
                or len(buf) >= _TRANSLATE_PHRASE_MAX_WORDS
            ):
                _flush()
        buf.append(raw_w)

    _flush()
    return phrases


def _extract_translation_array(raw_text: str) -> List[Dict[str, Any]]:
    """Parse an LLM translation response into a list of ``{\"id\": int, \"text\": str}`` dicts."""
    cleaned = _strip_code_fences(raw_text)
    if not cleaned:
        raise ValueError("AI returned an empty translation response.")

    def _keep_dicts(items: List[Any]) -> List[Dict[str, Any]]:
        return [x for x in items if isinstance(x, dict) and "id" in x and "text" in x]

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            out = _keep_dicts(parsed)
            if out:
                return out
        if isinstance(parsed, dict):
            for key in ("translations", "phrases", "items", "segments", "data"):
                val = parsed.get(key)
                if isinstance(val, list):
                    out = _keep_dicts(val)
                    if out:
                        return out
    except json.JSONDecodeError:
        pass

    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end > start:
        sub_fixed = re.sub(r",\s*([\]}])", r"\1", cleaned[start : end + 1])
        try:
            parsed = json.loads(sub_fixed)
            if isinstance(parsed, list):
                out = _keep_dicts(parsed)
                if out:
                    return out
        except json.JSONDecodeError:
            pass

    results: List[Dict[str, Any]] = []
    decoder = json.JSONDecoder()
    idx = 0
    length = len(cleaned)
    while idx < length:
        brace = cleaned.find("{", idx)
        if brace == -1:
            break
        try:
            obj, end_pos = decoder.raw_decode(cleaned, brace)
            if isinstance(obj, dict) and "id" in obj and "text" in obj:
                results.append(obj)
            idx = end_pos
        except json.JSONDecodeError:
            idx = brace + 1
    if results:
        return results

    raise ValueError(f"Could not parse JSON translation array: {cleaned[:200]}")


def _distribute_tokens_over_span(tokens: List[str], start: float, end: float) -> List[Dict[str, Any]]:
    """Distribute translated tokens across ``[start, end]`` proportionally by word length."""
    p_start = float(start)
    p_end = max(p_start + 0.05, float(end))
    span = p_end - p_start
    weights = [max(1, len(re.sub(r"\W+", "", tok)) or len(tok)) for tok in tokens]
    total_w = float(sum(weights))
    out: List[Dict[str, Any]] = []
    cum = 0.0
    prev_end = p_start
    count = len(tokens)
    for idx, (tok, weight) in enumerate(zip(tokens, weights)):
        w_start = p_start if idx == 0 else prev_end
        cum += weight
        if idx == count - 1:
            w_end = p_end
        else:
            raw_end = p_start + span * (cum / total_w)
            rounded = round(raw_end, 4)
            w_end = rounded if w_start < rounded < p_end else raw_end
        out.append({"word": tok, "start": w_start, "end": w_end})
        prev_end = w_end
    return out


def translate_caption_words(
    words: List[Dict[str, Any]],
    *,
    target_language: str,
    base_url: Optional[str],
    api_key: Optional[str],
    model: str,
    on_log: Optional[LogFn] = None,
) -> List[Dict[str, Any]]:
    """Translate word-level captions into ``target_language`` while preserving phrase timestamps."""
    if not words:
        return []
    lang_key = (target_language or "").strip().lower()
    if lang_key in _SKIP_TRANSLATE_LANGS:
        return list(words)
    model_id = (model or "").strip()
    if not model_id:
        if on_log:
            on_log(f"Caption translation to '{target_language}' skipped: no AI model configured.")
        return list(words)

    phrases = _group_words_into_phrases(words)
    if not phrases:
        return list(words)

    lang_name = resolve_output_language_name(target_language, fallback=target_language.strip())
    translated_by_id: Dict[int, str] = {}

    try:
        client = _make_client(base_url, api_key, timeout=60.0, max_retries=3)
        for offset in range(0, len(phrases), _TRANSLATE_BATCH_SIZE):
            batch = phrases[offset : offset + _TRANSLATE_BATCH_SIZE]
            payload = [{"id": p["id"], "text": p["text"]} for p in batch]
            prompt = (
                f"Translate each short video subtitle phrase below into natural spoken {lang_name}.\n"
                "Keep every phrase concise so it reads cleanly as vertical video captions.\n"
                "Return ONLY a valid JSON array matching the input IDs with no markdown fences and no extra text:\n"
                '[{"id": 0, "text": "..."}]\n\n'
                f"Input:\n{json.dumps(payload, ensure_ascii=False)}"
            )
            resp = client.chat.completions.create(
                model=model_id,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
            )
            raw_content = (resp.choices[0].message.content or "").strip() if resp.choices else ""
            parsed = _extract_translation_array(raw_content)
            for item in parsed:
                try:
                    pid = int(item["id"])
                except (ValueError, TypeError):
                    continue
                txt = str(item.get("text") or "").strip()
                if txt:
                    translated_by_id[pid] = txt

        if not translated_by_id:
            raise ValueError("AI returned zero translated caption phrases.")

        translated_words: List[Dict[str, Any]] = []
        for p in phrases:
            txt = translated_by_id.get(p["id"], "")
            tokens = txt.split() if txt else []
            if not tokens:
                translated_words.extend(p["words"])
            else:
                translated_words.extend(_distribute_tokens_over_span(tokens, p["start"], p["end"]))
        return translated_words
    except Exception as exc:
        if on_log:
            safe_err = _redact_secret(str(exc), api_key)
            on_log(f"Caption translation to '{lang_name}' failed ({safe_err}); keeping original captions.")
        return list(words)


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
    try:
        client = _make_client(base_url, api_key, timeout=60.0)
        resp = client.chat.completions.create(
            model=model.strip(),
            messages=[{"role": "user", "content": prompt}],
            temperature=0.6,
        )
    except Exception as exc:
        raise RuntimeError(_redact_secret(str(exc), api_key)) from None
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
