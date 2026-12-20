"""Verify Zavod delivery outcomes and one-to-one render coverage at the checkpoint seam."""
import pytest

from lib.checkpoint import CheckpointValidationError, validate_checkpoint
from lib.continuity_checker import build_review_request
from tests.zavod.test_gates import _cp, _filled_continuity_report


def _publish(*statuses, visibility=None, stage_status="completed"):
    entries = [
        {"platform": "website", "status": status, "timestamp": "2026-07-13T00:00:00Z"}
        for status in statuses
    ]
    if visibility:
        entries[-1]["visibility"] = visibility
    return _cp("publish", stage_status, {"publish_log": {"version": "1.0", "entries": entries}})


@pytest.mark.parametrize("statuses", [(), ("failed",), ("draft", "failed")])
def test_publish_cannot_close_empty_or_with_a_failed_destination(statuses):
    with pytest.raises(CheckpointValidationError, match="publish_log"):
        validate_checkpoint(_publish(*statuses))


@pytest.mark.parametrize("status", ["draft", "pending_review"])
@pytest.mark.parametrize("stage_status", ["completed", "awaiting_human"])
def test_public_draft_blocked_even_while_waiting_for_owner(status, stage_status):
    with pytest.raises(CheckpointValidationError, match="public"):
        validate_checkpoint(_publish(status, visibility="public", stage_status=stage_status))


def test_private_review_and_interrupted_publish_are_still_supported():
    validate_checkpoint(_publish("draft"))
    validate_checkpoint(_publish("pending_review", visibility="private"))
    validate_checkpoint(_publish("failed", stage_status="awaiting_human"))


def _compose(paths, reports):
    outputs = [
        {"path": path, "format": "mp4", "resolution": "1080x1920", "duration_seconds": 5}
        for path in paths
    ]
    report = {"version": "1.0", "outputs": outputs, "continuity_reports": reports}
    return _cp("compose", "completed", {"render_report": report})


@pytest.mark.parametrize("clips", [
    ["final.mp4"], ["final.mp4", "final.mp4"], ["hy/final.mp4", "final.mp4"],
])
def test_shared_basename_cannot_cover_distinct_versions(clips):
    reports = [_filled_continuity_report(clip, True) for clip in clips]
    with pytest.raises(CheckpointValidationError, match="continuity"):
        validate_checkpoint(_compose(["hy/final.mp4", "en/final.mp4"], reports))


def test_distinct_clip_paths_disambiguate_versions():
    paths = ["hy/final.mp4", "en/final.mp4"]
    reports = [_filled_continuity_report(path, True) for path in paths]
    validate_checkpoint(_compose(paths, reports))


def test_duplicate_output_paths_cannot_reuse_a_single_report():
    with pytest.raises(CheckpointValidationError, match="continuity"):
        validate_checkpoint(_compose(["renders/final.mp4", "renders/./final.mp4"],
                                     [_filled_continuity_report("final.mp4", True)]))


def test_builder_basename_still_works_when_unique(monkeypatch):
    monkeypatch.setattr("lib.continuity_checker.sample_frames", lambda video, n: ["frame.jpg"])
    path = "renders/final.mp4"
    report = build_review_request(path, {})
    assert report["clip"] == "final.mp4"
    for anchor in report["anchors"]:
        anchor["persists"] = True
    validate_checkpoint(_compose([path], [report]))
