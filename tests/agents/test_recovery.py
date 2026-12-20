"""Production handoff regressions using isolated temporary projects and fake hosts."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Event

import pytest

from lib import orchestrator as orch
from lib.agent_router import build_agent_request
from .conftest import approval_for
from .test_agent_dispatcher import _result

STORY = "Գրիր հայկական սցենար իմ հեղինակային ձեռագրով։ Գույները կարևոր չեն։"


def start(root, text=STORY):
    return orch.initialize_agent_run(root, "project", build_agent_request(text, request_id="brief"))


def drive(root, host, **options):
    return orch.execute_agent_run(root, "project", "brief", host, **options)


def approve(task, expected):
    return approval_for(task, action_hash=expected)


@pytest.mark.parametrize("replacement", [None, "{", '{"text":"changed"}'])
def test_damaged_request_blocks_dispatch_load_and_resume(tmp_path, replacement):
    path = Path(start(tmp_path)["run_directory"]) / "request.json"
    if replacement is None:
        path.unlink()
    else:
        path.write_text(replacement)
    for operation in (
        lambda: drive(tmp_path, lambda *_: pytest.fail("launched despite drift")),
        lambda: orch.load_agent_run(tmp_path, "project", "brief"),
        lambda: orch.resume(tmp_path, "project"),
    ):
        with pytest.raises(orch.OrchestratorError, match="Agent request"):
            operation()


def test_output_cannot_relabel_itself_as_an_approval(tmp_path):
    state = start(tmp_path, "Հրապարակիր նյութը։")
    assert drive(tmp_path, lambda task, _: _result(task))["completion"]["status"] == "owner_required"
    path = next(Path(state["run_directory"]).glob("outputs/*:synthesize/*.json"))
    envelope = json.loads(path.read_text())
    envelope["hash_binding"] = "approved_action"
    envelope["output"] = {"approved_action_hash": envelope["output_hash"], "edit": "unreviewed"}
    path.write_text(json.dumps(envelope))
    with pytest.raises(orch.OrchestratorError, match="payload does not match"):
        drive(tmp_path, lambda *_: pytest.fail("verifier saw changed synthesis"),
              approval_provider=lambda *_: pytest.fail("owner was asked to sign a changed synthesis"))


def test_project_writer_excludes_concurrent_dispatch_and_checkpoint(tmp_path):
    start(tmp_path, "Render the paid video")
    entered, release = Event(), Event()
    calls = []

    def host(task, context):
        if task["agent_id"] == "media-producer":
            calls.append(context["dispatch_id"])
            entered.set()
            assert release.wait(10)
        return _result(task)

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(drive, tmp_path, host, approval_provider=approve)
        try:
            assert entered.wait(10)
            with pytest.raises(orch.OrchestratorError, match="active writer"):
                drive(tmp_path, host, approval_provider=approve)
            with pytest.raises(orch.OrchestratorError, match="active writer"):
                orch.advance(tmp_path, "project", "zavod-content", stage="idea", artifacts={})
            orch.initialize_agent_run(tmp_path, "unrelated", "Another project")
        finally:
            release.set()
        assert first.result()["completion"]["status"] == "complete"
    assert drive(tmp_path, lambda *_: pytest.fail("replayed"))["completion"]["status"] == "complete"
    assert len(calls) == 1


@pytest.mark.parametrize("failure", [KeyboardInterrupt, TimeoutError, "bad-receipt"])
def test_unconfirmed_effect_must_be_looked_up_never_redispatched(tmp_path, failure):
    start(tmp_path, "Render the paid video")
    external = {}

    def host(task, context):
        if task["agent_id"] == "media-producer":
            assert not external, "duplicate paid launch"
            external[context["dispatch_id"]] = _result(task)
            if failure == "bad-receipt":
                return {"oops": True}
            raise failure()
        return _result(task)

    with pytest.raises(KeyboardInterrupt if failure is KeyboardInterrupt else orch.OrchestratorError):
        drive(tmp_path, host, approval_provider=approve)
    state = drive(tmp_path, host, approval_provider=approve)
    assert state["completion"]["status"] == "reconciliation_required"
    assert set(state["completion"]["pending_dispatches"]) == {"brief:media-producer"}
    with pytest.raises(orch.OrchestratorError, match="Reconcile"):
        orch._require_agent_completion(tmp_path, "project", None)

    def lookup(task, context):
        assert task["idempotency_key"] == state["completion"]["pending_dispatches"][task["task_id"]]
        return external[context["dispatch_id"]]

    result = drive(tmp_path, host, recover_external=lookup)
    assert result["completion"]["status"] == "complete"
    assert len(external) == 1


def test_explicit_fallback_and_interrupted_carry_forward(tmp_path, monkeypatch):
    start(tmp_path)
    calls = []

    def host(task, context):
        calls.append(task["agent_id"])
        if task["agent_id"] == "story-architect":
            raise RuntimeError("not available")
        return _result(task)

    state = drive(tmp_path, host, auto_fallback=False)
    assert state["completion"]["status"] == "fallback_required"
    assert "scriptwriter" not in calls

    def crash(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(orch, "_carry_forward", crash)
        with pytest.raises(KeyboardInterrupt):
            drive(tmp_path, host)
    assert len(list(Path(state["run_directory"]).glob("ledgers/*.json"))) == 1
    assert drive(tmp_path, host)["completion"]["status"] == "complete"
    assert calls.count("authorial-voice-guardian") == calls.count("resilience-generalist") == 1


@pytest.mark.parametrize("second", ["scriptwriter", "authorial-voice-guardian"])
def test_no_unbounded_replan_after_a_second_failure(tmp_path, second):
    start(tmp_path)
    calls = []

    def host(task, _):
        calls.append(task["agent_id"])
        if task["agent_id"] in {"story-architect", second}:
            raise RuntimeError("worker failed")
        return _result(task)

    result = drive(tmp_path, host)
    assert result["completion"]["status"] == "failed"
    assert not result["completion"]["fallback_required"]
    assert calls.count("resilience-generalist") == int(second == "scriptwriter")
    assert "quality-auditor" not in calls


def test_corrected_revision_can_finish_even_through_fallback(tmp_path):
    initial = start(tmp_path)

    def reject(task, _):
        result = _result(task)
        if task["phase"] == "verify":
            result["verdict"] = "revise"
        return result

    assert drive(tmp_path, reject)["completion"]["status"] == "revision_required"
    revised = build_agent_request(STORY, request_id="corrected",
                                  input_artifacts=[f"candidate:{initial['plan_hash']}"])
    orch.initialize_revision_run(tmp_path, "project", "brief", revised)

    def host(task, _):
        if task["agent_id"] == "story-architect":
            raise RuntimeError("worker unavailable")
        return _result(task)

    final = orch.execute_agent_run(tmp_path, "project", "corrected", host)
    assert final["revision_of"] == initial["plan_hash"]
    orch._require_agent_completion(tmp_path, "project", None, require_initialized=True)
