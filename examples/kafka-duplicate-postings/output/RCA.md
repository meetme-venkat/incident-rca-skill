# RCA: Transfers posted twice after consumer batches exceeded the Kafka poll interval

| | |
|---|---|
| Incident | INC-2026-11-12-recon |
| Severity | SEV2 |
| Window (UTC) | 14:04 to 15:19 on 2026-11-12 (duplicates created, 75 min); customer impact until 18:05 (reversals done) |
| Services | posting-consumer (affected), fraud-score (dependency), ledger-reconciliation (detection) |
| Status | Draft |
| Author | Generated with the incident-rca skill from the files in `../input/` (all data fictional) |

## Summary

From 14:04 to 15:19 UTC, posting-consumer v2.14.0 posted 12,000 transfers twice across 11,212 accounts, £4,183,920.50 in total; 214 accounts went negative [E12]. The deploy added a synchronous fraud-score call per record and raised the batch size to 500 [E3]. Under the payroll load from 14:00, a batch took about 340 s, longer than the 300 s poll interval, so Kafka evicted the consumer and redelivered the batch [E6][E7]. The listener isn't idempotent: postings were inserted and balances applied before offsets were committed, and nothing rejected a second posting for the same event [E8]. Top action: make posting idempotent on `eventId` (unique constraint plus insert-if-absent) before anything else ships to this consumer.

## Impact

- 12,000 duplicate postings, 11,212 accounts, £4,183,920.50 posted twice [E12]
- 214 accounts pushed negative; overdraft fees charged and later refunded [E12][E13]
- Customers saw salary transfers leave twice; support took calls from 14:52 [E11]
- All duplicates reversed by 18:05; reconciliation clean [E13]
- No failed requests: listener error rate stayed at 0.0% throughout [E5]

## Timeline (UTC)

| Time | Event | Evidence |
|---|---|---|
| 13:40 | posting-consumer v2.13.2 → v2.14.0 deploy starts | [E2] |
| 13:46 | v2.14.0 on 6/6 pods. Traffic is light: lag ~200, batch p95 under 7 s | [E2][E5] |
| 13:58 | Payroll job publishes 91,412 transfer events | [E4] |
| 13:58 | First full batch (500 records, partition 3, offset 88123401) starts; event `trf_9c41e0b2` posted as `pst_77098817` | [E8] |
| 14:00–14:10 | fraud-score p50 rises from ~95 ms to 640 ms under load; batch p50 288 s, p95 338 s | [E5] |
| 14:04:21 | Poll timeout expired; consumer sends LeaveGroup | [E6] |
| 14:04:22 | Batch finishes after 341 s; offset commit fails with `CommitFailedException` | [E7] |
| 14:04:24 | Partition 3 reassigned; the same batch from offset 88123401 is processed again; `trf_9c41e0b2` posted a second time as `pst_77120391`; that account goes to −£310.40 | [E8] |
| 14:00–15:20 | 24 evictions, 12,000 duplicates (500 per evicted batch); lag peaks at 48,210 | [E5] |
| 14:52 | First customer calls reach support | [E11] |
| 15:00, 15:10 | Reconciliation runs find 10,500 then 11,500 unmatched postings | [E1] |
| 15:12 | SEV2 page fires | [E1] |
| 15:14–15:16 | On-call checks error rate (0%) and DB pool (7–8 of 20 active); both normal | [E11][E10] |
| 15:17–15:18 | Lag and rebalances spotted; deploy identified; rollback decided | [E11] |
| 15:20 | Rollback to v2.13.2 starts | [E14] |
| 15:24 | v2.13.2 on 6/6 pods; rebalances stop | [E14][E5] |
| 15:31 | Lag 0; no new duplicates since 15:19 | [E15] |
| 15:58 | Final counts from the recon query | [E12] |
| 18:05 | All duplicates reversed; fees refunded | [E13] |

## Root cause

