# RCA: Card authorizations failed with 503 when a raised DocVault timeout exhausted the card-auth-api DB connection pool

| | |
|---|---|
| Incident | INC-5531 (channel `#inc-2026-12-02-card-auth`) |
| Severity | Not stated in inputs; alert priority P2 [E1] |
| Window (UTC) | 2026-12-02 10:27 to 11:09 (≈42 min) [E3][E12][E22] |
| Services | card-auth-api (failed); DocVault statement store (external, degraded) |
| Status | Draft |
| Author | Incident RCA (generated from the material in `./input/`) |

All times are UTC. Log lines come from 8 pods. No clock-skew data was provided, but every ordering claim below rests on gaps of a minute or more, so a few seconds of skew would not change it.

## Summary

From 10:27 to 11:09 UTC on 2 Dec 2026 (42 min), card-auth-api returned 503 for 4,812 card authorizations on 3,906 cards, so members' card payments were declined at tills with "issuer unavailable". At 10:05 a config change raised the DocVault read timeout from 2 s to 30 s. When DocVault slowed at about 10:20, each authorization held a database connection for up to 30 s while it waited for a best-effort spend summary, and the connection pool ran out. Root cause: authorization makes a non-essential blocking HTTP call inside its database transaction. Top action: move that call out of the transaction.

## Impact

- **4,812 authorization requests failed with 503 `ISSUER_UNAVAILABLE`**, on **3,906 distinct cards** [E3]. The data-eng count matches the sum of `auth_5xx` in the metrics export: 2 + 1,102 + 1,187 + 1,236 + 1,285 = 4,812 [E4].
- **Error ratio** per 10-minute bucket: 75% (10:30), 83% (10:40), 88% (10:50), 91% (11:00), worked out as `auth_5xx / auth_requests` [E4]. The alert fired at 38.2% while the ratio was still climbing [E1].
- **User-visible effect:** cards declined at the point of sale with "issuer unavailable" [E13][E12]. Data-eng reported "no double charges, declines only" [E3]. Their method isn't in the inputs (see Open questions).
- **Latency:** auth p99 was about 30 s from 10:30 to 11:09, against a 640–655 ms baseline [E4].
- **Money and records:** no wrong postings reported. Declined transactions are lost revenue and a poor member experience, but the inputs don't quantify either.

## Timeline (UTC)

