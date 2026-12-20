"""Read-only Windsor.ai Instagram observations for the ZavodOM idea stage."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

import requests
from jsonschema import ValidationError

from lib.performance_loop import (
    MAX_AGE, MIN_AGE, REQUIRED_REFS, DuplicateBriefError, parse_instant,
    check_account, latest_performance_briefs, performance_dir, save_performance_brief,
)

COUNTS = {
    "views": "media_views", "reach": "media_reach", "saves": "media_saved",
    "shares": "media_shares", "comments": "media_comments_count",
    "profile_visits": "media_profile_visits", "follows": "media_follows",
}
FIELDS = (
    "account_id", "media_id", "timestamp", "data_fetched_at", "media_type",
    "media_product_type", *COUNTS.values(), "media_reel_avg_watch_time",
)
FORMATS = {"CAROUSEL_ALBUM": "carousel", "IMAGE": "image", "VIDEO": "video",
           "REELS": "reel", "REEL": "reel"}


def _id(value: Any) -> str:
    if not re.fullmatch(r"[0-9]{1,40}", str(value)):
        raise ValueError("Expected a numeric Instagram id")
    return str(value)


def fetch_recent(account: str, api_key: str) -> dict:
    """Query a single account. Never surface URLs, keys or provider error bodies."""
    params = {
        "api_key": api_key, "select_accounts": _id(account),
        "date_preset": "last_3dT", "fields": ",".join(FIELDS),
        "refresh_since": "3d", "refresh_interval": "1h",
    }
    if not api_key.strip():
        raise ValueError("Missing WINDSOR_API_KEY")
    try:
        response = requests.get("https://connectors.windsor.ai/instagram", params=params,
                                timeout=(5, 60), allow_redirects=False)
        if response.status_code != 200:
            raise ValueError(f"Windsor read failed (HTTP {response.status_code})")
        return response.json()
    except requests.RequestException:
        raise ValueError("Windsor read failed, check connectivity and credentials") from None


def _observation_time(raw: str) -> datetime:
    # Windsor documents data_fetched_at as UTC even when the offset is omitted.
    if not isinstance(raw, str) or len(raw) < 19:
        raise ValueError("Missing provider observation time")
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _count(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return int(value)
    if type(value) is int and value >= 0:
        return value
    if type(value) is float and value >= 0 and value.is_integer():
        return int(value)
    raise ValueError("Invalid count")


def _metrics(row: dict, kind: str) -> dict:
    metrics = {name: _count(row.get(field)) for name, field in COUNTS.items()}
    watch = row.get("media_reel_avg_watch_time")
    if kind == "reel" and watch is not None:
        if type(watch) not in (int, float) or not math.isfinite(watch) or watch < 0:
            raise ValueError("Invalid average watch time")
        metrics["average_watch_time_seconds"] = watch / 1000
    return metrics


def _experiment(kind: str, metrics: dict) -> str:
    if kind == "reel" and metrics.get("average_watch_time_seconds") is not None:
        return "Keep topic and duration fixed. Test a different opening against average watch time."
    if metrics.get("reach") and metrics.get("saves") is not None:
        return "Keep topic and format fixed. Test a different opening against saves per 1,000 reached."
    return "Collect a comparable baseline for this format before changing the topic."


def collect(payload: dict, account: str, *, preview: bool = False) -> dict[str, int]:
    """Accept the native Windsor response. Rows outside the window never enter storage."""
    account = _id(account)
    if (not isinstance(payload, dict) or payload.get("status", "done") != "done"
            or payload.get("error") or not isinstance(payload.get("data"), list)):
        raise ValueError("Expected a completed Windsor response with data rows")
    rows = payload["data"]
    if payload.get("total_rows", len(rows)) != len(rows):
        raise ValueError("Incomplete Windsor response")
    if any(not isinstance(row, dict) or _id(row.get("account_id")) != account for row in rows):
        raise ValueError("Account mismatch, no rows imported")
    check_account(account)
    results: Counter[str] = Counter()
    now = datetime.now(timezone.utc)
    for row in rows:
        try:
            product, media_type = row.get("media_product_type"), row.get("media_type")
            if not isinstance(media_type, str) or (product is not None and not isinstance(product, str)):
                raise ValueError("Invalid media type")
            kind = "reel" if product in ("REEL", "REELS") else FORMATS.get(media_type)
            if not kind or product in ("STORY", "AD"):
                results["unsupported"] += 1
                continue
            media = _id(row.get("media_id"))
            pid = f"ig_{account}_{media}"
            if (performance_dir() / f"{pid}.json").exists():
                results["already_saved"] += 1
                continue
            published = parse_instant(row["timestamp"])
            measured = _observation_time(row["data_fetched_at"])
            if measured > now or measured < published:
                raise ValueError("Invalid measurement time")
            age = measured - published
            if age < MIN_AGE:
                results["pending" if now - published < MIN_AGE else "stale"] += 1
                continue
            if age > MAX_AGE:
                results["outside_window"] += 1
                continue
            metrics = _metrics(row, kind)
            if all(v is None for v in metrics.values()):
                raise ValueError("No measurements")
            brief = {
                "version": "1.0", "performance_id": pid,
                "project_id": f"instagram_{media}", "platform": "instagram",
                "source": "windsor.ai", "format": kind, "metrics_48h": metrics,
                "published_at": published.isoformat(), "measured_at": measured.isoformat(),
                "verdict": {"keep_hook_type": None, "repeat_topic": None,
                            "next_test": _experiment(kind, metrics)},
            }
            if preview:
                results["eligible"] += 1
            else:
                save_performance_brief(brief)
                results["saved"] += 1
        except DuplicateBriefError:
            results["already_saved"] += 1
        except (KeyError, ValueError, OverflowError, ValidationError):
            results["invalid"] += 1
    return dict(results)


def idea_evidence() -> dict:
    """Give the director observations and one next test. The creative choice stays open."""
    records = []
    for b in latest_performance_briefs():
        m = b["metrics_48h"]
        observed = {k: v for k, v in m.items() if v is not None}
        if m.get("reach"):
            for k in ("saves", "shares"):
                if m.get(k) is not None:
                    observed[f"{k}_per_1000_reached"] = round(m[k] * 1000 / m["reach"], 2)
        records.append({
            "performance_id": b["performance_id"], "platform": b["platform"],
            "format": b["format"], "published_at": b["published_at"],
            "measured_at": b["measured_at"], "signal": observed,
            "next_test": b["verdict"].get("next_test"),
        })
    # Compare the latest post to the nearest like-for-like baseline only.
    # Do not pool reach, infer causation or compare watch times of unknown durations.
    comparison = None
    if records:
        current = records[0]
        for prior in records[1:]:
            if (prior["platform"], prior["format"]) != (current["platform"], current["format"]):
                continue
            differences = {
                key: round(current["signal"][key] - prior["signal"][key], 2)
                for key in ("saves_per_1000_reached", "shares_per_1000_reached")
                if key in current["signal"] and key in prior["signal"]
            }
            if differences:
                comparison = {
                    "current": current["performance_id"], "baseline": prior["performance_id"],
                    "difference": differences,
                }
                break
    return {"references_required": len(records) >= REQUIRED_REFS,
            "observations": records, "comparison": comparison}
