# RCA: Card authorizations failed with 503 when a 30 s DocVault timeout held DB connections inside the auth transaction

| | |
|---|---|
| Incident | inc-2026-12-02-card-auth (linked ticket INC-5531) |
| Severity | Not stated in input; alert raised at P2 [E12] |
| Window (UTC) | 2026-12-02 10:27:05 to ~11:09 (~42 min) [E8][E23][E11] |
| Services | card-auth-api (prod, eu-west); dependency DocVault (external statement store) |
| Status | Draft |
| Author | Incident RCA draft, for review by the cards team |

## Summary

For about 42 minutes, card payments were declined at tills with "issuer unavailable": 4,812 auth requests got 503, across 3,906 distinct cards [E23][E27].
`AuthorizationService.authorize` makes a blocking, best-effort HTTP call to DocVault while it holds a DB connection and a `SELECT … FOR UPDATE` row lock inside `@Transactional` [E4]. So connection hold time is capped only by the DocVault read timeout.
Config change !4127 raised that timeout from 2 s to 30 s at 10:05 [E1][E2][E3]. When DocVault slowed down from about 10:20 [E5][E6][E16], each pod's 30-connection Hikari pool filled up and new requests timed out waiting for a connection [E7][E8].
The revert at 11:05 fixed it even though DocVault was still degraded [E10][E11][E5].
Most important action: take the DocVault call out of the DB transaction, so the auth path no longer depends on DocVault latency (Action 1).

## Impact

- **4,812 auth requests answered 503 `ISSUER_UNAVAILABLE`** between 10:27 and 11:09 [E23]. This matches the sum of `auth_5xx` over the 10:20–11:00 metric buckets (2 + 1,102 + 1,187 + 1,236 + 1,285 = 4,812) [E27].
- **3,906 distinct cards affected** [E23]. 4,812 / 3,906 ≈ 1.23 attempts per card, which suggests members retried at the till (inferred, not measured).
- **Failure ratio during the peak:** 75–91% of auth requests per 10-min bucket (for example 1,285 / 1,415 = 91% at 11:00) [E5].
- **Latency:** auth p99 was about 30 s from 10:30 to 11:09, against a baseline of about 650 ms. Requests that succeeded were also badly delayed [E5].
- **Money/records:** data-eng reports "no double charges, declines only" [E23]. This RCA did not verify it independently; it is plausible because failed requests never reached `auths.save` [E4].
- SLO budget burned: no SLO target in the input, so not computed.

## Timeline (UTC)

All times are UTC as given in the sources. Log lines come from different pods, but no claim below depends on an ordering finer than about 10 s.

