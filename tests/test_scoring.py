import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "eval"))
from scoring import mcnemar_exact, percentile, rows_match, score, wilson  # noqa: E402


def item(**kw):
    return {"expected": "answer", "ordered": False, **kw}


def answered(*rows):
    return {"status": "answered", "answers": [{"result": {"rows": r}} for r in rows]}


def test_extra_columns_and_row_order_are_accepted():
    assert rows_match([["a"], ["b"]], [["B", 2], ["A", 1]])
    assert not rows_match([["a"], ["b"]], [["b"], ["a"]], ordered=True)


def test_missing_rows_columns_or_values_are_not():
    assert not rows_match([["a"], ["b"]], [["a"]])
    assert not rows_match([["a", 1]], [["a"]])
    assert not rows_match([[1.0]], [[1.1]])
    assert not rows_match([["a"], ["a"]], [["a"], ["b"]])


def test_numbers_have_a_small_tolerance():
    assert rows_match([[82.1700001]], [[82.17]])


def test_two_part_answers_need_both_parts():
    gold = [[[1]], [["x"]]]
    assert score(item(), gold, answered([["x"]], [[1]]))
    assert score(item(), gold, answered([[1, "x"]]))
    assert not score(item(), gold, answered([[1]]))


def test_refusals():
    assert score(item(expected="refuse"), [], {"status": "refused", "answers": []})
    assert not score(item(expected="refuse"), [], answered([[1]]))
    assert not score(item(expected="refuse"), [], {"status": "failed", "answers": []})


def test_statistics():
    lo, hi = wilson(50, 100)
    assert (round(lo, 3), round(hi, 3)) == (0.404, 0.596)
    assert mcnemar_exact(0, 5) == 0.0625
    assert mcnemar_exact(3, 3) == 1.0
    assert percentile([1, 2, 3, 4], 50) == 2
