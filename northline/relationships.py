"""Title-free canonical relationship prover.

Compares structured oracle/feed/aggregation/tie-break/void/window/threshold
fields only. Free-text titles are ignored. AI proposals are quarantined
and can never approve arbitrage or set settlement_confidence = 1.0.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from northline.canonical import CanonicalMarket

ONE = Decimal("1")
ZERO = Decimal("0")


@dataclass(frozen=True)
class RelationshipProof:
    market_a: int
    market_b: int
    kind: str  # "identical" | "complement" | "none"
    proven: bool
    settlement_confidence: Decimal
    reason: str


@dataclass(frozen=True)
class AIProposal:
    """Quarantined AI proposal — never executable, never approving."""

    proposal_id: str
    market_a: int
    market_b: int
    claimed_kind: str
    status: str = "quarantined"


def _complete_settlement_fields(market: CanonicalMarket) -> bool:
    required_text = (
        market.underlying,
        market.resolution_source,
        market.tie_break_rule,
        market.void_policy,
        market.observation_mode,
        market.window_start,
        market.window_end,
    )
    return (
        all(isinstance(value, str) and value.strip() for value in required_text)
        and isinstance(market.threshold, Decimal)
        and market.threshold.is_finite()
    )


def prove_relationship(a: CanonicalMarket, b: CanonicalMarket) -> RelationshipProof:
    """Prove whether two markets share settlement semantics.

    Proven only when all required structured fields are present and match
    exactly. Titles are deliberately not compared.
    """
    if not _complete_settlement_fields(a) or not _complete_settlement_fields(b):
        return RelationshipProof(
            market_a=a.market_id,
            market_b=b.market_id,
            kind="none",
            proven=False,
            settlement_confidence=ZERO,
            reason="Required structured settlement fields are incomplete",
        )
    if a.canonical_key() == b.canonical_key():
        return RelationshipProof(
            market_a=a.market_id,
            market_b=b.market_id,
            kind="identical",
            proven=True,
            settlement_confidence=ONE,
            reason="All structured canonical fields match",
        )
    return RelationshipProof(
        market_a=a.market_id,
        market_b=b.market_id,
        kind="none",
        proven=False,
        settlement_confidence=ZERO,
        reason="Structured canonical fields differ; titles ignored",
    )


def prove_complement_pair(a: CanonicalMarket, b: CanonicalMarket) -> RelationshipProof:
    """Prove opposite polarity contracts from complete structured fields.

    Same settlement metadata alone proves identity, not complementarity.
    Complement proof requires explicit opposite polarity values; titles
    and inferred UP/DOWN wording are never considered.
    """
    if not _complete_settlement_fields(a) or not _complete_settlement_fields(b):
        return RelationshipProof(a.market_id, b.market_id, "none", False, ZERO, "Required structured settlement fields are incomplete")
    polarity_pairs = {("above", "below"), ("below", "above"), ("up", "down"), ("down", "up"), ("over", "under"), ("under", "over")}
    if (a.resolution_polarity, b.resolution_polarity) not in polarity_pairs:
        return RelationshipProof(a.market_id, b.market_id, "none", False, ZERO, "Explicit opposite resolution polarity is required")
    key_a = a.canonical_key()[:-1]
    key_b = b.canonical_key()[:-1]
    if key_a != key_b:
        return RelationshipProof(a.market_id, b.market_id, "none", False, ZERO, "Structured settlement fields differ")
    return RelationshipProof(
        market_a=a.market_id,
        market_b=b.market_id,
        kind="complement",
        proven=True,
        settlement_confidence=ONE,
        reason="Complete structured settlement fields match with explicit opposite polarity",
    )


def submit_ai_proposal(
    proposal_id: str,
    market_a: int,
    market_b: int,
    claimed_kind: str,
) -> AIProposal:
    """Quarantine an AI proposal. It can never approve arbitrage."""
    return AIProposal(
        proposal_id=proposal_id,
        market_a=market_a,
        market_b=market_b,
        claimed_kind=claimed_kind,
        status="quarantined",
    )


def ai_proposal_can_approve(proposal: AIProposal) -> bool:
    """AI proposals can never approve arbitrage (always False)."""
    return False