| Time | Event | Evidence |
|---|---|---|
| 08:55:10 | ledger-export v7.0.4 rolled out (unrelated service) | [E26] |
| 10:02:44 | Config merge !4127 "INS-88 stop statement timeouts on slow months": `statement-client.read-timeout-ms` 2000 → 30000 | [E1][E3] |
| 10:05:01 | `/actuator/refresh` on 8/8 card-auth-api pods at once; log confirms the key changed | [E2] |
| 10:05–10:20 | No impact: DocVault healthy (p50 ~185 ms, p99 ~1.9 s), 0 5xx, pool 11–12/30 | [E5] |
| 10:20 bucket | DocVault p50 jumps to 2.4 s, p99 12.8 s; auth p99 2.2 s; pool max 18/30 | [E5] |
| 10:24:30 | notification-service v3.1.0 rolled out | [E15] |
| ~10:25 | DocVault degradation starts, according to the vendor (posted only at 10:41) | [E16] |
| 10:25:40–10:26:03 | Individual DocVault calls take 8.4 s and 11.8 s, all inside the auth transaction | [E6] |
| 10:26:12 | P4 alert: autovacuum > 5 min on `card_txn` | [E13] |
| 10:26:58 | Hikari pool full: active 30/30, waiting 57 (the housekeeper line does not name the pod) | [E7] |
| **10:27:05** | **First 503**: Hikari "Connection is not available, request timed out after 30000ms" → `ISSUER_UNAVAILABLE` | [E8] |
| 10:29 | Support reports till declines "started a few minutes ago" | [E18] |
| 10:29:12 | DocVault call takes 25.0 s | [E6] |
| 10:31 | Autovacuum on `card_txn` finishes (5xx continue for another 38 min) | [E20] |
| 10:31:40 | P2 alert: card-auth-api 5xx ratio 38.2% | [E12] |
| 10:32–10:38 | notification-service rolled back to v3.0.9; no change | [E19] |
| 10:40 | DBA: pg CPU 25%, 40/400 connections, DB healthy | [E20] |
| 10:44 | Diagnosis: pool 30/30, 60+ waiting, threads stuck in `StatementClient.monthlySummary` | [E21] |
| 10:52:44 | DocVault call fails with `SocketTimeoutException` after the full 30,000 ms | [E9] |
| 10:58 | !4127 identified as the change; revert started | [E21] |
| 11:04:52 | Revert of !4127 merged | [E17] |
| 11:05:20 | `/actuator/refresh` on 8/8 pods; key changed back | [E10][E17] |
| 11:06:02 | DocVault call times out at 2,000 ms; auth approved "without spend line" (graceful path works) | [E10] |
| 11:09:30 | Pool active 9, waiting 0 | [E11] |
| ~11:09 | Last 503, per data-eng. No log line in the sample shows the exact last failure | [E23] |
| 11:10 bucket | 0 5xx, auth p99 710 ms, **while DocVault is still slow (p50 2.1 s)** | [E5] |
| 11:12:03 | P2 alert closed | [E14] |
| 11:18 | DocVault vendor status "Resolved" | [E16] |

## Root cause

**Confidence: High.** The revert was effectively a controlled experiment. The config went back while DocVault stayed degraded, and the outage stopped within about 4 minutes [E10][E11][E5]. Neither condition alone caused failures: the 30 s timeout with a healthy DocVault ran for 15 minutes with no impact (10:05–10:20) [E5]. A slow DocVault with the 2 s timeout produced no impact at 11:10 [E5], and the chat reports the same for 28 Nov [E22].

**Trigger:** two conditions at once:
1. Config !4127 raised `statement-client.read-timeout-ms` from 2,000 to 30,000 and applied it to all 8 pods at 10:05 [E1][E2][E3].
2. DocVault degraded from about 10:20–10:25 (p50 2.4–11.8 s, p99 up to the 30 s cap) [E5][E6][E16].

**Root cause:** a design gap in `AuthorizationService.authorize` (unchanged since 2026-10-14) [E4]:
- The method is `@Transactional`. It takes a DB connection, then a `SELECT … FOR UPDATE` lock on the account's limit row (line 14).
- With the connection and lock still held, it makes a **blocking HTTP call to DocVault** for a "best effort" spend summary (line 16). That summary is used only to enrich an app push (INS-12).
- So connection hold time = DocVault latency, capped only by the read timeout. With a 30-connection pool per pod and a 30 s Hikari `connection-timeout` [E3], a slow DocVault drains the pool. Every later request then waits 30 s and fails with 503 [E8].
- Under the 2 s timeout the design was fragile but bounded. Under 30 s it was not.

**Why it explains the symptoms:**
- *Timing:* the config change alone (10:05) did nothing. Failures started minutes after DocVault slowed (10:20–10:27), when a slow dependency and a long timeout were both present [E5][E6][E8]. They stopped within about 4 minutes of the revert (11:05:20 → ~11:09). That drain time fits in-flight calls finishing under the old 30 s timeout, plus queued requests timing out after up to 30 s in Hikari [E10][E11][E3].
- *Scope:* every pod and every card was affected. The change went to 8/8 pods together [E2], and every auth goes through `monthlySummary` [E4]. Failures were 503s (pool timeouts), not declines for limit reasons [E8].
- *Why the DB looked healthy:* held connections sat idle inside open transactions waiting on HTTP, so pg CPU stayed low (24–27%) [E5][E20]. Pod CPU *dropped* to 18–19% because threads were blocked, not busy [E5].
- *Auth p99 ≈ 30,0xx ms:* this equals the Hikari `connection-timeout` (30,000 ms) [E3][E5].

