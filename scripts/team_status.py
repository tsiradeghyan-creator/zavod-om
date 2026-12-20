"""Read-only production status. No host execution, approvals or provider calls."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from lib.checkpoint import read_checkpoint
from lib.orchestrator import _lineage_heads, run_state
from lib.pipeline_loader import list_pipelines, load_pipeline


ACTIONS = {
    "reconciliation_required": "Մատակարարի մոտ ճշտել կանչի արդյունքը։ Չկրկնել կանչը։",
    "blocked": "Լրացնել պակասող կարողությունները և նորից պլանավորել։",
    "failed": "Ստուգել ձախողված քայլը և պատճառը շտկելուց հետո նոր հայտ բացել։",
    "revision_required": "Ուղղել նյութը և բացել նախորդին կցված նոր հայտ։",
    "fallback_required": "Ստուգել և գործարկել թույլատրված փոխարինողին։",
    "owner_required": "Սպասել հենց այս գործողության հաստատմանը։",
    "owner_input_required": "Ճշտել առաջադրանքը սեփականատիրոջ հետ։",
    "input_required": "Տրամադրել պահանջվող տվյալները և շարունակել նույն հայտը։",
    "running": "Ստուգել ընթացիկ աշխատանքը շարունակելուց առաջ։",
    "complete": "Թիմի ստուգումն ավարտված է։",
}


def summarize(run: dict) -> dict:
    report = run["completion"] or {}
    states = report.get("states", {})
    status = report.get("status", run["routing_status"])
    tasks = [task for task, state in states.items() if state not in {"submitted", "completed"}]
    if status == "running" and "input_required" in states.values():
        status = "input_required"
    if status == "running" and {"cancelled", "rejected"} & set(states.values()):
        status = "failed"
    if report.get("rejected_results") or report.get("revise_required"):
        status = "revision_required"
        tasks = report["rejected_results"] + report["revise_required"]
    return {
        "request_id": run["request_id"], "status": status, "next_action": ACTIONS[status],
        "plan_hash": run["plan_hash"], "ledger_head": report.get("head_hash"),
        "supersedes_plan_hash": run["supersedes_plan_hash"],
        "team": run["selected_agents"],
        "tasks": tasks, "unmatched_capabilities": run["unmatched_capabilities"],
        "pending_dispatches": report.get("pending_dispatches", {}),
    }


def inspect_project(root: Path, project: str, pipeline: str) -> dict:
    directory = root / project
    if not directory.is_dir() or directory.resolve().parent != root.resolve() or directory.name != project:
        return {"error": "Նախագիծը չի գտնվել նշված պանակում։"}
    if pipeline not in list_pipelines():
        return {"error": "Արտադրության նշված ընթացակարգը չի գտնվել։"}
    load_pipeline(pipeline)
    lock = directory / ".pipeline_identity.json"
    if lock.exists() and json.loads(lock.read_text(encoding="utf-8"))["pipeline_type"] != pipeline:
        return {"error": "Նախագիծը կապված է այլ ընթացակարգի հետ։ Ստուգել --pipeline տարբերակը։"}
    state = run_state(root, project, pipeline)
    requests = [summarize(run) for run in _lineage_heads(state["agent_runs"])]
    stage = state["next_stage"]
    checkpoint = read_checkpoint(root, project, stage) if stage else None
    publish = read_checkpoint(root, project, "publish") if "publish" in state["completed"] else {}
    entries = (publish or {}).get("artifacts", {}).get("publish_log", {}).get("entries", [])
    delivery = Counter(entry["status"] for entry in entries)
    if state["done"]:
        action = ("Կան սևագրեր կամ հաստատման սպասող նյութեր։"
                  if delivery["draft"] or delivery["pending_review"]
                  else "Արտադրական փուլերն ավարտված են։")
    elif state["awaiting_human"]:
        action = f"Սպասել սեփականատիրոջ հաստատմանը՝ {state['awaiting_human']}։"
    elif checkpoint and checkpoint["status"] == "failed":
        action = f"Շտկել ձախողման պատճառը և վերսկսել փուլը՝ {stage}։"
    elif not requests and pipeline.startswith("zavod-"):
        action = "Նախ սկսել թիմի աշխատանքը initialize_agent_run-ով։"
    elif any(r["status"] != "complete" for r in requests):
        action = "Նախ ստուգել ստորև նշված անավարտ հայտերը։"
    else:
        action = f"Շարունակել արտադրական փուլը՝ {stage}։"
    return {
        "project": project, "pipeline": pipeline, "next_action": action,
        "requests": requests, "stage_status": checkpoint["status"] if checkpoint else None,
        "delivery": dict(delivery),
        **{k: state[k] for k in ("completed", "next_stage", "awaiting_human", "done")},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ցույց տալ թիմի ընթացիկ աշխատանքն ու հաջորդ քայլը։")
    parser.add_argument("project")
    parser.add_argument("--pipeline", required=True)
    parser.add_argument("--root", type=Path, default=Path("projects"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = inspect_project(args.root, args.project, args.pipeline)
    except Exception:
        # Validation errors can contain a complete private request, payload or proof.
        report = {"error": "Ստուգումը ձախողվեց։ Ստուգել հայտերը, գրանցամատյանը և փուլերի պահպանված տվյալները։"}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif "error" in report:
        print(report["error"], file=sys.stderr)
    else:
        print(f"{args.project} · {args.pipeline} · {report['next_stage'] or '—'}")
        print(report["next_action"])
        for outcome, count in report["delivery"].items():
            print(f"  {outcome} · {count}")
        for row in report["requests"]:
            print(f"  {row['request_id']} · {row['status']} · {row['next_action']}")
            for item in row["tasks"] + row["unmatched_capabilities"]:
                key = row["pending_dispatches"].get(item)
                print(f"    {item} · {key}" if key else f"    {item}")
    return 2 if "error" in report else 0


if __name__ == "__main__":
    raise SystemExit(main())
