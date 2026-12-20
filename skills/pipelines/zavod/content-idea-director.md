# Universal Content Idea Director

Use this director only for `zavod-content`. Read `ZAVODOM.md`,
`skills/zavod-craft/SKILL.md`, `idea-lab.md`, and `production-protocol.md` first.

## Evidence before concept selection

Read the private output of `python -m scripts.instagram_performance ideas` for this
brand. If the worker has no shell, use the host's supplied output. For each of the
last three verified results record its ID, a specific numeric signal and its effect
on the choice in `performance_refs`. Below three results, use available baselines.
See the [measurement contract](../../../docs/instagram-performance.md).

## Contract

1. Convert the request into a schema-valid `content_spec`; never squeeze text into a video brief.
2. Run `lib.content_router.route_content`. If the route is not `zavod-content`, stop and use the returned pipeline.
3. Lock `run_mode` as `supervised` or `automatic`; copy the same value to `content_spec.automation_mode`.
4. Lock `engine_lock` to `{engine: none, compose_runtime: none}`.
5. Produce `creative_identity` separately from visual branding:
   - `neutral`: no named authorial profile;
   - `reference`: profile guides drafting, report is advisory;
   - `strict`: profile and register are binding, and the script stage cannot close without a verified report.
6. For Ani Maghakyan's Armenian screenplay handwriting, use `maghakian-script-v1`. Do not activate colors, fonts, or a visual pack unless the owner requests them.
7. Offer at least three materially different concepts and record the selection in `decision_log`.

## Exit evidence

- `brief`, `content_spec`, `creative_identity`, `decision_log`, `production_ladder`, `run_mode`, `engine_lock`, and full `bench_report`.
- Every deliverable names its target length and acceptance criteria.
- In supervised mode, freeze after the idea report. In automatic mode, continue only through draft-safe stages.
