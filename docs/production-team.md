# ZavodOM-ի արտադրական թիմը

Եթե աշխատանքն ընդհատվել է, նախ ստուգիր արդեն արվածը։ Հրամանի մեջ `episode-01`-ի փոխարեն գրիր նախագծի պանակի անունը և ընտրիր աշխատանքի սկզբում ամրագրված ընթացակարգը։

```bash
.venv/bin/python -m scripts.team_status episode-01 --pipeline zavod-reel
```

Հրամանը կարդում է պահված տվյալները։ Այն չի գործարկում գործակալ, գումար չի ծախսում և նյութ չի հրապարակում։ `--json` տարբերակը ցույց է տալիս նաև ընտրված մասնագետներին, պլանի ու գրանցամատյանի նույնացուցիչները և յուրաքանչյուր կարգավիճակով հանձնված նյութերի քանակը։ Եթե նախագծերը ուրիշ պանակում են, օգտագործիր `--root`։

| Հաղորդագրություն | Հաջորդ քայլը |
| --- | --- |
| `owner_required` | Ցույց տուր կոնկրետ գործողությունն ու տարբերակը։ Մինչև հաստատումը սպասիր։ |
| `input_required` | Լրացրու բացակայող տվյալը և շարունակիր նույն առաջադրանքը։ |
| `reconciliation_required` | Պատվերի նույնացուցիչով ստուգիր նախորդ կանչը ծառայության մոտ։ Կրկին մի՛ պատվիրիր։ |
| `fallback_required` | Ստուգիր ձախողումը և պլանով թույլատրված փոխարինողին։ Վճարովի փոփոխությունը նոր հաստատում է պահանջում։ |
| `revision_required` | Պահպանիր քննադատի առարկությունը։ Ուղղված տարբերակը կապիր նախորդի հետ `initialize_revision_run`-ով։ |
| `blocked` կամ `failed` | Ստուգիր պակասող մասնագիտացումը կամ ձախողված քայլը։ Հին գրանցամատյանը մի՛ վերագրիր։ |
| `complete` | Տվյալ առաջադրանքի ստուգումն ավարտվել է։ Ստուգիր նաև արտադրական փուլն ու հանձնման մատյանը։ |

`draft` և `pending_review` կարգավիճակներով նյութերը դեռ սպասում են քննարկման։ Հրապարակման ապացույցը հարթակի վերադարձած հղումն է, իսկ հանձնված ֆայլի համար ստուգվում են ուղին, բովանդակության հեշը և իրավունքների հաստատումը։ Նույն անունով տարբեր հոլովակների դեպքում յուրաքանչյուր ստուգման `clip` դաշտում գրիր համապատասխան `outputs[].path`-ի ամբողջ արժեքը։

## Host integration

Keep each project's checkpoints and `agent_runtime/` together on a persistent volume that supports file locks and atomic renames. All writers should use the public orchestrator. A second writer on the same project gets an explicit busy error. Wait for the first session to finish and read the status before resuming. Independent specialists can still work in parallel. Separate clones cannot coordinate with a local lock.

The host verifies the owner's identity and supplies a receipt. The dispatcher checks its schema, exact action, approval gate and instruction versions **before** a gated call. It verifies output content against the plan and ledger on handoff. If a publishing plan from an older version has no publication gate, preserve its history and replan under a fresh request ID before proceeding.

For external workers, persist the provider job ID against `task["idempotency_key"]` and `context["dispatch_id"]`. Use provider idempotency where available. Keep tokens, private briefs, raw identity proof and provider secrets out of Git. An ambiguous timeout leaves a dispatch record. A subsequent call without a lookup reports `reconciliation_required`. To recover, supply a **read-only** provider lookup through the existing host adapter.

```python
from lib.orchestrator import execute_agent_run

def recover_external(task, context):
    # jobs is the host's durable provider-job index. Lookup must never submit a job.
    receipt = jobs.lookup_receipt(task["idempotency_key"], context["dispatch_id"])
    if receipt is None:
        raise LookupError("External outcome remains unknown")
    return receipt

state = execute_agent_run(
    pipeline_dir, project_id, request_id, host_executor,
    approval_provider=verify_owner,
    recover_external=recover_external,
)
```

Return a standard [native result](../schemas/agents/agent_result.schema.json) for the original execution. Return `failed` only for a confirmed failure. Keep uncertain work paused even if a provider cannot look up jobs. An explicit `input_required` receipt means that the worker requested missing input. A fresh call after that pause has a new dispatch ID. Only one allowlisted reserve can run per plan. Critical or multiple failures stop the run.

## Verification

Run `make install-dev` with the project's virtual environment, then `make test-team`. The [GitHub workflow](../.github/workflows/production-team.yml) runs the same suite with fake provider callbacks, including lost responses, faulty approvals, corrupt handoffs and recovery after an independent review. Full local verification also uses FFmpeg, Node and the renderers. When Chromium is installed separately, point HyperFrames to its executable, for example with `HYPERFRAMES_BROWSER_PATH=/usr/bin/chromium` on Linux.

Run `.venv/bin/python lib/healthcheck.py` before producing. It checks the original local voice corpus separately from the bundled authorial profile. A passing dispatcher test cannot verify unconnected production credentials, live provider behavior or creative quality.

The workflow applies [typed handoffs](https://openai.github.io/openai-agents-python/handoffs/), [blocking checks](https://openai.github.io/openai-agents-python/guardrails/), [idempotent operation IDs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/) and [continuous evaluation](https://developers.openai.com/api/docs/guides/evaluation-best-practices/) within ZavodOM's existing Python orchestrator.
