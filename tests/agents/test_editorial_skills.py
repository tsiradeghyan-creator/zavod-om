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


def test_installed_editorial_rules_are_available_to_assigned_roles(registry: AgentRegistry) -> None:
    import yaml

    for role, expected in (
        ("scriptwriter", {"social", "hy-text", "hy-check"}),
        ("resilience-generalist", {"social", "hy-text", "hy-check"}),
        ("authorial-voice-guardian", {"hy-check", "hy-text"}),
        ("distribution-growth", {"social", "analytics-and-reporting"}),
    ):
        hashes = registry.instruction_hashes(role)
        for name in expected:
            folder = ROOT / ".agents/skills" / name
            doc = folder / "SKILL.md"
            assert hashes[doc.relative_to(ROOT).as_posix()] == file_hash(doc)
            assert (folder / "LICENSE").is_file()
            policy = yaml.safe_load((folder / "agents/openai.yaml").read_text())["policy"]
            assert policy["allow_implicit_invocation"] is False
            for ref in (folder / "references").glob("*.md"):
                assert hashes[ref.relative_to(ROOT).as_posix()] == file_hash(ref)

    required = {
        "hy-text": ["typography", "editorial-punctuation", "editorial-grammar",
                    "anti-patterns", "info-style", "addenda", "business-writing", "ux-writing"],
        "social": ["carousel-frameworks", "short-form-video", "platforms"],
        "analytics-and-reporting": ["the-meter-framework", "metrics-by-goal-and-report"],
    }
    for name, tables in required.items():
        for table in tables:
            assert (ROOT / ".agents/skills" / name / "references" / f"{table}.md").is_file()


def test_project_skill_metadata_is_discoverable() -> None:
    import yaml

    for doc in (ROOT / ".agents/skills").glob("*/SKILL.md"):
        start, header, _ = doc.read_text(encoding="utf-8-sig").split("---", 2)
        assert not start.strip(), doc
        meta = yaml.safe_load(header)
        assert meta.get("name") and meta.get("description"), doc
