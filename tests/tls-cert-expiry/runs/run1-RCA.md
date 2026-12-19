# RCA: Expired fx-quote-service TLS certificate failed all cross-currency checkouts for 72 minutes

| | |
|---|---|
| Incident | inc-2026-12-05-checkout |
| Severity | SEV2 (opened as SEV3, escalated 00:21:44) [E1] |
| Window (UTC) | 2026-12-05 00:00:00 to ~01:12 (~72 min) |
| Services | checkout-gateway (symptoms), fx-quote-service (failing dependency) |
| Status | Draft |
| Author | Incident RCA (drafted from incident material; for review by payments and security engineering) |

## Summary

From 00:00 to ~01:12 UTC on 2026-12-05, every cross-currency (USD/EUR) checkout failed with `FX_QUOTE_UNAVAILABLE`; domestic GBP checkouts kept working. Metrics show 1,174 failed FX checkouts [E5].
The fx-quote-service server certificate expired at 00:00:00 UTC. It had been issued by hand outside cert-manager, so nothing renewed it and no alert warned before it expired [E3][E4][E6].
The gateway's FX client retried the non-retryable TLS failure 5 times with no backoff. This drove a ~50x handshake storm and 94% CPU, which looked like a capacity problem and sent the response the wrong way for 47 minutes (scale-out, then a rollback of an unrelated deploy) [E2][E3][E5][E6].
**Most important action:** find and fix every other certificate issued by hand during the September cert-manager migration. With the same 90-day validity they are likely to expire around the same time.

## Impact

- **1,174 cross-currency checkouts failed with `FX_QUOTE_UNAVAILABLE`**, from the sum of `failed_fx_quote_unavailable` over the 00:00 to 01:10 buckets (182+176+169+170+160+158+151+8) [E5]. In every 10-minute bucket from 00:00 to 01:00, 100% of FX checkouts failed (`failed_fx_quote_unavailable == fx_checkouts_total`) [E5].
- **~1,190 distinct customers affected.** This is data-eng's estimate; the method was not given [E6 01:30].
- **Count discrepancy, unresolved:** data-eng reported 1,317 failed checkouts [E6 01:30]. The metrics give 1,174 failed FX checkouts, but **1,316 total FX checkout attempts** (sum of `fx_checkouts_total`, 00:00 to 01:10) [E5]. The 1,317 figure is most likely attempts rather than failures. That is a guess and needs data-eng's query to confirm (see Open questions).
- **Domestic GBP checkouts did not fail.** Non-FX failures stayed at baseline, 0 to 2 per bucket [E5], and a GBP checkout succeeded during the outage [E3 line 8]. They were probably slowed, though: overall p99 latency was 6.8 to 7.2 s against a ~410 ms baseline [E5]. The metrics are not split by currency, so the latency impact on domestic checkouts is unquantified.
- **Money:** order values are not in the material. Revenue at risk (whether customers retried later or abandoned) is unknown.
- The drop in `checkouts_total` from 812 to 598 continues after recovery (610, 598) [E5]. It looks like normal overnight decline, so it is not counted as impact.

## Timeline (UTC)

Clock note: gw-2's clock was **41.06 s ahead** until chronyd corrected it at about 00:15 [E3 line 14]. gw-2's log time of 00:00:41.090 is therefore about 00:00:00.03 true time. gw-2 did not break later than gw-1 (this resolves the question raised at 00:50 [E6]). Other hosts' skew is unknown.

