# Existing hardening review design

## Intent
Finish the currently uncommitted Northline hardening work without expanding product scope. The goal is to preserve the app's read-only/paper-only boundary and validate that the current changes behave safely across discovery, market-data freshness, strategy eligibility, sizing, and session paper-risk handling.

## Approaches
1. **Review and close the existing patch (chosen):** inspect the in-progress diff against surrounding code and tests, add focused regression tests for confirmed gaps, make narrowly scoped fixes, then run the repository-mandated verification commands. This preserves the user's existing work and avoids unrelated scope.
2. Add a new feature on top of the patch: rejected because no new behavior was requested and the current patch already crosses several safety-sensitive boundaries.
3. Revert or broadly refactor the patch: rejected because the user asked to continue the existing development, the working tree contains user-visible progress, and the current tests pass.

## Scope
Review: venue cursor pagination and rate-limit handling; response market-ID and order-book level validation; venue timestamp freshness; scan grouping for related markets; candidate sizing caps; disabled strategies B/D; persistence and reset behavior of session-only dry-run risk; and dashboard wiring. One concrete parser gap is already visible: `parse_orderbook` casts `updateTimestampMs` with `int(...)`, which silently accepts booleans and truncates fractional values instead of rejecting malformed venue timestamps. Add focused tests and reject invalid timestamp representations; retain zero as the existing missing-timestamp sentinel so the engine can surface it as stale. Review and test the other boundaries without changing them unless a specific defect is confirmed.

## Non-goals and safety constraints
- No live order placement, signing, cancellation, or fund movement.
- No venue, asset-policy, profitability-floor, or risk-limit expansion.
- No wholesale refactor and no unrelated UI feature.
- Keep Decimal arithmetic for financial calculations and fail closed on invalid/stale market data.
- Preserve all pre-existing worktree changes; do not commit or revert user changes.

## Verification
Run targeted regression tests for any fixes, then the full pytest suite, `python -m northline run-sim --in-memory`, ledger initialization/verification in a temporary location, dependency consistency, compilation, and `git diff --check`. Report exact command results and any environment limitations. No live API access or trading writes are part of this work.