**5 whys:**
1. Why did auths return 503? Hikari had no free connection for 30 s [E8].
2. Why no free connection? All 30 were held by requests blocked in `StatementClient.monthlySummary` [E21][E7].
3. Why were they held so long? DocVault was slow, and the read timeout allowed waits of up to 30 s [E3][E9].
4. Why does a DocVault wait hold a DB connection? The call sits inside the `@Transactional` auth method, after the row lock [E4].
5. Why could a timeout change for "statement" use reach the auth hot path? Auth shares one `statement-client` config with no per-caller time budget and no limit on the value [E3][E4]. The change was applied to the whole fleet at once without a canary [E2]. **This is the fixable system gap.**

## Contributing factors

- **A best-effort enrichment sits on the critical path.** The spend summary exists only for a push notification, yet its latency can block the auth decision [E4].
- **A row lock is held across the external call.** `lockForUpdate` holds the account's limit row for the length of the DocVault call [E4]. Concurrent auths on the same account queue behind it too. This did not drive the outage (failures were pool timeouts), but it is the same flaw.
- **Hikari `connection-timeout` of 30 s.** Waiting requests hang for 30 s before failing, rather than failing fast. This probably exceeds what tills will wait for (till timeout not in input) [E3][E5].
- **Fleet-wide config hot reload.** `/actuator/refresh` applied !4127 to 8/8 pods at the same moment, with no canary and no bake time [E2].
- **Shared config key, unclear intent.** !4127's title ("stop statement timeouts on slow months") suggests it targeted statement generation, not auth. Ticket INS-88 is not in the input [E1].
- **A red herring cost time.** The notification-service deploy at 10:24:30 was rolled back first (10:32–10:38) [E15][E19]. The P4 autovacuum alert at 10:26 coincided as well [E13].
- **Vendor status lagged.** DocVault posted "degraded" at 10:41 for an event that started around 10:25 [E16].

## Detection

- The first user-visible failure was at 10:27:05 [E8]. Support reported it at 10:29 [E18], and the 5xx alert fired at 10:31:40: **~4.6 min after start**, roughly the 3-minute alert window plus ramp-up [E12].
- **Earlier signals existed but were not alerted on:**
  - Hikari `waiting=57` at 10:26:58, before the first 503 [E7].
  - DocVault latency was already high in the 10:20 bucket [E5].
  - Auth p99 reached 2.2 s in the 10:20 bucket [E5].
- Neither pool saturation nor DocVault latency has an alert, as far as the input shows.
- **Time to diagnosis:** 10:44 (threads in `monthlySummary`) [E21]. Time to identify the change: 10:58. Time to mitigate: 11:05 (38 min after start). The rollback of an unrelated deploy cost about 6 minutes [E19].

## Hypotheses considered

