"""Performance loop — publish+48h results become structural input to the next concept.

The strategy audit's missing layer: governance protects against spoiling, but nothing
teaches the system what WORKS in the market. Two pieces:

1. ``save_performance_brief()`` — stores the schema-validated publish+48h record under
   the performance directory (``library/performance/`` by default; the
   ``ZAVOD_PERFORMANCE_DIR`` env var overrides — tests point it at a tmp dir).
2. The coupling rule: once >=3 briefs exist, every NEW ``concept_selection`` decision
   must carry ``performance_refs`` covering the latest 3 published items — performance
   stops being a "we learned" sentence and becomes a checked input to the next choice.
   Enforced at the decision-log merge seam (checkpoint.py). With fewer than 3 briefs the
   rule is dormant: the loop has to warm up before it can bind.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from filelock import FileLock
from jsonschema import ValidationError

from schemas.artifacts import validate_artifact

_DEFAULT_DIR = Path(__file__).resolve().parent.parent / "library" / "performance"
REQUIRED_REFS = 3
MIN_AGE = timedelta(hours=48)
MAX_AGE = timedelta(hours=49)


def _config(key: str) -> str | None:
    # Workers and the collector must see the same account and performance directory.
    return os.environ.get(key) or dotenv_values(_DEFAULT_DIR.parents[1] / ".env").get(key)


def performance_dir() -> Path:
    override = _config("ZAVOD_PERFORMANCE_DIR")
    return Path(override).expanduser().resolve() if override else _DEFAULT_DIR


def check_account(account: str | None = None) -> None:
    """Use one private directory per brand, including during concept validation."""
    configured = _config("WINDSOR_INSTAGRAM_ACCOUNT_ID")
    accounts = {v for v in (configured, account) if v}
    for path in performance_dir().glob("ig_*_*.json"):
        _, owner, post = path.stem.split("_", 2)
        if owner.isdigit() and post.isdigit():
            accounts.add(owner)
    if len(accounts) > 1:
        raise ValueError("Instagram account mismatch. Use a separate ZAVOD_PERFORMANCE_DIR per brand.")


def parse_instant(raw: Any) -> datetime:
    """Normalize an unambiguous publication or observation instant to UTC."""
    dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("missing time zone")
    return dt.astimezone(timezone.utc)


def _validate_brief(brief: dict[str, Any]) -> datetime:
    validate_artifact("performance_brief", brief)
    if brief.get("source") == "windsor.ai" and not re.fullmatch(
        r"ig_[0-9]{1,40}_[0-9]{1,40}", brief["performance_id"]
    ):
        raise ValueError("Windsor observations need an account and media id")
    try:
        published = parse_instant(brief["published_at"])
        measured = parse_instant(brief["measured_at"])
    except ValueError as exc:
        raise ValueError("Unparseable ISO-8601 timestamp or missing timezone") from exc
    if any(isinstance(v, float) and not math.isfinite(v) for v in brief["metrics_48h"].values()):
        raise ValueError("Non-finite metric")
    if measured > datetime.now(timezone.utc):
        raise ValueError("Measurement is in the future")
    if not MIN_AGE <= measured - published <= MAX_AGE:
        raise ValueError("Require a measurement 48 to 49 hours after publication")
    return published


def save_performance_brief(brief: dict[str, Any]) -> Path:
    """Validate, then atomically append a private record even with concurrent collectors."""
    _validate_brief(brief)
    pdir = performance_dir()
    pdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = pdir / f"{brief['performance_id']}.json"
    with FileLock(pdir / ".write.lock", timeout=10):
        if path.exists():
            raise DuplicateBriefError(f"{path.name} already exists, history is append-only")
        if brief.get("source") == "windsor.ai":
            check_account(brief["performance_id"].split("_")[1])
        tmp = tempfile.NamedTemporaryFile(dir=pdir, mode="w", encoding="utf-8", delete=False)
        try:
            with tmp:
                json.dump(brief, tmp, indent=1, ensure_ascii=False, allow_nan=False)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return path


class DuplicateBriefError(ValueError):
    """An observation is already recorded under this identifier."""


def latest_performance_briefs(n: int = REQUIRED_REFS) -> list[dict[str, Any]]:
    """Validate persisted records too. Never promote an undated legacy snapshot."""
    check_account()
    briefs = []
    for p in performance_dir().glob("*.json"):
        try:
            b = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(b, dict):
                raise ValueError("expected an object")
            if "measured_at" not in b:
                parse_instant(b.get("published_at"))
                warnings.warn(f"{p.name}: missing measured_at, excluded from concept decisions")
                continue
            published = _validate_brief(b)
            if p.stem != b["performance_id"]:
                raise ValueError("filename does not match performance_id")
        except (ValueError, ValidationError) as exc:
            raise ValueError(f"{p.name}: invalid brief or unparseable timestamp") from exc
        briefs.append((published, p.stem, b))
    briefs.sort(reverse=True)
    return [b for _, _, b in briefs[:n]]


def latest_performance_ids(n: int = REQUIRED_REFS) -> list[str]:
    return [b["performance_id"] for b in latest_performance_briefs(n)]


def concept_refs_violation(decision: dict[str, Any]) -> str | None:
    """The coupling rule for one concept_selection decision, or None when satisfied.

    Dormant until the loop has >=3 published briefs; after that, a concept decision that
    does not reference ALL of the latest 3 performance ids is blocked — choosing the next
    direction while ignoring what just happened is exactly the failure this closes.

    Round-7.1 (re-audit №9): a plain subset check was gameable by padding
    ``performance_refs`` with every known performance_id — the latest 3 are trivially
    "included" without being the actual basis for the decision. Two closures:
      - every ref matching a latest-3 id must carry non-empty ``used_for`` AND ``signal``
        (schema already requires used_for; signal is enforced here);
      - every ref NOT among the latest 3 ("extras") must carry a non-empty ``rationale`` —
        padding is still possible, but each pad is now a written, auditable claim, not a
        free trivial-pass trick.
    """
    if decision.get("category") != "concept_selection":
        return None
    latest = latest_performance_ids()
    if len(latest) < REQUIRED_REFS:
        return None
    latest_set = set(latest)
    did = decision.get("decision_id")
    refs = [r for r in decision.get("performance_refs") or [] if isinstance(r, dict)]
    by_id = {str(r.get("performance_id")): r for r in refs}

    missing = [pid for pid in latest if pid not in by_id]
    if missing:
        return (
            f"concept_selection {did!r} ignores the latest published results {missing} — "
            f"every new concept decision must reference the last {REQUIRED_REFS} "
            "performance briefs (performance_refs)."
        )
    for pid in latest:
        r = by_id[pid]
        if not str(r.get("used_for") or "").strip():
            return f"concept_selection {did!r}: performance_refs entry for {pid!r} has no used_for"
        if not str(r.get("signal") or "").strip():
            return (
                f"concept_selection {did!r}: performance_refs entry for {pid!r} (one of "
                "the latest results) has no 'signal' — a real reference names what it "
                "observed, not just an id."
            )
    for pid, r in by_id.items():
        if pid in latest_set:
            continue
        if not str(r.get("rationale") or "").strip():
            return (
                f"concept_selection {did!r}: performance_refs entry for {pid!r} is not "
                "among the latest results and carries no 'rationale' — extra references "
                "must justify themselves, not just pad the list."
            )
    return None
