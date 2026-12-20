"""Read-only status checks against real local plans and simulated host receipts."""
import json
from pathlib import Path

import pytest

from lib.agent_router import build_agent_request
from lib.orchestrator import (
    OrchestratorError, advance, execute_agent_run, initialize_agent_run, initialize_revision_run,
)
from scripts.team_status import main

from .conftest import approval_for
from .test_agent_dispatcher import _result


def report(tmp_path, capsys, *, code=0, pipeline="zavod-content"):
    assert main(["test", "--root", str(tmp_path), "--pipeline", pipeline, "--json"]) == code
    output = capsys.readouterr()
    assert "PRIVATE" not in output.out + output.err
    return json.loads(output.out)


def test_status_is_read_only_and_redacts_untrusted_input(tmp_path, capsys):
    assert report(tmp_path, capsys, code=2)["error"]
    assert not (tmp_path / "test").exists()
    request = build_agent_request("PRIVATE", required_capabilities=["missing-craft"])
    run = initialize_agent_run(tmp_path, "test", request)
    assert report(tmp_path, capsys, code=2, pipeline="unknown")["error"]
    snapshot = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    row, = report(tmp_path, capsys)["requests"]
    assert row["status"] == "blocked"
    assert row["unmatched_capabilities"] == ["missing-craft"]
    assert snapshot == {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    (Path(run["run_directory"]) / "request.json").write_text('{"text":"PRIVATE"}')
    assert report(tmp_path, capsys, code=2)["error"]


def test_owner_pause_then_uncertain_external_call(tmp_path, capsys):
    req = build_agent_request("Render the paid video", request_id="render")
    initialize_agent_run(tmp_path, "test", req)

    def host(task, context):
        if task["agent_id"] == "media-producer":
            raise RuntimeError("PRIVATE")
        return _result(task)

    execute_agent_run(tmp_path, "test", "render", host)
    row, = report(tmp_path, capsys)["requests"]
    assert row["status"] == "owner_required"
    assert row["tasks"] == ["render:media-producer"]
    with pytest.raises(OrchestratorError):
        execute_agent_run(tmp_path, "test", "render", host,
                          approval_provider=lambda t, h: approval_for(t, action_hash=h))
    row, = report(tmp_path, capsys)["requests"]
    assert row["status"] == "reconciliation_required"
    assert len(row["pending_dispatches"]["render:media-producer"]) == 64


@pytest.mark.parametrize(("agent", "outcome", "status"), [
    ("scriptwriter", "failed", "fallback_required"),
    ("executive-producer", "failed", "failed"),
    ("executive-producer", "input_required", "input_required"),
])
def test_actionable_handoffs(tmp_path, capsys, agent, outcome, status):
    request = build_agent_request("Write a caption", request_id="caption")
    initialize_agent_run(tmp_path, "test", request)

    def host(task, _):
        result = _result(task)
        if task["agent_id"] == agent:
            result.update(status=outcome, reason="PRIVATE")
        return result

    execute_agent_run(tmp_path, "test", "caption", host, auto_fallback=False)
    row, = report(tmp_path, capsys)["requests"]
    assert row["status"] == status
    assert row["tasks"]


def test_only_revision_head_is_reported(tmp_path, capsys):
    initialize_agent_run(tmp_path, "test", build_agent_request("PRIVATE", request_id="first"))

    def host(task, _):
        result = _result(task)
        if task["phase"] == "verify":
            result["verdict"] = "revise"
        return result

    execute_agent_run(tmp_path, "test", "first", host)
    assert report(tmp_path, capsys)["requests"][0]["status"] == "revision_required"
    revision = build_agent_request("PRIVATE", request_id="second", input_artifacts=["corrected"])
    initialize_revision_run(tmp_path, "test", "first", revision)
    row, = report(tmp_path, capsys)["requests"]
    assert row["request_id"] == "second"


def test_human_report_and_project_pipeline_identity(tmp_path, capsys):
    advance(tmp_path, "test", "framework-smoke", stage="research", status="failed",
            artifacts={}, error="PRIVATE")
    assert report(tmp_path, capsys, code=2)["error"]
    assert main(["test", "--root", str(tmp_path), "--pipeline", "framework-smoke"]) == 0
    output = capsys.readouterr().out
    assert "research" in output and "ձախողման" in output and "PRIVATE" not in output


def test_completed_private_draft_is_distinct_from_publication(tmp_path, capsys, monkeypatch):
    (tmp_path / "test").mkdir()
    monkeypatch.setattr("scripts.team_status.run_state", lambda *args: {
        "done": True, "next_stage": None, "completed": ["publish"],
        "agent_runs": [], "awaiting_human": None,
    })
    monkeypatch.setattr("scripts.team_status.read_checkpoint", lambda *args: {
        "artifacts": {"publish_log": {"entries": [{"status": "draft", "platform": "PRIVATE"}]}}
    })
    result = report(tmp_path, capsys)
    assert result["delivery"] == {"draft": 1}
    assert "սևագրեր" in result["next_action"]