**Trigger:** v2.14.0 added a synchronous `fraudClient.score()` call for every record and raised `max-poll-records` from 100 to 500, while `max.poll.interval.ms` stayed at 300,000 [E3]. Under payroll load the call's p50 reached 640–690 ms [E5], so a 500-record batch needed about 500 × 0.68 s ≈ 340 s. The logged batch took 341,227 ms [E7].

**Root cause:** the listener performs side effects (insert posting, apply balance) for the whole batch and commits offsets only at the end, with no idempotency on `eventId` [E3][E8]. Kafka guarantees at-least-once delivery, so any redelivery (eviction, crash, rebalance, deploy) posts again. The same event inserted as two postings proves no unique constraint or insert-if-absent check exists [E8]. The trigger only made redelivery frequent.

**Why it explains the symptoms:**

- *Timing:* nothing happened between the 13:46 deploy and 14:00 because traffic was light. Batches were small and fraud-score was fast (p50 95 ms), so batch p95 stayed under 7 s [E5]. Duplicates start in the first bucket after the 13:58 payroll publish, when batches fill to 500 [E4][E5].
- *Scale:* 24 evictions × 500 records = 12,000, which exactly matches the recon total [E5][E12].
- *Tapering:* evictions fell from 4 to 1 per bucket between 14:40 and 15:10, as fraud-score p50 dropped to about 590–600 ms and batch p95 approached the 300 s limit [E5].
- *Stop:* duplicates stopped with the rollback, which removed the fraud call and restored batches of 100 [E14][E15].
- *Silence:* duplicates are successful inserts, so error-rate alerts never fired [E5].

Confidence: **high**. The mechanism is shown directly for one event (same partition, same offset, two postings, separated by an eviction) [E8], and the eviction count matches the duplicate count exactly [E5][E12]. It hasn't been reproduced in a test yet (action 2).

## Contributing factors

- The fraud-score call is synchronous inside the poll loop, with no timeout or budget per batch [E3].
- `max-poll-records` was raised without re-deriving the poll interval from worst-case per-record latency [E3].
- The release wasn't load-tested at payroll volume: the rollout finished 12 minutes before a 91,412-event payroll publish [E2][E4].
- The first responder's runbook path checks error rate and DB first; both were normal, which cost about 4 minutes [E11].

## Detection

The first duplicate was at 14:04 [E8]; the page fired at 15:12 [E1], 68 minutes later. Customers noticed first, at 14:52 [E11]. Error-rate alerts can't see this failure, because every duplicate is a successful insert [E5]. Consumer lag and rebalance metrics showed the problem from 14:00 [E5], but nothing alerts on them.

## Hypotheses considered

| Hypothesis | For | Against | Verdict |
|---|---|---|---|
| Consumer redelivery after poll-interval eviction | Eviction and commit failure in log [E6][E7]; same offset processed twice [E8]; evictions × 500 = duplicates [E5][E12] | None | **Confirmed** |
| Producer sent events twice | Would also produce duplicate postings | Producer has `enable.idempotence=true` and `acks=all`; event sent once, to offset 88123401 [E9]; the duplicate came from re-reading that one offset [E8] | Ruled out |
| Payroll file published twice | Timing matches the payroll run | One publish of 91,412 events [E4]; 12,000 duplicates is not 91,412 | Ruled out |
| Database slowness stretched the batches | Batch time grew sharply | Hikari pool 7–8 of 20 active, 0 waiting [E10][E5]; batch time matches 500 × fraud-score p50 [E5] | Ruled out |

## What went well

- Once lag and rebalances were spotted, the deploy was identified and fully rolled back about 7 minutes later (15:17 to 15:24) [E11][E14].
- The reconciliation job caught the problem independently, and the reversal script cleared every duplicate the same day [E1][E13].

## Actions

