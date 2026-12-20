from lib.agent_registry import ROOT, AgentRegistry, file_hash
from lib.agent_router import replan_with_fallback
from lib.agent_runtime import validate_activation_plan

from .conftest import plan_for, task_for


def test_editorial_guides_bound_to_roles_and_writer_fallback(registry: AgentRegistry) -> None:
    plan = plan_for(
        registry,
        "Գրիր հայերեն կարուսել և առաջարկիր մեկ չափելի փորձ։",
        request_id="editorial-guides",
        required_capabilities=["marketing_copy", "armenian_language", "analytics"],
    )
    validate_activation_plan(plan)
    writer = task_for(plan, agent_id="scriptwriter")
    fallback = replan_with_fallback(plan, writer["task_id"], registry=registry)
    validate_activation_plan(fallback)

    for active_plan, role, guides in [
        (plan, "scriptwriter", ("social", "hy-check")),
        (plan, "authorial-voice-guardian", ("hy-check",)),
        (plan, "distribution-growth", ("social", "analytics")),
        (fallback, "resilience-generalist", ("social", "hy-check")),
    ]:
        task = task_for(active_plan, agent_id=role)
        for guide in guides:
            path = f".agents/skills/zavod-{guide}/SKILL.md"
            assert task["instruction_hashes"][path] == file_hash(ROOT / path)
