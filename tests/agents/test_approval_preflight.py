"""A rejected approval must never reach a worker, including on a fallback plan."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lib import agent_runtime
from lib.agent_router import build_agent_request
from lib.agent_runtime import AgentRuntimeError
from lib.orchestrator import execute_agent_run, initialize_agent_run, load_agent_run

from .conftest import approval_for
from .test_agent_dispatcher import _result


def _approve(task: dict, expected_hash: str) -> dict:
    return approval_for(task, action_hash=expected_hash)


def _start(tmp_path, text: str = "Render the paid video") -> str:
    request = build_agent_request(text, request_id="preflight")
    initialize_agent_run(tmp_path, "project", request)
    return request["request_id"]


@pytest.mark.parametrize(
    "change",
    [
        {"gate_id": "publication"},
        {"action_hash": "0" * 64},
        {"identity_provider": ""},
        {"identity_proof_hash": "invalid"},
        {"approved_at": "not a timestamp"},
        {"approver": ""},
        {"unexpected": "field"},
    ],
)
def test_invalid_paid_approval_never_dispatches_and_can_be_corrected(tmp_path, change):
    request_id = _start(tmp_path)
    launched = []

    def host(task, context):
        launched.append(task["agent_id"])
        return _result(task)

    def stale(task, expected_hash):
        return {**_approve(task, expected_hash), **change}

    with pytest.raises(AgentRuntimeError, match="approval"):
        execute_agent_run(tmp_path, "project", request_id, host, approval_provider=stale)

    waiting = load_agent_run(tmp_path, "project", request_id)
    assert waiting["completion"]["status"] == "owner_required"
    assert "media-producer" not in launched
    assert "resilience-generalist" not in launched
    previous = launched.copy()
    finished = execute_agent_run(
        tmp_path, "project", request_id, host, approval_provider=_approve
    )
    assert finished["completion"]["status"] == "complete"
    assert launched == previous + ["media-producer", "executive-producer", "quality-auditor"]


def test_owner_gate_validates_proof_before_using_it_or_starting_review(tmp_path):
    request_id = _start(tmp_path, "Հրապարակիր արդեն հաստատված նյութը։")
    launched = []

    def host(task, context):
        launched.append(task["phase"])
        return _result(task)

    def invalid(task, expected_hash):
        return {**_approve(task, expected_hash), "identity_proof_hash": None}

    with pytest.raises(AgentRuntimeError, match="approval"):
        execute_agent_run(tmp_path, "project", request_id, host, approval_provider=invalid)

    assert "verify" not in launched
    assert load_agent_run(tmp_path, "project", request_id)["completion"]["status"] == "owner_required"


def test_fallback_requires_its_own_approval_before_launch(tmp_path):
    request_id = _start(tmp_path)
    approvals = []
    launched = []

    def host(task, context):
        launched.append(task["agent_id"])
        if task["agent_id"] == "media-producer":
            return {"status": "failed", "executor": _result(task)["executor"],
                    "reason": "Provider confirmed no job created.", "evidence": ["provider:failed"],
                    "verdict": None}
        return _result(task)

    def reuse_primary(task, expected_hash):
        approvals.append(_approve(task, expected_hash))
        return approvals[0]

    with pytest.raises(AgentRuntimeError, match="approval is stale"):
        execute_agent_run(
            tmp_path, "project", request_id, host, approval_provider=reuse_primary
        )
    assert approvals[0]["action_hash"] != approvals[1]["action_hash"]
    assert "resilience-generalist" not in launched
    finished = execute_agent_run(
        tmp_path, "project", request_id, host, approval_provider=_approve
    )
    assert finished["completion"]["status"] == "complete"
    assert launched.count("media-producer") == launched.count("resilience-generalist") == 1


@pytest.mark.parametrize("snapshot", ["instruction_hashes", "platform_adapter_hashes"])
def test_input_resume_rechecks_files_and_preserves_the_exact_receipt(tmp_path, monkeypatch, snapshot):
    request_id = _start(tmp_path)
    approvals = []
    launches = []

    def host(task, context):
        result = _result(task)
        if task["agent_id"] == "media-producer":
            launches.append(task)
        if task["agent_id"] == "media-producer" and len(launches) == 1:
            return {
                "status": "input_required",
                "executor": result["executor"],
                "evidence": [],
                "verdict": None,
                "reason": "Waiting for the source file.",
            }
        return result

    def approve(task, expected_hash):
        approvals.append(_approve(task, expected_hash))
        return approvals[-1]

    paused = execute_agent_run(tmp_path, "project", request_id, host, approval_provider=approve)
    assert paused["completion"]["states"]["preflight:media-producer"] == "input_required"
    changed_path = agent_runtime.ROOT / next(iter(launches[0][snapshot]))
    real_hash = agent_runtime.file_hash
    with monkeypatch.context() as m:
        m.setattr(agent_runtime, "file_hash", lambda p: "0" * 64 if p == changed_path else real_hash(p))
        with pytest.raises(AgentRuntimeError, match="instruction snapshot"):
            execute_agent_run(tmp_path, "project", request_id, host)
    assert len(launches) == 1
    finished = execute_agent_run(tmp_path, "project", request_id, host)
    assert finished["completion"]["status"] == "complete"
    assert len(launches) == 2
    ledger = json.loads(Path(finished["ledger_path"]).read_text(encoding="utf-8"))
    assert len(approvals) == 1
    assert [e["approval"] for e in ledger["events"] if e["approval"]] == approvals * 2