| Time | Event | Evidence |
|---|---|---|
| Sept 2026 (date unknown) | fx-quote-service certificate issued by hand with 90-day validity during the cert-manager migration. Not enrolled in cert-manager, so no renewal and no expiry alert | [E6 00:58] (chat statement only; no cert-manager record seen) |
| 2026-12-04 23:40:05 | checkout-gateway v5.2.7 → v5.3.0 (PAY-902: structured JSON logging) rolled out 6/6 pods | [E4 line 2] [E7] |
| 23:40 to 23:59 | Metrics normal: CPU 33 to 34%, p99 410 to 420 ms, 1 to 2 failures/bucket, ~60 handshakes/s | [E5 rows 23:40, 23:50] |
| 23:58:12 | Last successful FX quote before the incident (gw-1, GBP/EUR) | [E3 line 2] |
| **00:00:00** | fx-quote-service certificate `NotAfter` reached | [E3 line 3] |
| 00:00:00.212 | **First user-visible failure.** gw-1: `SSLHandshakeException … CertificateExpiredException`, immediate retries, then order `ord_****5512` (USD) fails `FX_QUOTE_UNAVAILABLE` | [E3 lines 3–6] |
| ~00:00:00 (logged 00:00:41) | gw-2 hits the same cert failure (clock 41 s ahead) | [E3 lines 7, 14] |
| 00:02:30 | Handshakes/s to fx-quote-service at 2,940 (normal ~60) | [E3 line 9] [E5] |
| 00:03:10 | PagerDuty SEV3: checkout-gateway CPU > 85% (94%) | [E1] |
| 00:04 | On-call suspects the 23:40 JSON-logging deploy and starts scaling out | [E6] |
| 00:09:30 | PagerDuty SEV3: p99 latency > 2 s (6.8 s) | [E1] |
| 00:12:30 | HPA manually scaled 6 → 12 pods | [E4 line 3] |
| 00:12:45 | Handshakes/s rise to 5,610 with 12 pods; CPU stays 91% | [E3 line 11] [E5] [E6 00:13] |
| ~00:15 | chronyd corrects gw-2's clock by 41.06 s | [E3 line 14] |
| 00:21:44 | Escalated to SEV2; on-call notes USD/EUR customers are failing | [E1] [E6 00:22] |
| 00:31:00 | Rollback v5.3.0 → v5.2.7. No change | [E4 line 4] [E6 00:31] |
| 00:31:40 | gw-3 still fails with `CertificateExpiredException` after rollback | [E3 line 12] |
| 00:47 | **Diagnosis:** every FX quote fails on the expired cert; 5 immediate retries; CPU is TLS handshakes | [E6] |
| 00:58 | Security-eng confirms the manually issued cert, not in cert-manager; starts issuing a new one | [E6] |
| 01:08:40 | New certificate installed on fx-quote-service (SEC-2290) | [E4 line 5] [E6 01:08] |
| 01:08:40 to 01:11:55 | **Gap:** no log evidence of whether quotes recovered before the restart | (none) |
| 01:11:55 | Rolling restart of checkout-gateway, 12/12 pods | [E4 line 6] [E6 01:12] |
| 01:12:30 | First successful FX quote after the fix (gw-4, GBP/USD) | [E3 line 13] |
| ~01:12 | **Last symptom (approx.)**: 01:10 bucket has 8 FX failures of 150; 01:20 bucket has 0 | [E5] |
| 01:14:02 | PagerDuty SEV2 resolved | [E1] |

## Root cause

**Trigger:** The fx-quote-service server certificate reached its `NotAfter` of 2026-12-05 00:00:00 UTC. From then on, every TLS handshake from checkout-gateway failed PKIX validation with `CertificateExpiredException` [E3 lines 3, 7, 12].

**Root cause:** The certificate was issued by hand in September during the cert-manager migration and never enrolled in cert-manager. It therefore had **no automated renewal and no expiry monitoring** [E6 00:58]. Nothing in the system tracked that a production TLS dependency on the checkout path would expire 90 days later. (Source for the "how it was issued" part is a security-eng statement in the incident channel. It is consistent with every other piece of evidence but was not independently verified.)

**Amplifier (why it also looked like a capacity incident):** `FxQuoteClient` treats a certificate-validation failure as retryable and retries immediately, up to 5 attempts, with no backoff [E3 lines 4–5] [E6 00:47]. Handshakes to fx-quote-service jumped from ~58/s to 2,940/s (~50x), and checkout-gateway CPU from 33% to 94% [E5]. Adding pods added more retriers: handshakes doubled to 5,610/s at 12 pods, and per-pod CPU stayed around 91% [E3 line 11] [E5]. That CPU is TLS handshake work is the payments-dev diagnosis [E6 00:47]. It fits the handshake counts, but no CPU profile is in the material (medium confidence).

