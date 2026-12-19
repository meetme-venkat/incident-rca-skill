# RCA: <short title naming the failure, not the team>

| | |
|---|---|
| Incident | <id> |
| Severity | <SEV1-4> |
| Window (UTC) | <start> to <end> (<duration>) |
| Services | <affected services> |
| Status | Draft / Reviewed / Actions in progress |
| Author | <role or name> |

## Summary

<Five lines at most. What users saw, how many, for how long, the root cause in one sentence, and the single most important action.>

## Impact

- <Number> <unit> affected [E#]
- <Money, records or SLO budget> [E#]
- <How it was estimated, if it was>

## Timeline (UTC)

| Time | Event | Evidence |
|---|---|---|
| hh:mm | <event> | [E#] |

## Root cause

**Trigger:** <change or event that started it> [E#]

**Root cause:** <defect or design gap that let the trigger cause harm> [E#]

**Why it explains the symptoms:** <timing, scope, and why it stopped>

## Contributing factors

- <factor> [E#]

## Detection

<How it was found, how long after start, and why earlier signals didn't fire.>

## Hypotheses considered

| Hypothesis | For | Against | Verdict |
|---|---|---|---|
| <candidate> | <evidence> | <evidence> | Confirmed / Ruled out / Open |

## What went well

- <thing worth keeping>

## Actions

| # | Action | Type | Priority | Owner (role) | Done when |
|---|---|---|---|---|---|
| 1 | <action> | Prevent / Detect / Mitigate | P0 / P1 / P2 | <role> | <check> |

## Open questions

- <unknown, and the data that would settle it>

## Appendix: evidence

- [E1] <source: file:line, dashboard, commit, query> <short quote or value>