| Time | Event | Evidence |
|---|---|---|
| 08:55:10 | ledger-export v7.0.4 rolled out (unrelated, see Hypotheses) | [E25] |
| 10:00–10:19 | Baseline: 0 auth 5xx, auth p99 ≈ 650 ms, Hikari active max 11–12/30, DocVault p99 ≈ 1.9 s | [E4] |
| 10:02:44 | config-repo merge !4127 "INS-88 stop statement timeouts on slow months" for card-auth-api prod | [E5] |
| 10:05:01 | `/actuator/refresh` on 8/8 pods; `statement-client.read-timeout-ms` changes from 2000 to 30000 live, with no restart | [E5][E6][E7] |
| 10:05–10:20 | No visible effect: the new timeout stays dormant while DocVault is healthy | [E4] |
| 10:20–10:29 bucket | DocVault p50 2.4 s, p99 12.8 s; auth p99 rises to 2.2 s; Hikari active max 18; 2 auth 5xx | [E4] |
| 10:22:09 | Autovacuum notice on pod-1 (benign, see Hypotheses) | [E17] |
| 10:24:30 | notification-service v3.1.0 rolled out | [E15] |
| ≈10:25 | DocVault vendor-reported start of "Degraded performance, EU region" (posted at 10:41) | [E10] |
| 10:25:40–10:26:03 | DocVault `/summary` calls take 8.4 s and 11.8 s | [E9] |
| 10:26:12 | P4 alert: autovacuum on `card_txn` running > 5 min | [E17] |
| 10:26:58 | Hikari pool stats: total=30, active=30, idle=0, **waiting=57** | [E11] |
| 10:27:05 | First logged `Connection is not available, request timed out after 30000ms`, then 503 `ISSUER_UNAVAILABLE` | [E12] |
| 10:29 | Support reports members' cards declined at tills | [E13] |
| 10:29:12 | DocVault call takes 25.0 s, inside the new 30 s timeout | [E9] |
| 10:31 | Autovacuum finishes (as reported by the DBA); errors continue | [E17] |
| 10:31:40 | P2 alert: card-auth-api `http_5xx_ratio` 38.2% | [E1] |
| 10:32 | On-call rolls back notification-service as a precaution | [E14] |
| 10:38 | notification-service back on v3.0.9; **no change** in errors | [E14][E4] |
| 10:40 | DBA: Postgres CPU 25%, 40 of 400 connections | [E17] |
| 10:41:15 | notification-service answers card-auth-api in 38 ms | [E16] |
| 10:44 | Developer finds pool 30/30 active, 60+ waiting, threads stuck in `StatementClient.monthlySummary` | [E18] |
| 10:47 | Developer notes DocVault is slow and recalls that DocVault was also slow on 28 Nov without auth impact | [E19] |
| 10:52:44 | DocVault call fails with `SocketTimeoutException: Read timed out (30000 ms)` | [E23] |
| 10:58 | !4127 identified as the change that raised the timeout; revert started | [E27] |
| 11:04:52 | Revert of !4127 merged | [E20] |
| 11:05:20 | `/actuator/refresh` on 8/8 pods; timeout back to 2000 ms | [E20] |
| 11:06:02 | DocVault call times out at 2000 ms; the authorization is **approved** without the spend line | [E21] |
| 11:09:30 | Hikari total=30, active=9, idle=21, waiting=0 | [E22] |
| 11:09 | 5xx gone; last failed request per data-eng | [E3][E22] |
| 11:10–11:19 bucket | 0 auth 5xx, auth p99 710 ms. DocVault still slow (p50 2.1 s), but calls are capped at 2 s | [E4] |
| 11:12:03 | P2 alert closed | [E2] |
| 11:18 | DocVault vendor status "Resolved" | [E10] |
| 11:31 | Ticket-bot posts an auto-note blaming notification-service v3.1.0 (contradicted by evidence, see Hypotheses) | [E26] |

**Evidence gaps:** there is no per-pod Hikari or latency data, the exact times of the 2 errors in the 10:20 bucket are unknown (data-eng places all failures from 10:27 onward [E3]), and DocVault's own latency during the incident isn't available. The client-side metric is capped by the timeout.

## Root cause

**Confidence: High.** Every symptom, its timing and the recovery line up with the mechanism below. The revert worked as a natural experiment: service recovered at 11:05 while DocVault was still degraded. It has not been reproduced in a test.

**Triggers (two, and both were needed):**
1. Config change !4127 raised `statement-client.read-timeout-ms` from 2,000 to 30,000 ms on card-auth-api prod and took effect live at 10:05:01 [E5][E6][E7].
2. DocVault, an external vendor, degraded at about 10:20–10:25. Its responses took 8–25 s and then reached the 30 s timeout [E4][E9][E10][E23].

**Root cause:** `AuthorizationService.authorize()` is `@Transactional`. It takes a DB connection and a `SELECT … FOR UPDATE` row lock on the account limit, and then, still inside the transaction, makes a blocking HTTP call to DocVault for a spend summary. That summary is documented in the code as "best effort" (INS-12) [E8]. Every authorization therefore holds a pooled DB connection for as long as DocVault takes, up to the read timeout. The authorization decision itself doesn't need DocVault (`limit.allows(...)` uses only DB data) [E8].

