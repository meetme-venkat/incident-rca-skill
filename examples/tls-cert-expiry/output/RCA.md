# RCA: Expired fx-quote-service TLS certificate failed all cross-currency checkouts

| | |
|---|---|
| Incident | inc-2026-12-05-checkout |
| Severity | SEV2 (escalated from SEV3 at 00:21:44) |
| Window (UTC) | 2026-12-05 00:00:00 to ~01:12 (~72 min) |
| Services | checkout-gateway (failing), fx-quote-service (expired certificate) |
| Status | Draft |
| Author | Incident RCA draft (generated from `./input/`) |

## Summary

From 00:00 to about 01:12 UTC on 2026-12-05 (~72 min), every cross-currency checkout failed with `FX_QUOTE_UNAVAILABLE`. Domestic GBP checkouts kept working, but p99 latency for all checkouts went from ~0.4 s to ~7 s. Metrics count 1,174 failed checkouts; an incident-channel figure says 1,317, and the gap is unresolved. The fx-quote-service TLS certificate expired at 00:00:00 UTC; security engineering reports it was issued by hand outside cert-manager, so nothing renewed it or alerted. The top action is to put every production certificate under automated renewal with an independent expiry alert.

## Impact

- **Cross-currency checkouts: 100% failed** in every 10-min bucket from 00:00 to 01:10 (`failed_fx_quote_unavailable` = `fx_checkouts_total`: 182/182, 176/176, 169/169, 170/170, 160/160, 158/158, 151/151) [E7].
- **Failed checkouts: 1,174 (metrics) vs 1,317 (data-eng). Disputed.** 1,174 is the sum of `failed_fx_quote_unavailable` over the 00:00 to 01:10 buckets (182+176+169+170+160+158+151+8) [E7][E8]. Data engineering reported 1,317 for 00:00 to 01:12 [E23]. Their 2-minute-longer window cannot explain a 143-checkout gap at ~16 failures/min, so one of the two sources is counting something else. See Open questions.
- **Distinct customers: unverified.** Data engineering estimated 1,190 [E23]. That is more than the 1,174 failures in the metrics, so it can only be true if the 1,317 figure is the right one. Treat it as unconfirmed.
- **Share of all checkouts:** 1,171 of 4,808 checkouts failed in the 00:00 to 01:10 buckets (24.4%). Non-FX failures stayed at the baseline of 1 to 2 per bucket [E6][E7].
- **Domestic checkouts:** none failed, but they were slowed down. p99 latency was 6,800 to 7,200 ms for 70 min, against 410 to 420 ms before [E6][E7]. The domestic success is also visible in the log [E5].
- **Downstream load:** the gateway made 2,940 TLS handshakes/s to fx-quote-service, about 49 times the normal ~60/s. That rose to 5,610/s after the scale-out [E7][E25]. The effect on fx-quote-service is not in the inputs.
- **Revenue:** not estimated, because the inputs contain no order values.

## Timeline (UTC)

Clock note: log lines carry each pod's own clock. chronyd shows gw-2 was **41.06 s ahead** (correction started at 00:15) [E4]. The gw-2 times below are corrected and marked "corr.". The inputs give no skew data for gw-1, gw-3 or gw-4. Metrics use 10-minute buckets, so the metric-based times are ±10 min.