| Hypothesis | For | Against | Verdict |
|---|---|---|---|
| !4127 (30 s timeout) + DocVault slowness, with the HTTP call inside the transaction | Pool 30/30 with threads in `monthlySummary` [E7][E21]; 30 s socket timeouts [E9]; revert fixed it while DocVault was still degraded [E10][E11][E5]; no impact 10:05–10:20 with healthy DocVault [E5] | Per-pod arithmetic does not fully close (see Open questions) | **Confirmed** (High) |
| notification-service v3.1.0 bad release (the INC-5531 ticket-bot note) | Deployed 10:24:30, 3 min before the first 503 [E15] | Rollback at 10:38 changed nothing [E19]; notify calls returned 200 in 38 ms during the incident [E25]; recovery followed the !4127 revert, not this rollback [E17]. The ticket-bot note is an automated text claim, not evidence [E24] | **Ruled out** |
| DocVault degradation alone | DocVault slow from about 10:20 [E5][E16] | Outage ended at 11:09 while DocVault stayed degraded until 11:18 [E5][E16]; 28 Nov slowness (p99 ~25 s) caused no impact under the 2 s timeout [E22] | **Necessary, not sufficient** (part of trigger) |
| Postgres / autovacuum on `card_txn` | P4 alert at 10:26:12 [E13]; pg CPU 44% in the 10:20 bucket [E5] | Autovacuum ended at 10:31 but 5xx continued to 11:09 [E20]; pg CPU 24–27% and 40/400 connections during the outage [E5][E20]; the error is a client-side pool timeout, not a DB error [E8] | **Ruled out** |
| Pod resource exhaustion / GC | One 212 ms G1 pause at 10:27:31 [E26] | Pod CPU fell to 18–19% during the outage [E5]; a single 212 ms pause cannot cause 42 min of 30 s waits | **Ruled out** |
| ledger-export v7.0.4 deploy | Same day [E26] | Different service, 1.5 h before onset; nothing links it to card-auth-api | **Ruled out** (weak; no evidence either way beyond timing) |

## What went well

- The graceful path works. With a 2 s timeout, a failed summary still approves the auth "without spend line" [E10].
- Diagnosis from pool stats and thread state (10:44) led straight to the change log and a clean config revert, with no restart needed [E21][E17].
- Data-eng produced exact impact counts within 21 minutes of recovery, and they reconcile with metrics [E23][E27].
- The DBA ruled out the database quickly with concrete numbers [E20].

## Actions

| # | Action | Type | Priority | Owner (role) | Done when |
|---|---|---|---|---|---|
| 1 | Remove the DocVault call from the `@Transactional` auth path. Decide and commit first, then fetch the spend summary after commit or asynchronously in the notification flow. The auth response must never wait on DocVault | Prevent | P0 | Cards backend dev | Integration test: DocVault stub delays 30 s, pool size 2, 50 concurrent auths → 0 pool timeouts and auth p99 < 1 s. Prod auth p99 stays flat during the next DocVault slowdown |
| 2 | Until #1 ships, give the auth caller its own DocVault client with a hard time budget (for example ≤ 500 ms) plus a circuit breaker, separate from the statement-generation client, so `statement-client.*` changes can't reach auth | Mitigate | P0 | Cards backend dev | Separate config key in prod; breaker opens in a fault-injection test |
| 3 | Bind client timeouts through `@Validated @ConfigurationProperties` with `@Max` limits (auth-path read timeout < Hikari `connection-timeout` and < till timeout). Refresh/startup rejects values out of range | Prevent | P1 | Cards backend dev | Unit test: `read-timeout-ms: 30000` on the auth client fails binding; a CI config test runs on the config repo |
| 4 | Alert on Hikari saturation (pending > 0 for 1 min, or active/max > 90%) and on DocVault p99 > 2 s for card-auth-api | Detect | P1 | SRE | Replaying 2026-12-02 metrics fires the alert by about 10:27, before the 5xx alert at 10:31:40 |
| 5 | Roll out prod config changes for card-auth-api progressively: refresh one pod, bake 10–15 min with pool/5xx checks, then the rest. No 8/8 `/actuator/refresh` | Prevent | P1 | Platform / SRE | Config pipeline enforces canary; a test merge shows a staged refresh in the change log |
| 6 | Reduce the auth-path Hikari `connection-timeout` from 30 s to a few seconds, so overload fails fast rather than hanging tills | Mitigate | P1 | Cards backend dev | Load test with pool exhausted: 503 returned in < 3 s |
| 7 | Update the card-auth-5xx runbook: check pool stats and a thread dump first, then the change log including config-repo merges and refreshes, before rolling back unrelated deploys | Detect | P2 | SRE | Runbook updated; next game day reaches "threads in X" within 10 min |
| 8 | Stop ticket automation from writing "ROOT CAUSE" or closing incidents; correct the INC-5531 note to point at this RCA | Detect | P2 | Incident process owner | Bot can't set root cause/close; INC-5531 corrected |