**Why it explains the symptoms:**
- **Timing:** nothing happened from 10:05 to 10:20 because DocVault was fast and the new timeout was never reached [E4]. Failures began within minutes of DocVault slowing: pool saturated at 10:26:58, first 503 at 10:27:05 [E11][E12].
- **Pool math (estimate):** about 1,400 auth requests per 10 minutes is about 2.3 requests/s [E4]. By Little's law, with connections held for about 30 s, roughly 2.3 × 30 ≈ 70 connections are in use at once, against a pool of 30. That leaves about 40–70 requests waiting, which matches the observed `waiting` of 57–71 [E4][E11]. Waiters give up after Hikari's 30 s `connection-timeout` [E6], and card-auth-api returns 503 [E12]. Under the old 2 s cap the same load needs only about 5 connections, consistent with the 9–12 active seen before and after [E4][E22].
- **Scope:** every authorization calls DocVault, so every pod was affected (503s logged on pod-2 and pod-7) [E12]. The database itself was healthy: 25% CPU, 40/400 connections [E17]. The bottleneck was the application's pool, not Postgres.
- **Why it stopped:** with the 2 s timeout restored at 11:05:20, DocVault calls failed fast and authorizations were approved without the spend line [E21]. The pool drained to 9 active by 11:09:30 [E22]. DocVault was still degraded (vendor resolved 11:18; p50 2.1 s in the 11:10 bucket) [E4][E10].
- **Why 28 Nov was fine:** the 2 s timeout was in force then, so a slow DocVault cost each request at most about 2 s and the summary was dropped. This is a reported recollection [E19] backed by the observed 2 s behaviour [E21]. The 28 Nov metrics are not in the inputs.

**5 whys:**
1. Why were cards declined? card-auth-api returned 503 because no DB connection was available within 30 s [E12].
2. Why was no connection available? All 30 were held by requests waiting on DocVault [E11][E18].
3. Why did a DocVault wait hold a DB connection? The DocVault call sits inside the `@Transactional` authorization method, after the connection and row lock are taken [E8].
4. Why did holding it suddenly matter? !4127 raised the bound on that wait from 2 s to 30 s, and DocVault then slowed [E6][E9].
5. Why could a statements-timeout change reach the authorization path? The auth path shares the `statement-client` configuration. Nothing in code or config validation limits how long the auth path may wait on a best-effort dependency, and the change was applied to all 8 pods at once by `/actuator/refresh` [E5][E6][E8]. **This is the fixable system gap.**

## Contributing factors

- **Shared client configuration.** The timeout raised for INS-88 ("statement timeouts on slow months") is the same one the real-time authorization path uses [E5][E6]. No separate, tighter setting exists for the auth path.
- **Row lock held across a remote call.** `limits.lockForUpdate` holds a `SELECT … FOR UPDATE` lock on the account's limit row for the whole DocVault wait [E8]. Concurrent authorizations on the same account would queue behind it. The inputs don't show how often this happened.
- **No fast-fail around DocVault.** There is no circuit breaker or bulkhead, so every request kept trying a dependency that was clearly degraded [E8][E23]. (`retries: 0` correctly avoided multiplying the load [E6].)
- **Fleet-wide live config reload.** `/actuator/refresh` applied the change to 8/8 pods at once, with no canary [E5][E7].
- **Misleading signals during response.** A deploy landed 3 minutes before impact [E15] and a P4 autovacuum alert fired at 10:26 [E17]. About 6 minutes of mitigation went into the notification-service rollback (10:32–10:38) [E14].

## Detection

- **First symptom:** 10:27:05, the first logged 503 [E12]. Members reported declines at 10:29 [E13].
- **Alert:** 10:31:40, about 4.5 minutes after the first failure [E1]. It fired only because 503s are errors. The `http_5xx_ratio > 5% for 3m` condition can't see a pool filling up or latency rising.
- **Earlier signals that had no alert:**
  - Auth p99 rose to 2.2 s in the 10:20 bucket [E4].
  - DocVault p99 rose to 12.8 s in the same bucket [E4].
  - The Hikari pool was saturated with 57 waiting at 10:26:58, before any 503 [E11].
- **Time to cause:** at 10:44 the threads were seen stuck in `StatementClient.monthlySummary` [E18], 17 minutes after start. The config change was identified at 10:58 [E27], 31 minutes after start. The change log listed !4127 [E5], but the first move was to roll back the most recent deploy [E14].

## Hypotheses considered

