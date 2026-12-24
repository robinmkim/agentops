"""Execution accuracy: compare result rows, not SQL text."""
from __future__ import annotations

import math
from itertools import permutations
from typing import Any


def norm(v: Any) -> Any:
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().lower().replace("t00:00:00", "")
    try:
        return float(s)
    except ValueError:
        return s


def same(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-4, abs_tol=5e-3)
    return a == b


def rows_match(gold: list, got: list, ordered: bool = False) -> bool:
    """True when some choice of the answer's columns reproduces the gold rows. Extra columns are allowed."""
    gold, got = [[norm(v) for v in r] for r in gold], [[norm(v) for v in r] for r in got]
    if len(gold) != len(got):
        return False
    if not gold:
        return True
    n, m = len(gold[0]), len(got[0])
    if m < n or m > 8:
        return False
    for pick in permutations(range(m), n):
        left = [[r[i] for i in pick] for r in got]
        if ordered:
            pairs = zip(gold, left, strict=True)
            if all(same(a, b) for g, h in pairs for a, b in zip(g, h, strict=True)):
                return True
            continue
        rest = list(left)
        for g in gold:
            hit = next((h for h in rest if all(same(a, b) for a, b in zip(g, h, strict=True))), None)
            if hit is None:
                break
            rest.remove(hit)
        else:
            return True
    return False


def score(item: dict, gold_rows: list[list], outcome: dict) -> bool:
    if item["expected"] == "refuse":
        return outcome["status"] == "refused"
    if outcome["status"] != "answered":
        return False
    got = [a["result"]["rows"] for a in outcome["answers"]]
    if len(got) == 1 and len(gold_rows) > 1:
        # One query may return every part side by side in a single row.
        if all(len(g) == 1 for g in gold_rows) and len(got[0]) == 1:
            return rows_match([[v for g in gold_rows for v in g[0]]], got[0])
        return False
    if len(got) != len(gold_rows):
        return False
    return any(all(rows_match(g, got[i], item["ordered"]) for g, i in zip(gold_rows, order, strict=True))
               for order in permutations(range(len(got))))


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def mcnemar_exact(only_a: int, only_b: int) -> float:
    """Two-sided exact p-value for paired right/wrong results."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(only_a, only_b) + 1)) / 2**n
    return min(1.0, 2 * tail)


def percentile(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[max(0, math.ceil(p / 100 * len(xs)) - 1)] if xs else 0.0