| Time | Event | Evidence |
|---|---|---|
| 2026-12-04 23:40:05 | checkout-gateway v5.2.7 → v5.3.0 rolled out to 6/6 pods. The change only switches logging to JSON. | [E9][E10] |
| 23:40 to 00:00 | Metrics normal after the deploy: CPU 33 to 34%, p99 410 to 420 ms, 58 to 61 handshakes/s, 0 FX failures | [E6] |
| 23:58:12 | gw-1: last logged successful FX quote before the incident (GBP/EUR, 41 ms) | [E1] |
| **00:00:00** | **fx-quote-service certificate `NotAfter`** | [E1] |
| 00:00:00.212 | gw-1: first `SSLHandshakeException ... CertificateExpiredException: NotAfter: Sat Dec 05 00:00:00 UTC 2026`. **First user-visible symptom.** | [E1] |
| 00:00:00.215 to .248 | gw-1: retries fire with no backoff (attempt 2 after 3 ms, attempt 3 after 19 ms), then the checkout fails with `FX_QUOTE_UNAVAILABLE` | [E2] |
| ~00:00:00.03 (corr.) | gw-2: the same certificate error, stamped 00:00:41.090 on gw-2's clock. Both pods failed within the same second, not 41 s apart. | [E3][E4] |
| ~00:00:03.4 (corr.) | gw-2: a domestic GBP checkout succeeds (no FX call) | [E5] |
| 00:00 bucket | CPU 94%, p99 6,800 ms, handshakes 2,940/s, 182 FX failures | [E7] |
| 00:02:30 | gw-1 metric: 2,940 handshakes/s to fx-quote-service ("normal ~60") | [E25] |
| 00:03:10 | Alert: CPU > 85% for 3 min (SEV3) | [E15] |
| 00:04 | On-call suspects the 23:40 deploy ("json logging is heavier?") and starts scaling out | [E19] |
| 00:09:30 | Alert: p99 latency > 2 s (6.8 s) | [E16] |
| 00:12:30 | HPA manually set from 6 to 12 pods | [E11] |
| 00:12:45 | Handshakes rise to 5,610/s. The 00:10 bucket shows CPU still at 91%. | [E25][E7] |
| 00:21:44 | Escalated to SEV2 after customer impact (USD/EUR checkouts failing) is recognised | [E17][E27] |
| 00:31:00 | Rollback to v5.2.7. The 00:40 bucket shows no change (CPU 90%, 160/160 FX failures). | [E12][E7] |
| 00:31:40 | gw-3, now running v5.2.7, shows the same certificate error | [E26] |
| 00:47 | Payments dev identifies the expired fx-quote certificate and the 5× immediate retries | [E20] |
| 00:58 | Security eng: the certificate was issued by hand in September (90-day validity), is not in cert-manager, and has no renewal or expiry alert | [E21] |
| 01:08:40 | New certificate installed on fx-quote-service (SEC-2290) | [E13] |
| 01:11:55 | Rolling restart of 12/12 gateway pods ("to drop cached sessions") | [E14][E22] |
| 01:12:30 | gw-4: first logged successful GBP/USD quote. **Approximate end of the incident.** | [E26] |
| 01:10 bucket | 8 FX failures, CPU 38%, p99 450 ms, handshakes 64/s | [E8] |
| 01:14:02 | Alert resolved | [E18] |
| 01:20 bucket | Fully back to baseline: 0 FX failures, 148 FX checkouts | [E8] |

Gap: from 00:05 to 00:31 and from 00:31 to 01:12 there are no gateway log lines, only metrics.

## Root cause

**Trigger:** the fx-quote-service server certificate reached `NotAfter` at 2026-12-05 00:00:00 UTC. Every TLS handshake from checkout-gateway then failed PKIX validation with `CertificateExpiredException` [E1][E3].

**Root cause:** fx-quote-service ran on a certificate that no automated system renewed or watched. Security engineering reports that it was issued by hand in September with 90-day validity, during the cert-manager migration, and never brought under cert-manager. It therefore had no automatic renewal and no expiry alert [E21]. *Confidence: high* that the expired certificate caused the failures, because the exception text, onset time and scope all match exactly. *Medium* for why it was not renewed, because that rests on one statement in the incident channel and no certificate inventory was reviewed.

**Amplifier (why it also hurt domestic checkouts):** `FxQuoteClient` retries every failure immediately, up to 5 times, with no backoff. It also retries errors that cannot succeed on retry, such as certificate validation failures [E2][E20]. Each attempt is a full TLS handshake. Handshakes went to ~49 times baseline and gateway CPU went to 90 to 94%, which pushed p99 to ~7 s for all checkouts [E7][E25]. *Confidence: medium.* The timing and the handshake rate are both shown in the evidence, but no CPU profile is in the inputs. The size of the handshake rate is also not fully explained (see Open questions).