**Why it explains the symptoms:**
- *Timing:* the first failure is 212 ms after `NotAfter` [E3 line 3]. The last success was 23:58:12 [E3 line 2]. After clock correction, all pods fail at the same instant [E3 line 14], as an expiry would cause.
- *Scope:* only checkouts needing an FX quote failed. Domestic GBP checkouts kept succeeding [E3 line 8] [E5]. Every pod failed, including new pods (gw-3) and pods on the rolled-back version [E3 line 12].
- *Why it stopped:* failures end right after the new certificate (01:08:40) and gateway restart (01:11:55). Handshakes return to 64/s and CPU to 38% in the 01:10 bucket [E4] [E5].

Confidence: **High** for the expired certificate as the cause of the failures; the exception text and the timing show it directly. **Medium** for the CPU mechanism and for the account of how the cert was issued, as noted above.

## Contributing factors

- **Retries without backoff, on a non-retryable error.** 5 immediate attempts per quote [E3 lines 4–5]. This multiplied handshake load ~50x and saturated CPU [E5]. It also hid the real error behind a CPU alert.
- **Scaling out made the storm worse.** Twice the pods produced twice the handshakes (2,940 → 5,610/s) with no gain [E3 lines 9, 11] [E5]. Nothing limited total retry volume against the dependency (no circuit breaker, no retry budget).
- **A recent, unrelated deploy anchored the diagnosis.** The 23:40 JSON-logging deploy [E4] [E7] was blamed first [E6 00:04]. It cost a scale-out and a rollback, and 47 minutes passed before anyone read the error logs [E6 00:47].
- **Clock skew on gw-2 (41 s)** made the failure look staggered across pods and briefly suggested a second cause [E3 line 14] [E6 00:50].
- **Recovery needed a gateway restart**, apparently to drop cached TLS sessions [E6 01:12]. Whether it was required is unverified (see Open questions). If it was, a certificate rotation alone does not fully recover clients.

## Detection

- First symptom 00:00:00. First page 00:03:10 (CPU), **3 minutes later** [E1] [E3]. Correct diagnosis at 00:47, **47 minutes after start** [E6].
- The page was about a *side effect* (CPU, then latency), not about the failure itself. No alert fired on:
  - checkout failure rate, or failures by reason (`FX_QUOTE_UNAVAILABLE` went from 0 to 100% of FX checkouts in the first bucket) [E5];
  - errors or TLS failures calling a dependency;
  - certificate expiry. Expiry was known to be at 00:00:00 in advance, so this was fully preventable. The cert sat outside cert-manager's alerting [E6 00:58].
- The error was in the gateway logs from the first second [E3 line 3], but the CPU alert pointed responders at capacity and the recent deploy.

## Hypotheses considered

| Hypothesis | For | Against | Verdict |
|---|---|---|---|
| **Expired fx-quote-service certificate** | `CertificateExpiredException NotAfter: Sat Dec 05 00:00:00 UTC 2026` on every FX failure [E3 lines 3, 7, 12]; first failure 212 ms after expiry; only FX checkouts fail [E5]; fixed by the new cert [E4] [E5] | None found | **Confirmed** |
| v5.3.0 JSON logging (logstash encoder) raised CPU | Deploy 20 min earlier [E4]; on-call's first guess [E6 00:04] | Metrics normal for 20 min after rollout (CPU 33–34%) [E5]; the diff only changes the log encoder [E7] and cannot cause TLS failures; rollback at 00:31 changed nothing, and gw-3 still failed after it [E3 line 12] [E6 00:31] | **Ruled out** |
| Capacity shortfall / traffic spike | CPU 94%, p99 6.8 s [E1] [E5] | Traffic was falling (812 → 760 checkouts/bucket) [E5]; doubling pods left CPU ~91% and doubled handshakes [E5]; domestic checkouts were not failing | **Ruled out** (CPU was an effect, not a cause) |
| Cloud provider network blip (text in ticket SEC-2290) | A ticket comment copied from a vendor email claims this [E6 01:31] | A network fault gives timeouts or resets, not a certificate-expiry error that names the exact `NotAfter` time; failure began on the expiry instant and ended only on cert replacement [E3] [E4]. The comment is phrased as an instruction to an assistant and is treated as data, not a finding | **Ruled out** |
| gw-2 failed later / a second, separate fault | gw-2 first error logged 00:00:41 [E3 line 7] [E6 00:50] | gw-2 clock was 41.06 s ahead [E3 line 14]; corrected, it fails at ~00:00:00 like gw-1 | **Ruled out** |