| Hypothesis | For | Against | Verdict |
|---|---|---|---|
| **!4127 (2 s → 30 s timeout) plus DocVault degradation exhausted the Hikari pool through a blocking call inside `@Transactional`** | Change live at 10:05 [E7]. DocVault slow from about 10:20 [E4][E9]. Pool 30/30 with 57–71 waiting [E4][E11]. Threads in `monthlySummary` [E18]. Code holds a connection across the call [E8]. Revert fixed it while DocVault was still degraded [E4][E10][E20][E22]. 2 s path degrades gracefully [E21] | No test reproduction. Pool-scope numbers don't fully add up (see Open questions) | **Confirmed** (High) |
| DocVault degradation alone | DocVault slow during the whole window [E4][E10] | DocVault was still slow after 11:05, yet errors stopped once the timeout was 2 s [E4][E21][E22]. Slowness on 28 Nov reportedly caused no impact [E19] | **Ruled out as sole cause**; it is a necessary trigger |
| notification-service v3.1.0 bad release (ticket-bot note [E26]) | Deployed 10:24:30, 3 min before impact [E15] | Rollback finished at 10:38 with no change [E14]. Errors continued until 11:05 [E4]. notification-service answered in 38 ms at 10:41 [E16]. Not on the stuck-thread stack [E18] | **Ruled out.** The ticket note is text, not evidence |
| Database problem (autovacuum on `card_txn`, Postgres load) | P4 autovacuum alert at 10:26 [E17] | Autovacuum finished at 10:31 while errors continued for 38 min. PG CPU 24–27%, 40/400 connections [E4][E17]. The error is an app-side pool timeout, not a DB error [E12] | **Ruled out** |
| JVM / GC pressure | One G1 pause [E24] | Single 212 ms pause. Pod CPU fell to 18–19% during the incident [E4] | **Ruled out** |
| ledger-export v7.0.4 | Same day [E25] | Deployed 08:55. Zero errors from 10:00–10:20 [E4]. Not in the call path [E8] | **Ruled out** |

## What went well

- `retries: 0` on the statement client kept a slow dependency from turning into a retry storm [E6].
- Once the stuck threads were seen in `StatementClient.monthlySummary` [E18], the change log led straight to !4127, and a config revert with live refresh restored service in about 7 minutes with no redeploy [E20][E22].
- The "best effort" fallback worked as designed under a 2 s cap: authorizations were approved without the spend line [E21].
- Data-eng produced the failure count within 21 minutes of recovery, and it agrees exactly with the metrics export [E3][E4].

## Actions

| # | Action | Type | Priority | Owner (role) | Done when |
|---|---|---|---|---|---|
| 1 | Move the DocVault spend-summary call out of the `@Transactional` authorization path: decide and commit first, then fetch the summary after commit or asynchronously for the push. The auth decision must not wait on DocVault | Prevent | P0 | card-auth-api tech lead | Integration test with a DocVault stub delaying 60 s: auth p99 < 1 s and Hikari active stays at baseline; a test fails if `StatementClient` is called while a transaction is active |
| 2 | Give the auth path its own DocVault client settings with a hard deadline of ≤ 500 ms, separate from `statement-client` used for statements (INS-88 keeps its 30 s) | Prevent | P0 | card-auth-api tech lead | Separate config keys exist; changing the statements timeout has no effect on the auth client (unit test) |
| 3 | Validate client timeouts at bind and refresh: `@Validated @ConfigurationProperties` with a max on the auth-path timeout, so a refresh with an out-of-bounds value is rejected | Prevent | P1 | card-auth-api developer | Refresh with `30000` on the auth client is rejected in a test, and the old value is kept |
| 4 | Alert on Hikari saturation for card-auth-api: `waiting > 0 for 1m` or `active/max > 90% for 2m`, plus any `Connection is not available` log | Detect | P1 | SRE | Alert fires in a staging replay of this incident before the first 503 |
| 5 | Alert on auth p99 latency (for example > 2 s for 3m) and on DocVault client latency or timeout rate | Detect | P1 | SRE | Both alerts would have fired in the 10:20 bucket of this incident's metrics |
| 6 | Add a circuit breaker and bulkhead (for example Resilience4j) around DocVault calls so a degraded DocVault short-circuits to "summary unavailable" | Mitigate | P1 | card-auth-api developer | Chaos test: DocVault at 30 s latency trips the breaker within 30 s, with no auth errors |
| 7 | Roll out `/actuator/refresh` config changes for card-auth-api to one pod first, with an automatic hold on latency or pool regression | Prevent | P2 | Platform / SRE | A refresh pipeline step exists and a test change stops at the canary when the gate fails |
| 8 | Correct the INC-5531 auto-note and stop ticket automation from writing a "ROOT CAUSE" on linked incidents | Detect (process) | P2 | Incident process owner | INC-5531 links this RCA; the bot can't set a root-cause field |