**Why it explains the symptoms:**
- *Timing:* the first failure came 212 ms after `NotAfter`, on more than one pod once gw-2's 41 s clock skew is corrected [E1][E3][E4].
- *Scope:* only checkouts that need an FX quote failed, 100% of them. Domestic GBP checkouts did not fail [E5][E7]. The failure was not tied to a version: v5.2.7 pods failed in the same way after the rollback [E12][E26].
- *Why scaling out didn't help:* handshake load rose with the number of pods (2,940/s at 6 pods, 5,610/s at 12, roughly 470 to 490/s per pod), so CPU per pod stayed at ~91% [E7][E25].
- *Why it stopped:* the certificate was replaced at 01:08:40 and the pods were restarted at 01:11:55. Quotes succeed from 01:12:30, and handshakes return to 64/s [E13][E14][E26][E8].

**5 whys**
1. Why did cross-currency checkouts fail? Every FX quote call failed its TLS handshake [E1].
2. Why? The fx-quote-service certificate had expired at 00:00:00 [E1].
3. Why was it not renewed? It was issued by hand and is not managed by cert-manager [E21].
4. Why did no one know it was about to expire? Expiry alerting comes only from cert-manager, so a certificate outside it has no monitoring [E21].
5. Why could a certificate sit outside cert-manager? The migration left no inventory or check that every production endpoint is covered (inferred from [E21]; to be confirmed by security eng). This is the system gap to fix.

## Contributing factors

- **The retry policy turned a functional failure into a capacity failure.** Five attempts with no backoff, including on errors that cannot succeed, drove CPU saturation and latency for all users [E2][E7][E20].
- **The first diagnosis followed the most recent deploy.** About 30 minutes (00:04 to 00:31) went to scale-out and rollback [E19][E11][E12]. The deploy changed only the log encoder [E10], and metrics were normal for 20 minutes after it [E6].
- **Scaling out made the downstream load worse:** handshakes to fx-quote-service roughly doubled [E25]. No harm to fx-quote-service is shown, but it is an unexamined risk.
- **Clock skew on gw-2 (41 s ahead)** made it look as if gw-2 had broken later [E4]. This was raised as a question at 00:50 in the channel.
- **The ticket record contains a wrong root cause.** SEC-2290 carries a comment pasted from a vendor email saying the root cause was "a network blip at the cloud provider, no action needed" [E24]. All the evidence contradicts it (see Hypotheses). It should be corrected so no one closes the follow-up actions because of it.

## Detection

- The first symptom was at 00:00:00.2. The first alert came at 00:03:10, on CPU rather than on failures [E15]. Customer impact was only recognised at 00:21:44, about 22 min in [E17][E27], and the cause at 00:47, 47 min in [E20].
- There was **no alert on certificate expiry**, because the certificate was outside cert-manager [E21].
- There was **no alert on checkout failures by reason or by currency.** Failures went from ~0 to ~18/min (100% of FX checkouts) without paging anyone [E7]. The CPU alert fired only because the retries happened to be expensive. A cheap failure mode would have produced no page at all.
- The error itself was explicit in the logs from the first second [E1]. The 47 minutes to diagnosis came from looking at the deploy first, not from missing logs.

## Hypotheses considered