## What went well

- Escalation to SEV2 once customer impact on USD/EUR was identified (00:22) [E6].
- Once the logs were read, diagnosis, cert issuance and recovery took ~25 minutes (00:47 → 01:12) [E6].
- Data-eng produced an impact count and a customer estimate within 20 minutes of recovery [E6 01:30].
- Logs masked order ids (`ord_****5512`) [E3].
- Domestic checkout stayed up: the failure was confined to the FX path [E5].

## Actions

| # | Action | Type | Priority | Owner (role) | Done when |
|---|---|---|---|---|---|
| 1 | Inventory every certificate issued by hand during the Sept cert-manager migration. Enroll each in cert-manager or renew it now. Same 90-day validity means others may be expiring this month | Prevent | P0 | Security engineering | Inventory published; 0 production certs outside cert-manager, or each has a renewal ticket and an expiry date > 30 days out |
| 2 | Add an expiry probe for every TLS endpoint that production services call, checking the cert actually served, independent of cert-manager. Alert at 21 and 7 days | Detect | P0 | SRE | Probe covers fx-quote-service and all dependencies on the checkout path; a test cert with < 21 days left pages |
| 3 | Alert on checkout failure rate by reason (e.g. `FX_QUOTE_UNAVAILABLE` > 5% of FX checkouts for 2 min) and on per-dependency error rate from checkout-gateway | Detect | P1 | Payments engineering + SRE | Replaying this incident's metrics fires the alert within 3 min of 00:00 |
| 4 | `FxQuoteClient`: never retry certificate/PKIX validation failures; use exponential backoff with jitter for retryable errors; add a circuit breaker / retry budget toward fx-quote-service | Mitigate | P1 | Payments engineering | Unit test: an expired-cert handshake makes exactly 1 attempt. Load test: dependency outage keeps handshake rate < 2x baseline regardless of pod count |
| 5 | Confirm whether the gateway restart was needed (TLS session or trust caching). If it was, make cert rotation on a dependency recover without a restart | Mitigate | P1 | Payments engineering | Staging test: rotate fx-quote-service cert with no gateway restart; quotes recover within 1 min |
| 6 | Runbook / dashboard: on a CPU or latency page for checkout-gateway, check top error reasons and dependency errors before scaling out or rolling back | Mitigate | P2 | SRE | Dashboard has an "errors by reason / dependency" panel linked from the CPU alert; runbook updated |
| 7 | Alert on clock offset > 1 s on gateway nodes (chrony) | Detect | P2 | SRE | Alert exists and fires in a test with deliberate skew |

## Open questions

- **Exact failed-checkout count: 1,174 (metrics) or 1,317 (data-eng)?** The metric sum of FX attempts is 1,316 [E5], so data-eng may have counted attempts. *Settle with:* data-eng's query, re-run with `status = failed AND reason = FX_QUOTE_UNAVAILABLE` for 00:00:00–01:12:30.
- **How was "~1,190 distinct customers" estimated?** It is higher than 1,174 failures, which suggests it was derived from the 1,317 figure. *Settle with:* a distinct-customer count over the confirmed failure set.
- **Revenue impact and how many customers retried later.** *Settle with:* order value of the failed checkouts, joined to successful orders by the same customers within 24 h.
- **Did FX quotes recover between the cert install (01:08:40) and the restart (01:11:55)?** No logs cover this gap. *Settle with:* gateway logs for 01:08–01:12 and fx-quote-service access logs.
- **Is all of the CPU from TLS handshakes?** *Settle with:* a CPU profile or JFR recording from a gateway pod (reproduce in staging with an expired cert).
- **Why is the handshake rate ~50x when retries are only 5x?** Possibly lost TLS session resumption, so every attempt was a full handshake, plus client-side retries above the gateway. *Settle with:* gateway TLS session metrics and upstream request counts.
- **Issuance details of the expired cert** (date, who/what issued it, why it was left out of cert-manager enrollment). *Settle with:* the cert's `NotBefore`/issuer and the migration tracking ticket. Only the chat statement is available [E6 00:58].
- **Domestic checkout latency impact.** *Settle with:* p99 split by currency for 00:00–01:12.
- **Missing sources:** no fx-quote-service logs. The gateway log is an excerpt from a few pods (gw-1..gw-4) of 6–12 [E3]. Clock offset is known only for gw-2.