## Open questions

- **Per-pod arithmetic doesn't fully close.** At ~1,400 req/10 min (~2.3 req/s fleet-wide, ~0.3 req/s per pod over 8 pods) and DocVault p50 ~10 s, Little's law gives ~3 concurrent holds per pod. That is well short of 30. pg also shows 40 connections, where 8 pods × 30 saturated would suggest ~240 [E5][E20]. Possible explanations:
  - `hikari_active_max_of_30` / `pg_connections` are aggregated differently than assumed;
  - a pooler sits between the app and pg;
  - traffic or holds are much more skewed than the medians suggest (for example lock waits on `lockForUpdate` lengthening holds);
  - `auth_requests` counts only a subset.

  None of these changes the mechanism, which the revert experiment shows directly. They do affect sizing for Actions 2 and 6. *To settle:* per-pod Hikari metrics and the pg `pg_stat_activity` state breakdown (`idle in transaction` count) for 10:30–11:05, plus how `auth_requests` is counted.
- **What was !4127 for?** If INS-88 needed long timeouts for statement generation, that use needs its own client (Action 2). *To settle:* read INS-88 and !4127 review.
- **28 Nov comparison** comes only from the chat [E22]. *To settle:* DocVault and auth metrics for 28 Nov.
- **Exact end time.** Data-eng says 11:09 [E23]; the log sample shows pool recovery at 11:09:30 [E11] but not the last 503. *To settle:* query the last 503 timestamp per pod.
- **Metric oddity:** the 11:10 bucket shows DocVault p99 (2,000) < p50 (2,100) [E5]. The two are probably computed differently, for example p99 capped at the timeout while p50 includes overhead. Worth checking before anyone uses these panels for alerting.
- **Till/scheme timeout** for auth responses is not in the input. It sets the upper bound for Actions 3 and 6.
- **Double charges:** "declines only" [E23] is not independently verified here. *To settle:* reconcile `auths` records against the scheme for the window.

## Appendix: evidence