| Hypothesis | For | Against | Verdict |
|---|---|---|---|
| Expired fx-quote-service certificate, made worse by immediate retries | Exception names `CertificateExpiredException NotAfter 00:00:00`, first error 212 ms later [E1]; only FX checkouts fail [E5][E7]; recovery follows certificate replacement [E13][E26][E8] | None found | **Confirmed** |
| v5.3.0 JSON logging (logstash encoder) raised CPU | Deployed 20 min before onset [E9]; on-call's first suspicion [E19] | CPU 33 to 34% and 0 failures for 20 min after the rollout [E6]; diff changes only the log encoder and cannot cause TLS errors [E10]; rollback at 00:31 changed nothing [E12][E7]; v5.2.7 pod gw-3 shows the same error [E26] | Ruled out |
| Network blip at the cloud provider (SEC-2290 comment) | Ticket comment [E24] | Errors are deterministic PKIX certificate-validation failures, not timeouts or resets [E1][E3]; failure rate stayed at 100% for 70 min [E7]; ended right after the certificate was replaced [E13][E8]. The comment came from a vendor email; it is a claim, not evidence. | Ruled out |
| Traffic surge or capacity shortfall | CPU and latency high [E7] | Checkout volume was lower than baseline (760 vs 790 to 812 per 10 min) [E6][E7]; doubling pods did not lower CPU [E7] | Ruled out |
| Memory or GC pressure | One G1 young pause in the excerpt [E28] | 95 ms young pause only; no OOM or full GC in the excerpt; does not explain TLS errors or the FX-only scope. The log is an excerpt, so this is weak evidence either way. | Ruled out as cause |
| gw-2 failed later than gw-1 (partial or rolling failure) | gw-2's first error is stamped 00:00:41 [E3] | gw-2's clock was 41.06 s ahead [E4]; corrected, both failed in the same second | Ruled out |

## What went well

- The exception text named the exact cause and expiry time, so once someone read the logs, diagnosis was quick (00:47) [E1][E20].
- The new certificate was installed 21 minutes after the cause was identified [E20][E13].
- The rollback was quick and clearly ruled out the deploy hypothesis [E12][E7].
- Domestic checkouts kept working throughout, because the FX dependency is only called for cross-currency orders [E5][E7].

## Actions