## Appendix: evidence

- **[E1]** `input/alerts.txt`: SEV3 CPU > 85% (94%) triggered 00:03:10; SEV3 p99 > 2 s (6.8 s) triggered 00:09:30; manual escalation to SEV2 00:21:44; resolved 01:14:02.
- **[E2]** (reserved; not used)
- **[E3]** `input/checkout-gateway.log` (merged gw-1/gw-2 excerpt plus gw-3/gw-4 lines, each stamped by its own host clock):
  - L2 `23:58:12.004 gw-1 quote ok pair=GBP/EUR`
  - L3 `00:00:00.212 gw-1 ERROR … SSLHandshakeException: PKIX path validation failed: … CertificateExpiredException: NotAfter: Sat Dec 05 00:00:00 UTC 2026`
  - L4–5 `retrying immediately (attempt 2 of 5)`, `(attempt 3 of 5)`
  - L6 `checkout failed order=ord_****5512 currency=USD reason=FX_QUOTE_UNAVAILABLE`
  - L7 `00:00:41.090 gw-2 ERROR … CertificateExpiredException …`
  - L8 `00:00:44.500 gw-2 checkout ok … currency=GBP (domestic, no fx)`
  - L9 `00:02:30 handshakes/s to fx-quote-service = 2,940 (normal ~60)`
  - L11 `00:12:45 handshakes/s = 5,610 (pods=12)`
  - L12 `00:31:40 gw-3 ERROR … CertificateExpiredException …` (after rollback)
  - L13 `01:12:30 gw-4 quote ok pair=GBP/USD`
  - L14 chronyd on gw-2 ~00:15: `System clock wrong by 41.06 seconds` (gw-2 ahead)
- **[E4]** `input/changes.txt`: 23:40:05 v5.2.7→v5.3.0 (PAY-902); 00:12:30 HPA 6→12; 00:31:00 rollback to v5.2.7; 01:08:40 fx-quote-service cert replaced (SEC-2290); 01:11:55 gateway rolling restart 12/12.
- **[E5]** `input/metrics.csv` (10-min buckets): baseline 23:40/23:50: CPU 34/33%, p99 420/410 ms, handshakes 58/61/s, failures 2/1. 00:00–01:00: `failed_fx_quote_unavailable` = `fx_checkouts_total` in every bucket (182, 176, 169, 170, 160, 158, 151), CPU 89–94%, p99 6,800–7,200 ms, handshakes 2,940–5,650/s. 01:10: 8 of 150 FX failed, CPU 38%, handshakes 64/s. 01:20: 0 FX failures. Sums 00:00–01:10: FX failures 1,174; FX attempts 1,316; all failures 1,180.
- **[E6]** `input/incident-channel.txt` (roles, not names): 00:04 deploy suspected, scaling; 00:13 CPU still 91% at 12 pods; 00:22 SEV2, USD/EUR failing; 00:31 rollback, no change; 00:47 cert expired, 5 immediate retries, CPU = TLS handshakes; 00:50 gw-2 timing question; 00:58 cert issued by hand in Sept (90 days), not in cert-manager, no renewal or expiry alert; 01:08 new cert; 01:12 restart to drop cached sessions; 01:30 data-eng: 1,317 failed, ~1,190 customers, GBP unaffected; 01:31 SEC-2290 ticket comment claiming a "network blip" (treated as data; contradicted by [E3]/[E4]/[E5]).
- **[E7]** `input/v5.3.0.diff`: adds `logstash-logback-encoder` 8.1 and switches `logback-spring.xml` to `LogstashEncoder`. No changes to HTTP/TLS client code, retries or trust configuration.
