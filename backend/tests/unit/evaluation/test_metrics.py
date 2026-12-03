import pytest

from evaluation.metrics import calibration, classification_report, confusion, wilson


def test_confusion_and_classification_report() -> None:
    truth = [True, True, True, False, False, False]
    predicted = [True, True, False, True, False, False]

    report = classification_report(truth, predicted)

    assert (report.confusion.tp, report.confusion.fp, report.confusion.tn, report.confusion.fn) == (
        2,
        1,
        2,
        1,
    )
    assert report.precision == pytest.approx(2 / 3)
    assert report.recall == pytest.approx(2 / 3)
    assert report.f1 == pytest.approx(2 / 3)
    assert report.accuracy == pytest.approx(4 / 6)


def test_undefined_metrics_are_none_not_zero() -> None:
    report = classification_report([True, False], [False, False])

    assert report.precision is None  # no positive predictions: precision is undefined
    assert report.recall == 0.0
    assert report.f1 is None
    assert report.precision_ci is None


def test_mismatched_lengths_are_rejected() -> None:
    with pytest.raises(ValueError):
        confusion([True], [True, False])


def test_wilson_interval_matches_reference_values() -> None:
    interval = wilson(8, 10)
    assert interval is not None
    assert (round(interval.low, 3), round(interval.high, 3)) == (0.49, 0.943)
    zero = wilson(0, 5)
    assert zero is not None and zero.low == 0.0 and zero.high == pytest.approx(0.434, abs=1e-3)
    assert wilson(0, 0) is None


def test_brier_score_bounds() -> None:
    assert calibration([True, False], [1.0, 0.0]).brier == 0.0
    assert calibration([True, False], [0.5, 0.5]).brier == 0.25
    assert calibration([True, False], [0.0, 1.0]).brier == 1.0


def test_calibration_bins_and_ece() -> None:
    truth = [True, False, True, True]
    probabilities = [0.95, 0.95, 0.15, 1.0]

    result = calibration(truth, probabilities, bins=10)

    top = result.bins[9]
    assert top.count == 3  # 1.0 falls in the last bin
    assert top.observed_rate == pytest.approx(2 / 3)
    assert result.bins[1].count == 1
    # Top bin: |0.9667 - 0.6667| * 3/4; low bin: |0.15 - 1| * 1/4.
    assert result.expected_calibration_error == pytest.approx(0.3 * 0.75 + 0.85 * 0.25)


@pytest.mark.parametrize(
    ("truth", "probabilities"), [([], []), ([True], [1.2]), ([True], [0.5, 0.5])]
)
def test_invalid_calibration_input(truth: list[bool], probabilities: list[float]) -> None:
    with pytest.raises(ValueError):
        calibration(truth, probabilities)