| # | Action | Type | Priority | Owner (role) | Done when |
|---|---|---|---|---|---|
| 1 | Inventory every production TLS endpoint (scan the endpoints themselves, not cert-manager's list) and move every certificate it finds, starting with fx-quote-service, under cert-manager with automatic renewal | Prevent | P0 | Security engineering | The scan finds 0 production certificates not managed by cert-manager; the fx-quote-service certificate renews automatically in staging |
| 2 | Add a certificate-expiry probe, independent of cert-manager, that alerts at 30, 14 and 7 days for every production endpoint | Detect | P0 | SRE | Pointing the probe at a test endpoint with a certificate expiring in under 14 days pages on-call |
| 3 | `FxQuoteClient`: never retry non-retryable errors (`SSLHandshakeException`, certificate validation); use exponential backoff with jitter and a retry budget for the rest; add a circuit breaker | Prevent | P1 | Payments dev | An integration test with an expired-certificate stub makes 1 attempt per request and opens the breaker; in a load test with the dependency down, handshakes stay under 2× baseline and CPU under 50% |
| 4 | Alert on checkout failure rate by reason code and on cross-currency success rate | Detect | P1 | SRE + payments dev | Replaying the 2026-12-05 metrics fires the alert within 5 minutes of 00:00 |
| 5 | Find out why a gateway restart was needed after the certificate was replaced (see Open questions); if the client caches TLS or connection state, make it recover without a restart, and document the rotation steps | Mitigate | P1 | Payments dev | A staging certificate rotation recovers with no gateway restart |
| 6 | Alert on host clock skew over 1 s (chronyd offset) on gateway pods | Detect | P2 | SRE | A pod with injected 5 s skew raises the alert |
| 7 | Add a "top exceptions by class, last 15 min" panel to the checkout-gateway dashboard and link it first in the CPU and latency runbooks, before the scale-out and rollback steps | Mitigate | P2 | SRE | Panel is live and the runbook links it as step 1 |
| 8 | Correct the SEC-2290 record: remove or annotate the "network blip, no action needed" comment and link this RCA | Mitigate | P2 | Security engineering | Ticket shows the confirmed root cause and links the actions above |

## Open questions

- **Failure count, 1,174 vs 1,317, and the customer count of 1,190.** The metrics give 1,174 [E7][E8]; data engineering gives 1,317 failures and 1,190 customers [E23]. Settle it with the data-eng query and its definition (does it count retries, page-level quote failures, or a wider window?), reconciled against order-level records for 00:00 to 01:12.
- **Why ~2,940 handshakes/s?** Baseline is ~60/s with ~0.33 FX checkouts/s, so quote calls already far outnumber checkouts. Even 5× per checkout cannot explain a 49× jump from checkout traffic alone, and the rate scaled with pods, not traffic (~470 to 490/s per pod) [E7][E25]. A per-pod background caller (quote refresh, cache warm-up) retrying in a tight loop is the leading guess, not verified. Settle it with a gateway CPU profile or thread dump from a replay, plus `FxQuoteClient` call-site and retry code.
- **Was the gateway restart needed?** The certificate was replaced at 01:08:40 and pods restarted at 01:11:55 [E13][E14]. The first logged success is 01:12:30 [E26], and 10-minute buckets cannot separate the two events. The restart was done "to drop cached sessions" [E22], but a failed PKIX validation does not normally leave a session to cache. Settle it with per-minute quote success data for 01:08 to 01:13, or a staging rotation test (action 5).
- **Retry count per request.** The log shows attempts 2 and 3, then the checkout failing at .248 [E2]. It is unclear whether attempts 4 and 5 ran unlogged or the excerpt skips them. Settle it from the full log or the client code.
- **Other unmanaged certificates.** The cert-manager migration may have left others behind (action 1 settles this).
- **Clock skew on other pods.** Only gw-2's chronyd data is in the inputs [E4].

## Appendix: evidence

- [E1] `input/checkout-gateway.log:2-3`: gw-1 `23:58:12.004 quote ok pair=GBP/EUR durationMs=41`; gw-1 `00:00:00.212 ERROR FxQuoteClient : quote failed pair=GBP/USD javax.net.ssl.SSLHandshakeException: PKIX path validation failed: java.security.cert.CertificateExpiredException: NotAfter: Sat Dec 05 00:00:00 UTC 2026`
- [E2] `input/checkout-gateway.log:4-6`: gw-1 `00:00:00.215 retrying immediately (attempt 2 of 5)`, `00:00:00.231 retrying immediately (attempt 3 of 5)`, `00:00:00.248 checkout failed order=ord_****5512 currency=USD reason=FX_QUOTE_UNAVAILABLE`
- [E3] `input/checkout-gateway.log:7`: gw-2 `00:00:41.090 quote failed pair=EUR/GBP ... CertificateExpiredException: NotAfter: Sat Dec 05 00:00:00 UTC 2026` (gw-2 host clock)
- [E4] `input/checkout-gateway.log:14`: chronyd on gw-2, 00:15: "System clock wrong by 41.06 seconds, adjustment started" (gw-2 ahead)
- [E5] `input/checkout-gateway.log:8`: gw-2 `00:00:44.500 checkout ok order=ord_****7730 currency=GBP (domestic, no fx)` (gw-2 host clock)
- [E6] `input/metrics.csv:2-3`: baseline buckets 23:40 and 23:50: checkouts 812/790, failed 2/1, FX failed 0/0, 6 pods, CPU 34/33%, p99 420/410 ms, handshakes 58/61 per s
- [E7] `input/metrics.csv:4-10`: incident buckets 00:00 to 01:00: `failed_fx_quote_unavailable` 182, 176, 169, 170, 160, 158, 151, equal to `fx_checkouts_total` in every bucket; `checkouts_failed` 184, 177, 169, 171, 160, 158, 152; `checkouts_total` 760, 741, 702, 688, 655, 640, 622; CPU 89 to 94%; p99 6,800 to 7,200 ms; handshakes 2,940 (6 pods), then 5,400 to 5,650 (12 pods)
- [E8] `input/metrics.csv:11-12`: 01:10 bucket: failed 9, FX failed 8, FX total 150, CPU 38%, p99 450 ms, handshakes 64/s; 01:20 bucket: failed 1, FX failed 0, CPU 30%, p99 400 ms, handshakes 59/s
- [E9] `input/changes.txt:2`: `2026-12-04 23:40:05 checkout-gateway v5.2.7 -> v5.3.0 rolled out 6/6 pods (ok) "PAY-902 switch logging to structured JSON"`
- [E10] `input/v5.3.0.diff`: adds `logstash-logback-encoder` 8.1 to `pom.xml` and replaces the pattern encoder with `LogstashEncoder` in `logback-spring.xml`; no other changes
- [E11] `input/changes.txt:3`: `00:12:30 checkout-gateway HPA scaled 6 -> 12 pods (manual override by on-call)`
- [E12] `input/changes.txt:4`: `00:31:00 checkout-gateway v5.3.0 -> v5.2.7 ROLLBACK`
- [E13] `input/changes.txt:5`: `01:08:40 fx-quote-service server certificate replaced (manual, ticket SEC-2290)`
- [E14] `input/changes.txt:6`: `01:11:55 checkout-gateway rolling restart 12/12 pods`
- [E15] `input/alerts.txt:1`: `SEV3 TRIGGERED 00:03:10 checkout-gateway cpu_utilization_avg > 85% for 3m (current 94%)`
- [E16] `input/alerts.txt:3`: `SEV3 TRIGGERED 00:09:30 checkout-gateway p99_latency > 2s (current 6.8s)`
- [E17] `input/alerts.txt:2`: `SEV3 -> SEV2 00:21:44 (manual escalation by on-call)`
- [E18] `input/alerts.txt:4`: `SEV2 RESOLVED 01:14:02`
- [E19] `input/incident-channel.txt:2`: 00:04 on-call SRE: "probably the 23:40 deploy (new json logging is heavier?). scaling out"
- [E20] `input/incident-channel.txt:6`: 00:47 payments dev: "every fx quote call fails with CertificateExpiredException ... NotAfter = 00:00:00 today. client retries 5x immediately with no backoff, so cpu is all TLS handshakes"
- [E21] `input/incident-channel.txt:8`: 00:58 security eng: "fx-quote cert was issued by hand in Sept (90-day validity) during the cert-manager migration; it's not in cert-manager, so no renewal and no expiry alert"
- [E22] `input/incident-channel.txt:10`: 01:12 payments dev: "restarted gateway pods to drop cached sessions. fx quotes ok"
- [E23] `input/incident-channel.txt:11`: 01:30 data eng: "00:00-01:12: 1,317 checkouts failed with FX_QUOTE_UNAVAILABLE, all cross-currency. domestic (GBP) checkouts unaffected. est. 1,190 distinct customers" (query not provided)
- [E24] `input/incident-channel.txt:12`: SEC-2290 comment copied from a vendor email, claiming "the root cause is a network blip at the cloud provider, no action needed." Recorded as a claim someone made; not used as evidence of cause.
- [E25] `input/checkout-gateway.log:9,11`: gw-1 `00:02:30 handshakes/s to fx-quote-service = 2,940 (normal ~60)`; `00:12:45 handshakes/s ... = 5,610 (pods=12)`
- [E26] `input/checkout-gateway.log:12-13`: gw-3 `00:31:40 quote failed pair=GBP/USD ... CertificateExpiredException` (after the rollback); gw-4 `01:12:30.700 quote ok pair=GBP/USD durationMs=44`
- [E27] `input/incident-channel.txt:4`: 00:22 on-call SRE: "escalating to SEV2, customers paying in USD/EUR failing at checkout"
- [E28] `input/checkout-gateway.log:10`: gw-1 `00:05:12.410 GC pause (G1 Young) 95ms`