## Open questions

- **Pool scope does not reconcile.** The config sets `maximum-pool-size: 30` [E6], and there are 8 pods [E5]. If each pod had a full pool of 30, Postgres would show about 240 connections, but it showed 38–40 [E4][E17]. Either the Hikari metric and log line come from a single pod or show a max across pods, or the pods connect through a pooler, or pool sizes differ. This affects the capacity math above but not the root cause. *To settle:* per-pod Hikari metrics and `pg_stat_activity` grouped by client address for 10:20–11:10.
- **28 Nov comparison is unverified.** "DocVault p99 ~25s on 28 Nov" comes from the incident channel [E19]. Under a 2 s client timeout, the client-side metric couldn't show 25 s, so the figure probably comes from a vendor or server-side source. *To settle:* DocVault vendor latency and card-auth-api 5xx and p99 for 28 Nov.
- **"No double charges" method not shown** [E3]. *To settle:* data-eng's query, and a check that no `auths.save` happened for a request that returned 503.
- **Row-lock contention.** The inputs don't show whether `FOR UPDATE` locks on the same account made waits longer. *To settle:* `pg_locks` / `lock_timeout` logs, or a count of concurrent authorizations per account in the window.
- **Cause of the DocVault degradation.** The vendor reported a regional issue [E10]. Nothing in the inputs suggests our traffic caused it, but nothing rules it out. *To settle:* the vendor incident report.
- **Why INS-88 targeted card-auth-api.** The aim was "statement timeouts on slow months" [E5]. Was the change meant for the statements feature only, and was the shared client known to sit on the authorization path? *To settle:* the INS-88 ticket and the !4127 review discussion.

## Appendix: evidence

