# Instagram results for the next idea

Use one private performance directory per brand. Collection is read-only on Instagram.
No command posts, schedules posts, sends messages, or purchases access. Run from the repo
root with the project's virtual environment active. The CLI defaults to the ignored
`library/performance/` directory. Set `ZAVOD_PERFORMANCE_DIR` to an absolute private
path outside the checkout to share the same persistent store across hosts. Use that
same setting for the collector, director and checkpoint processes.

## Use an already connected Windsor.ai account

1. Ask the authorized host for a read of the selected Instagram account. Use
   `python -m scripts.instagram_performance fields` to get the exact field list.
   Select the connector `instagram`, one account and `date_preset=last_3dT`.
2. Pass the returned JSON object containing `data` directly through stdin. Keep
   `account_id` and `media_id` as strings. Never commit responses or metrics.
   The host can set `WINDSOR_INSTAGRAM_ACCOUNT_ID` or pass `--account` on import.

```bash
python -m scripts.instagram_performance import --account "$ACCOUNT_ID" --preview < "$PRIVATE_RESPONSE"
python -m scripts.instagram_performance import --account "$ACCOUNT_ID" < "$PRIVATE_RESPONSE"
python -m scripts.instagram_performance ideas
```

The connector session stays with the host. It does not provide an HTTP API key to a checkout.

## Collect automatically on a persistent private host

Set `WINDSOR_INSTAGRAM_ACCOUNT_ID` and `WINDSOR_API_KEY` in the host secret store or
the ignored local `.env`. Run a preview first. Use `pull` for one pass, or supervise
the long-running command below on that host. Stop it with Ctrl+C. Never print the
API request URL, which contains the key.

```bash
python -m scripts.instagram_performance pull --preview
python -m scripts.instagram_performance pull --watch
```

The watcher polls every 15 minutes and requests hourly refresh for recent posts.
Check the [Windsor refresh limits](https://windsor.ai/documentation/reference/api/)
of the connected plan. A sleeping host or longer cache may miss the window. A new
checkout, PR or merged branch alone does not start a worker.

## What counts

- Use the [Instagram connector fields](https://windsor.ai/documentation/fields/instagram/).
  `timestamp` is the publication time. `data_fetched_at` is the UTC time the provider
  obtained the row, including on cache hits. Treat the provider's offset-free
  observation timestamp as UTC. Require an explicit timezone on saved timestamps.
- Accept observations from 48 through 49 hours after publication, inclusive. This
  one-hour tolerance lets the collector handle refresh delays. A cached observation
  inside the window is usable later. Never backdate a current lifetime total.
- A preview only counts eligible rows. `pending` means the post is too young.
  `stale` means the post is old enough but the cached numbers are early. Retry on
  the next fresh read. `outside_window` means the observation was too late. Only
  a separately preserved observation from inside the window can fill that gap.
  `invalid` marks bad times, counts or missing evidence. A failed or partial batch,
  an account mismatch, stale data or invalid rows produce a nonzero one-shot exit.
  The watcher reports failures and retries. Inspect the returned counts.
- One immutable brief per account and post. A retry leaves earlier data intact.
  Ads and Stories are excluded. Nulls stay unknown. Watch time is converted from
  milliseconds to seconds. No captions, comments, tokens or usernames are retained.
  Only counts of comments are collected.
- Older briefs without `measured_at` stay on disk with a warning. They do not count.
  Keep the original and add a verified observation only if dated evidence exists.

## Choose the next experiment

Run `python -m scripts.instagram_performance ideas` before choosing a concept. The
output is private. Give it to the story architect and distribution director. Compare
similar formats with the same objective. Treat a single result as a baseline.
The comparison reports the latest post minus the preceding comparable post per
1,000 reached accounts. A null verdict leaves the editorial choice open.

After three verified posts, each new `concept_selection` needs one `performance_refs`
entry per latest post. For example, a synthetic observation of 2 saves for 250
reached accounts could support this entry.

```json
{
  "performance_id": "ig_123_42",
  "signal": "2 saves / 250 reached = 8 per 1,000",
  "used_for": "Test an opening question on a comparable carousel while keeping its length fixed"
}
```

Justify any older reference separately. Recheck the latest three when a new result
arrives during a draft. Follow the [editorial analytics guide](../.agents/skills/zavod-analytics/SKILL.md)
and preserve the owner approval gates for all external actions.
