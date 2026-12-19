"""Title-free prover tests."""

from decimal import Decimal

from northline.canonical import CanonicalMarket
from northline.relationships import (
    ai_proposal_can_approve,
    prove_complement_pair,
    prove_relationship,
    submit_ai_proposal,
)


def _market(mid: int, title: str) -> CanonicalMarket:
    return CanonicalMarket(
        market_id=mid,
        title=title,
        underlying="BNB",
        resolution_source="bnb-oracle",
        tie_break_rule="none",
        void_policy="void",
        observation_mode="spot",
        window_start="2026-01-01T00:00:00Z",
        window_end="2026-01-01T01:00:00Z",
        threshold=Decimal("600"),
    )


def test_titles_ignored():
    a = _market(1, "BNB Up")
    b = _market(2, "Completely different title")
    proof = prove_relationship(a, b)
    assert proof.proven is True


def test_structured_mismatch_rejected():
    a = _market(1, "Same title")
    b = CanonicalMarket(
        market_id=2, title="Same title", underlying="ETH",
        resolution_source="bnb-oracle", tie_break_rule="none",
        void_policy="void", observation_mode="spot",
        window_start="2026-01-01T00:00:00Z", window_end="2026-01-01T01:00:00Z",
        threshold=Decimal("600"),
    )
    assert prove_relationship(a, b).proven is False


def test_ai_proposal_quarantined():
    proposal = submit_ai_proposal("p1", 1, 2, "identical")
    assert proposal.status == "quarantined"
    assert ai_proposal_can_approve(proposal) is False


def test_missing_structured_fields_do_not_prove_identity():
    a = CanonicalMarket(market_id=1, underlying="BNB")
    b = CanonicalMarket(market_id=2, underlying="BNB")
    assert prove_relationship(a, b).proven is False


def test_complement_requires_explicit_opposite_polarity():
    a = CanonicalMarket(**{**_market(1, "BNB above").__dict__, "resolution_polarity": "above"})
    b = CanonicalMarket(**{**a.__dict__, "market_id": 2, "resolution_polarity": "below"})
    assert prove_complement_pair(a, b).proven is True
    assert prove_complement_pair(_market(3, "same"), _market(4, "same")).proven is False