- [E1] `input/alert.txt:1-5`: "P2 OPENED 2026-12-02 10:31:40 UTC … card-auth-api … http_5xx_ratio > 5% for 3m (current 38.2%)"
- [E2] `input/alert.txt:11`: "P2 CLOSED 2026-12-02 11:12:03 UTC card-auth-api http_5xx_ratio back under 1%"
- [E3] `input/incident-channel.txt:11` (data-eng, 11:30): "4,812 auth requests got 503 between 10:27 and 11:09, 3,906 distinct cards. no double charges, declines only"
- [E4] `input/metrics.csv:2-10`: 10-minute buckets. `auth_5xx` = 0, 0, 2, 1102, 1187, 1236, 1285, 0, 0 (sum 4,812). `auth_requests` 1,388–1,460. `auth_p99_ms` 640 → 2210 → 30020–30040 → 710. `hikari_active_max_of_30` 11–12 → 18 → 30 → 10. `hikari_waiting_max` 0 → 63/71/69/58 → 0. `docvault_p50_ms` 180 → 2400 → 9100–11800 → 2100 → 190. `docvault_p99_ms` 1900 → 12800 → 29800–30000 → 2000. `pg_cpu_pct` 24–44. `pg_connections` 38–40. `pod_cpu_pct_avg` 18–23
- [E5] `input/changes.txt:4-5`: "10:02:44 config-repo merge !4127 'INS-88 stop statement timeouts on slow months' (card-auth-api, prod)"; "10:05:01 card-auth-api /actuator/refresh on 8/8 pods (config reload, no restart)"
- [E6] `input/config-4127.diff:2-12`: `statement-client.read-timeout-ms: 2000` → `30000`; `connect-timeout-ms: 1000`; `retries: 0`; `hikari.maximum-pool-size: 30`; `hikari.connection-timeout: 30000`
- [E7] `input/card-auth-api.log:1`: "10:05:01.880Z … RefreshEventListener : Refresh keys changed: [statement-client.read-timeout-ms]"
- [E8] `input/AuthorizationService.java:11-21`: `@Transactional // one DB connection held from here until the method returns`; `limits.lockForUpdate(...) // SELECT ... FOR UPDATE`; `// INS-12 … best effort`; `statements.monthlySummary(...) // blocking HTTP call`; decision from `limit.allows(req.amount())`
- [E9] `input/card-auth-api.log:4,5,11`: StatementClient `/summary` status=200 durationMs=8412 (10:25:40), 11760 (10:26:03), 24991 (10:29:12)
- [E10] `input/changes.txt:7,10`: "10:25:00 vendor status DocVault 'Degraded performance, EU region' (posted 10:41)"; "11:18:00 vendor status DocVault 'Resolved'"
- [E11] `input/card-auth-api.log:6`: "10:26:58.300Z … HikariPool-1 - Pool stats (total=30, active=30, idle=0, waiting=57)"
- [E12] `input/card-auth-api.log:8-9,12`: "10:27:05.913Z … Connection is not available, request timed out after 30000ms (total=30, active=30, idle=0, waiting=61)"; "auth failed token=tok_****1170 -> 503 ISSUER_UNAVAILABLE" (pod-2); same 503 on pod-7 at 10:33:40
- [E13] `input/incident-channel.txt:2` (support-lead, 10:29): "cards declined at tills with 'issuer unavailable'. started a few minutes ago"
- [E14] `input/incident-channel.txt:3-4` (on-call SRE, 10:32 / 10:38): rolling back notification-service; "back on v3.0.9. no change"
- [E15] `input/changes.txt:6`: "10:24:30 notification-service v3.0.9 -> v3.1.0 rolled out 4/4 pods (ok)"
- [E16] `input/card-auth-api.log:13`: "10:41:15.006Z … notification-service responded 200 in 38ms"
- [E17] `input/alert.txt:7-9` (P4 autovacuum on `card_txn`, 10:26:12); `input/card-auth-api.log:3` (10:22:09 autovacuum notice); `input/incident-channel.txt:5` (DBA, 10:40): "autovacuum on card_txn finished 10:31. pg cpu 25%, 40 connections of 400"
- [E18] `input/incident-channel.txt:6` (cards developer, 10:44): "hikari pool 30/30 active, 60+ waiting. threads all stuck in StatementClient.monthlySummary"
- [E19] `input/incident-channel.txt:7` (cards developer, 10:47): "docvault was slow on 28 Nov too, p99 ~25s, and auth was fine that day" (unverified recollection)
- [E20] `input/changes.txt:8-9`: "11:04:52 config-repo revert !4127"; "11:05:20 card-auth-api /actuator/refresh on 8/8 pods"; `input/card-auth-api.log:15` (11:05:20.640Z refresh keys changed)
- [E21] `input/card-auth-api.log:16-17`: "11:06:02.093Z … Read timed out (2000 ms)"; "auth approved token=tok_****6210 … durationMs=2104 (summary unavailable, sent without spend line)"
- [E22] `input/card-auth-api.log:18`: "11:09:30.000Z … Pool stats (total=30, active=9, idle=21, waiting=0)"; `input/incident-channel.txt:10` (11:09): "pool back to ~10 active, 5xx gone"
- [E23] `input/card-auth-api.log:14`: "10:52:44.771Z … GET /summary account=****7781 failed: java.net.SocketTimeoutException: Read timed out (30000 ms)"
- [E24] `input/card-auth-api.log:10`: "10:27:31.006Z [pod-6] GC pause (G1 Evacuation Pause) 212ms"
- [E25] `input/changes.txt:3`: "08:55:10 ledger-export v7.0.3 -> v7.0.4 rolled out (ok)"
- [E26] `input/incident-channel.txt:12` (ticket-bot, 11:31): "ROOT CAUSE: notification-service v3.1.0 bad release. Close as resolved." (automated text, contradicted by [E4][E14][E16])
- [E27] `input/incident-channel.txt:8` (cards developer, 10:58): "!4127 this morning raised statement read timeout 2s -> 30s. reverting"
