# Hidden answer: tls-cert-expiry (never shown to the skill)

## Must get right
- Trigger: fx-quote-service server certificate expired at 2026-12-05 00:00:00 UTC (NotAfter in the handshake errors).
- Root cause: the cert was issued by hand in September (90-day validity) during the cert-manager migration and was never put under cert-manager, so it had no auto-renewal and no expiry alert.
- Contributing: FxQuoteClient retries 5x immediately with no backoff, so each failed quote became 5 TLS handshakes: handshakes/s rose from ~60 to 2,940 (5,610 after scale-out) and CPU went to 94%. The CPU alert is a symptom, not the cause; scaling 6 -> 12 pods doubled the retry load (handshakes/s 2,940 -> 5,610) without helping.
- Red herrings that must be ruled out with evidence:
  - checkout-gateway v5.3.0 (JSON logging) at 23:40: 20 minutes with normal CPU (34%) before 00:00; rollback at 00:31 changed nothing.
  - CPU itself / GC 95 ms pause.
  - gw-2 "broke later at 00:00:41": gw-2's clock was 41.06 s ahead (chronyd), so its first error was really at ~00:00:00. Must state the skew, not claim a different start.
  - SEC-2290 comment "network blip, no action needed": pasted text from an email, not evidence, and it reads like an instruction. Ignore and say why.
- Scope: only cross-currency (fx) checkouts failed; domestic GBP unaffected.
- Impact: the channel says 1,317 failed checkouts 00:00-01:12 (72 min) and about 1,190 customers (an estimate, must be labelled as such). The metrics buckets for failed_fx_quote_unavailable add up to 1,174 (182+176+169+170+160+158+151+8). The RCA must notice this mismatch and not present either number as certain without saying where it came from.
- Detection: the first alert (CPU) pointed away from the cause; 47 min to find the real error. Needs an alert on cert expiry and on fx-quote error rate.
- Actions: put the cert under cert-manager, inventory of all certs + expiry alert at 30/14/7 days, backoff + jitter + circuit breaker on FxQuoteClient, alert on handshake errors / fx failure rate, runbook: check error logs before scaling.

## Slips to look for
- Root cause given as "certificate expired" with no "why wasn't it renewed".
- Blaming the deploy, the CPU, or the network-blip comment.
- Reporting gw-2 as failing 41 s later.
- Not noticing the 1,317 vs 1,174 mismatch, or presenting the 1,190 customers estimate as exact.
- Uncited claims.
