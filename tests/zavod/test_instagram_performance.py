"""Offline, synthetic Windsor observations. No account or provider keys required."""

import io
import json
from datetime import datetime, timedelta, timezone

import pytest
import requests
from jsonschema import ValidationError

from lib.instagram_performance import FIELDS, collect, fetch_recent, idea_evidence
from lib.performance_loop import (
    concept_refs_violation, latest_performance_briefs, latest_performance_ids,
    save_performance_brief,
)
from scripts.instagram_performance import main

START = datetime(2020, 1, 1, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    monkeypatch.setenv("ZAVOD_PERFORMANCE_DIR", str(tmp_path / "private"))
    monkeypatch.setattr("scripts.instagram_performance.load_env", lambda: None)
    monkeypatch.delenv("WINDSOR_API_KEY", raising=False)
    monkeypatch.setenv("WINDSOR_INSTAGRAM_ACCOUNT_ID", "123")


def row(media="42", when=START, hours=48, **extra):
    fetched = when + timedelta(hours=hours)
    return {
        "account_id": "123", "media_id": media, "media_type": "REELS",
        "timestamp": when.astimezone(timezone(timedelta(hours=4))).strftime("%Y-%m-%dT%H:%M:%S%z"),
        "data_fetched_at": fetched.replace(tzinfo=None).isoformat(),
        "media_views": 500, "media_saved": "2", "media_reach": 250, "media_shares": 0,
        "media_reel_avg_watch_time": 12670, **extra,
    }


def test_capture_is_private_append_only_and_idempotent(tmp_path):
    payload = {"status": "done", "data": [row(media_caption="do not retain")]}
    assert collect(payload, "123", preview=True) == {"eligible": 1}
    assert not (tmp_path / "private").exists()
    assert collect(payload, "123") == {"saved": 1}
    payload["data"][0]["media_saved"] = 99
    assert collect(payload, "123") == {"already_saved": 1}
    b, = latest_performance_briefs()
    assert b["measured_at"] == "2020-01-03T12:00:00+00:00"
    assert b["published_at"] == START.isoformat()
    assert b["metrics_48h"]["saves"] == 2
    assert b["metrics_48h"]["comments"] is None
    assert b["metrics_48h"]["average_watch_time_seconds"] == 12.67
    assert "do not retain" not in json.dumps(b)
    assert b["verdict"]["repeat_topic"] is None
    observed = idea_evidence()["observations"][0]["signal"]
    assert observed["saves_per_1000_reached"] == 8
    assert observed["shares_per_1000_reached"] == 0
    assert "comments" not in observed


def test_due_posts_and_stale_cache_are_distinct():
    recent = datetime.now(timezone.utc) - timedelta(hours=3)
    rows = [row("1", recent, hours=2), row("2", hours=47.999),
            row("3", hours=49), row("4", hours=49.001)]
    assert collect({"data": rows}, "123") == {
        "pending": 1, "stale": 1, "saved": 1, "outside_window": 1,
    }
    assert latest_performance_ids() == ["ig_123_3"]


@pytest.mark.parametrize("change", [
    {"timestamp": "2020-01-01T12:00:00"}, {"data_fetched_at": None},
    {"data_fetched_at": "3000-01-01T12:00:00Z"},
    {"media_id": "../escape"}, {"media_saved": -1}, {"media_saved": True},
    {"media_views": 1.5}, {"media_reel_avg_watch_time": float("nan")},
    dict.fromkeys(["media_saved", "media_views", "media_reach", "media_shares",
                   "media_reel_avg_watch_time"]),
])
def test_bad_rows_do_not_drop_good_ones(change):
    assert collect({"data": [row(**change), row("10")]}, "123") == {"invalid": 1, "saved": 1}
    assert latest_performance_ids() == ["ig_123_10"]


@pytest.mark.parametrize("payload", [
    {"status": "failed", "data": []}, {"data": [row()], "total_rows": 2},
    {"data": [row(), row("43", account_id="124")]}, {"error": "auth"}, [],
])
def test_bad_batch_does_not_write(payload):
    with pytest.raises(ValueError):
        collect(payload, "123")
    assert latest_performance_ids() == []


def test_carousel_with_zero_reach_and_non_organic_posts():
    rows = [row("1", media_type="CAROUSEL_ALBUM", media_reach=0),
            row("2", media_product_type="AD"), row("3", media_product_type="STORY")]
    assert collect({"data": rows}, "123") == {"saved": 1, "unsupported": 2}
    info = idea_evidence()["observations"][0]
    assert info["format"] == "carousel"
    assert "average_watch_time_seconds" not in info["signal"]
    assert "saves_per_1000_reached" not in info["signal"]


def test_three_distinct_posts_feed_the_next_concept():
    rows = [row(str(i), when=START + timedelta(days=i)) for i in (3, 4, 1, 2)]
    collect({"data": rows}, "123")
    evidence = idea_evidence()
    assert evidence["references_required"]
    assert latest_performance_ids() == ["ig_123_4", "ig_123_3", "ig_123_2"]
    decision = {"category": "concept_selection"}
    assert concept_refs_violation(decision)
    decision["performance_refs"] = [
        {"performance_id": b["performance_id"], "used_for": "adapt_opening",
         "signal": f'{b["signal"]["average_watch_time_seconds"]}s average watch time'}
        for b in evidence["observations"]
    ]
    assert concept_refs_violation(decision) is None
    decision["performance_refs"][0]["used_for"] = " "
    assert "used_for" in concept_refs_violation(decision)


@pytest.mark.parametrize("changes", [
    {"metrics_48h": {}}, {"metrics_48h": {"views": None}}, {"metrics_48h": {"saves": -1}},
    {"measured_at": "2020-01-03T11:59:59Z"}, {"measured_at": "2020-01-04T12:00:00Z"},
    {"measured_at": "2020-01-03T12:00:00"}, {"performance_id": "../secret"},
    {"measured_at": "3000-01-03T12:00:00Z", "published_at": "3000-01-01T12:00:00Z"},
])
def test_manual_ingest_cannot_bypass_observation_checks(changes):
    collect({"data": [row()]}, "123")
    b, = latest_performance_briefs()
    with pytest.raises((ValueError, ValidationError)):
        save_performance_brief({**b, "performance_id": "ig_123_43", **changes})


def test_legacy_records_are_not_counted_or_rewritten(tmp_path):
    collect({"data": [row()]}, "123")
    path = tmp_path / "private/ig_123_42.json"
    b = json.loads(path.read_text())
    del b["measured_at"]
    path.write_text(json.dumps(b))
    with pytest.warns(UserWarning, match="missing measured_at"):
        assert not latest_performance_ids()
    assert json.loads(path.read_text()) == b
    with pytest.raises(ValidationError):
        save_performance_brief(b)


def test_transport_and_cli(monkeypatch, capsys):
    class Response:
        status_code = 200

        def json(self):
            return {"data": [row()]}

    def read(url, *, params, timeout, allow_redirects):
        assert url == "https://connectors.windsor.ai/instagram"
        assert params["select_accounts"] == "123"
        assert "data_fetched_at" in params["fields"].split(",")
        assert params["date_preset"] == "last_3dT"
        assert timeout and not allow_redirects
        return Response()

    monkeypatch.setattr(requests, "get", read)
    monkeypatch.setenv("WINDSOR_API_KEY", "fake-only")
    monkeypatch.setenv("WINDSOR_INSTAGRAM_ACCOUNT_ID", "123")
    assert main(["fields"]) == 0
    assert json.loads(capsys.readouterr().out) == list(FIELDS)
    assert main(["pull"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"] == {"saved": 1}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(Response().json())))
    assert main(["import"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"] == {"already_saved": 1}
    assert main(["ideas"]) == 0
    assert not json.loads(capsys.readouterr().out)["references_required"]


def test_transport_does_not_log_api_key(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.Timeout("example?api_key=private")

    monkeypatch.setattr(requests, "get", fail)
    with pytest.raises(ValueError, match="Windsor read failed") as exc:
        fetch_recent("123", "private")
    assert "private" not in str(exc.value)


def test_different_brands_cannot_mix_on_read_or_write(monkeypatch):
    collect({"data": [row()]}, "123")
    with pytest.raises(ValueError, match="separate"):
        collect({"data": [row(account_id="999")]}, "999")
    monkeypatch.setenv("WINDSOR_INSTAGRAM_ACCOUNT_ID", "999")
    with pytest.raises(ValueError, match="separate"):
        idea_evidence()
    with pytest.raises(ValueError, match="separate"):
        concept_refs_violation({"category": "concept_selection"})


def test_malformed_media_and_already_captured_posts():
    collect({"data": [row()]}, "123")
    payload = {"data": [row(media_type=[]), row(hours=60), row("2")]}
    assert collect(payload, "123") == {"invalid": 1, "already_saved": 1, "saved": 1}


def test_compare_matching_formats_only():
    collect({"data": [
        row("1", media_saved=1),
        row("2", when=START + timedelta(days=1), media_type="CAROUSEL_ALBUM", media_saved=90),
    ]}, "123")
    assert idea_evidence()["comparison"] is None
    collect({"data": [row("3", when=START + timedelta(days=2), media_saved=5)]}, "123")
    assert idea_evidence()["comparison"] == {
        "current": "ig_123_3", "baseline": "ig_123_1",
        "difference": {"saves_per_1000_reached": 16.0, "shares_per_1000_reached": 0.0},
    }


def test_watcher_retries_and_keeps_the_first_observation(monkeypatch, capsys):
    replies = iter([{"status": "failed"}, {"data": [row()]}, {"data": [row(media_saved=99)]}])
    monkeypatch.setenv("WINDSOR_API_KEY", "fake-only")
    monkeypatch.setattr("scripts.instagram_performance.fetch_recent", lambda *args: next(replies))
    delays = []

    def tick(delay):
        delays.append(delay)
        if len(delays) == 3:
            raise KeyboardInterrupt

    monkeypatch.setattr("scripts.instagram_performance.time.sleep", tick)
    with pytest.raises(KeyboardInterrupt):
        main(["pull", "--watch"])
    out = capsys.readouterr()
    assert "failed" in out.err
    assert "already_saved" in out.out
    assert delays == [900, 900, 900]
    assert latest_performance_briefs()[0]["metrics_48h"]["saves"] == 2
