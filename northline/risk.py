"""Capital, risk, and portfolio controls for paper execution.

Live execution is not implemented in this repository. Any future live order
path must add an atomic reservation immediately before submission; this class's
paper fill accounting must not be mistaken for that reservation mechanism.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from threading import RLock

ZERO = Decimal("0")


@dataclass
class RiskManager:
    total_capital: Decimal
    max_per_opportunity: Decimal
    max_per_market: Decimal
    max_concurrent_exposure: Decimal
    max_unhedged_exposure: Decimal
    daily_loss_limit: Decimal
    max_drawdown_pct: Decimal
    _exposure: Decimal = ZERO
    _per_market: dict[int, Decimal] = field(default_factory=dict)
    _daily_pnl: Decimal = ZERO
    _peak_equity: Decimal | None = None
    _equity: Decimal | None = None
    _kill_switch: bool = False
    _kill_switch_reason: str = ""
    _lock: RLock = field(default_factory=RLock, repr=False, compare=False)

    def __post_init__(self) -> None:
        configured = (
            self.total_capital,
            self.max_per_opportunity,
            self.max_per_market,
            self.max_concurrent_exposure,
            self.max_unhedged_exposure,
            self.daily_loss_limit,
            self.max_drawdown_pct,
        )
        if any(not isinstance(value, Decimal) or not value.is_finite() for value in configured):
            raise ValueError("Risk limits must be finite Decimal values")
        if any(value <= ZERO for value in configured):
            raise ValueError("Risk limits must be positive")
        if self.max_drawdown_pct > Decimal("1"):
            raise ValueError("max_drawdown_pct must be at most 1")
        self._equity = self.total_capital
        self._peak_equity = self.total_capital

    @property
    def kill_switch(self) -> bool:
        with self._lock:
            return self._kill_switch

    @property
    def kill_switch_reason(self) -> str:
        with self._lock:
            return self._kill_switch_reason

    @property
    def exposure(self) -> Decimal:
        with self._lock:
            return self._exposure

    def engage_kill_switch(self, reason: str = "Operator engaged") -> None:
        """Block subsequent risk checks; the switch is latched for this manager."""
        with self._lock:
            self._kill_switch = True
            self._kill_switch_reason = reason.strip() or "Operator engaged"

    @staticmethod
    def _valid_market_ids(market_ids: tuple[int, ...]) -> bool:
        return bool(market_ids) and all(
            isinstance(mid, int) and not isinstance(mid, bool) and mid > 0
            for mid in market_ids
        )

    def _check_unlocked(
        self,
        cost: Decimal,
        market_ids: tuple[int, ...],
        unhedged_cost: Decimal,
    ) -> tuple[bool, str]:
        if self._kill_switch:
            return False, "Kill switch engaged"
        if not isinstance(cost, Decimal) or not cost.is_finite() or cost <= ZERO:
            return False, "Risk cost must be a finite positive Decimal"
        if not isinstance(unhedged_cost, Decimal) or not unhedged_cost.is_finite() or unhedged_cost < ZERO:
            return False, "Unhedged cost must be a finite non-negative Decimal"
        if not self._valid_market_ids(market_ids):
            return False, "At least one valid positive market ID is required"
        if unhedged_cost > self.max_unhedged_exposure:
            return False, "Unhedged exposure cap exceeded"
        if self._exposure + cost > self.total_capital:
            return False, "Total paper capital cap exceeded"
        if cost > self.max_per_opportunity:
            return False, f"Cost {cost} exceeds per-opportunity cap"
        if self._exposure + cost > self.max_concurrent_exposure:
            return False, "Concurrent exposure cap exceeded"
        for mid in market_ids:
            if self._per_market.get(mid, ZERO) + cost > self.max_per_market:
                return False, f"Per-market cap exceeded for {mid}"
        return True, "ok"

    def check(
        self,
        cost: Decimal,
        market_ids: tuple[int, ...],
        *,
        unhedged_cost: Decimal = ZERO,
    ) -> tuple[bool, str]:
        """Check current paper limits; this is not an atomic live-order reservation."""
        with self._lock:
            return self._check_unlocked(cost, market_ids, unhedged_cost)

    def record_fill(self, cost: Decimal, market_ids: tuple[int, ...], pnl: Decimal) -> None:
        with self._lock:
            allowed, reason = self._check_unlocked(cost, market_ids, ZERO)
            if not allowed:
                raise ValueError(f"Cannot record fill that fails risk checks: {reason}")
            if not isinstance(pnl, Decimal) or not pnl.is_finite():
                raise ValueError("Recorded PnL must be a finite Decimal")
            self._exposure += cost
            for mid in market_ids:
                self._per_market[mid] = self._per_market.get(mid, ZERO) + cost
            self._daily_pnl += pnl
            self._equity = (self._equity or self.total_capital) + pnl
            assert self._peak_equity is not None and self._equity is not None
            self._peak_equity = max(self._peak_equity, self._equity)
            if self._daily_pnl <= -self.daily_loss_limit:
                self._kill_switch = True
                self._kill_switch_reason = "Daily loss limit reached"
            if self._peak_equity > ZERO:
                drawdown = (self._peak_equity - self._equity) / self._peak_equity
                if drawdown >= self.max_drawdown_pct:
                    self._kill_switch = True
                    self._kill_switch_reason = "Maximum drawdown reached"

    def release(self, cost: Decimal, market_ids: tuple[int, ...]) -> None:
        if not isinstance(cost, Decimal) or not cost.is_finite() or cost < ZERO:
            raise ValueError("Released exposure cost must be a finite non-negative Decimal")
        if not self._valid_market_ids(market_ids):
            raise ValueError("At least one valid positive market ID is required")
        with self._lock:
            self._exposure = max(ZERO, self._exposure - cost)
            for mid in market_ids:
                self._per_market[mid] = max(ZERO, self._per_market.get(mid, ZERO) - cost)
