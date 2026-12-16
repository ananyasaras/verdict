"""Token-by-token output comparison.

Tokens are separated by ASCII whitespace only (space, \\t, \\n, \\r, \\v, \\f), so CRLF, trailing whitespace,
blank lines and different line breaking never matter. Exact mode compares bytes. Float mode compares
tokens that BOTH look like plain decimal numbers with an absolute/relative tolerance; everything else
(including nan/inf spellings) must match byte for byte.
"""
import re
from typing import Optional, Tuple

_NUM = re.compile(rb"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")


def _num(tok: bytes) -> Optional[float]:
    if not _NUM.match(tok):
        return None
    try:
        return float(tok)
    except (ValueError, OverflowError):
        return None


def _tok_equal(e: bytes, a: bytes, tol: Optional[Tuple[float, float]]) -> bool:
    if e == a:
        return True
    if tol is None:
        return False
    fe, fa = _num(e), _num(a)
    if fe is None or fa is None:
        return False
    if fe in (float("inf"), float("-inf")) or fa in (float("inf"), float("-inf")):
        return False  # overflowed literals are only equal if byte-identical (checked above)
    if fe == fa:  # also makes -0.0 == 0.0
        return True
    abs_tol, rel_tol = tol
    diff = abs(fe - fa)
    if diff != diff:  # nan (inf - inf)
        return False
    return diff <= max(abs_tol, rel_tol * max(abs(fe), abs(fa)))


def compare(expected: bytes, actual: bytes, tol: Optional[Tuple[float, float]] = None) -> bool:
    """tol = (abs_tol, rel_tol) enables float mode; None = exact tokens."""
    te, ta = expected.split(), actual.split()  # bytes.split() == ASCII whitespace only
    if len(te) != len(ta):
        return False
    return all(_tok_equal(e, a, tol) for e, a in zip(te, ta))