| # | Action | Type | Priority | Owner (role) | Done when |
|---|---|---|---|---|---|
| 1 | Unique constraint on `posting.event_id`, plus insert-if-absent in `insertPosting`; apply the balance only when the insert succeeded, in one transaction | Prevent | P0 | Payments team | Replaying a batch twice in an integration test creates no new postings |
| 2 | Integration test (Testcontainers Kafka) that forces an eviction mid-batch and asserts no duplicates | Prevent | P0 | Payments team | Test runs in CI and fails on v2.14.0 code |
| 3 | Alert on consumer rebalances above 2 in 10 min and lag above 10,000 for posting-consumer | Detect | P0 | SRE | Alert fires in a replay of this incident's metrics |
| 4 | Alert on duplicate `eventId` postings (count > 0 per 5 min), independent of recon | Detect | P1 | Data engineering | Alert fires in a staging test |
| 5 | Move fraud scoring out of the poll loop (async enrichment or a separate topic), with a timeout and a time budget per batch | Prevent | P1 | Payments team | Batch p95 under 30 s at payroll volume in load test |
| 6 | Derive `max-poll-records` from `max.poll.interval.ms` ÷ (p99 per-record time × 2), and document it in config | Prevent | P1 | Payments team | Config review checklist includes it |
| 7 | Freeze posting-consumer deploys in the 60 minutes before scheduled payroll runs, or load-test at payroll volume first | Mitigate | P2 | Release management | Freeze window in the deploy pipeline |
| 8 | Add consumer lag and rebalances to the first step of the recon-mismatch runbook | Detect | P2 | SRE | Runbook updated |

## Open questions

- Reconciliation runs at 14:10–14:50 should already have seen mismatches (1,000 by 14:10 [E5]), but the first page fired after the 15:00 and 15:10 runs [E1]. We need the recon run logs and its schedule from 14:00 to 15:10 to explain the late alert.
- Were any duplicated transfers paid out to external accounts before the reversal? We need the outbound payments report for the 11,212 accounts.

## Appendix: evidence

All files are in `../input/`.

- [E1] `alert.txt`: SEV2 at 15:12:04; recon runs at 15:00 and 15:10 found 10,500 and 11,500
- [E2] `deploys.txt`: v2.14.0 started 13:40:10, rolled out 13:46:51
- [E3] `v2.14.0.diff`: `max-poll-records` 100 → 500; `max.poll.interval.ms: 300000` unchanged; synchronous `fraudClient.score(ev)` before `insertPosting`; `ack.acknowledge()` after the loop
- [E4] `deploys.txt`: payroll job published 91,412 events at 13:58:30
- [E5] `metrics.csv`: duplicates by bucket (total 12,000), evictions (total 24), rebalances, lag, Hikari usage, fraud-score p50, batch p50/p95, error rate 0.0%
- [E6] `posting-consumer.log` 14:04:21.640: "consumer poll timeout has expired…"; 14:04:21.642 LeaveGroup
- [E7] `posting-consumer.log` 14:04:22.913: `batch done size=500 durationMs=341227`; 14:04:22.915 `CommitFailedException`
- [E8] `posting-consumer.log`: 14:04:24.502 batch re-received from `firstOffset=88123401`; `eventId=trf_9c41e0b2` posted at 13:58:42.006 as `pst_77098817` and again at 14:04:24.977 as `pst_77120391`; balance −310.40
- [E9] `posting-consumer.log` (producer side): `enable.idempotence=true acks=all`; `trf_9c41e0b2` sent once, to partition 3, offset 88123401
- [E10] `posting-consumer.log`: Hikari `total=20, active=7/8, waiting=0` at 14:01 and 14:05
- [E11] `incident-channel.txt`: 14:52 support calls; 15:14–15:18 investigation steps
- [E12] `incident-channel.txt` 15:58: 12,000 duplicates, 11,212 accounts, £4,183,920.50, 214 negative accounts
- [E13] `incident-channel.txt` 18:05: all duplicates reversed; fees refunded
- [E14] `deploys.txt`: rollback started 15:20:05, completed 15:24:40
- [E15] `incident-channel.txt` 15:31: lag 0, no new duplicates since 15:19
