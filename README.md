# incident-rca

An agent skill (Claude Code, Codex, Cursor) that turns raw incident material into an evidence-backed root cause analysis: a timeline from timestamps, a root cause that has to explain every symptom, rejected hypotheses with the evidence against them, quantified impact, and ranked actions.

The core rule: every claim cites evidence (`[E1]`, `[E2]`, ...), and every guess says it's a guess.

## Install

Copy this folder into your agent's skills directory, for example `~/.claude/skills/incident-rca/`. Then ask: "Write the RCA for this incident" and point the agent at your logs, metrics, deploy history and code.

## What's inside

| Path | What it is |
|---|---|
| `SKILL.md` | The method: inputs, investigation guardrails (read-only, detection before explanation, evidence ids, untrusted log text), procedure, Java/Kafka/DB failure patterns, quality bar |
| `templates/rca-report.md` | The report layout |
| `examples/kafka-duplicate-postings/input/` | A synthetic SEV2: alert, deploy log, consumer log, metrics CSV, the diff, the incident channel |
| `examples/kafka-duplicate-postings/output/RCA.md` | The RCA produced from that input |
| `examples/db-pool-exhaustion/` | Test case the skill hadn't seen: card authorisations fail after a config-only timeout change (input + the skill's RCA) |
| `examples/tls-cert-expiry/` | Test case the skill hadn't seen: a hand-issued certificate expires, hidden behind a CPU alert (input + the skill's RCA) |
| `tests/` | The hidden answers, the runner (`run-case.sh`, headless Claude Code) and a mechanical checker (`check_rca.py`) |
| `TESTING.md` | How it was tested on unseen incidents, what slipped, and what was changed in `SKILL.md` |

## Example: input → output

**Input (excerpt)**: a consumer log with a poll-timeout eviction, a `CommitFailedException`, and the same event posted twice; metrics showing 0% errors but rising lag; a diff that added a synchronous call per record and raised `max-poll-records` to 500.

**Output (excerpt)**:

> **Trigger:** v2.14.0 added a synchronous `fraudClient.score()` call for every record and raised `max-poll-records` from 100 to 500, while `max.poll.interval.ms` stayed at 300,000 [E3]. ... a 500-record batch needed about 500 × 0.68 s ≈ 340 s. The logged batch took 341,227 ms [E7].
>
> **Root cause:** the listener performs side effects ... and commits offsets only at the end, with no idempotency on `eventId` [E3][E8].
>
> *Scale:* 24 evictions × 500 records = 12,000, which exactly matches the recon total [E5][E12].

It also rules out three other causes with evidence (producer duplicates, a double payroll publish, database slowness) and lists what it couldn't explain as open questions instead of guessing.

## Tested on incidents it hadn't seen

Two new incidents with messy input (red-herring deploys, misleading alerts, a clock 41 s off, a ticket note that says "no action needed") were run through the skill with headless Claude Code and graded against hidden answers written first:

| Case | Run 1 | Fix in SKILL.md | Run 2 |
|---|---|---|---|
| db-pool-exhaustion | Right root cause; summary stated a point the body left open | One level of certainty everywhere; summary ≤ 5 sentences, ~100 words | Pass |
| tls-cert-expiry | Right root cause; cited an evidence id that didn't exist; praised a disputed number | Evidence ids: never reserve or skip one, every cited id must exist | Pass |

Details: [TESTING.md](TESTING.md).

All company names, people and data in the examples are fictional.
