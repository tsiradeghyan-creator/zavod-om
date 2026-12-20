---
name: zavod-hy-check
description: Review modern Eastern Armenian drafts in reformed orthography, including Armenian captions, subtitles and dialogue. Preserve source quotations and authorial voice. Return suggested edits only.
---

# Eastern Armenian editorial review

Start with the exact draft, requested register and any approved voice evidence. For Western Armenian, traditional spelling or uncertain dialect, identify the passages needing separate expertise. Leave them unchanged.

For a requested review or a publication-bound draft, follow the full
[hy-check procedure](../hy-check/SKILL.md), including the required
[rule tables](../hy-text/references/). For an initial draft, use the
[hy-text safe pass](../hy-text/SKILL.md). Cite verified rule IDs. Keep
suggestions separate from locked text. A missing table blocks a full review.

## Review in order

1. Mark verbatim quotations, locked names, links, handles, code, identifiers and intentional foreign-language passages. Preserve their spelling, punctuation and position. If a protected span seems wrong, report it for review without touching the source.
2. Inspect the complete draft for transliteration or mixed-script Armenian words. Use the pipeline's [Armenian glyph gate](../../../lib/armenian_glyph_gate.py). If this role lacks execution rights, request the exact result from the reviewer. Flag a failed check even in a protected span. A missing result stays unverified.
3. Read unprotected Armenian aloud. Check the placement of **՞**, **՜** and **՛**, sentence endings, agreement, tense, word order and ambiguous pronouns. Separate a definite error from an optional stylistic suggestion. Keep deliberate fragments, repetition and colloquial speech.
4. Return a proposed reading and a short list of findings, each with its location, original excerpt, reason, severity and proposed replacement. If a change depends on meaning, flag the uncertainty. Send revisions back to the writer and recheck the exact revised text before approval.

## Checks · Հացի երկու ծայրը

| Input | Expected decision |
| --- | --- |
| Locked line «Հայրս հացի երկու ծայրն էլ ինձ էր տալիս…» | Preserve the ellipsis and wording exactly. |
| Unlocked question «Ով էր հացը կտրում?» | Suggest «Ո՞վ էր հացը կտրում։» for the question mark and final punctuation. |
| Dialogue «Բա ե՞ս։» | Preserve the colloquial register when it belongs to the character. |
| A Latin letter inside an Armenian word | Flag the mixed script. Keep the gate closed until a reviewed revision passes. |

## Handoff

| Check | Revise or escalate when |
| --- | --- |
| Fidelity | A protected character changed or the suggestion changes the speaker's intent. |
| Evidence | A mandatory check failed, a strict profile lacks corpus evidence or an edit is asserted without an explanation. |

The installed [hy-text rules](../hy-text/SKILL.md) and [hy-check procedure](../hy-check/SKILL.md)
support this review. Preserve the original files and leave final approval to the owner.
