// card-auth-api, current main (unchanged since 2026-10-14). Thornbury Credit Union (fictional).
@Service
@RequiredArgsConstructor
public class AuthorizationService {

    private final CardRepository cards;
    private final LimitRepository limits;
    private final StatementClient statements;   // HTTP client to DocVault
    private final AuthRepository auths;

    @Transactional            // one DB connection held from here until the method returns
    public AuthDecision authorize(AuthRequest req) {
        Card card = cards.findByToken(req.cardToken()).orElseThrow();
        Limit limit = limits.lockForUpdate(card.accountId());          // SELECT ... FOR UPDATE
        // INS-12: show "you've spent X this month" in the app push; best effort
        SpendSummary summary = statements.monthlySummary(card.accountId()); // blocking HTTP call
        AuthDecision decision = limit.allows(req.amount())
                ? AuthDecision.approve(summary)
                : AuthDecision.decline("LIMIT");
        auths.save(decision.toRecord(req));
        return decision;
    }
}