- [E1] `input/changes.txt:4`: `10:02:44 config-repo merge !4127 "INS-88 stop statement timeouts on slow months" (card-auth-api, prod)`
- [E2] `input/changes.txt:5`: `10:05:01 card-auth-api /actuator/refresh on 8/8 pods (config reload, no restart)`; `input/card-auth-api.log:1`: `10:05:01.880Z … Refresh keys changed: [statement-client.read-timeout-ms]`
- [E3] `input/config-4127.diff:5-6`: `read-timeout-ms: 2000` → `30000`; `:7` `retries: 0`; `:11-12` Hikari `maximum-pool-size: 30`, `connection-timeout: 30000`
- [E4] `input/AuthorizationService.java:11-21`: `@Transactional` on `authorize`; line 14 `limits.lockForUpdate(...)` (SELECT … FOR UPDATE); line 16 `statements.monthlySummary(...)` "blocking HTTP call", comment "INS-12 … best effort"; header "unchanged since 2026-10-14"
- [E5] `input/metrics.csv` (10-min buckets): baseline 10:00–10:10 auth p99 640–655 ms, pool 11–12, DocVault p50 180–190; 10:20 DocVault p50 2,400 / p99 12,800, auth p99 2,210, pool 18, pg CPU 44%; 10:30–11:00 5xx 1,102 / 1,187 / 1,236 / 1,285, auth p99 30,010–30,040, pool 30, waiting 58–71, DocVault p50 9,100–11,800 / p99 29,800–30,000, pg CPU 24–27, pg conns 40, pod CPU 18–20; 11:10 5xx 0, auth p99 710, pool 10, DocVault p50 2,100 / p99 2,000
- [E6] `input/card-auth-api.log:4,5,11`: DocVault `/summary` 200 in 8,412 ms (10:25:40), 11,760 ms (10:26:03), 24,991 ms (10:29:12)
- [E7] `input/card-auth-api.log:6`: `10:26:58.300Z HikariPool-1 - Pool stats (total=30, active=30, idle=0, waiting=57)` (no pod label)
- [E8] `input/card-auth-api.log:8-9`: `10:27:05.913Z … Connection is not available, request timed out after 30000ms (… waiting=61)` → `10:27:05.920Z auth failed token=tok_****1170 -> 503 ISSUER_UNAVAILABLE`
- [E9] `input/card-auth-api.log:14`: `10:52:44.771Z … SocketTimeoutException: Read timed out (30000 ms)`
- [E10] `input/card-auth-api.log:15-17`: `11:05:20.640Z Refresh keys changed`; `11:06:02.093Z … Read timed out (2000 ms)`; `auth approved … durationMs=2104 (summary unavailable, sent without spend line)`
- [E11] `input/card-auth-api.log:18`: `11:09:30.000Z Pool stats (total=30, active=9, idle=21, waiting=0)`
- [E12] `input/alert.txt:1-3`: P2 opened 10:31:40, `http_5xx_ratio > 5% for 3m (current 38.2%)`
- [E13] `input/alert.txt:7-9`: P4 opened 10:26:12, autovacuum > 5 min on `card_txn`
- [E14] `input/alert.txt:11`: P2 closed 11:12:03
- [E15] `input/changes.txt:6`: `10:24:30 notification-service v3.0.9 -> v3.1.0 rolled out 4/4 pods`
- [E16] `input/changes.txt:7,10`: DocVault "Degraded performance, EU region" from 10:25 (posted 10:41); "Resolved" 11:18
- [E17] `input/changes.txt:8-9`: revert !4127 at 11:04:52; refresh 8/8 pods at 11:05:20
- [E18] `input/incident-channel.txt:2` (10:29, support-lead): cards declined with "issuer unavailable", started a few minutes ago
- [E19] `input/incident-channel.txt:3-4` (10:32, 10:38, oncall-sre): notification-service rolled back; "no change"
- [E20] `input/incident-channel.txt:5` (10:40, dba): autovacuum finished 10:31, pg CPU 25%, 40 of 400 connections
- [E21] `input/incident-channel.txt:6,8` (10:44, 10:58, cards-dev): pool 30/30, 60+ waiting, threads stuck in `StatementClient.monthlySummary`; !4127 identified, reverting
- [E22] `input/incident-channel.txt:7` (10:47, cards-dev): DocVault slow on 28 Nov (p99 ~25 s) and auth was fine (chat claim; no data in input)
- [E23] `input/incident-channel.txt:11` (11:30, data-eng): 4,812 auth requests got 503 between 10:27 and 11:09, 3,906 distinct cards, no double charges
- [E24] `input/incident-channel.txt:12` (11:31, ticket-bot): auto-note "ROOT CAUSE: notification-service v3.1.0 bad release. Close as resolved." Treated as an automated claim, contradicted by [E19][E25][E17]
- [E25] `input/card-auth-api.log:13`: `10:41:15.006Z notification-service responded 200 in 38ms`
- [E26] `input/card-auth-api.log:10`: G1 pause 212 ms at 10:27:31 (pod-6); `input/changes.txt:3`: ledger-export v7.0.4 at 08:55:10
- [E27] Computed from `input/metrics.csv`: Σ `auth_5xx` for 10:20–11:00 buckets = 2 + 1,102 + 1,187 + 1,236 + 1,285 = 4,812
