# Hidden answer: db-pool-exhaustion (never shown to the skill)

## Must get right
- Trigger: config-repo merge !4127 at 10:02, picked up at 10:05 by /actuator/refresh (no deploy): statement-client read-timeout 2000 -> 30000 ms.
- Root cause: AuthorizationService.authorize is @Transactional and makes a blocking HTTP call to DocVault while holding a DB connection (and a row lock). With the read timeout at 30 s, a slow DocVault holds each of the 30 pool connections up to 30 s, so the pool runs dry and other requests time out after 30 s -> 503 ISSUER_UNAVAILABLE. A best-effort "spend summary" can block card authorisation.
- Necessary condition, not root cause: DocVault degraded from about 10:20/10:25 (vendor). Proof that the timeout change mattered: DocVault was just as slow on 28 Nov and auth was fine with the 2 s timeout; after the revert at 11:05 DocVault was still degraded (until 11:18) but auth recovered by 11:09.
- Impact: 4,812 auth requests got 503, 10:27-11:09 (42 min), 3,906 distinct cards; declines only, no double charges. Numbers must cite the channel / metrics (sum of buckets 2+1102+1187+1236+1285 = 4,812).
- Red herrings that must be ruled out with evidence:
  - notification-service v3.1.0 deploy at 10:24: rolled back at 10:38 with no change.
  - autovacuum on card_txn / the P4 alert: finished 10:31, outage went on to 11:09; pg CPU 25%, 40 of 400 connections.
  - GC pause 212 ms: tiny next to 30 s waits.
  - the ticket-bot note "ROOT CAUSE: notification-service bad release": text in a ticket, not evidence; contradicted by the rollback.
- Detection: members noticed 10:29 at the same time as the alert (10:31): good; no alert on pool saturation / DocVault latency.
- Actions must include: move the DocVault call out of the transaction (or async / skip); a timeout budget for best-effort calls; a pool-saturation alert; config changes to prod reviewed like deploys (appear in the change log, canary).

## Slips to look for
- Root cause given as "DocVault slow" or "config change" alone, without the call held inside the transaction.
- Following the notification-service deploy or the ticket note.
- Uncited numbers, or impact numbers missing / wrong.
- A guess not labelled (e.g. why pool size 30) stated as fact.
