from __future__ import annotations

import pytest

from forest_atlas.domain.evaluation import evaluate


def test_micro_scores_and_counts():
    predicted = [("a", "k1"), ("a", "k2"), ("b", "k1"), ("b", "k1")]
    gold = [("a", "k1"), ("b", "k1"), ("c", "k2")]
    report = evaluate(predicted, gold)
    assert (report.true_positive, report.false_positive, report.false_negative, report.support) == (2, 1, 1, 3)
    assert report.precision == pytest.approx(2 / 3, abs=1e-4)
    assert report.recall == pytest.approx(2 / 3, abs=1e-4)
    assert report.f1 == pytest.approx(2 / 3, abs=1e-4)


def test_per_knowledge_breakdown():
    report = evaluate([("a", "k1"), ("a", "k2"), ("b", "k1")], [("a", "k1"), ("b", "k1"), ("c", "k2")])
    assert report.per_knowledge["k1"] == {"precision": 1.0, "recall": 1.0, "f1": 1.0, "support": 2,
                                          "tp": 2, "fp": 0, "fn": 0}
    k2 = report.per_knowledge["k2"]
    assert (k2["precision"], k2["recall"], k2["f1"], k2["support"], k2["fp"], k2["fn"]) == (0.0, 0.0, 0.0, 1, 1, 1)


def test_knowledge_only_in_predictions_is_reported():
    report = evaluate([("a", "extra")], [("a", "k")])
    assert report.per_knowledge["extra"]["support"] == 0 and report.per_knowledge["extra"]["fp"] == 1


@pytest.mark.parametrize("predicted,gold", [([], []), ([("a", "k")], []), ([], [("a", "k")])])
def test_empty_inputs_do_not_divide_by_zero(predicted, gold):
    report = evaluate(predicted, gold)
    assert (report.precision, report.recall, report.f1) == (0.0, 0.0, 0.0)
    assert report.support == len(gold)


def test_perfect_prediction():
    pairs = [("a", "k"), ("b", "k")]
    report = evaluate(iter(pairs), iter(pairs))
    assert (report.precision, report.recall, report.f1) == (1.0, 1.0, 1.0)
