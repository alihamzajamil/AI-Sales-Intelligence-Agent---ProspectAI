"""Classification and calibration metrics. Pure functions over (truth, prediction) pairs."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

# 95% two-sided normal quantile, for Wilson score intervals.
_Z = 1.959963984540054


@dataclass(frozen=True)
class Interval:
    low: float
    high: float


@dataclass(frozen=True)
class Confusion:
    tp: int
    fp: int
    tn: int
    fn: int

    @property
    def total(self) -> int:
        return self.tp + self.fp + self.tn + self.fn


def confusion(truth: Sequence[bool], predicted: Sequence[bool]) -> Confusion:
    if len(truth) != len(predicted):
        raise ValueError("truth and predictions must have the same length")
    pairs = list(zip(truth, predicted, strict=True))
    return Confusion(
        tp=sum(t and p for t, p in pairs),
        fp=sum(p and not t for t, p in pairs),
        tn=sum(not t and not p for t, p in pairs),
        fn=sum(t and not p for t, p in pairs),
    )


def ratio(numerator: int, denominator: int) -> float | None:
    """None, not 0, when undefined: "no positive predictions" isn't zero precision."""
    return numerator / denominator if denominator else None


def wilson(successes: int, trials: int) -> Interval | None:
    """95% Wilson score interval: well-behaved for small samples and extreme proportions,
    which matters with ~100 items where a few cases move a metric by several points."""
    if trials == 0:
        return None
    p = successes / trials
    denominator = 1 + _Z**2 / trials
    centre = (p + _Z**2 / (2 * trials)) / denominator
    margin = _Z * math.sqrt(p * (1 - p) / trials + _Z**2 / (4 * trials**2)) / denominator
    return Interval(max(0.0, centre - margin), min(1.0, centre + margin))


@dataclass(frozen=True)
class ClassificationReport:
    confusion: Confusion
    precision: float | None
    recall: float | None
    f1: float | None
    accuracy: float | None
    precision_ci: Interval | None
    recall_ci: Interval | None


def classification_report(truth: Sequence[bool], predicted: Sequence[bool]) -> ClassificationReport:
    c = confusion(truth, predicted)
    precision = ratio(c.tp, c.tp + c.fp)
    recall = ratio(c.tp, c.tp + c.fn)
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall > 0
        else None
    )
    return ClassificationReport(
        confusion=c,
        precision=precision,
        recall=recall,
        f1=f1,
        accuracy=ratio(c.tp + c.tn, c.total),
        precision_ci=wilson(c.tp, c.tp + c.fp),
        recall_ci=wilson(c.tp, c.tp + c.fn),
    )


@dataclass(frozen=True)
class CalibrationBin:
    low: float
    high: float
    count: int
    mean_predicted: float | None
    observed_rate: float | None


@dataclass(frozen=True)
class Calibration:
    brier: float
    expected_calibration_error: float
    bins: list[CalibrationBin]


def calibration(
    truth: Sequence[bool], probabilities: Sequence[float], bins: int = 10
) -> Calibration:
    """How well score/100, read as "chance this lead is qualified", matches reality.

    Brier score is the mean squared error of those probabilities (0 is perfect, 0.25 is
    what always answering 0.5 gets). Expected calibration error is the count-weighted gap
    between predicted and observed rates across equal-width bins.
    """
    if len(truth) != len(probabilities) or not truth:
        raise ValueError("need equal, non-empty sequences")
    if any(not 0 <= p <= 1 for p in probabilities):
        raise ValueError("probabilities must be within [0, 1]")
    n = len(truth)
    brier = sum((p - float(t)) ** 2 for t, p in zip(truth, probabilities, strict=True)) / n
    result: list[CalibrationBin] = []
    ece = 0.0
    for b in range(bins):
        low, high = b / bins, (b + 1) / bins
        # The last bin includes 1.0.
        members = [
            (t, p)
            for t, p in zip(truth, probabilities, strict=True)
            if low <= p < high or (b == bins - 1 and p == 1.0)
        ]
        if not members:
            result.append(CalibrationBin(low, high, 0, None, None))
            continue
        mean_p = sum(p for _, p in members) / len(members)
        observed = sum(t for t, _ in members) / len(members)
        ece += len(members) / n * abs(mean_p - observed)
        result.append(CalibrationBin(low, high, len(members), mean_p, observed))
    return Calibration(brier=brier, expected_calibration_error=ece, bins=result)


def mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None
