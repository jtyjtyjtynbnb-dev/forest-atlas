from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class EvaluationReport:
    precision: float
    recall: float
    f1: float
    support: int
    true_positive: int
    false_positive: int
    false_negative: int
    per_knowledge: dict[str, dict] = field(default_factory=dict)


def _scores(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return round(precision, 4), round(recall, 4), round(f1, 4)


def evaluate(predicted: Iterable[tuple[str, str]], gold: Iterable[tuple[str, str]]) -> EvaluationReport:
    """Micro-averaged set P/R/F1 over (node, knowledge) pairs, plus a per-knowledge breakdown.

    Duplicates are ignored. ``support`` is the number of gold pairs; per-knowledge entries exist for
    every knowledge id seen in either side, with ``fp``/``fn`` so false positives stay visible.
    """
    predicted_set = {(str(node), str(knowledge)) for node, knowledge in predicted}
    gold_set = {(str(node), str(knowledge)) for node, knowledge in gold}
    tp_pairs = predicted_set & gold_set
    tp, fp, fn = len(tp_pairs), len(predicted_set - gold_set), len(gold_set - predicted_set)
    precision, recall, f1 = _scores(tp, fp, fn)
    per_knowledge: dict[str, dict] = {}
    for knowledge in sorted({knowledge for _, knowledge in predicted_set | gold_set}):
        k_tp = sum(1 for _, k in tp_pairs if k == knowledge)
        k_pred = sum(1 for _, k in predicted_set if k == knowledge)
        k_gold = sum(1 for _, k in gold_set if k == knowledge)
        k_precision, k_recall, k_f1 = _scores(k_tp, k_pred - k_tp, k_gold - k_tp)
        per_knowledge[knowledge] = {"precision": k_precision, "recall": k_recall, "f1": k_f1, "support": k_gold,
                                    "tp": k_tp, "fp": k_pred - k_tp, "fn": k_gold - k_tp}
    return EvaluationReport(precision, recall, f1, len(gold_set), tp, fp, fn, per_knowledge)
