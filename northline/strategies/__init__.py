"""Two-phase strategies A–E (paper-only, depth-aware)."""

from northline.strategies.a_implication import scan as scan_a
from northline.strategies.b_rebalancing import scan as scan_b
from northline.strategies.c_complement import scan as scan_c
from northline.strategies.d_monotonic import scan as scan_d
from northline.strategies.e_integrity import scan as scan_e

STRATEGIES = {
    "A": scan_a,
    "B": scan_b,
    "C": scan_c,
    "D": scan_d,
    "E": scan_e,
}

__all__ = ["STRATEGIES", "scan_a", "scan_b", "scan_c", "scan_d", "scan_e"]
