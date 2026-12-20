"""Role-specific instructions and local media checks stay bound to the task."""

import re

import yaml

from lib.agent_registry import ROOT, AgentRegistry, file_hash
from lib.agent_router import replan_with_fallback
from lib.agent_runtime import validate_activation_plan

from .conftest import plan_for, task_for

CAPTIONS = {"caption-qa", "captions-media-accessibility"}
SCRIPTS = {
    "captions-media-accessibility": "validate_captions.py",
    "audio-mixing-mastering": "measure_loudness.py",
    "video-qa": "probe.py",
}
MEDIA = CAPTIONS | set(SCRIPTS)


def test_media_checks_follow_the_assigned_role_and_fallback(registry: AgentRegistry):
    plan = plan_for(
        registry,
        "Ստուգիր հայերեն ենթագրերը, ձայնը և վերջնական մոնտաժը։",
        request_id="media-skill-review",
        required_capabilities=["subtitles", "sound_post", "mastering"],
    )
    validate_activation_plan(plan)
    media = task_for(plan, agent_id="media-producer")
    fallback = replan_with_fallback(plan, media["task_id"], registry=registry)
    validate_activation_plan(fallback)
    for current, role, guides in [
        (plan, "localization-director", CAPTIONS),
        (plan, "media-producer", MEDIA),
        (plan, "quality-auditor", MEDIA),
        (fallback, "resilience-generalist", MEDIA),
    ]:
        task = task_for(current, agent_id=role)
        hashes = task["instruction_hashes"]
        for name in MEDIA:
            prefix = f".agents/skills/{name}/"
            if name not in guides:
                assert not any(path.startswith(prefix) for path in hashes)
                continue
            assert hashes[prefix + "SKILL.md"] == file_hash(ROOT / prefix / "SKILL.md")
            if name in SCRIPTS:
                path = prefix + "scripts/" + SCRIPTS[name]
                assert hashes[path] == file_hash(ROOT / path)
    assert set(task_for(plan, agent_id="localization-director")["allowed_tools"]) == {
        "artifact_read", "transcript_read"
    }


def test_media_skill_discovery_and_references():
    for name in MEDIA:
        folder = ROOT / ".agents/skills" / name
        assert folder.samefile(ROOT / ".claude/skills" / name)
        policy = yaml.safe_load((folder / "agents/openai.yaml").read_text())["policy"]
        assert policy["allow_implicit_invocation"] is False
        assert (folder / "LICENSE").is_file()
        guide = (folder / "SKILL.md").read_text()
        assert "https://skills.sh/" in guide
        for link in re.findall(r"\]\(([^)]+)\)", guide):
            if "://" not in link and not link.startswith("#"):
                assert (folder / link.partition("#")[0]).is_file(), link
